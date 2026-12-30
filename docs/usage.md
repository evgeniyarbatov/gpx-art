# Usage

## Dependencies

**System**

- Python 3.11+
- [uv](https://docs.astral.sh/uv) (dependency management)
- `make`
- For `make random`: `find`, `shuf`, `xargs`, `cp`

If `shuf` is unavailable, use `make dtwselect` then `make render`.

**Python packages** are declared in `pyproject.toml` and locked in `uv.lock` (installed via `uv sync` / `make setup`): `gpxpy`, `matplotlib`, `numpy`, `pandas`, `scipy`, `fastdtw`, `shapely`.

## Setup

1. Install dependencies:

```bash
make setup
```

2. Point at your GPX library:

- Put files in `./source-gpx`, or
- pass `SOURCE_DIR=/absolute/path/to/your/gpx` to Make targets.

## Quick start

Full pipeline (clean → random sample → render):

```bash
make art SOURCE_DIR=/absolute/path/to/your/gpx NUMBER_OF_GPX=20
```

Diverse tracks then render:

```bash
make dtwselect SOURCE_DIR=/absolute/path/to/your/gpx NUMBER_OF_GPX=20
make plot
make render
```

## Pen plotter

```bash
uv run python scripts/plotter.py stone samples/vmm-100-mile.gpx images/stone.svg
uv run python scripts/plotter.py terrace samples/vmm-100-mile.gpx images/terrace.svg
uv run python scripts/plotter.py palimpsest gpx/ images/walks.svg
```

`stone` and `terrace` take one GPX file with elevation. The same minimum relief as
the PNG applies to `stone`. For `palimpsest`, give a directory of timestamped walks.
The public race sample has no timestamps.

The 200 mm square SVG uses open paths only. A pen retraces heavier strokes up to
three times, so leave duplicate paths intact when preparing the job. Thin lines
hang between the ridge and its shadow in `stone`. The regular render commands
continue to produce PNGs.

## Make targets

| Target | Description |
|---|---|
| `make setup` | `uv sync` — create/update `.venv` |
| `make lock` | Refresh `uv.lock` |
| `make test` | Run unit tests |
| `make clean-output` | Clear generated `gpx/*` and `images/*` |
| `make random` | Copy random GPX files from `SOURCE_DIR` into `gpx/` |
| `make dtwselect` | Copy diverse GPX files via DTW into `gpx/` |
| `make plot` | Grid preview of tracks in `gpx/` |
| `make render` | Render all styles to `images/` |
| `make render-ground` | Render `breath`, `terrace`, `stone`, `rubbing` to `images-ground/` |
| `make render-time` | Render `ma`, `score`, `kintsugi`, `chladni`, `study`, `canal` from `GPX_DIR` to `images-time/` |
| `make ground-file` | One GPX through those styles: `make ground-file GPX=path [STYLES=breath,stone]` |
| `make render-series` | Series styles on a folder of timed GPX: `make render-series SERIES_DIR=dir [STYLES=palimpsest]` → `images-series/` |
| `make art` | `random` then `render` (default target) |
| `make art-file` | Render a single GPX file: `make art-file GPX=path/to/file.gpx [STYLES=style1,style2] [REPEAT=n]` |
| `make gallery` | Redraw the README gallery: the sample course in every kept lon/lat style → `docs/gallery/` |

Variables: `SOURCE_DIR` (default `./source-gpx`), `NUMBER_OF_GPX` (default `20`), `GPX_DIR`, `IMAGES_DIR`.

`art-file` clears `IMAGES_DIR` first, then writes to it using every registered style, or only those listed in `STYLES` (comma-separated, matching names in [docs/scripts.md](scripts.md)). `REPEAT=n` renders each style n times per file (output `<style>-<n>-<track>.png`) — useful for styles with per-render randomness (e.g. `painting`, `network`).

`GPX_DIR` and `IMAGES_DIR` default to `$(DATA_DIR)/gpx` and `$(DATA_DIR)/images`, where `DATA_DIR` defaults to `~/Documents/data/gpx-art` (`$(DATA_ROOT)/gpx-art`, `DATA_ROOT` defaulting to `~/Documents/data`). `make render-ground` reads `GPX_DIR` too (override with `GROUND_GPX_DIR=…`); it and `make ground-file` write to `$(DATA_DIR)/images-ground`. `make render-time` writes to `$(DATA_DIR)/images-time`. Override the root with `make <target> DATA_ROOT=/other/root`, or the exact path with `make <target> DATA_DIR=/tmp/run-42`.

## Personal parquet source

Optional lane in `make/parquet.mk`. Not listed by `make help`.

```bash
make art-parquet
make help-parquet
```

| Target | Description |
|---|---|
| `make pipeline` | `art-parquet`, then `render-ground`, `render-time`, `series` and `city` (defaults `CITY=Ho Chi Minh City`, `CLUSTERS=1,3,4`, `SERIES=hcmc`): every image in one run |
| `make data-repo` | Sparse-clone or update `GPX_DATA_REPO` (only the parquet folder) under `$(DATA_DIR)/activity-data`; parquet targets run it first |
| `make random-parquet` | Sample ≥10 km tracks from every parquet file into `gpx/` |
| `make dtwselect-parquet` | Same pool, FastDTW-diverse, not near the current `gpx/` set |
| `make art-parquet` | `dtwselect-parquet` then `render` |
| `make series-report` | Rank `CITY`'s repeated-walk clusters |
| `make series` | Select `CLUSTERS` into `series/<SERIES>/`, then `render-series` |
| `make city` | Every walk in `CITY` into `series/<SERIES>-city/`, rendered as `remembered-city` and `year-lines` |

Parquet targets default to 100 tracks (`NUMBER_OF_GPX=100`). Override with `make art-parquet NUMBER_OF_GPX=40`. `PARQUET_DIR` defaults to `$(DATA_DIR)/activity-data/gpx-data/data/parquet`. City files with no track ≥10 km are skipped.
