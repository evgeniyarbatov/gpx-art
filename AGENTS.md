# gpx-art

## What this is

Renders GPX tracks as artistic PNGs in many matplotlib styles.

Pipeline: select GPX tracks into `gpx/` → `gpx-art.py` applies each registered style → write `images/<style>-<track>.png`.

Details: [docs/architecture.md](docs/architecture.md), [docs/artistic-direction.md](docs/artistic-direction.md), [docs/scripts.md](docs/scripts.md), [docs/usage.md](docs/usage.md). Keep README high-level; put operational detail in `docs/`.

## Commands

```sh
make setup                            # uv sync → .venv
make test                             # unit tests; fails if coverage drops
make render                           # render all styles
make render-ground                    # elevation styles → images-ground/
make render-time                      # timestamp styles → images-time/
make render-sketches                  # sketches still to be judged → images-sketches/
make series-report CITY=…             # repeated-walk clusters (personal parquet)
make series CITY=… CLUSTERS=1,3 SERIES=name  # select + render → images-series/
make city CITY=…                      # every walk in the city → remembered-city, year-lines
make dtwselect SOURCE_DIR=… NUMBER_OF_GPX=20
make random SOURCE_DIR=… NUMBER_OF_GPX=20
make plot                             # grid preview of gpx/
make art SOURCE_DIR=…                 # random + render
make art-parquet                      # parquet DTW sample (100) + render
make pipeline                         # art-parquet + render-ground + render-time + series + city
make help-parquet                     # personal targets
make clean-output                     # clear gpx/* and images/*
```

Run scripts via `uv run python scripts/…` or Make (Make already uses `uv run`). Python ≥3.11; deps in `pyproject.toml` / `uv.lock`.

Single test example:

```sh
uv run python -m unittest tests.test_gpx_art_core.TestGpxArtCore.test_style_decorator_registers_function -v
```

## Layout

| Path | Role |
|---|---|
| `scripts/gpx-art.py` | Style registry + renderer + optional QR |
| `scripts/ground-art.py` | Elevation styles (`breath`, `terrace`, `stone`, `rubbing`) |
| `scripts/sketch-art.py` | Sketches: lat/lon styles waiting to be kept or cut; separate registry |
| `scripts/time-art.py` | Timestamp styles (`ma`, `score`, `kintsugi`, `chladni`, `study`, `canal`), stop and signal-gap helpers |
| `scripts/ink.py` | Ink and paper as pixels (`Sheet`: brush strokes, wet pools, marbling), used by the ink styles in every registry |
| `scripts/series.py` | Repeated-walk clusters → series GPX |
| `scripts/series-art.py` | Series styles (`palimpsest`, `desordres`, `remembered-city`, `year-lines`): many walks, one sheet |
| `scripts/render.py` | One track × one style from a seed (`--list-styles`, `--size preview\|full`) |
| `scripts/gallery.py` | README gallery → `docs/gallery/` (`make gallery`) |
| `scripts/dtw-select.py` | Diverse track selection (FastDTW) |
| `scripts/plot-gpx.py` | Visual preview |
| `scripts/utils.py` | `get_files`, `get_df`, `get_lon_lat`, `path_length_km` |
| `scripts/sample-tracks.py` | Personal parquet → GPX sample |
| `scripts/parquet_tracks.py` | Personal parquet ingest helpers |
| `make/parquet.mk` | Personal parquet Make targets |
| `tests/` | unittest; loads scripts via `_module_loader.py` |
| `gpx/`, `images/` | Working input/output (regenerated; large outputs not for commits) |

## Style system

Artistic criteria (pressure, phrases, lifts, what fails): [docs/artistic-direction.md](docs/artistic-direction.md).

Styles live in `scripts/gpx-art.py` as decorated functions:

```python
@style("name")
def name(lons, lats):
    # matplotlib draw…
    return fig, bg_color
```

- Before adding or changing a style, follow [Choose before inventing](docs/artistic-direction.md#choose-before-inventing): tune what wins first, one new style at a time, and never add one unasked.
- `/tune-style <style>` walks through that comparison for one style.
- Register only via `@style`; `STYLES` is the catalog.
- `taste.yaml` lists each registry's `kept` styles (the default render set) and `cut` names; `tests/test_taste.py` fails when they drift from `STYLES`.
- Signature: lon/lat arrays in → `(fig, bg_color)` out.
- Prefer shared helpers (`essence_path`, `flow_path`, `ink_stroke`, palettes) over one-off path logic.
- `extract_style_source` must still find the full `@style` function by AST — keep the decorator form intact.

## Tests

- `unittest` + `tests/_module_loader.load_script_module` (hyphenated script names).
- Prefer core unit tests (registry, extract source, utils, DTW helpers) over full PNG generation in CI-style runs.

## Do not

- Commit bulk `images/` / personal `gpx/` dumps. Only `docs/gallery/` (from `make gallery`) and the public course in `samples/` belong in git.
- Restate README content into more docs; extend the existing `docs/` files instead.
- Add comments that narrate history or restate the code (project follows global comment discipline).

## Before you finish a change

- Search for functions, files, settings and dependencies the change left unused, and delete them. Don't comment code out.
- In the same commit, correct whatever the change made wrong in `README.md`, `docs/` and this file. Fix stale lines you come across.
- If the project's purpose or audience changed, rewrite the opening of `README.md` and this file, and propose a new GitHub description.
- Run the tests. The `upkeep` workflow also fails on broken doc links, documented `make` targets that don't exist, and unused Python code.
