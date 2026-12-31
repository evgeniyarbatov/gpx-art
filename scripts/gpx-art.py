import ast
import os
import random
import sys
import time
from collections.abc import Callable, Sequence

import gpxpy
import matplotlib.pyplot as plt
import numpy as np
import numpy.typing as npt
from ink import STEP_PX, Sheet, brush_path, fit
from matplotlib.axes import Axes
from matplotlib.figure import Figure
from scipy.ndimage import gaussian_filter, map_coordinates
from utils import get_files, get_lon_lat, kept_styles

FloatArray = npt.NDArray[np.float64]
StyleFunc = Callable[[FloatArray, FloatArray], tuple[Figure, str]]

# ============================================================================
# STYLE CATALOG - Easy to add/remove styles
# ============================================================================

STYLES: dict[str, StyleFunc] = {}


def style(name: str) -> Callable[[StyleFunc], StyleFunc]:
    """Decorator to register a style function"""

    def decorator(func: StyleFunc) -> StyleFunc:
        STYLES[name] = func
        return func

    return decorator


def extract_style_source(script_path: str, style_name: str) -> str:
    """
    Extract the full source code of a function decorated with @style('style_name').
    Includes the decorator and full function body.
    """
    try:
        with open(script_path) as f:
            source = f.read()
    except Exception as e:
        return f"# Error reading source: {e}"

    try:
        tree = ast.parse(source)
    except Exception as e:
        return f"# Error parsing source: {e}"

    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            # Check decorators
            for dec in node.decorator_list:
                if (
                    isinstance(dec, ast.Call)
                    and getattr(dec.func, "id", None) == "style"
                    and dec.args
                    and isinstance(dec.args[0], ast.Constant)
                    and dec.args[0].value == style_name
                ):
                    # Include decorators and full function body.
                    lines = source.splitlines()
                    start_line = node.lineno
                    if node.decorator_list:
                        start_line = min(d.lineno for d in node.decorator_list)
                    func_lines = lines[start_line - 1 : node.end_lineno]
                    return "\n".join(func_lines) + "\n"

    return f"# Could not find function decorated with @style('{style_name}')"


# ============================================================================
# COLOR PALETTES
# ============================================================================

ZEN_MINIMAL = [
    ("#fefefe", "#2c2c2c"),
    ("#f9f9f9", "#3a3a3a"),
    ("#ffffff", "#1a1a1a"),
    ("#fcfcfc", "#444444"),
]

# Japanese-lens accents (not full palettes — single materials)
SUMI_INK = "#1a1a1a"
SUMI_WASH = "#f7f4ee"

CITY_RUN_EXTENT = 0.035


# ============================================================================
# UTILITY FUNCTIONS
# ============================================================================


def extract_coordinates(gpx_filename: str) -> tuple[FloatArray, FloatArray]:
    lons, lats = get_lon_lat(gpx_filename)
    return np.array(lons), np.array(lats)


def create_figure(bg_color: str, dpi: int = 300) -> tuple[Figure, Axes]:
    """Create matplotlib figure with standard settings"""
    fig, ax = plt.subplots(dpi=dpi)
    ax.set_facecolor(bg_color)
    ax.set_aspect("equal", "datalim")
    ax.set_xticks([])
    ax.set_yticks([])
    ax.axis("off")
    return fig, ax


def save_figure(fig: Figure, filename: str, bg_color: str) -> None:
    """Save figure with standard settings"""
    fig.tight_layout(pad=0.1)
    plt.savefig(filename, dpi=300, facecolor=bg_color, edgecolor="none", bbox_inches="tight")
    plt.close()


def segment_lengths(lons: FloatArray, lats: FloatArray) -> FloatArray:
    """Per-segment Euclidean lengths in lon/lat degrees."""
    return np.hypot(np.diff(lons), np.diff(lats))


def path_extent(lons: FloatArray, lats: FloatArray) -> float:
    """Characteristic scale of the track bounding box."""
    return float(max(lons.max() - lons.min(), lats.max() - lats.min(), 1e-9))


def structure_scale(lons: FloatArray, lats: FloatArray) -> float:
    """Multiplier for distances tuned on city runs; never below 1, so compact loops stay dense."""
    return max(path_extent(lons, lats) / CITY_RUN_EXTENT, 1.0)


def downsample_path(lons: FloatArray, lats: FloatArray, n: int) -> tuple[FloatArray, FloatArray]:
    """Evenly sample n points along the index (not arc length)."""
    if len(lons) <= n:
        return lons.copy(), lats.copy()
    idx = np.linspace(0, len(lons) - 1, n).astype(int)
    return lons[idx], lats[idx]


def even_path(lons: FloatArray, lats: FloatArray, n: int = 6000) -> tuple[FloatArray, FloatArray]:
    """Points spaced evenly along the route, so straights count as much as corners."""
    dist = np.concatenate([[0.0], np.cumsum(segment_lengths(lons, lats))])
    grid = np.linspace(0, dist[-1], max(n, len(lons)))
    return np.interp(grid, dist, lons), np.interp(grid, dist, lats)


def pad_limits(ax: Axes, lons: FloatArray, lats: FloatArray, pad_ratio: float = 0.12) -> None:
    """Expand axes so thin/faint styles don't get clipped by tight bbox."""
    extent = path_extent(lons, lats)
    pad = extent * pad_ratio
    ax.set_xlim(lons.min() - pad, lons.max() + pad)
    ax.set_ylim(lats.min() - pad, lats.max() + pad)


def flow_path(lons: FloatArray, lats: FloatArray, n: int = 400) -> tuple[FloatArray, FloatArray]:
    """Organic mid-density path — more life than bones, less noise than raw GPS."""
    return downsample_path(lons, lats, min(n, len(lons)))


def ink_stroke(
    ax: Axes,
    xs: FloatArray | Sequence[float],
    ys: FloatArray | Sequence[float],
    color: str,
    lw: float = 3.5,
    alpha: float = 1.0,
) -> None:
    """Rounded ink line."""
    ax.plot(
        xs,
        ys,
        color=color,
        linewidth=lw,
        alpha=alpha,
        solid_capstyle="round",
        solid_joinstyle="round",
    )


def pace_weights(lons: FloatArray, lats: FloatArray) -> FloatArray:
    """Slow steps → high weight (thick ink). Length N, aligned to points."""
    d = segment_lengths(lons, lats)
    inv = 1.0 / (d + np.percentile(d[d > 0], 15) + 1e-12)
    w = inv / (inv.max() + 1e-12)
    out = np.empty(len(lons))
    out[0] = w[0]
    out[-1] = w[-1]
    if len(lons) > 2:
        out[1:-1] = 0.5 * (w[:-1] + w[1:])
    return out


def turn_pressure(xs: FloatArray, ys: FloatArray, smooth: int = 11) -> FloatArray:
    """Turning intensity [0, 1] along path — thick at corners."""
    pressure = np.zeros(len(xs))
    for i in range(1, len(xs) - 1):
        v1 = np.array([xs[i] - xs[i - 1], ys[i] - ys[i - 1]])
        v2 = np.array([xs[i + 1] - xs[i], ys[i + 1] - ys[i]])
        n1, n2 = np.linalg.norm(v1), np.linalg.norm(v2)
        if n1 > 0 and n2 > 0:
            pressure[i] = 1 - np.clip(np.dot(v1, v2) / (n1 * n2), -1, 1)
    if len(pressure) > smooth and smooth > 1:
        k = smooth if smooth % 2 == 1 else smooth + 1
        p = np.pad(pressure, k // 2, mode="edge")
        pressure = np.convolve(p, np.ones(k) / k, mode="valid")
    result: FloatArray = pressure / (pressure.max() + 1e-12)
    return result


def attack_release(n: int, power: float = 0.65) -> FloatArray:
    """Sin envelope [0, 1] over n segment starts of a phrase."""
    if n <= 1:
        return np.ones(max(n, 1))
    t = np.linspace(0, 1, n)
    return np.sin(np.pi * t) ** power


def path_normals(xs: FloatArray, ys: FloatArray) -> tuple[FloatArray, FloatArray]:
    """Unit normals along path (length N)."""
    dx = np.gradient(xs)
    dy = np.gradient(ys)
    L = np.hypot(dx, dy) + 1e-12
    return -dy / L, dx / L


def marble_drop(rings: list[FloatArray], centre: FloatArray, r: float) -> list[FloatArray]:
    """A drop of radius r on water pushes every ring already floating outward, area-preserving."""
    out = []
    for ring in rings:
        d = ring - centre
        n2 = np.maximum((d**2).sum(axis=1, keepdims=True), 1e-18)
        out.append(centre + d * np.sqrt(1 + r * r / n2))
    return out


def refine_ring(ring: FloatArray, max_step: float) -> FloatArray:
    """Subdivide a closed ring so no edge is longer than max_step."""
    nxt = np.roll(ring, -1, axis=0)
    k = np.maximum(1, np.ceil(np.linalg.norm(nxt - ring, axis=1) / max_step).astype(int))
    if k.max() == 1:
        return ring
    return np.vstack(
        [
            ring[i] + (nxt[i] - ring[i]) * (np.arange(k[i])[:, None] / k[i])
            for i in range(len(ring))
        ]
    )


# ============================================================================
# STYLE IMPLEMENTATIONS
# ============================================================================


@style("stitch")
def stitch(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """Running stitch: thread pulled straight, short at turns; each new lap sews its own row."""
    xs, ys = even_path(lons, lats, 1100)
    path, source = brush_path(fit(xs, ys, (0.1, 0.1, 0.9, 0.9)))
    turn = np.interp(source, np.arange(len(xs)), turn_pressure(xs, ys, smooth=25))
    sheet = Sheet(5)
    rng = sheet.rng

    sewn: list[FloatArray] = []
    start = 0
    while start < len(path) - 8:
        reach = rng.uniform(0.75, 1.25) * (92 - 50 * float(turn[start]))
        end = min(start + int(reach / STEP_PX), len(path) - 1)
        ends = path[[start, end]]
        middle = ends.mean(axis=0)
        row = sum(float(np.hypot(*(middle - other))) < 24 for other in sewn[:-2])
        across = np.array([ends[0, 1] - ends[1, 1], ends[1, 0] - ends[0, 0]])
        across = across / (np.hypot(*across) + 1e-9) * (1 if across[1] >= 0 else -1)
        sewn.append(middle)
        thread, _ = brush_path(ends + across * 17 * row + rng.normal(0, 1.5, (2, 2)))
        sheet.stroke(thread, 3.0 + 5.0 * attack_release(len(thread), 0.5), 0.95)
        start = end + int(rng.uniform(20, 32) / STEP_PX)
    return sheet.figure(SUMI_WASH, SUMI_INK), SUMI_WASH


@style("scaffold")
def scaffold(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """The route propped up from a ground line: posts crowd where it climbs the page."""
    xs, ys = even_path(lons, lats, 1100)
    page = fit(xs, ys, (0.12, 0.12, 0.88, 0.88))
    ground = float(page[:, 1].mean())
    sheet = Sheet(11)
    rng = sheet.rng
    path, source = brush_path(page, 3.0)
    turn = np.interp(source, np.arange(len(xs)), turn_pressure(xs, ys, smooth=9))

    feet = range(0, len(page), 8)
    for k, i in enumerate(feet):
        x, y = page[i]
        if rng.random() < 0.12 or abs(y - ground) < 8:
            continue
        foot = ground if rng.random() < 0.8 else y + (ground - y) * rng.uniform(0.35, 0.85)
        lean = rng.normal(0, 2.0)
        post, _ = brush_path(np.array([[x, y], [x + lean, foot + rng.normal(0, 4)]]))
        sheet.stroke(post, rng.uniform(0.6, 1.3), np.linspace(0.85, 0.42, len(post)))
        if k % 2 == 0 and i + 8 < len(page) and rng.random() < 0.8:
            brace, _ = brush_path(np.array([[x, foot], page[i + 8]]))
            sheet.stroke(brace, 1.3, 0.8)
    sheet.stroke(path, 2.0 + 5.5 * turn, 0.95)
    return sheet.figure(SUMI_WASH, SUMI_INK), SUMI_WASH


@style("painting")
def painting(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """Ink wash alone: blots dropped along the route, no line under them."""
    sheet = Sheet(random.randrange(2**31))
    path, _ = brush_path(fit(lons, lats, (0.15, 0.15, 0.85, 0.85)))
    for _ in range(34):
        x, y = path[random.randrange(len(path))]
        wet = random.random()
        for _ in range(random.randint(2, 5)):
            sheet.pool(
                x + random.gauss(0, 10 + 20 * wet),
                y + random.gauss(0, 10 + 20 * wet),
                random.uniform(0.5, 1.2) * (18 + 84 * wet**2),
                random.uniform(0.05, 0.2) + 0.7 * (1 - wet) ** 3,
            )
    sheet.bleed(reach=7.0, depth=2.6)
    return sheet.figure(SUMI_WASH, SUMI_INK), SUMI_WASH


@style("notan-fill")
def notan_fill(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """The route as one solid mass: a skyline silhouette filled black, not a line."""
    bg_color, fg_color = "#f9f6f0", "#141414"
    fig, ax = create_figure(bg_color)
    lons, lats = even_path(lons, lats)

    n_bins = 120
    edges = np.linspace(lons.min(), lons.max(), n_bins + 1)
    bin_idx = np.clip(np.digitize(lons, edges) - 1, 0, n_bins - 1)
    skyline = np.full(n_bins, np.nan)
    for b in range(n_bins):
        mask = bin_idx == b
        if mask.any():
            skyline[b] = lats[mask].max()
    valid = ~np.isnan(skyline)
    if valid.sum() >= 2:
        skyline = np.interp(np.arange(n_bins), np.flatnonzero(valid), skyline[valid])
    elif valid.any():
        skyline[:] = skyline[valid][0]

    centers = (edges[:-1] + edges[1:]) / 2
    base = lats.min() - (lats.max() - lats.min()) * 0.06
    poly_x = np.concatenate([centers, centers[::-1]])
    poly_y = np.concatenate([skyline, np.full(n_bins, base)])
    ax.fill(poly_x, poly_y, color=fg_color, alpha=0.95, linewidth=0)

    pad_limits(ax, lons, lats, 0.1)
    return fig, bg_color


@style("tempo-grid")
def tempo_grid(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """Small multiples: the route split into equal-count chunks, one panel per chunk."""
    bg_color, fg_color = random.choice(ZEN_MINIMAL)
    xs, ys = flow_path(lons, lats, 900)

    cols, n_chunks = 4, 12
    rows = -(-n_chunks // cols)
    fig, axes = plt.subplots(rows, cols, dpi=300, figsize=(cols * 1.6, rows * 1.6))
    fig.patch.set_facecolor(bg_color)

    bounds = np.linspace(0, len(xs), n_chunks + 1).astype(int)
    weights = pace_weights(xs, ys)
    for i, ax in enumerate(axes.flat):
        ax.set_facecolor(bg_color)
        ax.set_aspect("equal", "datalim")
        ax.set_xticks([])
        ax.set_yticks([])
        ax.axis("off")
        if i >= n_chunks:
            continue
        a, b = bounds[i], bounds[i + 1]
        if b - a < 2:
            continue
        seg_x, seg_y = xs[a:b], ys[a:b]
        w = weights[a:b]
        for j in range(len(seg_x) - 1):
            ink_stroke(
                ax,
                seg_x[j : j + 2],
                seg_y[j : j + 2],
                fg_color,
                lw=0.8 + w[j] * 2.6,
                alpha=0.85,
            )
        pad_limits(ax, seg_x, seg_y, 0.15)

    return fig, bg_color


@style("corridor")
def corridor(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """Filled mass from local spread, not distance-from-baseline: thick where the route loops."""
    bg_color, fg_color = "#f9f6f0", "#141414"
    fig, ax = create_figure(bg_color)
    lons, lats = even_path(lons, lats)

    n_bins = 140
    edges = np.linspace(lons.min(), lons.max(), n_bins + 1)
    bin_idx = np.clip(np.digitize(lons, edges) - 1, 0, n_bins - 1)
    top = np.full(n_bins, np.nan)
    bottom = np.full(n_bins, np.nan)
    for b in range(n_bins):
        mask = bin_idx == b
        if mask.any():
            top[b] = lats[mask].max()
            bottom[b] = lats[mask].min()
    valid = ~np.isnan(top)
    if valid.sum() >= 2:
        idxs = np.arange(n_bins)
        top = np.interp(idxs, idxs[valid], top[valid])
        bottom = np.interp(idxs, idxs[valid], bottom[valid])
    elif valid.any():
        top[:] = top[valid][0]
        bottom[:] = bottom[valid][0]

    centers = (edges[:-1] + edges[1:]) / 2
    poly_x = np.concatenate([centers, centers[::-1]])
    poly_y = np.concatenate([top, bottom[::-1]])
    ax.fill(poly_x, poly_y, color=fg_color, alpha=0.9, linewidth=0)

    pad_limits(ax, lons, lats, 0.12)
    return fig, bg_color


@style("network")
def network(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """Turns wired to their nearest neighbours: a knot grows heavy where the route keeps returning."""
    xs, ys = even_path(lons, lats, 1100)
    page = fit(xs, ys, (0.14, 0.14, 0.86, 0.86))
    order = np.argsort(-turn_pressure(xs, ys, smooth=9), kind="stable")
    knots: list[int] = []
    for i in order:
        if all(np.hypot(*(page[i] - page[k])) > 62 for k in knots):
            knots.append(int(i))
        if len(knots) == 42:
            break
    nodes = page[knots]
    visits = (np.hypot(*(page[:, None] - nodes[None]).transpose(2, 0, 1)) < 45).sum(axis=0)
    weight = visits / visits.max()

    sheet = Sheet(23)
    rng = sheet.rng
    gaps = np.hypot(*(nodes[:, None] - nodes[None]).transpose(2, 0, 1))
    wires = {(min(i, j), max(i, j)) for i in range(len(nodes)) for j in np.argsort(gaps[i])[1:4]}
    along = np.argsort(knots)
    wires |= {(min(i, j), max(i, j)) for i, j in zip(along, along[1:], strict=False)}
    for i, j in sorted(wires):
        slack = np.array([0, rng.uniform(0, 0.05) * gaps[i, j]])
        wire, _ = brush_path(
            np.array([nodes[i], nodes[[i, j]].mean(axis=0) + slack, nodes[j]]), 30
        )
        pull = 0.5 * (weight[i] + weight[j]) * min(1.0, 110 / gaps[i, j])
        sheet.stroke(wire, 0.9 + 5.5 * pull, np.linspace(0.95, 0.55 + 0.3 * pull, len(wire)))
    for (x, y), w in zip(nodes, weight, strict=True):
        sheet.pool(x, y, 7 + 30 * w, 0.5 + 0.7 * w)
    return sheet.figure(SUMI_WASH, SUMI_INK), SUMI_WASH


@style("simplify")
def simplify(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """Progressive simplification layers"""
    bg_color, fg_color = random.choice(ZEN_MINIMAL)
    fig, ax = create_figure(bg_color)

    gpx = gpxpy.gpx.GPX()
    gpx_track = gpxpy.gpx.GPXTrack()
    gpx.tracks.append(gpx_track)
    gpx_segment = gpxpy.gpx.GPXTrackSegment()
    gpx_track.segments.append(gpx_segment)

    for lon, lat in zip(lons, lats, strict=False):
        gpx_segment.points.append(gpxpy.gpx.GPXTrackPoint(lat, lon))

    tolerance_values = structure_scale(lons, lats) * np.linspace(10, 100, 10)
    for tolerance in tolerance_values:
        gpx_copy = gpx.clone()
        gpx_copy.simplify(tolerance)

        simple_lons, simple_lats = [], []
        for track in gpx_copy.tracks:
            for segment in track.segments:
                for point in segment.points:
                    simple_lons.append(point.longitude)
                    simple_lats.append(point.latitude)

        if len(simple_lons) > 1:
            ax.plot(
                simple_lons,
                simple_lats,
                color=fg_color,
                linewidth=1.2,
                solid_capstyle="round",
            )

    return fig, bg_color


# ============================================================================
# JAPANESE LENS
# Between bones and noise: clear ideas, living line, room to breathe.
# ============================================================================


# --- Sumi-e (墨絵) ---


@style("sumi-wet")
def sumi_wet(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """Wet pools where the route turns: ink creeps along the fibres, broken spine between."""
    xs, ys = flow_path(lons, lats, 480)
    energy = np.clip(0.4 * pace_weights(xs, ys) + 0.6 * turn_pressure(xs, ys, smooth=9), 0, 1)
    sheet = Sheet(17)
    path, source = brush_path(fit(xs, ys, (0.16, 0.16, 0.84, 0.84)))
    force = np.interp(source, np.arange(len(xs)), energy)
    normals = np.column_stack(path_normals(path[:, 0], path[:, 1]))
    rng = sheet.rng

    i = 0
    while i < len(path):
        e = float(force[i])
        if e > 0.3 or rng.random() < 0.2:
            for _ in range(int(rng.integers(1, 3 + int(e * 3)))):
                x, y = path[i] + normals[i] * rng.normal(0, 6 + 22 * e)
                sheet.pool(x, y, (10 + 62 * e) * rng.uniform(0.4, 1.3), 0.08 + 0.32 * e)
        i += int(rng.uniform(30, 90) / STEP_PX)

    start = 0
    while start < len(path) - 8:
        end = min(start + int(rng.uniform(90, 420) / STEP_PX), len(path))
        if rng.random() > 0.25 and end - start > 8:
            env = attack_release(end - start, 0.7)
            sheet.stroke(path[start:end], 1 + env * (2 + 7 * force[start:end]), 0.45 + 0.5 * env)
        start = end + int(rng.uniform(10, 60) / STEP_PX)
    return sheet.figure(SUMI_WASH, SUMI_INK), SUMI_WASH


# --- Shodō (書道) ---


@style("shodo")
def shodo(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """Fude pressure: the brush presses at turns, is dipped there, and runs dry between."""
    xs, ys = flow_path(lons, lats, 720)
    energy = np.clip(0.7 * turn_pressure(xs, ys, smooth=9) + 0.3 * pace_weights(xs, ys), 0, 1)
    sheet = Sheet(2)
    path, source = brush_path(fit(xs, ys))
    force = np.interp(source, np.arange(len(xs)), energy)

    start = 0
    while start < len(path) - 8:
        least, most = (int(px / STEP_PX) for px in (260, 760))
        ahead = force[start + least : start + most]
        end = start + least + int(ahead.argmax()) if len(ahead) else len(path)
        run = force[start:end]
        spent = np.linspace(0, 1, len(run))
        sheet.stroke(path[start:end], 1.6 + 19 * run, 1.05 - 0.55 * spent**1.6 + 0.3 * run)
        if run[0] > 0.45:
            x, y = path[start]
            sheet.pool(x, y, 12 + 26 * float(run[0]), 0.5)
        start = max(end - 4, start + 1)
    return sheet.figure(SUMI_WASH, SUMI_INK), SUMI_WASH


@style("suminagashi")
def suminagashi(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """Ink drops land where the body slowed; the route is the comb dragged through the water."""
    xs, ys = flow_path(lons, lats, 900)
    extent = path_extent(xs, ys)
    xs, ys = (xs - xs.min()) / extent, (ys - ys.min()) / extent
    k = 15
    slow = np.convolve(np.pad(pace_weights(xs, ys), k // 2, mode="edge"), np.ones(k) / k, "valid")
    floor = np.percentile(slow, 55)
    centres: list[int] = []
    for i in np.argsort(-slow):
        if slow[i] < floor or len(centres) == 9:
            break
        if all(abs(i - j) > len(xs) // 14 for j in centres):
            centres.append(int(i))
    rng = np.random.default_rng(5)
    theta = np.linspace(0, 2 * np.pi, 240, endpoint=False)
    unit = np.column_stack([np.cos(theta), np.sin(theta)])
    rings: list[FloatArray] = []
    inked: list[bool] = []
    for i in sorted(centres):
        c = np.array([xs[i], ys[i]])
        strength = (slow[i] - slow.min()) / (np.ptp(slow) + 1e-12)
        r0 = 0.009 + 0.008 * strength
        # alternate ink and clear water at one centre, as the brushes do in turn
        for m in range(8 + 2 * int(strength * 7)):
            r = r0 * (0.9 if m % 2 == 0 else 1.1) * float(rng.uniform(0.8, 1.2))
            rings = [*marble_drop(rings, c, r), c + unit * r]
            inked.append(m % 2 == 0)
    rings = [refine_ring(ring, 0.004) for ring in rings]
    dist = np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(xs), np.diff(ys)))])
    t = np.arange(0.0, dist[-1], 0.002)
    route = np.column_stack([np.interp(t, dist, xs), np.interp(t, dist, ys)])
    tangent = np.gradient(route, axis=0)
    tangent /= np.linalg.norm(tangent, axis=1, keepdims=True) + 1e-12
    # blurred tangents give a smooth drag field: overlapping laps cancel instead of shredding rings
    lo = np.vstack([*rings, route]).min(axis=0) - 0.15
    span = float((np.vstack([*rings, route]).max(axis=0) + 0.15 - lo).max())
    res = 600
    ij = ((route - lo) / span * (res - 1)).astype(int)
    fx, fy = np.zeros((res, res)), np.zeros((res, res))
    np.add.at(fx, (ij[:, 1], ij[:, 0]), tangent[:, 0])
    np.add.at(fy, (ij[:, 1], ij[:, 0]), tangent[:, 1])
    sigma = 0.012 / span * res
    fx, fy = gaussian_filter(fx, sigma), gaussian_filter(fy, sigma)
    peak = float(np.hypot(fx, fy).max()) + 1e-12
    steps, reach = 30, 0.22
    for _ in range(steps):
        moved = []
        for ring in rings:
            g = ((ring - lo) / span * (res - 1)).T[::-1]
            v = np.column_stack([map_coordinates(fx, g, order=1), map_coordinates(fy, g, order=1)])
            moved.append(refine_ring(ring + v / peak * reach / steps, 0.003))
        rings = moved
    allp = np.vstack([*rings, route])
    page = fit(allp[:, 0], allp[:, 1], (0.1, 0.1, 0.9, 0.9))
    *shapes, line = np.split(page, np.cumsum([len(ring) for ring in rings]))
    sheet = Sheet(5)
    sheet.stroke(brush_path(line)[0], 1.0, 0.5)
    sheet.marble(shapes, inked)
    return sheet.figure(SUMI_WASH, SUMI_INK), SUMI_WASH


# ============================================================================
# MAIN FUNCTIONS
# ============================================================================


def create_art(gpx_filename: str, image_filename: str, style_name: str) -> None:
    """Create art from GPX file using specified style"""
    start_time = time.time()  # ⏱ Start timing

    if style_name not in STYLES:
        available = ", ".join(sorted(STYLES.keys()))
        raise ValueError(f"Unknown style '{style_name}'. Available: {available}")

    lons, lats = extract_coordinates(gpx_filename)

    if len(lons) < 2:
        print(f"Not enough GPS points in {gpx_filename}")
        return

    fig, bg_color = STYLES[style_name](lons, lats)
    save_figure(fig, image_filename, bg_color)

    end_time = time.time()  # ⏱ End timing
    duration = end_time - start_time

    print(f"Created {style_name}: {image_filename} ({duration:.2f} seconds)")


def main(gpx_dir: str, images_dir: str, styles: list[str] | None = None, repeat: int = 1) -> None:
    os.makedirs(images_dir, exist_ok=True)
    style_names = styles if styles is not None else kept_styles("lonlat")
    for name, gpx_path in get_files(gpx_dir):
        for style_name in style_names:
            for r in range(1, repeat + 1):
                suffix = f"{style_name}-{r}" if repeat > 1 else style_name
                output_filename = os.path.join(images_dir, f"{suffix}-{name}.png")
                create_art(gpx_path, output_filename, style_name)


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("Usage: python gpx-art.py <gpx_dir> <images_dir> [--styles s1,s2,...] [--repeat N]")
        sys.exit(1)

    gpx_dir, images_dir = sys.argv[1], sys.argv[2]
    styles = None
    repeat = 1
    args = sys.argv[3:]
    i = 0
    while i < len(args):
        if args[i] == "--styles" and i + 1 < len(args):
            styles = [s.strip() for s in args[i + 1].split(",") if s.strip()]
            i += 2
        elif args[i] == "--repeat" and i + 1 < len(args):
            repeat = int(args[i + 1])
            i += 2
        else:
            print(f"Unknown argument: {args[i]}")
            sys.exit(1)

    main(gpx_dir, images_dir, styles=styles, repeat=repeat)
