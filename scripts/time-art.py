import os
import sys
from collections.abc import Callable
from dataclasses import dataclass

import matplotlib.pyplot as plt
import numpy as np
import numpy.typing as npt
import pandas as pd
from ink import HEIGHT, SQUARE, STEP_PX, WIDTH, Sheet, brush_path, fit, noise, smoothstep
from matplotlib.axes import Axes
from matplotlib.figure import Figure
from scipy.ndimage import gaussian_filter, gaussian_filter1d, map_coordinates
from utils import get_df, get_files, kept_styles

plt.switch_backend("Agg")

FloatArray = npt.NDArray[np.float64]
StyleFunc = Callable[["Track"], tuple[Figure, str]]

SUMI_INK = "#1a1a1a"
SUMI_WASH = "#f7f4ee"
GOLD = "#b8913a"
EARTH_RADIUS_M = 6_371_000.0

STYLES: dict[str, StyleFunc] = {}


class NoTimeError(ValueError):
    pass


@dataclass(frozen=True)
class Track:
    lon: FloatArray
    lat: FloatArray
    t: FloatArray
    start: pd.Timestamp

    @property
    def xy(self) -> tuple[FloatArray, FloatArray]:
        lat0 = float(np.radians(self.lat.mean()))
        scale = EARTH_RADIUS_M * np.pi / 180.0
        x = (self.lon - float(self.lon.mean())) * scale * np.cos(lat0)
        y = (self.lat - float(self.lat.mean())) * scale
        return x, y

    @property
    def steps(self) -> tuple[FloatArray, FloatArray]:
        """Per segment: metres covered and seconds taken."""
        x, y = self.xy
        return np.hypot(np.diff(x), np.diff(y)), np.diff(self.t)


@dataclass(frozen=True)
class Stop:
    first: int
    last: int
    seconds: float


def style(name: str) -> Callable[[StyleFunc], StyleFunc]:
    def decorator(func: StyleFunc) -> StyleFunc:
        STYLES[name] = func
        return func

    return decorator


def load_track(path: str) -> Track:
    df = get_df(path)
    if df.empty or df["time"].isna().any():
        raise NoTimeError(f"no timestamps in {path}")
    times = pd.to_datetime(df["time"], utc=True)
    t = (times - times.iloc[0]).dt.total_seconds().to_numpy(dtype=float)
    keep = np.concatenate([[True], np.diff(t) > 0])
    return Track(
        df["lon"].to_numpy(dtype=float)[keep],
        df["lat"].to_numpy(dtype=float)[keep],
        t[keep],
        pd.Timestamp(times.iloc[0]),
    )


def solar_hours(track: Track) -> FloatArray:
    """Clock time of each point as local solar hours, from UTC and longitude."""
    midnight = track.start.normalize()
    utc = (track.start - midnight).total_seconds() + track.t
    return (utc / 3600.0 + track.lon / 15.0) % 24.0


def stops(track: Track, min_seconds: float = 20.0, max_speed: float = 0.4) -> list[Stop]:
    """Runs of segments where the body stood still, longer than a breath."""
    dist, dt = track.steps
    still = (dist < 40.0) & (dist < max_speed * dt)
    out: list[Stop] = []
    i = 0
    while i < len(still):
        if not still[i]:
            i += 1
            continue
        j = i
        while j < len(still) and still[j]:
            j += 1
        seconds = float(dt[i:j].sum())
        if seconds >= min_seconds:
            out.append(Stop(i, j, seconds))
        i = j
    return out


def local_pace(track: Track, reach: int = 6) -> FloatArray:
    """Per segment: median speed of the moving segments around it, itself left out."""
    dist, dt = track.steps
    speed = np.where((dt > 0) & (dist >= 40.0), dist / np.maximum(dt, 1e-9), np.nan)
    out = np.full(len(dist), np.nan)
    for i in range(len(dist)):
        near = np.concatenate([speed[max(0, i - reach) : i], speed[i + 1 : i + 1 + reach]])
        if np.isfinite(near).any():
            out[i] = np.nanmedian(near)
    return out


def signal_gaps(track: Track, min_seconds: float = 90.0, min_metres: float = 80.0) -> list[int]:
    """Segments where the body kept going and the satellite did not.

    A long silent segment at the pace around it is just a straight street; a gap is one whose
    chord speed cannot be that pace (a detour the chord cuts, or a jump ahead).
    """
    dist, dt = track.steps
    rel = dist / np.maximum(dt, 1e-9) / local_pace(track)
    hit = (dt >= min_seconds) & (dist >= min_metres) & ((rel < 0.5) | (rel > 1.6))
    return [int(i) for i in np.where(hit)[0]]


def attack_release(n: int, power: float = 0.65) -> FloatArray:
    if n <= 1:
        return np.ones(max(n, 1))
    return np.sin(np.pi * np.linspace(0, 1, n)) ** power


def turn_pressure(xs: FloatArray, ys: FloatArray, window: int = 5) -> FloatArray:
    heading = np.unwrap(np.arctan2(np.diff(ys), np.diff(xs)))
    turn = np.abs(np.diff(heading, prepend=heading[:1]))
    if len(turn) > window:
        turn = np.convolve(
            np.pad(turn, window // 2, mode="edge"), np.ones(window) / window, "valid"
        )
    out: FloatArray = np.clip(turn / (np.percentile(turn, 95) + 1e-9), 0, 1)
    return out


def _blank(bg: str, figsize: tuple[float, float]) -> tuple[Figure, Axes]:
    fig, ax = plt.subplots(figsize=figsize, dpi=300)
    fig.patch.set_facecolor(bg)
    ax.set_facecolor(bg)
    ax.axis("off")
    fig.subplots_adjust(0, 0, 1, 1)
    return fig, ax


def _fit(ax: Axes, xs: FloatArray, ys: FloatArray, pad_ratio: float = 0.12) -> None:
    span = max(float(np.ptp(xs)), float(np.ptp(ys)), 1.0)
    pad = span * pad_ratio
    cx, cy = (xs.max() + xs.min()) / 2, (ys.max() + ys.min()) / 2
    ax.set_xlim(cx - span / 2 - pad, cx + span / 2 + pad)
    ax.set_ylim(cy - span / 2 - pad, cy + span / 2 + pad)
    ax.set_aspect("equal")


def moving_runs(keep: npt.NDArray[np.bool_]) -> list[tuple[int, int]]:
    """First and last point of each unbroken run of kept segments."""
    edge = np.flatnonzero(np.diff(np.concatenate([[False], keep, [False]]).astype(int)))
    return [(int(a), int(b)) for a, b in edge.reshape(-1, 2)]


@style("ma")
def ma(track: Track) -> tuple[Figure, str]:
    """The rests are the marks: each stop a pool sized by how long you stood; motion a hair."""
    xs, ys = track.xy
    page = fit(xs, ys, (0.14, 0.14, 0.86, 0.86), SQUARE)
    rests = stops(track)
    moving = np.ones(len(xs) - 1, dtype=bool)
    for s in rests:
        moving[s.first : s.last] = False
    sheet = Sheet(3, SQUARE)
    for a, b in moving_runs(moving):
        sheet.stroke(brush_path(page[a : b + 1])[0], 1.0, 0.42)
    for s in rests:
        x, y = page[s.first : s.last + 1].mean(axis=0)
        weight = float(np.clip(np.log1p(s.seconds / 20.0) / np.log1p(30.0), 0.0, 1.0))
        radius = 13 + 92 * weight**1.4
        sheet.pool(x, y, radius * 1.45, 0.06 + 0.12 * weight)
        for _ in range(3):
            dx, dy = sheet.rng.normal(0, radius * 0.14, 2)
            sheet.pool(x + dx, y + dy, radius * sheet.rng.uniform(0.8, 1.05), 0.3 + 0.5 * weight)
    sheet.bleed(reach=6.0, depth=2.8)
    return sheet.figure(SUMI_WASH, SUMI_INK), SUMI_WASH


@style("score")
def score(track: Track) -> tuple[Figure, str]:
    """Clock time runs across, compass heading is the pitch; each straight is a held note."""
    bg, ink = SUMI_WASH, SUMI_INK
    fig, ax = _blank(bg, (16, 5))
    xs, ys = track.xy
    clock = np.unwrap(solar_hours(track), period=24.0)
    moving = np.ones(len(xs) - 1, dtype=bool)
    for s in stops(track):
        moving[s.first : s.last] = False
    heading = np.arctan2(np.diff(xs), np.diff(ys))
    pitch = 7 - np.round(np.mod(heading, 2 * np.pi) / (np.pi / 4)).astype(int) % 8
    first, last = float(clock[0]), float(clock[-1])
    span = max(last - first, 1e-3)
    for line in range(8):
        ax.plot([first, last], [line, line], color=ink, lw=0.25, alpha=0.12, zorder=0)
    for q in np.arange(np.ceil(first * 4) / 4, last, 0.25):
        whole = abs(q - round(q)) < 1e-6
        ax.plot([q, q], [-0.4, 7.4], color=ink, lw=0.5 if whole else 0.25, alpha=0.2, zorder=0)
    i = 0
    while i < len(pitch):
        j = i
        while j + 1 < len(pitch) and pitch[j + 1] == pitch[i] and moving[j + 1] == moving[i]:
            j += 1
        a, b = float(clock[i]), float(clock[j + 1])
        if moving[i] and b - a > span * 0.001:
            mid, half = (a + b) / 2, max(b - a, span * 0.005) / 2
            t = np.linspace(mid - half, mid + half, 48)
            body = 0.03 + 0.16 * attack_release(48, 0.5) * min(1.0, (b - a) / (span * 0.03))
            level = float(pitch[i])
            ax.fill_between(t, level - body, level + body, color=ink, alpha=0.85, linewidth=0)
        i = j + 1
    ax.set_xlim(first - span * 0.03, last + span * 0.03)
    ax.set_ylim(-2.0, 9.0)
    return fig, bg


@style("kintsugi")
def kintsugi(track: Track) -> tuple[Figure, str]:
    """Gold only in the repair: where the body went on and the satellite fell silent."""
    xs, ys = track.xy
    page = fit(xs, ys, (0.13, 0.13, 0.87, 0.87), SQUARE)
    gaps = signal_gaps(track)
    whole = np.ones(len(xs) - 1, dtype=bool)
    whole[gaps] = False
    pressure = turn_pressure(xs, ys)
    sheet, lacquer = Sheet(9, SQUARE), Sheet(10, SQUARE)
    for a, b in moving_runs(whole):
        path, source = brush_path(page[a : b + 1])
        press = np.interp(source, np.arange(b - a) + 0.5, pressure[a:b])
        thirst = gaussian_filter1d(sheet.rng.standard_normal(len(path)), 160 / STEP_PX)
        thirst = thirst / (np.abs(thirst).max() + 1e-9)
        sheet.stroke(path, 2.4 + 9 * press, 0.85 + 0.35 * thirst)
    for i in gaps:
        chord, _ = brush_path(page[i : i + 2])
        # a crack wanders; the lacquer follows it rather than the chord
        jag = gaussian_filter1d(np.cumsum(lacquer.rng.standard_normal(len(chord))), 6 / STEP_PX)
        jag = (jag - np.linspace(jag[0], jag[-1], len(chord))) * 1.1
        side = page[i + 1] - page[i]
        normal = np.array([-side[1], side[0]]) / (np.linalg.norm(side) + 1e-9)
        env = attack_release(len(chord), 0.4)
        bead = min(1.0, len(chord) * STEP_PX / 160)
        lacquer.stroke(chord + np.outer(jag, normal), 3 + 7 * env * bead, 1.15)
    return sheet.figure(SUMI_WASH, SUMI_INK, over=(lacquer, GOLD)), SUMI_WASH


def plate_modes(limit: int = 8) -> list[tuple[int, int]]:
    """Square-plate modes (n < m), lowest pitch first."""
    pairs = [(n, m) for n in range(1, limit) for m in range(n + 1, limit + 1) if (m - n) % 2 == 1]
    return sorted(pairs, key=lambda p: (p[0] ** 2 + p[1] ** 2, p))


def cadence(track: Track, step: float = 5.0) -> tuple[FloatArray, FloatArray]:
    """Frequencies (Hz) and power of the run's speed, periods from 30 s to 20 min."""
    dist, _ = track.steps
    covered = np.concatenate([[0.0], np.cumsum(dist)])
    t = np.arange(0.0, float(track.t[-1]), step)
    speed = np.gradient(np.interp(t, track.t, covered), step)
    speed = speed - speed.mean()
    power = np.abs(np.fft.rfft(speed * np.hanning(len(speed)))) ** 2
    freq = np.fft.rfftfreq(len(speed), step)
    band = (freq >= 1 / 1200) & (freq <= 1 / 30)
    return freq[band].astype(np.float64), power[band].astype(np.float64)


def plate(freq: FloatArray, power: FloatArray, gx: FloatArray, gy: FloatArray) -> FloatArray:
    """Plate displacement driven by the two strongest rhythms; each picks a mode by its pitch."""
    modes = plate_modes()
    peaks = [i for i in range(1, len(power) - 1) if power[i - 1] <= power[i] >= power[i + 1]]
    peaks = sorted(peaks, key=lambda i: -power[i])[:2] or [0]
    lo, hi = np.log(freq[0]), np.log(freq[-1])
    picked = [
        modes[int(round((np.log(freq[i]) - lo) / (hi - lo + 1e-12) * (len(modes) - 1)))]
        for i in peaks
    ]
    # one mode driven twice with opposite signs cancels to a bare grid
    if len(picked) == 2 and picked[0] == picked[1]:
        peaks, picked = peaks[:1], picked[:1]
    field = np.zeros_like(gx)
    for rank, (i, (n, m)) in enumerate(zip(peaks, picked, strict=True)):
        sign = -1.0 if rank == 0 else 1.0
        amp = float(np.sqrt(power[i] / power[peaks[0]]))
        field += amp * (
            np.cos(n * np.pi * gx) * np.cos(m * np.pi * gy)
            + sign * np.cos(m * np.pi * gx) * np.cos(n * np.pi * gy)
        )
    return field


@style("chladni")
def chladni(track: Track) -> tuple[Figure, str]:
    """The run's cadence drives a square plate; sand settles on the lines that do not move."""
    bg, ink = SUMI_WASH, SUMI_INK
    fig, ax = _blank(bg, (8, 8))
    freq, power = cadence(track)
    rng = np.random.default_rng(0)
    gx, gy = rng.random(700_000), rng.random(700_000)
    if len(freq) < 3:
        field = np.cos(np.pi * gx) * np.cos(2 * np.pi * gy)
    else:
        field = plate(freq, power, gx, gy)
    sigma = 0.03 * float(np.std(field)) + 1e-12
    settled = rng.random(len(field)) < np.exp(-((field / sigma) ** 2))
    ax.scatter(gx[settled], gy[settled], s=0.25, c=ink, alpha=0.6, linewidths=0)
    ax.set_xlim(-0.1, 1.1)
    ax.set_ylim(-0.1, 1.1)
    ax.set_aspect("equal")
    return fig, bg


def save_figure(fig: Figure, filename: str, bg: str) -> None:
    fig.savefig(filename, dpi=300, facecolor=bg, edgecolor="none")
    plt.close(fig)


def moving_speed(track: Track) -> FloatArray:
    """Per point: speed while moving, with stops bridged by the pace either side of them."""
    dist, dt = track.steps
    speed = dist / np.maximum(dt, 1e-9)
    moving = np.ones(len(speed), dtype=bool)
    for stop in stops(track):
        moving[stop.first : stop.last] = False
    if not moving.any():
        moving[:] = True
    at = np.arange(len(speed)) + 0.5
    return np.interp(np.arange(len(track.t)), at[moving], np.minimum(speed, 12.0)[moving])


def slowest_stretch(speed: FloatArray, share: float) -> tuple[int, int]:
    """The run of samples, a given share of the whole, with the lowest mean speed."""
    n = max(int(len(speed) * share), 2)
    total = np.concatenate([[0.0], np.cumsum(speed)])
    first = int(np.argmin(total[n:] - total[:-n]))
    return first, first + n


@style("study")
def study(track: Track) -> tuple[Figure, str]:
    """The hardest stretch is finished; the rest is a few searching lines that stop early."""
    x, y = track.xy
    page = fit(x, y)
    path, source = brush_path(page)
    at = np.arange(len(x))
    pace = gaussian_filter1d(np.interp(source, at, moving_speed(track)), len(path) / 60)
    share, whole = 0.16, float(np.ptp(path, axis=0).max())
    first, last = slowest_stretch(pace, share)
    while np.ptp(path[first:last], axis=0).max() > 0.42 * whole and share > 0.03:
        share *= 0.85
        first, last = slowest_stretch(pace, share)
    sheet = Sheet(int(track.t[-1]) % 9973)
    rng = sheet.rng

    for soften, reach in ((70.0, 0.95), (30.0, 0.6), (11.0, 0.32)):
        guess = gaussian_filter1d(path, soften / STEP_PX, axis=0, mode="nearest")
        sway = gaussian_filter1d(rng.standard_normal(guess.shape), 90 / STEP_PX, axis=0)
        guess = guess + sway / sway.std() * 3.0
        for line in (guess[last - 20 :], guess[: first + 20][::-1]):
            line = line[: int(len(line) * reach * rng.uniform(0.75, 1.0))]
            start = 0
            while start < len(line) - 20:
                end = min(start + int(rng.uniform(180, 620) / STEP_PX), len(line))
                fade = 1 - np.arange(start, end) / len(line)
                env = attack_release(end - start, 0.35)
                sheet.stroke(line[start:end], 1.2 + 1.5 * env * fade, 0.55 + 0.4 * fade * env)
                start = end + int(rng.uniform(20, 110) / STEP_PX)

    done = path[first:last]
    turn = np.interp(source, at[:-1] + 0.5, turn_pressure(x, y))[first:last]
    slow = 1 - (pace[first:last] - pace.min()) / max(float(np.ptp(pace)), 1e-9)
    tangent = np.gradient(gaussian_filter1d(done, 12, axis=0), axis=0)
    normal = np.column_stack([-tangent[:, 1], tangent[:, 0]])
    normal /= np.linalg.norm(normal, axis=1, keepdims=True) + 1e-9
    env = attack_release(len(done), 0.3)
    lean = noise(rng, (1, len(done)), (0, 70 / STEP_PX))[0]
    i = 0
    while i < len(done):
        size = (14 + 46 * slow[i] * lean[i]) * env[i]
        spot = done[i] + normal[i] * (size * 0.8 + 6)
        sheet.pool(spot[0], spot[1], size * rng.uniform(0.7, 1.2) + 3, 0.08 + 0.2 * lean[i])
        i += int(rng.uniform(20, 46) / STEP_PX)
    press = np.clip(0.25 * slow + 0.65 * turn + 0.5 * lean - 0.2, 0, 1)
    sheet.stroke(done, 1.6 + env * 17 * press, 0.55 + 0.55 * press)
    for gap in (9.0, 17.0):
        cut = rng.integers(0, len(done) // 3, 2)
        side = (done - normal * (gap + 9 * press[:, None]))[cut[0] : len(done) - cut[1]]
        sheet.stroke(side, 0.8 + 1.2 * attack_release(len(side)), 0.62)
    return sheet.figure(SUMI_WASH, SUMI_INK), SUMI_WASH


def level(x: FloatArray, y: FloatArray) -> tuple[FloatArray, FloatArray]:
    """Turn the route so its long axis lies along the page."""
    points = np.column_stack([x - x.mean(), y - y.mean()])
    axes = np.linalg.svd(points, full_matrices=False)[2]
    if axes[0, 0] < 0:
        axes[0] = -axes[0]
    along, across = points @ axes[0], points @ np.array([-axes[0, 1], axes[0, 0]])
    return along, across


def unsteadiness(track: Track) -> FloatArray:
    """Per point: how far the body was from an even pace, stops included. 0 steady, 1 broken."""
    dist, dt = track.steps
    speed = dist / np.maximum(dt, 1e-9)
    usual = float(np.median(speed[speed > 0.4])) if (speed > 0.4).any() else 1.0
    swing = np.clip(np.abs(speed / usual - 1) / 0.8, 0, 1)
    for stop in stops(track):
        swing[stop.first : stop.last] = 1.0
    return np.interp(np.arange(len(track.t)), np.arange(len(swing)) + 0.5, swing)


@style("canal")
def canal(track: Track) -> tuple[Figure, str]:
    """The route above still water: an even pace keeps its echo whole, stops and surges break it."""
    x, y = level(*track.xy)
    path, source = brush_path(fit(x, y, (0.1, 0.1, 0.9, 0.49)))
    at = np.arange(len(x))
    turn = np.interp(source, at[:-1] + 0.5, turn_pressure(x, y))
    broken = gaussian_filter1d(np.interp(source, at, unsteadiness(track)), 26 / STEP_PX)
    sheet = Sheet(int(track.t[-1]) % 9973)
    rng = sheet.rng

    start = 0
    while start < len(path) - 8:
        end = min(start + int(rng.uniform(400, 900) / STEP_PX), len(path))
        spent = np.linspace(0, 1, end - start)
        sheet.stroke(path[start:end], 2.2 + 11 * turn[start:end], 1.05 - 0.45 * spent**2)
        start = end - 3 if end < len(path) else end

    rows, cols, dist, step = sheet.nearest(path, 60.0)
    mass, swing = np.zeros((HEIGHT, WIDTH)), np.zeros((HEIGHT, WIDTH))
    near = np.exp(-((dist / 25) ** 2))
    mass[rows, cols], swing[rows, cols] = near, near * broken[step]
    swing = gaussian_filter(swing, 14) / (gaussian_filter(mass, 14) + 1e-3)

    water = float(path[:, 1].max()) + 26
    yy, xx = np.mgrid[0:HEIGHT, 0:WIDTH].astype(float)
    depth = yy - water
    above = water - depth / 0.86
    ripple = noise(rng, (HEIGHT, WIDTH), (4.5, 70.0)) - 0.5
    trouble = map_coordinates(swing, [above, xx], order=1)
    shift = ripple * (5 + 170 * trouble) * np.clip(depth / 120, 0.25, 1)
    echo = map_coordinates(gaussian_filter(sheet.tone, (0.8, 2.0)), [above, xx + shift], order=1)
    glint = noise(rng, (HEIGHT, WIDTH), (3.0, 46.0))
    lit = smoothstep((glint - 0.05 - 0.66 * trouble) / 0.12)
    below = depth > 0
    sheet.tone[below] = (echo * lit * (0.62 + 0.36 * sheet.tooth))[below]
    return sheet.figure(SUMI_WASH, SUMI_INK), SUMI_WASH


def create_art(gpx_filename: str, image_filename: str, style_name: str) -> None:
    if style_name not in STYLES:
        available = ", ".join(sorted(STYLES.keys()))
        raise ValueError(f"Unknown style '{style_name}'. Available: {available}")
    try:
        track = load_track(gpx_filename)
    except NoTimeError:
        print(f"No timestamps in {gpx_filename}")
        return
    if len(track.t) < 3:
        print(f"Not enough timed points in {gpx_filename}")
        return
    fig, bg = STYLES[style_name](track)
    save_figure(fig, image_filename, bg)
    print(f"Created {style_name}: {image_filename}")


def main(gpx_dir: str, images_dir: str, styles: list[str] | None = None) -> None:
    os.makedirs(images_dir, exist_ok=True)
    style_names = styles if styles is not None else kept_styles("time")
    for name, gpx_path in get_files(gpx_dir):
        for style_name in style_names:
            output = os.path.join(images_dir, f"{style_name}-{name}.png")
            create_art(gpx_path, output, style_name)


if __name__ == "__main__":
    if len(sys.argv) not in (3, 5) or (len(sys.argv) == 5 and sys.argv[3] != "--styles"):
        sys.exit("Usage: python time-art.py <gpx_dir> <images_dir> [--styles s1,s2]")
    main(sys.argv[1], sys.argv[2], sys.argv[4].split(",") if len(sys.argv) == 5 else None)
