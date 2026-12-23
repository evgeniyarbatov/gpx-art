"""Render one track as a plain line and in every kept lon/lat style, for the README gallery."""

import argparse
import shutil
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import render
from utils import kept_styles

SEED = 7
WORKERS = 4
PLAIN = "track"


def render_cell(name: str, track: Path, out_dir: Path) -> Path:
    out = out_dir / f"{name}.png"
    if name == PLAIN:
        lons, lats = render.gpx_art.extract_coordinates(str(track))
        fig, ax = render.gpx_art.create_figure("#ffffff")
        ax.plot(lons, lats, color=render.gpx_art.SUMI_INK, linewidth=0.8)
        fig.tight_layout(pad=0.1)
        return render.save(fig, "#ffffff", out, "preview", "tight")
    with tempfile.TemporaryDirectory() as tmp:
        shutil.copyfile(render.render(SEED, {"style": name}, track, Path(tmp), "preview"), out)
    return out


def main() -> None:
    parser = argparse.ArgumentParser(prog="gallery")
    parser.add_argument("track", type=Path)
    parser.add_argument("out_dir", type=Path)
    args = parser.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    names = [PLAIN, *kept_styles("lonlat")]
    with ProcessPoolExecutor(WORKERS) as pool:
        jobs = [pool.submit(render_cell, name, args.track, args.out_dir) for name in names]
        for job in jobs:
            print(job.result())


if __name__ == "__main__":
    main()
