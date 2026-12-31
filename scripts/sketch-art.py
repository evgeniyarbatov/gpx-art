"""Sketches: new readings of a route, waiting to be kept or cut. Lat/lon only."""

import os
import sys
from collections.abc import Callable

import matplotlib.pyplot as plt
import numpy as np
import numpy.typing as npt
from ink import DPI, HEIGHT, PAGE, STEP_PX, WIDTH, Sheet, arc, brush_path, fit, noise, smoothstep
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.collections import PolyCollection
from matplotlib.figure import Figure
from scipy.ndimage import (
    binary_fill_holes,
    gaussian_filter,
    gaussian_filter1d,
    label,
    minimum_filter1d,
    zoom,
)
from scipy.signal import lfilter
from scipy.spatial import cKDTree
from utils import get_files, get_lon_lat, kept_styles

plt.switch_backend("Agg")

FloatArray = npt.NDArray[np.float64]
IntArray = npt.NDArray[np.int64]
BoolArray = npt.NDArray[np.bool_]
Box = tuple[float, float, float, float]
StyleFunc = Callable[[FloatArray, FloatArray], tuple[Figure, str]]

SUMI_INK, SUMI_WASH = "#1a1a1a", "#f7f4ee"
CINNABAR, CINNABAR_PAPER = "#a83228", "#efe8df"
RISO_BLUE, RISO_PINK, RISO_PAPER = "#2743c9", "#ff5a8a", "#f4efe4"
TEAL, TEAL_PAPER = "#1f5c5c", "#ebe4d8"
RUST, RUST_PAPER = "#a84828", "#e8dfd2"
SLATE, CHALK = "#1c1c1c", "#e8e6e2"
SNOW, DUSK = "#fbfaf6", "#b9b2a5"

STYLES: dict[str, StyleFunc] = {}


def style(name: str) -> Callable[[StyleFunc], StyleFunc]:
    def decorator(func: StyleFunc) -> StyleFunc:
        STYLES[name] = func
        return func

    return decorator


# --- The route, and where it turns ---


def even(points: FloatArray, n: int) -> FloatArray:
    """n points spaced evenly along the way, so straights count as much as corners."""
    s = arc(points)
    grid = np.linspace(0, s[-1], n)
    return np.column_stack([np.interp(grid, s, points[:, k]) for k in (0, 1)])


def plan(lons: FloatArray, lats: FloatArray, n: int = 1100) -> FloatArray:
    return even(np.column_stack([lons, lats]), n)


def turning(points: FloatArray, calm: float = 8.0) -> FloatArray:
    """How hard the way bends at each point, 0 to 1."""
    step = np.diff(points, axis=0)
    cross = step[:-1, 0] * step[1:, 1] - step[:-1, 1] * step[1:, 0]
    bend = np.abs(np.arctan2(cross, (step[:-1] * step[1:]).sum(axis=1)))
    smooth = gaussian_filter1d(np.pad(1 - np.cos(bend), 1), calm)
    out: FloatArray = smooth / max(smooth.max(), 1e-9)
    return out


def place(points: FloatArray, box: Box = (0.13, 0.13, 0.87, 0.87)) -> FloatArray:
    return fit(points[:, 0], points[:, 1], box, PAGE)


def trace(
    lons: FloatArray,
    lats: FloatArray,
    box: Box = (0.13, 0.13, 0.87, 0.87),
    soften: float = 5.0,
    calm: float = 8.0,
) -> tuple[FloatArray, FloatArray]:
    """The route in even brush steps on the page, with the turning force at each step."""
    points = plan(lons, lats)
    path, source = brush_path(place(points, box), soften)
    return path, np.interp(source, np.arange(len(points)), turning(points, calm))


def attack_release(n: int, power: float = 0.65) -> FloatArray:
    out: FloatArray = np.sin(np.pi * np.linspace(0, 1, max(n, 2))[:n]) ** power
    return out


def corners(path: FloatArray, force: FloatArray, count: int, apart: float) -> list[int]:
    """The hardest turns, none closer than `apart` pixels to a harder one."""
    chosen: list[int] = []
    for i in np.argsort(-force, kind="stable"):
        if len(chosen) == count:
            break
        if all(np.hypot(*(path[i] - path[j])) >= apart for j in chosen):
            chosen.append(int(i))
    return chosen


def heading(path: FloatArray, calm: float = 6.0) -> FloatArray:
    """Unit direction of travel at each step."""
    step = np.gradient(gaussian_filter1d(path, calm, axis=0, mode="nearest"), axis=0)
    out: FloatArray = step / np.maximum(np.hypot(*step.T), 1e-9)[:, None]
    return out


def left_of(direction: FloatArray) -> FloatArray:
    return np.column_stack([direction[:, 1], -direction[:, 0]])


def bones(points: FloatArray, tolerance: float) -> list[int]:
    """Indices of the few points that hold the shape (Ramer-Douglas-Peucker)."""
    keep, stack = {0, len(points) - 1}, [(0, len(points) - 1)]
    while stack:
        a, b = stack.pop()
        if b - a < 2:
            continue
        chord, off = points[b] - points[a], points[a + 1 : b] - points[a]
        length = np.hypot(*chord)
        away = (
            np.abs(chord[0] * off[:, 1] - chord[1] * off[:, 0]) / length
            if length > 1e-9
            else np.hypot(*off.T)
        )
        worst = int(away.argmax())
        if away[worst] > tolerance:
            middle = a + 1 + worst
            keep.add(middle)
            stack += [(a, middle), (middle, b)]
    return sorted(keep)


def stretches(n: int, count: int) -> list[slice]:
    edges = np.linspace(0, n, count + 1).astype(int)
    return [slice(int(a), int(b)) for a, b in zip(edges[:-1], edges[1:], strict=True)]


# --- Marks a brush stroke cannot make ---


def blurred(field: FloatArray, sigma: float) -> FloatArray:
    """A wide blur, worked at quarter size: nothing finer survives it anyway."""
    rows, cols = field.shape
    small = field.reshape(rows // 4, 4, cols // 4, 4).mean(axis=(1, 3))
    out: FloatArray = zoom(
        gaussian_filter(small, sigma / 4), 4, order=1, grid_mode=True, mode="nearest"
    )
    return out


def patches(rng: np.random.Generator, sigma: float) -> FloatArray:
    """Wide soft patches over the page, uniform on [0, 1]."""
    small = noise(rng, (HEIGHT // 4, WIDTH // 4), sigma / 4)
    out: FloatArray = zoom(small, 4, order=1, grid_mode=True, mode="nearest")
    return out


def raster(polygons: list[FloatArray], values: FloatArray | list[float]) -> FloatArray:
    """Shapes painted in order, each covering what lies under it."""
    fig = Figure(figsize=(WIDTH / DPI, HEIGHT / DPI), dpi=DPI, facecolor="black")
    canvas = FigureCanvasAgg(fig)
    ax = fig.add_axes((0, 0, 1, 1))
    ax.axis("off")
    ax.set_xlim(0, WIDTH)
    ax.set_ylim(HEIGHT, 0)
    greys = [str(float(np.clip(v, 0, 1))) for v in values]
    ax.add_collection(PolyCollection(polygons, facecolors=greys, edgecolors="none"))
    canvas.draw()  # type: ignore[no-untyped-call]
    out: FloatArray = np.asarray(canvas.buffer_rgba())[..., 0] / 255.0  # type: ignore[no-untyped-call]
    return out


def lay(sheet: Sheet, alpha: FloatArray) -> None:
    sheet.tone = 1 - (1 - sheet.tone) * (1 - np.clip(alpha, 0, 1))


def caught(sheet: Sheet, print_: FloatArray) -> FloatArray:
    """Ink from a print or a loaded edge, held only where the paper's tooth takes it."""
    return 0.95 * smoothstep((1.35 * print_ - 0.55 * sheet.tooth) / 0.4)


def blades(
    roots: FloatArray, tips: FloatArray, width: FloatArray | float, bend: FloatArray | float = 0.0
) -> list[FloatArray]:
    """Tapered flicks from root to tip, swollen near the root, bowed sideways by `bend` pixels."""
    t = np.linspace(0, 1, 9)
    along = tips - roots
    side = left_of(along / np.maximum(np.hypot(*along.T), 1e-9)[:, None])
    half = np.broadcast_to(np.asarray(width, dtype=float), (len(roots),))
    bow = np.broadcast_to(np.asarray(bend, dtype=float), (len(roots),))
    spine = roots[:, None] + along[:, None] * t[:, None]
    spine = spine + side[:, None] * (np.sin(np.pi * t) * bow[:, None])[..., None]
    swell = np.sin(np.pi * t**0.6) ** 0.8
    out = side[:, None] * (swell * half[:, None])[..., None]
    return list(np.concatenate([spine + out, (spine - out)[:, ::-1]], axis=1))


def mass(sheet: Sheet, inside: BoolArray, load: float = 0.9, ragged: float = 5.0) -> FloatArray:
    """A shape filled with a flat brush: torn at the edge, a little dry in the middle."""
    edge = gaussian_filter(inside.astype(float), ragged) - 0.5
    body = smoothstep(edge / 0.12 + 0.5 + 0.9 * (sheet.tooth - 0.5) + 0.6 * (sheet.cloud - 0.5))
    dry = smoothstep((load + 0.35 * (sheet.cloud - 0.5) - 0.75 * sheet.tooth + 0.15) / 0.3)
    return 0.95 * body * dry


def near_path(sheet: Sheet, path: FloatArray, reach: float) -> BoolArray:
    out = np.zeros(sheet.tone.shape, dtype=bool)
    rows, cols, _, _ = sheet.nearest(path, reach)
    out[rows, cols] = True
    return out


def silhouette(sheet: Sheet, path: FloatArray, reach: float) -> BoolArray:
    """Everything the route covers or closes off."""
    filled: BoolArray = binary_fill_holes(near_path(sheet, path, reach))
    return filled


def plots(sheet: Sheet, path: FloatArray, smallest: int = 150) -> tuple[IntArray, list[int]]:
    """The pieces of ground the route closes off, as labels, largest first."""
    pieces, count = label(~near_path(sheet, path, 9.0))
    sizes = np.bincount(pieces.ravel(), minlength=count + 1)
    inner = [k for k in range(1, count + 1) if k != pieces[0, 0] and sizes[k] >= smallest]
    return pieces.astype(np.int64), sorted(inner, key=lambda k: -sizes[k])


def scatter(rng: np.random.Generator, spacing: float) -> FloatArray:
    """Loose positions over the whole page, never quite on a grid."""
    xs, ys = np.meshgrid(np.arange(0, WIDTH, spacing), np.arange(0, HEIGHT, spacing))
    grid = np.column_stack([xs.ravel(), ys.ravel()])
    out: FloatArray = grid + rng.uniform(-0.65, 0.65, grid.shape) * spacing
    return out


def reach_to(path: FloatArray, points: FloatArray) -> tuple[FloatArray, IntArray]:
    distance, step = cKDTree(path).query(points)
    return np.asarray(distance), np.asarray(step)


# --- Handwriting and brush ---


@style("letter")
def letter(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """The route as a handwritten letter: cut into words, each turned upright, read from the right."""
    points = plan(lons, lats, 3000)
    page, turn = place(points), turning(points, 6.0)
    sheet = Sheet(31)
    rng = sheet.rng
    x, y, ink, start = WIDTH * 0.86, HEIGHT * 0.13, 1.0, 0
    while start < len(page) - 20 and x > WIDTH * 0.12:
        end = min(start + int(len(page) * rng.uniform(0.018, 0.038)), len(page))
        part = page[start:end] - page[start:end].mean(axis=0)
        _, _, axes = np.linalg.svd(part, full_matrices=False)
        word = part @ np.column_stack([axes[1], axes[0]])
        if word[-1, 1] < word[0, 1]:
            word = -word
        tall, wide = np.maximum(np.ptp(word, axis=0)[::-1], 1e-9)
        word *= min(rng.uniform(95, 190) / tall, 92 / wide)
        tall = np.ptp(word[:, 1])
        if y + tall > HEIGHT * 0.88:
            x, y = x - 122, HEIGHT * 0.13 + rng.uniform(0, 34)
        path, source = brush_path(word - [0, word[:, 1].min()] + [x + rng.normal(0, 5), y], 4.0)
        force = np.interp(source, np.arange(end - start), turn[start:end])
        spent = np.linspace(0, 1, len(path))
        sheet.stroke(path, 1.6 + 7.5 * force + 3.5 * (1 - spent) ** 2, ink - 0.25 * spent)
        y += tall + rng.uniform(14, 40)
        ink = 1.05 if ink < 0.66 else ink - 0.07
        start = end
    return sheet.figure(SUMI_WASH, SUMI_INK), SUMI_WASH


@style("single-breath")
def single_breath(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """The whole route as one gesture of a broad brush, dry before it arrives."""
    loose = gaussian_filter1d(plan(lons, lats, 1200), 70.0, axis=0, mode="nearest")
    path, _ = brush_path(place(loose, (0.22, 0.24, 0.78, 0.76)), 40.0)
    sheet = Sheet(8)
    spent = np.linspace(0, 1, len(path))
    press = 26 + 34 * attack_release(len(path), 0.45) * (1 - 0.45 * spent)
    sheet.stroke(path, press, 1.12 - 0.72 * spent**0.8)
    return sheet.figure(CINNABAR_PAPER, CINNABAR), CINNABAR_PAPER


@style("over-under")
def over_under(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """A broad line that lifts over itself: at every crossing you see which way came later."""
    path, force = trace(lons, lats, soften=9.0)
    sheet = Sheet(61)
    half = 11 + 6 * force
    load = 0.72 + 0.2 * np.sin(np.arange(len(path)) / 190) + 0.2 * force
    step = 60
    for start in range(0, len(path) - 8, step):
        run = slice(start, min(start + step + 3, len(path)))
        clear = path[start + 14 : run.stop - 14]
        if len(clear) > 4:
            rows, cols, _, _ = sheet.nearest(clear, float(half[run].max()) + 9)
            sheet.tone[rows, cols] = 0
        sheet.stroke(path[run], half[run], load[run])
    return sheet.figure(SUMI_WASH, SUMI_INK), SUMI_WASH


@style("six-panels")
def six_panels(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """A folding screen: the route crosses six panels and slips a little at every fold."""
    path, force = trace(lons, lats, (0.08, 0.16, 0.92, 0.84), 7.0)
    sheet = Sheet(62)
    left, right = path[:, 0].min() - 30, path[:, 0].max() + 30
    wide = (right - left) / 6
    panel = np.clip(((path[:, 0] - left) / wide).astype(int), 0, 5)
    slip = np.array([0, 46, -22, 38, -48, 14])
    for run in np.split(np.arange(len(path)), np.flatnonzero(np.diff(panel)) + 1):
        k = panel[run[0]]
        inner = np.abs(path[run, 0] - left - (k + 0.5) * wide) < wide / 2 - 11
        part = run[inner]
        if len(part) > 8:
            sheet.stroke(path[part] + [0, slip[k]], 5 + 11 * force[part], 0.95 - 0.07 * k)
    for k in range(7):
        x = left + k * wide
        ends = np.array([[x, HEIGHT * 0.07], [x + 1, HEIGHT * 0.93]])
        fold, _ = brush_path(ends)
        sheet.stroke(fold, 1.1, 0.55, strength=0.5)
    return sheet.figure(SUMI_WASH, SUMI_INK), SUMI_WASH


@style("taiko")
def taiko(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """Only the seven hardest turns, struck like a drum; the running between them is silence."""
    path, force = trace(lons, lats, (0.17, 0.17, 0.83, 0.83), calm=12.0)
    sheet = Sheet(63)
    rng = sheet.rng
    for rank, i in enumerate(corners(path, force, 7, 210)):
        reach = 62 - 6 * rank
        blow = path[max(i - reach, 0) : i + reach]
        sheet.stroke(
            blow,
            (50 - 5.5 * rank) * (0.45 + 0.55 * attack_release(len(blow), 0.4)),
            1.0 - 0.05 * rank,
        )
        away = rng.uniform(0, 2 * np.pi, 26)
        far = (54 - 5 * rank) + rng.exponential(42, 26)
        for a, d in zip(away, far, strict=True):
            x, y = path[i] + d * np.array([np.cos(a), np.sin(a)])
            sheet.pool(x, y, float(rng.uniform(1.5, 7.5) * 60 / (30 + d)), 1.6)
    sheet.bleed(reach=1.5)
    return sheet.figure(SUMI_WASH, SUMI_INK), SUMI_WASH


@style("scribble")
def scribble(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """A pencil that never leaves the paper: small loops on the straights, wide ones at the turns."""
    path, force = trace(lons, lats, (0.15, 0.15, 0.85, 0.85), calm=16.0)
    sheet = Sheet(65)
    rng = sheet.rng
    drift = gaussian_filter1d(rng.standard_normal(len(path)), 30)
    radius = 9 + 40 * force + 7 * drift / drift.std()
    phase = np.cumsum(0.34 / (1 + 1.6 * force))
    loops = path + np.column_stack([np.cos(phase), 0.8 * np.sin(phase)]) * radius[:, None]
    line, source = brush_path(loops, 2.0)
    press = np.interp(source, np.arange(len(path)), force)
    sheet.stroke(line, 1.0 + 1.5 * press, 0.62 + 0.25 * press, strength=0.85)
    return sheet.figure(SUMI_WASH, SUMI_INK), SUMI_WASH


@style("smudge")
def smudge(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """Charcoal, then the side of the hand: every mark dragged the same way across the sheet."""
    path, force = trace(lons, lats, (0.1, 0.14, 0.78, 0.86))
    sheet = Sheet(66)
    sheet.stroke(path, 5 + 11 * force, 0.72 + 0.2 * force)
    keep = 0.9925
    dragged = lfilter([1 - keep], [1, -keep], sheet.tone, axis=1)
    skin = noise(sheet.rng, sheet.tone.shape, (3.0, 160.0))
    lay(sheet, 3.4 * dragged * smoothstep((skin - 0.25) / 0.6) * (0.55 + 0.75 * sheet.tooth))
    return sheet.figure(SUMI_WASH, SUMI_INK), SUMI_WASH


# --- Lessons from drawings ---


@style("restated")
def restated(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """Corrections left in: loose first tries beside the line, and one passage finally decided."""
    points = plan(lons, lats)
    page = place(points)
    sheet = Sheet(37)
    rng = sheet.rng
    for loose, drift in ((46.0, 15.0), (26.0, 10.0), (12.0, 6.0)):
        attempt = gaussian_filter1d(page, loose, axis=0, mode="nearest") + rng.normal(0, drift, 2)
        start = 0
        while start < len(attempt) - 30:
            end = min(start + int(rng.uniform(90, 330)), len(attempt))
            path, _ = brush_path(attempt[start:end], 6.0)
            sheet.stroke(path, 1.5 + 1.3 * attack_release(len(path)), 0.62, strength=0.8)
            start = end - int(rng.uniform(-30, 26))
    turn = turning(points, 4.0)
    span = len(page) * 3 // 10
    busiest = int(np.convolve(turn, np.ones(span), mode="valid").argmax())
    path, source = brush_path(page[busiest : busiest + span], 4.0)
    force = np.interp(source, np.arange(span), turn[busiest : busiest + span])
    sheet.stroke(path, 1.5 + attack_release(len(path), 0.5) * (4 + 13 * force), 0.95)
    return sheet.figure(SUMI_WASH, SUMI_INK), SUMI_WASH


@style("study-sheet")
def study_sheet(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """A page from a sketchbook: fragments at different sizes, one worked up, the others left."""
    points = plan(lons, lats, 2400)
    turn = turning(points, 9.0)
    sheet = Sheet(67)
    layout: list[tuple[Box, float, float]] = [
        ((0.36, 0.30, 0.90, 0.90), 0.16, 15.0),
        ((0.08, 0.08, 0.34, 0.40), 1.00, 2.6),
        ((0.44, 0.08, 0.62, 0.24), 0.07, 5.0),
        ((0.72, 0.07, 0.93, 0.25), 0.10, 4.0),
        ((0.08, 0.56, 0.27, 0.90), 0.09, 5.5),
    ]
    taken = np.zeros(len(points), dtype=bool)
    for box, share, press in layout:
        span = max(int(share * len(points)), 40)
        score = np.convolve(np.where(taken, -0.02, turn), np.ones(span), mode="valid")
        a = int(score.argmax())
        if share < 1:
            taken[a : a + span] = True
        path, source = brush_path(place(points[a : a + span], box), 5.0)
        force = np.interp(source, np.arange(span), turn[a : a + span])
        stop = len(path) if share in (1.0, 0.16) else int(0.82 * len(path))
        fade = np.minimum(1, np.linspace(1, 0, len(path)) * 4)[:stop]
        sheet.stroke(path[:stop], (0.28 + 0.9 * force[:stop]) * press * (0.4 + 0.6 * fade), 0.88)
    return sheet.figure(SUMI_WASH, SUMI_INK), SUMI_WASH


@style("beside")
def beside(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """A drawn line with its colour laid beside it, never on it."""
    path, force = trace(lons, lats, (0.16, 0.16, 0.84, 0.84), calm=4.0)
    colour, line = Sheet(33), Sheet(34)
    broad = gaussian_filter1d(path, 90.0, axis=0, mode="nearest")
    start = 0
    while start < len(path) - 60:
        end = min(start + int(colour.rng.uniform(260, 520) / STEP_PX), len(path))
        if colour.rng.random() < 0.62:
            colour.stroke(broad[start:end] + [74, 46], 34.0, 0.72, strength=0.62)
        start = end
    down = np.sin(np.arange(len(path)) * STEP_PX / 170 + 2) > -0.93
    for run in np.split(np.arange(len(path)), np.flatnonzero(np.diff(down)) + 1):
        if down[run[0]] and len(run) > 12:
            line.stroke(path[run], 1.4 + 5 * force[run] + 1.2 * attack_release(len(run)), 0.9)
    return colour.figure(TEAL_PAPER, TEAL, over=(line, SUMI_INK)), TEAL_PAPER


@style("dark-mass")
def dark_mass(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """One big dark shape first, then all the drawing at its edge."""
    path, _ = trace(lons, lats, (0.2, 0.2, 0.8, 0.8))
    sheet = Sheet(69)
    rng = sheet.rng
    shape = blurred(silhouette(sheet, path, 26.0).astype(float), 12.0) > 0.5
    lay(sheet, mass(sheet, shape, 1.0, 4.0))
    slope = blurred(shape.astype(float), 14.0)
    gy, gx = np.gradient(slope, axis=0), np.gradient(slope, axis=1)
    rows, cols = np.nonzero(np.abs(gaussian_filter(shape.astype(float), 3.0) - 0.5) < 0.12)
    pick = rng.choice(len(rows), 900)
    rows, cols = rows[pick], cols[pick]
    out: FloatArray = -np.column_stack([gx[rows, cols], gy[rows, cols]])
    out /= np.maximum(np.hypot(*out.T), 1e-9)[:, None]
    roots = np.column_stack([cols, rows]) - out * 8
    busy = sheet.cloud[rows, cols] ** 2
    tips = roots + out * (14 + 62 * busy * rng.random(900))[:, None] + rng.normal(0, 9, (900, 2))
    lay(sheet, caught(sheet, raster(blades(roots, tips, 2.4, rng.normal(0, 4, 900)), [0.9] * 900)))
    return sheet.figure(SUMI_WASH, SUMI_INK), SUMI_WASH


@style("glazes")
def glazes(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """Three thin washes that never quite agree on the shape, and a few dark accents to settle it."""
    path, force = trace(lons, lats, (0.18, 0.18, 0.82, 0.82))
    wash, accent = Sheet(71), Sheet(72)
    rng = wash.rng
    body = silhouette(wash, path, 16.0).astype(float)
    for soft, shift in ((46.0, (-34, 22)), (26.0, (26, -14)), (12.0, (0, 6))):
        torn = blurred(np.roll(body, shift, axis=(1, 0)), soft) + 0.34 * (patches(rng, 60.0) - 0.5)
        inside = smoothstep((torn - 0.4) / 0.05)
        rim = np.exp(-(((torn - 0.43) / 0.035) ** 2))
        wash.water += 0.3 * inside * (0.6 + 0.5 * wash.cloud) + 0.2 * rim
    wash.bleed(reach=3.0, depth=1.2)
    for i in corners(path, force, 9, 150):
        run = slice(max(i - 46, 0), i + 46)
        part = path[run]
        accent.stroke(part, 1 + 5.5 * attack_release(len(part)), 0.9)
    return wash.figure(TEAL_PAPER, TEAL, over=(accent, SUMI_INK)), TEAL_PAPER


@style("full-field")
def full_field(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """A page filled with dabs that follow the route, and one plot left as quiet as a white cloth."""
    path, _ = trace(lons, lats, (0.12, 0.12, 0.88, 0.88))
    sheet = Sheet(73)
    rng = sheet.rng
    ahead = heading(path, 40.0)
    at = scatter(rng, 25.0)
    distance, step = reach_to(path, at)
    pieces, inner = plots(sheet, path)
    inside = np.clip(at.astype(int), 0, [WIDTH - 1, HEIGHT - 1])
    quiet = pieces[inside[:, 1], inside[:, 0]] == inner[0] if inner else distance < 40
    at, distance, along = at[~quiet], distance[~quiet], ahead[step[~quiet]]
    turn = rng.normal(0, 0.16, len(at)) + 0.0016 * distance
    along = np.column_stack(
        [
            along[:, 0] * np.cos(turn) - along[:, 1] * np.sin(turn),
            along[:, 0] * np.sin(turn) + along[:, 1] * np.cos(turn),
        ]
    )
    length = rng.uniform(26, 52, len(at))[:, None]
    values = np.clip(1.02 - distance / 900 + rng.normal(0, 0.13, len(at)), 0.35, 1)
    dabs = blades(at - along * length / 2, at + along * length / 2, rng.uniform(3, 7, len(at)))
    lay(sheet, caught(sheet, raster(dabs, values)))
    return sheet.figure(TEAL_PAPER, TEAL), TEAL_PAPER


# --- Trees, weather, ground ---


@style("screen")
def screen(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """The route seen through near trunks, which stand where it runs up and down the page."""
    path, force = trace(lons, lats, (0.1, 0.2, 0.9, 0.8), calm=4.0)
    far, near = Sheet(43), Sheet(44)
    rng = near.rng
    far.stroke(path, 4 + 8 * force, 0.86)
    rise = np.abs(np.diff(path[:, 1]))
    climb, edges = np.histogram(path[1:, 0], bins=48, range=(0, WIDTH), weights=rise)
    trunks: list[float] = []
    for b in np.argsort(-climb, kind="stable"):
        x = float(edges[b] + edges[b + 1]) / 2
        if climb[b] > 0 and all(abs(x - other) > 170 for other in trunks):
            trunks.append(x)
        if len(trunks) == 6:
            break
    for rank, x in enumerate(trunks):
        lean = rng.normal(0, 46)
        ends = [[x - lean, -40], [x + rng.normal(0, 14), HEIGHT / 2], [x + lean, HEIGHT + 40]]
        trunk, _ = brush_path(np.array(ends), 160.0)
        girth = (52 - 7 * rank) * rng.uniform(0.85, 1.1)
        near.stroke(trunk, girth * np.linspace(0.72, 1.12, len(trunk)), 0.98)
    return far.figure(SUMI_WASH, RUST, over=(near, SUMI_INK)), SUMI_WASH


@style("grove")
def grove(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """The route laid on the ground and a tree at each hard turn: far ones pale, near ones black."""
    points = plan(lons, lats) * [1, 0.5]
    path, source = brush_path(place(points, (0.1, 0.42, 0.9, 0.93)), 5.0)
    force = np.interp(source, np.arange(len(points)), turning(points))
    sheet = Sheet(74)
    rng = sheet.rng
    depth = (path[:, 1] - path[:, 1].min()) / max(np.ptp(path[:, 1]), 1e-9)
    sheet.stroke(path, 1.2 + 4 * depth, 0.42 + 0.2 * depth, strength=0.7)
    for i in sorted(corners(path, force, 17, 62), key=lambda k: depth[k]):
        near, foot = float(depth[i]), path[i]
        tall = (150 + 560 * near) * rng.uniform(0.8, 1.15)
        lean = rng.normal(0, 0.05) * tall
        top = foot + [lean, -tall]
        bend = (foot + top) / 2 + [rng.normal(0, 0.03) * tall, 0]
        trunk, _ = brush_path(np.array([foot, bend, top]), tall / 9)
        girth = (2.5 + 17 * near) * np.linspace(1.15, 0.3, len(trunk))
        sheet.stroke(trunk, girth, 0.4 + 0.6 * near, strength=0.45 + 0.5 * near)
        for _ in range(int(3 + 5 * near)):
            k = int(rng.uniform(0.45, 0.95) * len(trunk))
            reach = tall * rng.uniform(0.1, 0.24)
            tip = trunk[k] + [rng.choice([-1, 1]) * reach, -reach * rng.uniform(0.3, 1.1)]
            limb, _ = brush_path(np.array([trunk[k], (trunk[k] + tip) / 2 + [0, 6], tip]), 6.0)
            sheet.stroke(
                limb,
                girth[k] * np.linspace(0.6, 0.1, len(limb)),
                0.45 + 0.5 * near,
                0.45 + 0.5 * near,
            )
    return sheet.figure(SUMI_WASH, SUMI_INK), SUMI_WASH


@style("plum")
def plum(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """An old plum branch: heavy at the start, thin at the end, in flower only at the hardest turns."""
    path, force = trace(lons, lats, soften=7.0, calm=5.0)
    branch, flowers = Sheet(27), Sheet(28)
    rng = branch.rng
    age = 1 - np.linspace(0, 1, len(path))
    branch.stroke(path, 2 + 17 * age**1.5 + 4 * force * age, 0.62 + 0.3 * age * force + 0.12 * age)
    ahead = heading(path)
    side = left_of(ahead)
    for i in corners(path, force, 9, 130):
        reach = rng.choice([-1, 1]) * rng.uniform(45, 120)
        tip = path[i] + side[i] * reach + ahead[i] * rng.uniform(10, 50)
        bend = (path[i] + tip) / 2 + ahead[i] * rng.uniform(8, 20)
        twig, _ = brush_path(np.array([path[i], bend, tip]), 14.0)
        branch.stroke(twig, np.linspace(4.5, 1.2, len(twig)), 0.8)
        for _ in range(int(rng.integers(1, 4))):
            x, y = tip + rng.normal(0, 17, 2)
            flowers.pool(x, y, rng.uniform(11, 21), rng.uniform(0.5, 1.0))
    flowers.bleed(reach=3.0)
    return branch.figure(SUMI_WASH, SUMI_INK, over=(flowers, CINNABAR)), SUMI_WASH


@style("bamboo")
def bamboo(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """Only the straights, each a jointed cane, with leaves where one gives way to the next."""
    page = place(plan(lons, lats))
    sheet = Sheet(75)
    rng = sheet.rng
    joints = page[bones(page, 26.0)]
    leaves: list[FloatArray] = []
    spans = np.hypot(*np.diff(joints, axis=0).T)
    for a, b, span in zip(joints[:-1], joints[1:], spans, strict=True):
        if span < 60:
            continue
        along = (b - a) / span
        half = 4 + 13 * min(1.0, span / 520)
        for piece in stretches(1000, max(1, round(span / rng.uniform(95, 150)))):
            ends = np.array([a + along * span * t / 1000 for t in (piece.start, piece.stop)])
            cane, _ = brush_path(ends + np.array([along * 5, -along * 5]), 1.0)
            flare = 1 + 0.28 * np.abs(np.linspace(-1, 1, len(cane))) ** 6
            sheet.stroke(cane, half * flare, rng.uniform(0.62, 0.95))
        for _ in range(int(rng.integers(2, 6))):
            swing = rng.normal(0.9, 0.5) * rng.choice([-1, 1])
            c, s = np.cos(swing), np.sin(swing)
            way = np.array([along[0] * c - along[1] * s, along[0] * s + along[1] * c]) + [0, 0.35]
            root = b + rng.normal(0, 5, 2)
            tip = root + way * rng.uniform(55, 125)
            leaves += blades(root[None], tip[None], rng.uniform(5, 10), rng.normal(0, 6))
    if leaves:
        lay(sheet, caught(sheet, raster(leaves, [0.98] * len(leaves))))
    return sheet.figure(SUMI_WASH, SUMI_INK), SUMI_WASH


@style("reeds")
def reeds(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """Reeds growing along the route, every blade leaning the way the walk was going."""
    path, force = trace(lons, lats, (0.13, 0.24, 0.87, 0.9), calm=14.0)
    ahead = heading(path, 20.0)
    sheet = Sheet(76)
    rng = sheet.rng
    at = np.sort(rng.integers(0, len(path), 780))
    tall = rng.gamma(4.0, 17.0, len(at)) * (0.55 + 1.6 * force[at])
    lean = 0.75 * ahead[at, 0] + rng.normal(0, 0.16, len(at))
    roots = path[at] + rng.normal(0, 5, (len(at), 2))
    tips = roots + np.column_stack([lean * tall, -tall])
    tufts = blades(roots, tips, 1.4 + 0.016 * tall, -0.16 * lean * tall)
    lay(sheet, caught(sheet, raster(tufts, rng.uniform(0.5, 1.0, len(at)))))
    return sheet.figure(SUMI_WASH, SUMI_INK), SUMI_WASH


@style("leaf-fall")
def leaf_fall(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """The route as a bare branch in wind, its leaves torn off the turns and carried one way."""
    path, force = trace(lons, lats, (0.1, 0.1, 0.72, 0.76), 6.0, 10.0)
    branch, leaves = Sheet(77), Sheet(78)
    rng = leaves.rng
    branch.stroke(path, 2.2 + 6.5 * force + 3 * np.linspace(1, 0, len(path)), 0.86)
    chance = 0.15 + force
    at = rng.choice(len(path), 330, p=chance / chance.sum())
    gone = rng.exponential(1.0, 330)
    where = path[at] + np.column_stack([190 * gone, 92 * gone + 30 * np.sin(3 * gone)])
    where += rng.normal(0, 12, (330, 2))
    spin = rng.normal(0.4, 0.9, 330)
    way = np.column_stack([np.cos(spin), np.sin(spin)]) * rng.uniform(11, 27, 330)[:, None]
    drift = blades(
        where - way / 2, where + way / 2, rng.uniform(3, 6.5, 330), rng.normal(0, 3, 330)
    )
    lay(leaves, caught(leaves, raster(drift, rng.uniform(0.6, 1.0, 330))))
    return branch.figure(RUST_PAPER, SUMI_INK, over=(leaves, RUST)), RUST_PAPER


@style("flock")
def flock(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """The route as birds: wings open on the straights, folded where it turns."""
    path, force = trace(lons, lats, (0.12, 0.12, 0.88, 0.88), calm=16.0)
    ahead = heading(path, 20.0)
    side = left_of(ahead)
    sheet = Sheet(79)
    rng = sheet.rng
    at = np.sort(rng.integers(0, len(path), 150))
    size = rng.gamma(5.0, 4.6, 150) + 7
    body = path[at] + side[at] * rng.normal(0, 26, 150)[:, None]
    marks: list[FloatArray] = []
    for sign in (-1, 1):
        fold = np.clip(2.2 * force[at], 0, 1) + rng.uniform(-0.15, 0.25, 150)
        wing = sign * side[at] * (1.15 - 0.6 * fold)[:, None] - ahead[at] * (0.25 + fold)[:, None]
        marks += blades(body, body + wing * size[:, None], 0.085 * size + 1, -sign * 0.2 * size)
    marks += blades(
        body - ahead[at] * 0.2 * size[:, None], body + ahead[at] * 0.45 * size[:, None], 2.2
    )
    lay(sheet, caught(sheet, raster(marks, [0.95] * len(marks))))
    return sheet.figure(SUMI_WASH, SUMI_INK), SUMI_WASH


@style("rain")
def rain(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """Slanting rain that stops where it meets the route; the ground beneath stays dry."""
    path, force = trace(lons, lats, (0.12, 0.3, 0.88, 0.86))
    sheet = Sheet(81)
    rng = sheet.rng
    slant = 0.2
    across = path[:, 0] + slant * path[:, 1]
    roof = np.full(int(WIDTH * 1.4), float(HEIGHT) * 1.05)
    np.minimum.at(roof, across.astype(int), path[:, 1])
    roof = minimum_filter1d(roof, 9)
    start = np.column_stack([rng.uniform(0, len(roof) - 1, 1500), rng.uniform(-150, HEIGHT, 1500)])
    lane = start[:, 0]
    stop = np.minimum(start[:, 1] + rng.gamma(3.0, 42.0, 1500), roof[lane.astype(int)] - 5)
    falls = stop - start[:, 1] > 18
    lane, top, stop = lane[falls], start[falls, 1], stop[falls]
    roots = np.column_stack([lane - slant * top, top])
    tips = np.column_stack([lane - slant * stop, stop])
    drops = blades(tips, roots, rng.uniform(0.9, 2.3, len(lane)))
    lay(sheet, caught(sheet, raster(drops, rng.uniform(0.45, 0.85, len(lane)))))
    sheet.stroke(path, 4.5 + 9 * force, 0.95)
    return sheet.figure(SUMI_WASH, SUMI_INK), SUMI_WASH


@style("falls")
def falls(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """Water spilling from every level stretch, and nothing at all from the steep ones."""
    path, _ = trace(lons, lats, (0.13, 0.1, 0.87, 0.74))
    level = np.abs(heading(path, 10.0)[:, 0]) ** 3
    sheet = Sheet(82)
    rng = sheet.rng
    sheet.stroke(path, 1 + 5 * level, 0.5 + 0.45 * level)
    for i in np.sort(rng.choice(len(path), 210, p=level / level.sum())):
        drop = float(rng.gamma(2.2, 62.0) + 24)
        x, y = path[i]
        ends = [[x, y], [x + rng.normal(0, 2), y + drop / 2], [x + rng.normal(0, 3), y + drop]]
        thread, _ = brush_path(np.array(ends), 5.0)
        spent = np.linspace(0, 1, len(thread))
        sheet.stroke(thread, rng.uniform(1.5, 5.5) * (1 - 0.6 * spent), 0.92 - 0.55 * spent)
    return sheet.figure(SUMI_WASH, SUMI_INK), SUMI_WASH


@style("snow-load")
def snow_load(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """Black branches at dusk carrying snow, which only settles where the route runs level."""
    path, force = trace(lons, lats, soften=8.0)
    wood, snow = Sheet(83), Sheet(84)
    level = smoothstep((np.abs(heading(path, 12.0)[:, 0]) - 0.35) / 0.5)
    wood.stroke(path, 9 + 6 * force, 0.98)
    heap = noise(snow.rng, (1, len(path)), (0.0, 40.0))[0]
    depth = level * (7 + 11 * heap)
    for run in np.split(np.arange(len(path)), np.flatnonzero(np.diff(depth > 3)) + 1):
        if depth[run[0]] > 3 and len(run) > 10:
            thick = depth[run] * attack_release(len(run), 0.35)
            bank = path[run] - np.column_stack([np.zeros(len(run)), 7 + 0.55 * thick])
            snow.stroke(bank, thick + 0.5, 1.12)
    for x, y in snow.rng.uniform((0, 0), PAGE, (110, 2)):
        snow.pool(x, y, float(snow.rng.uniform(1.5, 4.5)), 1.5)
    snow.bleed(reach=1.0)
    return wood.figure(DUSK, SUMI_INK, over=(snow, SNOW)), DUSK


@style("paddies")
def paddies(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """The ground a route closes off, flooded like fields: the smallest plots hold the darkest water."""
    path, _ = trace(lons, lats, soften=6.0)
    sheet = Sheet(47)
    pieces, inner = plots(sheet, path)
    for k in inner:
        plot = pieces == k
        depth = 0.25 + 1.5 * float(np.exp(-plot.sum() / 26_000))
        inside = gaussian_filter(plot.astype(float), 3.0)
        rim = inside - blurred(plot.astype(float), 16.0)
        sheet.water += depth * inside * (0.55 + 0.6 * sheet.cloud) + 0.7 * np.clip(rim, 0, 1)
    sheet.bleed(reach=2.0, depth=1.5)
    sheet.stroke(path, 1.6, 0.72)
    return sheet.figure(SUMI_WASH, SUMI_INK), SUMI_WASH


@style("ranges")
def ranges(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """The route folded into mountains: its last stretch far and flat, its first near and dark."""
    page = place(plan(lons, lats, 2400))
    sheet = Sheet(53)
    columns = np.arange(WIDTH)
    folds = 5
    for k, part in enumerate(np.array_split(page, folds)[::-1]):
        near = k / (folds - 1)
        along = np.linspace(-0.05, 1.05, len(part)) * WIDTH
        ridge = part[:, 1] - part[:, 1].mean()
        ridge = ridge / (np.abs(ridge).max() + 1e-9) * (75 + 70 * near)
        crest = HEIGHT * (0.34 + 0.44 * near) + np.interp(columns, along, ridge)
        below = np.arange(HEIGHT)[:, None] - crest[None, :]
        body = smoothstep((below + 7 * (sheet.cloud - 0.5)) / 3)
        fade = np.exp(-np.maximum(below, 0) / (70 + 330 * near))
        tone = body * fade * (0.16 + 0.8 * near**1.6)
        dry = 0.35 * near * smoothstep((sheet.tooth - 0.55) / 0.2)
        clear = 1 - body * (0.75 + 0.25 * near)
        sheet.tone = sheet.tone * clear + tone * (1 - dry)
    return sheet.figure(SUMI_WASH, SUMI_INK), SUMI_WASH


# --- Light and water ---


@style("long-shadow")
def long_shadow(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """The hour before seven: the route stands up and throws one long shadow across the page."""
    path, force = trace(lons, lats, (0.08, 0.08, 0.72, 0.76))
    sheet = Sheet(85)
    few = path[np.linspace(0, len(path) - 1, 420).astype(int)]
    throw, layers = np.array([400.0, 190.0]), 26
    quads: list[FloatArray] = []
    values: list[float] = []
    for k in range(layers, 0, -1):
        near, far = few + throw * (k - 1) / layers, few + throw * k / layers
        quads += list(np.stack([near[:-1], near[1:], far[1:], far[:-1]], axis=1))
        values += [0.62 * (1 - (k - 1) / layers) ** 0.8 + 0.06] * (len(few) - 1)
    shade = gaussian_filter(raster(quads, values), 2.0)
    lay(sheet, shade * (0.72 + 0.5 * sheet.tooth * sheet.cloud))
    sheet.stroke(path, 4 + 8 * force, 1.0)
    return sheet.figure(SUMI_WASH, SUMI_INK), SUMI_WASH


@style("lamps")
def lamps(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """Running before dawn: the way exists only under the lamps, one at each hard turn."""
    path, force = trace(lons, lats, calm=12.0)
    sheet = Sheet(87)
    light = np.zeros(sheet.tone.shape)
    yy, xx = np.mgrid[0:HEIGHT, 0:WIDTH].astype(float)
    for rank, i in enumerate(corners(path, force, 9, 230)):
        x, y = path[i]
        reach = 128 - 6 * rank
        light = np.maximum(light, np.exp(-((xx - x) ** 2 + (yy - y) ** 2) / reach**2))
    sheet.stroke(path, 8 + 7 * force, 0.95)
    grain = smoothstep((0.75 * light + 0.12 - sheet.tooth * 0.8) / 0.3)
    sheet.tone = sheet.tone * smoothstep(light / 0.55) + 0.3 * light * grain * (1 - sheet.tone)
    return sheet.figure(SLATE, CHALK), SLATE


@style("star-trail")
def star_trail(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """The route as stars in a long exposure, all turning about the place it started."""
    path, force = trace(lons, lats, calm=10.0)
    sheet = Sheet(88)
    rng = sheet.rng
    chance = 0.12 + force
    pole = path[0]
    for i in rng.choice(len(path), 150, replace=False, p=chance / chance.sum()):
        x, y = path[i] - pole
        radius = float(np.hypot(x, y))
        if radius < 14:
            continue
        swept = np.arctan2(y, x) - np.linspace(0.42, 0, max(int(0.42 * radius / 3), 8))
        trail, _ = brush_path(pole + radius * np.column_stack([np.cos(swept), np.sin(swept)]), 1.0)
        bright = np.linspace(0.3, 1, len(trail)) ** 1.5
        weight = 0.9 + 3.8 * rng.random() ** 3 + 2 * force[i]
        sheet.stroke(trail, weight * (0.45 + 0.55 * bright), 0.28 + 0.75 * bright)
    return sheet.figure(SLATE, CHALK), SLATE


@style("ripples")
def ripples(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """The route as light on black water, broken into level strokes that widen towards you."""
    path, _ = trace(lons, lats, (0.13, 0.11, 0.87, 0.89))
    sheet = Sheet(89)
    rng = sheet.rng
    at = rng.integers(0, len(path), 640)
    near = (path[at, 1] - path[:, 1].min()) / max(np.ptp(path[:, 1]), 1e-9)
    row = 13 * np.round(path[at, 1] / 13) + rng.normal(0, 1.6, len(at))
    middle = path[at, 0] + rng.normal(0, 1, len(at)) * (3 + 17 * near)
    half = rng.gamma(2.2, 5.0, len(at)) * (0.7 + 2.3 * near) + 5
    left, right = np.column_stack([middle - half, row]), np.column_stack([middle + half, row])
    glints = blades(left, right, 1.6 + 2.8 * near)
    lay(sheet, caught(sheet, raster(glints, rng.uniform(0.55, 1.0, len(at)))))
    return sheet.figure(SLATE, CHALK), SLATE


@style("far-shore")
def far_shore(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """The route seen edge-on as a far shore, under a great deal of sky, with its echo in the water."""
    points = plan(lons, lats)
    page = place(points, (0.16, 0.1, 0.84, 0.9))
    level = HEIGHT * 0.66
    page[:, 1] = level + (page[:, 1] - page[:, 1].max()) * 0.13
    path, source = brush_path(page, 4.0)
    force = np.interp(source, np.arange(len(points)), turning(points))
    sheet = Sheet(91)
    rng = sheet.rng
    sheet.stroke(path, 3 + 8 * force, 0.92)
    at = rng.integers(0, len(path), 300)
    deep = rng.exponential(0.8, 300)
    y = 2 * level - path[at, 1] + 16 + 62 * deep
    half = rng.gamma(2.0, 9.0, 300) * (0.8 + 0.5 * deep) + 5
    x = path[at, 0] + rng.normal(0, 5, 300) * (1 + deep)
    echo = blades(np.column_stack([x - half, y]), np.column_stack([x + half, y]), 1.4 + 0.9 * deep)
    lay(sheet, caught(sheet, raster(echo, np.clip(0.95 - 0.17 * deep, 0.42, 1))))
    return sheet.figure(SUMI_WASH, SUMI_INK), SUMI_WASH


# --- Prints, paper, cut shapes ---


@style("overprint")
def overprint(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """Two inks, out and back, each printed as the ground it encloses; a third colour where they meet."""
    page = place(plan(lons, lats, 2000))
    half = len(page) // 2
    out, back = Sheet(41), Sheet(42)
    for sheet, part, shift in (
        (out, page[: half + 80], (-7, 5)),
        (back, page[half - 80 :], (8, -6)),
    ):
        path, _ = brush_path(part + shift, 8.0)
        lay(sheet, 0.86 * mass(sheet, silhouette(sheet, path, 15.0), 0.86, 2.5))
    return out.figure(RISO_PAPER, RISO_BLUE, over=(back, RISO_PINK)), RISO_PAPER


@style("gouge")
def gouge(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """A woodblock: the route is what the knife went around, clear beside it and rough further off."""
    path, force = trace(lons, lats, (0.17, 0.17, 0.83, 0.83), 7.0)
    sheet = Sheet(92)
    rng = sheet.rng
    ahead = heading(path, 30.0)
    at = scatter(rng, 15.0)
    distance, step = reach_to(path, at)
    cut = (distance > 13 + 7 * force[step]) & (
        rng.random(len(at)) < 1.25 * np.exp(-distance / 105)
    )
    at, along = at[cut], ahead[step[cut]]
    length = rng.uniform(14, 34, len(at))[:, None]
    cuts = blades(at - along * length / 2, at + along * length / 2, rng.uniform(2.6, 5.2, len(at)))
    away = raster(cuts, [1.0] * len(cuts))
    block = np.zeros(sheet.tone.shape, dtype=bool)
    block[int(HEIGHT * 0.06) : int(HEIGHT * 0.94), int(WIDTH * 0.06) : int(WIDTH * 0.94)] = True
    lay(sheet, mass(sheet, block, 0.95, 2.5) * (1 - away))
    return sheet.figure(SUMI_WASH, SUMI_INK), SUMI_WASH


@style("blotted")
def blotted(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """The sheet folded while still wet: the route on one side, a patchy memory of it on the other."""
    path, force = trace(lons, lats, (0.54, 0.14, 0.94, 0.86))
    sheet = Sheet(93)
    sheet.stroke(path, 6 + 13 * force, 1.05)
    patch = smoothstep((patches(sheet.rng, 34.0) - 0.36) / 0.3)
    ghost = np.roll(sheet.tone[:, ::-1], (9, 5), axis=(0, 1))
    pressed = gaussian_filter(ghost, 2.5) * patch * smoothstep((1.0 - sheet.tooth) / 0.55)
    lay(sheet, 0.72 * pressed)
    fold, _ = brush_path(np.array([[WIDTH / 2, 0], [WIDTH / 2 + 3, HEIGHT]]), 1.0)
    sheet.stroke(fold, 1.2, 0.5, strength=0.35)
    return sheet.figure(SUMI_WASH, SUMI_INK), SUMI_WASH


@style("resist")
def resist(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """The route drawn in wax, unseen until a few wide strokes of colour pass over it."""
    path, force = trace(lons, lats, (0.16, 0.16, 0.84, 0.84))
    wax, wash = Sheet(94), Sheet(95)
    rng = wash.rng
    wax.stroke(path, 7 + 7 * force, 1.0)
    for k, y in enumerate(np.linspace(path[:, 1].min() + 40, path[:, 1].max() - 40, 5)):
        here = path[np.abs(path[:, 1] - y) < 100, 0]
        a, b = here.min() - rng.uniform(30, 150), here.max() + rng.uniform(30, 150)
        ends = np.array([[a, y + rng.normal(0, 14)], [(a + b) / 2, y], [b, y + rng.normal(0, 14)]])
        sweep, _ = brush_path(ends if k % 2 else ends[::-1], 60.0)
        wash.stroke(sweep, 78.0, np.linspace(1.0, 0.55, len(sweep)), strength=0.86)
    wash.tone *= 1 - 0.96 * wax.tone
    return wash.figure(TEAL_PAPER, TEAL), TEAL_PAPER


@style("counterchange")
def counterchange(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """Half the page is ink: the route runs in black, meets the dark, and carries on in white."""
    path, force = trace(lons, lats)
    sheet = Sheet(96)
    line = Sheet(97)
    line.stroke(path, 6 + 9 * force, 1.05)
    middle = path.mean(axis=0)
    yy, xx = np.mgrid[0:HEIGHT, 0:WIDTH].astype(float)
    shore = gaussian_filter1d(sheet.rng.standard_normal(HEIGHT), 70)
    edge = middle[0] + 0.22 * (yy - middle[1]) + 60 * (shore / shore.std())[:, None]
    dark = mass(sheet, xx > edge, 1.05, 3.0)
    sheet.tone = dark * (1 - line.tone) + (1 - dark) * line.tone
    return sheet.figure(SUMI_WASH, SUMI_INK), SUMI_WASH


@style("torn")
def torn(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """The route's whole shape torn from one sheet of coloured paper, its white fibre showing."""
    path, _ = trace(lons, lats, (0.18, 0.18, 0.82, 0.82))
    fibre, sheet = Sheet(98), Sheet(99)
    rng = sheet.rng
    shape = gaussian_filter(silhouette(sheet, path, 24.0).astype(float), 9.0)
    rough = noise(rng, shape.shape, 7.0) - 0.5
    slow = patches(rng, 38.0)
    fibre.tone = smoothstep((shape + 0.16 * rough - 0.33) / 0.05)
    colour = smoothstep((shape + 0.22 * rough - 0.5 - 0.34 * slow**2) / 0.05)
    sheet.tone = colour * (0.9 + 0.1 * sheet.tooth)
    return fibre.figure(DUSK, SNOW, over=(sheet, CINNABAR)), DUSK


@style("crooks")
def crooks(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """No line at all: only the ground held in the crook of each bend, cut off by the short way across."""
    page = place(plan(lons, lats, 2000))
    sheet = Sheet(101)
    for k, run in enumerate(stretches(len(page), 17)):
        part = page[run.start : run.stop + 1]
        chord = part[-1] - part[0]
        off = part - part[0]
        bow = np.abs(chord[0] * off[:, 1] - chord[1] * off[:, 0]).max() / max(
            np.hypot(*chord), 1.0
        )
        if bow > 9:
            shape = raster([part], [1.0]) > 0.5
            lay(sheet, mass(sheet, shape, 0.98 - 0.2 * (k % 3), 2.5))
    return sheet.figure(SUMI_WASH, SUMI_INK), SUMI_WASH


@style("lone-mark")
def lone_mark(lons: FloatArray, lats: FloatArray) -> tuple[Figure, str]:
    """The whole route written small, once, in a very large field."""
    points = plan(lons, lats)
    path, source = brush_path(place(points, (0.66, 0.6, 0.82, 0.78)), 3.0)
    force = np.interp(source, np.arange(len(points)), turning(points))
    sheet = Sheet(104)
    sheet.stroke(path, 2.6 + 6 * force, 1.0)
    return sheet.figure(CINNABAR_PAPER, CINNABAR), CINNABAR_PAPER


def save_figure(fig: Figure, filename: str, bg: str) -> None:
    fig.savefig(filename, dpi=DPI, facecolor=bg, edgecolor="none")
    plt.close(fig)


def create_art(gpx_filename: str, image_filename: str, style_name: str) -> None:
    lons, lats = get_lon_lat(gpx_filename)
    if len(lons) < 2:
        print(f"Skipping {gpx_filename}: not enough points")
        return
    fig, bg = STYLES[style_name](np.array(lons), np.array(lats))
    save_figure(fig, image_filename, bg)


def main(gpx_dir: str, images_dir: str, styles: list[str] | None = None) -> None:
    os.makedirs(images_dir, exist_ok=True)
    for name, gpx_path in get_files(gpx_dir):
        for style_name in styles if styles is not None else kept_styles("sketches"):
            create_art(gpx_path, os.path.join(images_dir, f"{style_name}-{name}.png"), style_name)


if __name__ == "__main__":
    if len(sys.argv) not in (3, 5) or (len(sys.argv) == 5 and sys.argv[3] != "--styles"):
        sys.exit("Usage: python sketch-art.py <gpx_dir> <images_dir> [--styles s1,s2]")
    main(sys.argv[1], sys.argv[2], sys.argv[4].split(",") if len(sys.argv) == 5 else None)
