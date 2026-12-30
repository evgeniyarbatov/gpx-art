"""Export pen paths for an elevation track or a series of walks."""

import argparse
from collections.abc import Iterable, Iterator
from pathlib import Path
from xml.etree import ElementTree as ET

import matplotlib.pyplot as plt
import numpy as np
import numpy.typing as npt
from ink import SQUARE, brush_path
from matplotlib.collections import LineCollection
from matplotlib.figure import Figure
from render import _load, ground_art

series_art = _load("series-art.py", "series_art_styles")
Points = npt.NDArray[np.float64]
Stroke = tuple[Points, int]
SIDE = 200  # millimetres


def stone_strokes(track: Path) -> Iterator[Stroke]:
    shadow, top, foot, force = ground_art.stone_paths(
        *ground_art.hilly(ground_art.load_track(str(track)))
    )
    scale = SIDE / SQUARE[0]
    yield brush_path(shadow, 8.0)[0] * scale, 1
    # Replace the wash between ridge and shadow with sparse vertical threads.
    for start, end in zip(top[::24], foot[::24], strict=True):
        if np.linalg.norm(end - start) * scale >= 1:
            yield np.array([start, end]) * scale, 1
    passes = np.digitize(force[:-1], [0.25, 0.60]) + 1
    first = 0
    for stop in [*(np.flatnonzero(np.diff(passes)) + 1), len(passes)]:
        yield top[first : stop + 1] * scale, int(passes[first])
        first = stop


def figure_strokes(fig: Figure) -> Iterator[Stroke]:
    """Follow the exact shelves and surviving street segments, without plotting axes or paper."""
    ax = fig.axes[0]
    ax.apply_aspect()
    to_page = ax.transData - fig.transFigure

    def page(points: Points) -> Points:
        xy = to_page.transform(points) * SIDE
        xy[:, 1] = SIDE - xy[:, 1]
        return xy

    for line in ax.lines:
        yield page(line.get_xydata()), 2 if line.get_linewidth() > 1 else 1
    for group in ax.collections:
        if isinstance(group, LineCollection):
            # Group neighbouring segments of equal weight to avoid one pen lift per sample.
            paths = group.get_segments()
            counts = np.digitize(group.get_linewidths(), [1, 3]) + 1
            first = 0
            for i, count in enumerate(counts):
                if (
                    i == len(paths) - 1
                    or counts[i + 1] != count
                    or not np.array_equal(paths[i][1], paths[i + 1][0])
                ):
                    points = [paths[first][0], *(p[1] for p in paths[first : i + 1])]
                    yield page(np.array(points)), int(count)
                    first = i + 1


def strokes(style: str, source: Path) -> Iterator[Stroke]:
    if style == "stone":
        yield from stone_strokes(source)
        return
    if style == "terrace":
        fig, _ = ground_art.terrace(ground_art.load_track(str(source)))
    elif style == "palimpsest":
        walks = series_art.load_walks(str(source))
        if not walks:
            raise ValueError("palimpsest needs a directory of timed GPX walks")
        fig, _ = series_art.palimpsest(walks)
    else:
        raise ValueError(f"unknown plotter style: {style}")
    try:
        yield from figure_strokes(fig)
    finally:
        plt.close(fig)


def export(lines: Iterable[Stroke], out: Path) -> None:
    root = ET.Element(
        "svg",
        xmlns="http://www.w3.org/2000/svg",
        width=f"{SIDE}mm",
        height=f"{SIDE}mm",
        viewBox=f"0 0 {SIDE} {SIDE}",
    )
    for xy, passes in lines:
        if not np.isfinite(xy).all():
            raise ValueError("non-finite plot coordinates")
        points = [f"{x:.3f},{y:.3f}" for x, y in xy]
        if len(set(points)) < 2:
            continue
        for _ in range(passes):
            ET.SubElement(
                root,
                "path",
                {
                    "d": "M" + " L".join(points),
                    "fill": "none",
                    "stroke": "black",
                    "stroke-width": "0.3",
                },
            )
            points.reverse()
    if not len(root):
        raise ValueError("no drawable paths")
    out.parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(root).write(out, encoding="utf-8", xml_declaration=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("style", choices=("stone", "terrace", "palimpsest"))
    parser.add_argument("source", type=Path, help="one GPX file, or a directory for palimpsest")
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    if args.out.suffix.lower() != ".svg":
        parser.error("output must be an .svg file")
    try:
        export(strokes(args.style, args.source), args.out)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
