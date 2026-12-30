import os
import sys
from collections.abc import Callable

import matplotlib.pyplot as plt
import numpy as np
import numpy.typing as npt
from ink import HEIGHT, SQUARE, STEP_PX, WIDTH, Sheet, brush_path, fit, noise, smoothstep
from matplotlib.axes import Axes
from matplotlib.figure import Figure
from scipy.ndimage import gaussian_filter1d, map_coordinates, median_filter
from scipy.spatial import cKDTree
from utils import get_df, get_files, kept_styles

plt.switch_backend("Agg")

FloatArray = npt.NDArray[np.float64]
StyleFunc = Callable[["Track"], tuple[Figure, str]]

SUMI_INK = "#1a1a1a"
SUMI_WASH = "#f7f4ee"
MIN_RELIEF_M = 40.0
ALTIMETER_SETTLE_M = 500.0
WIDE = (2400, 1600)

STYLES: dict[str, StyleFunc] = {}


class NoElevationError(ValueError):
    pass


class TooFlatError(ValueError):
    pass


class Track:
    def __init__(
        self, lon: FloatArray, lat: FloatArray, elev: FloatArray, dist: FloatArray
    ) -> None:
        self.lon = lon
        self.lat = lat
        self.elev = elev
        self.dist = dist


def style(name: str) -> Callable[[StyleFunc], StyleFunc]:
    def decorator(func: StyleFunc) -> StyleFunc:
        STYLES[name] = func
        return func

    return decorator


def cumulative_m(lon: FloatArray, lat: FloatArray) -> FloatArray:
    dist = np.zeros(len(lon), dtype=float)
    if len(lon) < 2:
        return dist
    radius = 6_371_000.0
    phi1 = np.radians(lat[:-1])
    phi2 = np.radians(lat[1:])
    dphi = np.radians(np.diff(lat))
    dlmb = np.radians(np.diff(lon))
    a = np.sin(dphi / 2) ** 2 + np.cos(phi1) * np.cos(phi2) * np.sin(dlmb / 2) ** 2
    step = 2 * radius * np.arctan2(np.sqrt(a), np.sqrt(np.maximum(1 - a, 0)))
    dist[1:] = np.cumsum(step)
    return dist


def _filled_elevation(raw: npt.NDArray[np.float64]) -> FloatArray:
    elev = raw.astype(float)
    good = np.isfinite(elev)
    if not good.any():
        raise NoElevationError("track has no elevation")
    if not good.all():
        idx = np.arange(len(elev), dtype=float)
        elev = np.interp(idx, idx[good], elev[good])
    return elev


def load_track(path: str) -> Track:
    df = get_df(path)
    if df.empty:
        raise NoElevationError(f"no points in {path}")
    lon = df["lon"].to_numpy(dtype=float)
    lat = df["lat"].to_numpy(dtype=float)
    elev = _filled_elevation(df["elevation"].to_numpy(dtype=float))
    return Track(lon, lat, elev, cumulative_m(lon, lat))


def _strict_dist(dist: FloatArray) -> FloatArray:
    out = dist.astype(float).copy()
    for i in range(1, len(out)):
        if out[i] <= out[i - 1]:
            out[i] = out[i - 1] + 1e-3
    return out


def resample(track: Track, n: int) -> Track:
    n = max(2, min(n, len(track.dist)))
    if len(track.dist) <= n:
        return track
    dist = _strict_dist(track.dist)
    target = np.linspace(dist[0], dist[-1], n)
    return Track(
        np.interp(target, dist, track.lon),
        np.interp(target, dist, track.lat),
        np.interp(target, dist, track.elev),
        target,
    )


def smooth_meters(values: FloatArray, dist: FloatArray, window_m: float) -> FloatArray:
    if len(values) < 3 or dist[-1] <= dist[0]:
        return values.copy()
    spacing = (dist[-1] - dist[0]) / (len(values) - 1)
    win = int(round(window_m / max(spacing, 1e-6)))
    if win % 2 == 0:
        win += 1
    if win <= 1 or win >= len(values):
        return values.copy()
    kernel = np.ones(win) / win
    pad = win // 2
    return np.convolve(np.pad(values, pad, mode="edge"), kernel, mode="valid")


def climb_spans(
    dist: FloatArray,
    elev: FloatArray,
    min_grade: float = 3.0,
    min_gain: float = 40.0,
    min_len: float = 400.0,
) -> list[tuple[int, int]]:
    """Point index pairs (start, end) of sustained climbs. end is inclusive."""
    n = len(dist)
    if n < 2:
        return []
    run = np.diff(dist)
    rise = np.diff(elev)
    up = (run > 0) & np.isfinite(rise) & (rise / np.maximum(run, 1e-9) * 100.0 >= min_grade)
    spans: list[tuple[int, int]] = []
    i = 0
    last = n - 1
    while i < last:
        if not bool(up[i]):
            i += 1
            continue
        j = i
        while j < last and bool(up[j]):
            j += 1
        gain = float(elev[j] - elev[i])
        length = float(dist[j] - dist[i])
        if gain >= min_gain and length >= min_len:
            spans.append((i, j))
        i = j + 1
    return spans


def attack_release(n: int, power: float = 0.65) -> FloatArray:
    if n <= 1:
        return np.ones(max(n, 1))
    t = np.linspace(0, 1, n)
    return np.sin(np.pi * t) ** power


def local_xy(lon: FloatArray, lat: FloatArray) -> tuple[FloatArray, FloatArray]:
    lat0 = float(np.radians(lat.mean()))
    x = (lon - float(lon.mean())) * np.cos(lat0) * 111_320.0
    y = (lat - float(lat.mean())) * 110_540.0
    return x, y


def _blank(bg: str, figsize: tuple[float, float]) -> tuple[Figure, Axes]:
    fig, ax = plt.subplots(figsize=figsize, dpi=300)
    fig.patch.set_facecolor(bg)
    ax.set_facecolor(bg)
    ax.set_xticks([])
    ax.set_yticks([])
    ax.axis("off")
    fig.subplots_adjust(0, 0, 1, 1)
    return fig, ax


def _stroke(
    ax: Axes,
    xs: FloatArray | list[float],
    ys: FloatArray | list[float],
    color: str,
    lw: float,
    alpha: float,
) -> None:
    ax.plot(
        xs,
        ys,
        color=color,
        linewidth=lw,
        alpha=alpha,
        solid_capstyle="round",
        solid_joinstyle="round",
    )


def _fit(ax: Axes, xs: FloatArray, ys: FloatArray, pad_ratio: float = 0.12) -> None:
    span = max(float(xs.max() - xs.min()), float(ys.max() - ys.min()), 1.0)
    pad = span * pad_ratio
    ax.set_xlim(float(xs.min()) - pad, float(xs.max()) + pad)
    ax.set_ylim(float(ys.min()) - pad, float(ys.max()) + pad)
    ax.set_aspect("equal", adjustable="box")


def _prepare(track: Track, n: int, smooth_m: float) -> Track:
    sampled = resample(track, n)
    elev = smooth_meters(sampled.elev, sampled.dist, smooth_m)
    return Track(sampled.lon, sampled.lat, elev, sampled.dist)


def settle_ends(elev: FloatArray, spacing: float) -> FloatArray:
    """Level off a jump steeper than any runnable slope near the start or the end."""
    out = elev.copy()
    near = max(int(ALTIMETER_SETTLE_M / spacing), 1)
    cliff = np.flatnonzero(np.abs(np.diff(out)) > max(0.6 * spacing, 6.0))
    head, tail = cliff[cliff < near], cliff[cliff >= len(out) - 1 - near]
    if len(head):
        out[: head[-1] + 1] = out[head[-1] + 1]
    if len(tail):
        out[tail[0] + 1 :] = out[tail[0]]
    return out


def hilly(track: Track) -> tuple[Track, float]:
    """The track with its elevation settled, and its relief; refuses one with no hills to draw."""
    even = resample(track, 1500)
    spacing = max(float(np.ptp(even.dist)) / (len(even.dist) - 1), 1e-6)
    # a barometer finding its level jumps for a few hundred metres, a hill does not
    window = min(int(ALTIMETER_SETTLE_M / spacing) | 1, len(even.dist) // 4 | 1)
    elev = median_filter(settle_ends(even.elev, spacing), window, mode="nearest")
    path = Track(even.lon, even.lat, smooth_meters(elev, even.dist, 80), even.dist)
    relief = float(np.ptp(path.elev))
    if relief < MIN_RELIEF_M:
        raise TooFlatError(f"{relief:.0f} m of relief, needs {MIN_RELIEF_M:.0f}")
    return path, relief


def climb_press(path: Track, relief: float) -> FloatArray:
    """Per point: brush pressure on the climbs that make the hill, 1 at 12 percent."""
    grade = np.gradient(path.elev, _strict_dist(path.dist)) * 100.0
    settled = smooth_meters(path.elev, path.dist, 300)
    climbing = np.zeros(len(grade))
    for a, b in climb_spans(path.dist, settled, 1.5, max(15.0, 0.12 * relief), 200.0):
        climbing[a : b + 1] = attack_release(b - a + 1, 0.4)
    press: FloatArray = np.clip(smooth_meters(grade, path.dist, 300) / 12.0, 0, 1) * climbing
    return press


@style("breath")
def breath(track: Track) -> tuple[Figure, str]:
    """Distance across, elevation up: the brush presses on the climbs and their ink drains down."""
    path, relief = hilly(track)
    press = climb_press(path, relief)
    width, height = WIDE
    tall = 0.46 * height * float(np.clip((relief / 500.0) ** 0.5, 0.35, 1.0))
    x = width * (0.08 + 0.84 * (path.dist - path.dist[0]) / float(np.ptp(path.dist)))
    y = 0.76 * height - tall * (path.elev - float(path.elev.min())) / relief
    sheet = Sheet(int(path.dist[-1]) % 9973, WIDE)

    cols = np.arange(int(x[0]), int(x[-1]))
    line = np.interp(cols, x, y)
    held = gaussian_filter1d(np.interp(cols, x, press), 14)
    deep = np.arange(height)[:, None] - line + 26 * (sheet.cloud[:, cols] - 0.5)
    drain = 34 + 230 * held
    body = np.exp(-np.maximum(deep, 0) / drain) * smoothstep(deep / 5)
    ends = np.minimum(1, np.minimum(np.arange(len(cols)), np.arange(len(cols))[::-1]) / 60)
    sheet.water[:, cols] += body * (0.1 + 0.55 * held) * ends
    sheet.water *= smoothstep((0.95 - np.arange(height)[:, None] / height) / 0.16)
    sheet.bleed(reach=6.0, depth=1.5)

    stroke, source = brush_path(np.column_stack([x, y]), 4.0)
    force = np.interp(source, np.arange(len(x)), press)
    sheet.stroke(stroke, 1.4 + 19 * force**1.2, 0.5 + 0.6 * force)
    return sheet.figure(SUMI_WASH, SUMI_INK), SUMI_WASH


@style("terrace")
def terrace(track: Track) -> tuple[Figure, str]:
    """Map shape cut into shelves. Each shelf is a band of elevation."""
    bg, ink = SUMI_WASH, SUMI_INK
    fig, ax = _blank(bg, (8, 8))
    path = _prepare(track, 1200, 180)
    x, y = local_xy(path.lon, path.lat)
    relief = float(path.elev.max() - path.elev.min())
    if relief < 40:
        level = np.zeros(len(x), dtype=int)
    else:
        level = np.floor((path.elev - float(path.elev.min())) / relief * (8 - 1e-6)).astype(int)
        level = np.clip(level, 0, 7)
    extent = max(float(x.max() - x.min()), float(y.max() - y.min()), 1.0)
    gap = extent * (0.065 if int(level.max()) > 0 else 0.0)
    drawn_y = y + level.astype(float) * gap
    start = 0
    for i in range(1, len(level) + 1):
        if i < len(level) and int(level[i]) == int(level[start]):
            continue
        if i - start >= 2:
            _stroke(ax, x[start:i], drawn_y[start:i], ink, 1.7, 0.9)
        if i < len(level):
            _stroke(
                ax,
                [float(x[i - 1]), float(x[i])],
                [float(drawn_y[i - 1]), float(drawn_y[i])],
                ink,
                0.6,
                0.28,
            )
        start = i
    _fit(ax, x, drawn_y, 0.1)
    return fig, bg


def stone_paths(
    path: Track, relief: float
) -> tuple[FloatArray, FloatArray, FloatArray, FloatArray]:
    """Shadow, lifted brush path, corresponding feet, and climbing pressure in page order."""
    x, y = local_xy(path.lon, path.lat)
    span = max(float(np.ptp(x)), float(np.ptp(y)), 1.0)
    rise = (path.elev - float(path.elev.min())) / relief
    rise = rise * span * 0.5 * float(np.clip((relief / 500.0) ** 0.5, 0.25, 1.0))
    flat_x, flat_y = x, y * 0.62
    lift_x, lift_y = x + rise * 0.18, flat_y + rise
    page = fit(
        np.concatenate([flat_x, lift_x]),
        np.concatenate([flat_y, lift_y]),
        (0.13, 0.13, 0.87, 0.87),
        SQUARE,
    )
    shadow, lifted = page[: len(x)], page[len(x) :]
    top, source = brush_path(lifted, 4.0)
    at = np.arange(len(x))
    foot = np.column_stack([np.interp(source, at, shadow[:, k]) for k in (0, 1)])
    return shadow, top, foot, np.interp(source, at, climb_press(path, relief))


@style("stone")
def stone(track: Track) -> tuple[Figure, str]:
    """The route lifted off its own shadow: height is true to the hill, cloth hangs between."""
    path, relief = hilly(track)
    shadow, top, foot, force = stone_paths(path, relief)
    sheet = Sheet(int(path.dist[-1]) % 9973, SQUARE)
    drop = np.linspace(0, 1, 900)[:, None, None]
    cloth = (top + (foot - top) * drop).reshape(-1, 2)
    fall = np.hypot(*(foot - top).T)
    ink = np.outer(1.15 - drop[:, 0, 0], fall / 900).ravel()
    cells = np.round(cloth).astype(int)
    inside = ((cells >= 0) & (cells < SQUARE[0])).all(axis=1)
    np.add.at(sheet.water, (cells[inside, 1], cells[inside, 0]), 0.11 * ink[inside])
    sheet.bleed(reach=4.0, depth=1.5)

    sheet.stroke(brush_path(shadow, 8.0)[0], 1.3, 0.5)
    sheet.stroke(top, 1.8 + 15 * force**1.2, 0.6 + 0.5 * force)
    return sheet.figure(SUMI_WASH, SUMI_INK), SUMI_WASH


def save_figure(fig: Figure, filename: str, bg: str) -> None:
    fig.savefig(filename, dpi=300, facecolor=bg, edgecolor="none")
    plt.close(fig)


def climb_catch(track: Track) -> FloatArray:
    """Per point: how hard the ground pushes back, 0 on the flat or going down, 1 on steep climbs."""
    even = resample(track, 1200)
    elev = smooth_meters(even.elev, even.dist, 160.0)
    grade = np.gradient(elev, _strict_dist(even.dist))
    steep = float(np.clip(np.percentile(grade, 93), 0.018, 0.1))
    return np.interp(track.dist, even.dist, np.clip(grade / steep, 0, 1))


@style("rubbing")
def rubbing(track: Track) -> tuple[Figure, str]:
    """Paper laid over the ground and rubbed: climbs catch dark, the flat stays a bare groove."""
    path, source = brush_path(
        fit(track.lon * np.cos(np.radians(track.lat.mean())), track.lat, (0.17, 0.17, 0.83, 0.83))
    )
    catch = gaussian_filter1d(
        np.interp(source, np.arange(len(track.lon)), climb_catch(track)), 14 / STEP_PX
    )
    tree = cKDTree(path)
    catch = np.array([catch[near].max() for near in tree.query_ball_point(path, 9.0)])

    sheet = Sheet(int(track.dist[-1]) % 9973)
    rng = sheet.rng
    shape = (HEIGHT, WIDTH)
    yy, xx = np.mgrid[0:HEIGHT, 0:WIDTH].astype(float)
    dist, step = tree.query(np.column_stack([xx.ravel(), yy.ravel()]), workers=-1)
    dist, push = np.asarray(dist).reshape(shape), catch[step].reshape(shape)

    sweep = noise(rng, shape, (5.0, 120.0))
    sweep = map_coordinates(sweep, [yy + 0.45 * xx, xx], order=1, mode="wrap")
    reach = 120 + 110 * (sheet.cloud - 0.5) + 170 * (sweep - 0.5)
    hand = smoothstep((reach - dist) / 90) * (0.55 + 0.6 * sweep)

    ridge = 9 + 34 * push
    raised = push * np.exp(-((dist / ridge) ** 4))
    groove = (1 - push) * np.exp(-((dist / 6.5) ** 4))
    drape = push * np.exp(-(((dist - ridge * 1.35) / (0.3 * ridge)) ** 2))
    relief = 0.3 + 0.95 * raised - 0.6 * groove - 0.22 * drape
    sheet.tone = 0.96 * smoothstep((hand * relief - 0.62 * sheet.tooth + 0.02) / 0.14)
    return sheet.figure(SUMI_WASH, SUMI_INK), SUMI_WASH


def create_art(gpx_filename: str, image_filename: str, style_name: str) -> None:
    if style_name not in STYLES:
        available = ", ".join(sorted(STYLES.keys()))
        raise ValueError(f"Unknown style '{style_name}'. Available: {available}")
    try:
        track = load_track(gpx_filename)
    except NoElevationError:
        print(f"No elevation in {gpx_filename}")
        return
    if len(track.lon) < 2:
        print(f"Not enough GPS points in {gpx_filename}")
        return
    try:
        fig, bg = STYLES[style_name](track)
    except TooFlatError as flat:
        print(f"Skipped {style_name}: {gpx_filename} has {flat}")
        return
    save_figure(fig, image_filename, bg)
    print(f"Created {style_name}: {image_filename}")


def main(gpx_dir: str, images_dir: str, styles: list[str] | None = None) -> None:
    os.makedirs(images_dir, exist_ok=True)
    style_names = styles if styles is not None else kept_styles("ground")
    for name, gpx_path in get_files(gpx_dir):
        for style_name in style_names:
            output = os.path.join(images_dir, f"{style_name}-{name}.png")
            create_art(gpx_path, output, style_name)


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("Usage: python ground-art.py <gpx_dir> <images_dir> [--styles s1,s2,...]")
        sys.exit(1)
    gpx_dir, images_dir = sys.argv[1], sys.argv[2]
    styles = None
    args = sys.argv[3:]
    i = 0
    while i < len(args):
        if args[i] == "--styles" and i + 1 < len(args):
            styles = [s.strip() for s in args[i + 1].split(",") if s.strip()]
            i += 2
        else:
            print(f"Unknown argument: {args[i]}")
            sys.exit(1)
    main(gpx_dir, images_dir, styles)
