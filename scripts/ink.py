"""Ink on paper as pixels: strokes catch on the paper's tooth, pools bleed along its fibres."""

from dataclasses import dataclass, field

import matplotlib.pyplot as plt
import numpy as np
import numpy.typing as npt
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.colors import to_rgb
from matplotlib.figure import Figure
from scipy.ndimage import gaussian_filter, gaussian_filter1d, map_coordinates
from scipy.spatial import cKDTree
from scipy.special import ndtr

FloatArray = npt.NDArray[np.float64]

WIDTH, HEIGHT = 1920, 1440
PAGE = (WIDTH, HEIGHT)
SQUARE = (2400, 2400)
DPI = 300
STEP_PX = 1.5


def noise(
    rng: np.random.Generator, shape: tuple[int, int], sigma: float | tuple[float, float]
) -> FloatArray:
    """Smooth noise, uniform on [0, 1]."""
    raw = gaussian_filter(rng.standard_normal(shape), sigma, mode="wrap")
    out: FloatArray = ndtr((raw - raw.mean()) / raw.std())
    return out


def smoothstep(x: FloatArray) -> FloatArray:
    t = np.clip(x, 0, 1)
    out: FloatArray = t * t * (3 - 2 * t)
    return out


def fit(
    xs: FloatArray,
    ys: FloatArray,
    box: tuple[float, float, float, float] = (0.12, 0.12, 0.88, 0.88),
    size: tuple[int, int] = PAGE,
) -> FloatArray:
    """Map plan coordinates (y up) into a page box (left, top, right, bottom), keeping proportion."""
    left, top, right, bottom = np.array(box) * (*size, *size)
    scale = min((right - left) / max(np.ptp(xs), 1e-12), (bottom - top) / max(np.ptp(ys), 1e-12))
    px = (left + right) / 2 + (xs - (xs.max() + xs.min()) / 2) * scale
    py = (top + bottom) / 2 - (ys - (ys.max() + ys.min()) / 2) * scale
    return np.column_stack([px, py])


def arc(points: FloatArray) -> FloatArray:
    return np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(points, axis=0).T))])


def brush_path(points: FloatArray, soften: float = 5.0) -> tuple[FloatArray, FloatArray]:
    """Even pixel steps with corners rounded by the hand; also the source index of each step."""
    s = arc(points)
    grid = np.linspace(0, s[-1], max(int(s[-1] / STEP_PX), 8))
    source = np.interp(grid, s, np.arange(len(points), dtype=float))
    path = np.column_stack([np.interp(grid, s, points[:, k]) for k in (0, 1)])
    return gaussian_filter1d(path, soften / STEP_PX, axis=0, mode="nearest"), source


@dataclass
class Sheet:
    seed: int = 0
    size: tuple[int, int] = PAGE
    tone: FloatArray = field(init=False)
    water: FloatArray = field(init=False)

    def __post_init__(self) -> None:
        self.rng = np.random.default_rng(self.seed)
        shape = self.size[::-1]
        fine = noise(self.rng, shape, 1.0)
        laid = noise(self.rng, shape, (1.1, 7.0))
        coarse = noise(self.rng, shape, 4.0)
        mix = 0.5 * fine + 0.25 * laid + 0.25 * coarse
        self.tooth: FloatArray = ndtr((mix - mix.mean()) / mix.std())
        self.cloud = noise(self.rng, shape, 22.0)
        self.tone = np.zeros(shape)
        self.water = np.zeros(shape)

    def _near(self, path: FloatArray, reach: float) -> tuple[slice, slice] | None:
        x0, y0 = np.floor(path.min(axis=0) - reach).astype(int)
        x1, y1 = np.ceil(path.max(axis=0) + reach).astype(int)
        rows, cols = (
            slice(max(y0, 0), min(y1, self.size[1])),
            slice(max(x0, 0), min(x1, self.size[0])),
        )
        return (rows, cols) if rows.start < rows.stop and cols.start < cols.stop else None

    def nearest(
        self, path: FloatArray, reach: float
    ) -> tuple[npt.NDArray[np.int64], npt.NDArray[np.int64], FloatArray, npt.NDArray[np.int64]]:
        """Pixels within reach of the path: rows, columns, distance and nearest step."""
        window = self._near(path, reach)
        if window is None:
            empty = np.zeros(0, dtype=np.int64)
            return empty, empty, np.zeros(0), empty
        grid = np.zeros(self.tone.shape, dtype=bool)
        r = int(np.ceil(reach)) + 8
        for x, y in path[:: max(1, int(4 / STEP_PX))].astype(int):
            grid[max(y - r, 0) : max(y + r, 0), max(x - r, 0) : max(x + r, 0)] = True
        rows, cols = np.nonzero(grid)
        dist, step = cKDTree(path).query(np.column_stack([cols, rows]), distance_upper_bound=reach)
        dist, step = np.asarray(dist), np.asarray(step)
        ok = np.isfinite(dist)
        return rows[ok], cols[ok], dist[ok], step[ok]

    def stroke(
        self,
        path: FloatArray,
        half_width: FloatArray | float,
        load: FloatArray | float = 1.0,
        strength: float = 0.95,
    ) -> None:
        """One brush stroke. Load 1 is a full brush; below about 0.6 the paper shows through."""
        n = len(path)
        half = np.broadcast_to(np.asarray(half_width, dtype=float), (n,))
        ink = np.broadcast_to(np.asarray(load, dtype=float), (n,))
        rows, cols, dist, step = self.nearest(path, float(half.max()) + 2)
        if len(rows) == 0:
            return
        tangent = np.gradient(path, axis=0)
        off = np.column_stack([cols, rows]) - path[step]
        side = np.sign(tangent[step, 0] * off[:, 1] - tangent[step, 1] * off[:, 0])
        across = side * dist / np.maximum(half[step], 0.5)
        hairs = noise(self.rng, (64, max(n // 6, 8)), (1.0, 9.0))
        hair = hairs[
            np.clip(((across + 1.2) / 2.4 * 63).astype(int), 0, 63),
            np.minimum(step // 6, hairs.shape[1] - 1),
        ]
        rough = self.tooth[rows, cols]
        wobble = self.cloud[rows, cols] + 0.6 * rough - 0.8
        edge = np.clip((1 - np.abs(across) + 0.22 * wobble) * half[step] / 1.3 + 0.5, 0, 1)
        dry = 1.25 - ink[step]
        cover = ink[step] + dry * (hair - 0.5) - 0.9 * rough + 0.1
        alpha = strength * edge * smoothstep(cover / 0.16)
        self.tone[rows, cols] = 1 - (1 - self.tone[rows, cols]) * (1 - alpha)

    def pool(self, x: float, y: float, radius: float, ink: float) -> None:
        """A wet drop: ragged outline, pale body, darker rim where it dried."""
        r = int(radius * 1.6) + 2
        cx, cy = int(x), int(y)
        rows = slice(max(cy - r, 0), min(cy + r, self.size[1]))
        cols = slice(max(cx - r, 0), min(cx + r, self.size[0]))
        if rows.start >= rows.stop or cols.start >= cols.stop:
            return
        yy, xx = np.mgrid[rows, cols]
        inside = 1 - np.hypot(xx - x, yy - y) / radius + 0.7 * (self.cloud[rows, cols] - 0.5)
        rim = np.exp(-(((inside - 0.1) / 0.06) ** 2))
        self.water[rows, cols] += ink * (smoothstep(inside / 0.16) * 0.7 + 0.35 * rim)

    def bleed(self, reach: float = 5.0, depth: float = 1.7) -> None:
        """Let the water creep along the fibres, then settle into the tooth."""
        if not self.water.any():
            return
        shape = self.tone.shape
        yy, xx = np.mgrid[0 : shape[0], 0 : shape[1]].astype(float)
        drift = [
            (noise(self.rng, shape, 11.0) - 0.5) * 3.2 * reach
            + (noise(self.rng, shape, 2.6) - 0.5) * 1.1 * reach
            for _ in range(2)
        ]
        crept = map_coordinates(
            self.water, [yy + drift[0], xx + drift[1]], order=1, mode="nearest"
        )
        halo = np.maximum(gaussian_filter(self.water, reach * 1.5) - 0.02, 0)
        held = 1 - np.exp(-(0.8 * crept + 0.2 * halo))
        wet = depth * held * (0.7 + 0.6 * self.tooth)
        self.tone = 1 - (1 - self.tone) * np.exp(-wet)
        self.water = np.zeros(shape)

    def marble(self, polygons: list[FloatArray], inked: list[bool]) -> None:
        """Lay nested shapes in order, ink over water over ink, their edges softened by the paper."""
        fig = Figure(figsize=(self.size[0] / DPI, self.size[1] / DPI), dpi=DPI, facecolor="black")
        canvas = FigureCanvasAgg(fig)
        ax = fig.add_axes((0, 0, 1, 1))
        ax.axis("off")
        ax.set_xlim(0, self.size[0])
        ax.set_ylim(self.size[1], 0)
        for polygon, is_ink in zip(polygons, inked, strict=True):
            ax.fill(*polygon.T, color="white" if is_ink else "black", linewidth=0)
        canvas.draw()  # type: ignore[no-untyped-call]
        print_ = np.asarray(canvas.buffer_rgba())[..., 0] / 255.0  # type: ignore[no-untyped-call]
        caught = smoothstep((1.35 * print_ - 0.55 * self.tooth) / 0.4)
        self.tone = 1 - (1 - self.tone) * (1 - 0.95 * caught)

    def figure(self, paper: str, ink: str, over: tuple["Sheet", str] | None = None) -> Figure:
        """Print the sheet, with a second sheet in another colour laid over it if given."""
        self.bleed()
        page = np.array(to_rgb(paper))
        for sheet, colour in ((self, ink), *((over,) if over else ())):
            tone = np.clip(sheet.tone, 0, 1)[..., None]
            page = page * (1 - tone) + np.array(to_rgb(colour)) * tone
        fig, ax = plt.subplots(figsize=(self.size[0] / DPI, self.size[1] / DPI), dpi=DPI)
        fig.subplots_adjust(0, 0, 1, 1)
        ax.imshow(page, interpolation="antialiased", aspect="equal")
        ax.axis("off")
        return fig
