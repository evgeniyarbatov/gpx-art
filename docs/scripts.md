# Scripts

All commands assume the project root and use `uv run` (or `make` targets that wrap the same).

## `scripts/gpx-art.py`

Main art generator.

```bash
# all styles
uv run python scripts/gpx-art.py <gpx_dir> <images_dir>

# subset of styles
uv run python scripts/gpx-art.py <gpx_dir> <images_dir> \
  --styles network,sumi-wet
```

**Behavior**

- Enumerates every `.gpx` in `<gpx_dir>` via `utils.get_files`.
- For each track × style, extracts lon/lat, runs the style function, writes PNG.
- Output name: `<style>-<track_name>.png` in `<images_dir>` (or `<style>-<n>-<track_name>.png` when `--repeat` > 1).

**Flags**

| Flag | Effect |
|---|---|
| `--styles s1,s2,...` | Render only the named styles |
| `--repeat N` | Render each style N times per track |

**Registered styles (11)**

`corridor`, `network`, `notan-fill`, `painting`, `scaffold`, `shodo`, `simplify`, `stitch`, `sumi-wet`, `suminagashi`, `tempo-grid`.

Make wrapper: `make render`.

---

## `scripts/ground-art.py`

Elevation styles. Same directory contract as `gpx-art.py`, separate registry, so lat/lon styles stay on longitude and latitude only.

```bash
uv run python scripts/ground-art.py <gpx_dir> <images_dir>
uv run python scripts/ground-art.py <gpx_dir> <images_dir> --styles breath,stone
```

| Style | What it draws |
|---|---|
| `breath` | Distance across, elevation up. Thick ink on sustained climbs, draining down the page; empty sky. Skips runs under 40 m of relief. |
| `terrace` | The map shape cut onto shelves keyed to elevation. |
| `stone` | The plan-view line as a shadow, the same line lifted by elevation with a wash hung between. Skips runs under 40 m of relief. |
| `rubbing` | Paper laid over the ground and rubbed: climbs catch dark, the flat stays a bare groove. |

Tracks without an `<ele>` stream are skipped. Output: `<style>-<track>.png`.

Make wrappers: `make render-ground` (the working set in `gpx/`), `make ground-file GPX=path`. Both write to `images-ground/`.

---

## `scripts/sketch-art.py`

New lat/lon styles waiting to be kept or cut. Same directory contract as `ground-art.py`, separate registry. To keep one, move it to `gpx-art.py`; to cut one, delete its function and move its name to `cut` in `taste.yaml`.

```bash
uv run python scripts/sketch-art.py <gpx_dir> <images_dir> [--styles letter,rain]
```

| Style | What it draws |
|---|---|
| `letter` | The route as a handwritten letter: cut into words, each turned upright, read from the right. |
| `single-breath` | The whole route as one gesture of a broad brush, dry before it arrives. |
| `over-under` | A broad line that lifts over itself: at every crossing you see which way came later. |
| `six-panels` | A folding screen: the route crosses six panels and slips a little at every fold. |
| `taiko` | Only the seven hardest turns, struck like a drum; the running between them is silence. |
| `scribble` | A pencil that never leaves the paper: small loops on the straights, wide ones at the turns. |
| `smudge` | Charcoal, then the side of the hand: every mark dragged the same way across the sheet. |
| `restated` | Corrections left in: loose first tries beside the line, and one passage finally decided. |
| `study-sheet` | A page from a sketchbook: fragments at different sizes, one worked up, the others left. |
| `beside` | A drawn line with its colour laid beside it, never on it. |
| `dark-mass` | One big dark shape first, then all the drawing at its edge. |
| `glazes` | Three thin washes that never quite agree on the shape, and a few dark accents to settle it. |
| `full-field` | A page filled with dabs that follow the route, and one plot left as quiet as a white cloth. |
| `screen` | The route seen through near trunks, which stand where it runs up and down the page. |
| `grove` | The route laid on the ground and a tree at each hard turn: far ones pale, near ones black. |
| `plum` | An old plum branch: heavy at the start, thin at the end, in flower only at the hardest turns. |
| `bamboo` | Only the straights, each a jointed cane, with leaves where one gives way to the next. |
| `reeds` | Reeds growing along the route, every blade leaning the way the walk was going. |
| `leaf-fall` | The route as a bare branch in wind, its leaves torn off the turns and carried one way. |
| `flock` | The route as birds: wings open on the straights, folded where it turns. |
| `rain` | Slanting rain that stops where it meets the route; the ground beneath stays dry. |
| `falls` | Water spilling from every level stretch, and nothing at all from the steep ones. |
| `snow-load` | Black branches at dusk carrying snow, which only settles where the route runs level. |
| `paddies` | The ground a route closes off, flooded like fields: the smallest plots hold the darkest water. |
| `ranges` | The route folded into mountains: its last stretch far and flat, its first near and dark. |
| `long-shadow` | The hour before seven: the route stands up and throws one long shadow across the page. |
| `lamps` | Running before dawn: the way exists only under the lamps, one at each hard turn. |
| `star-trail` | The route as stars in a long exposure, all turning about the place it started. |
| `ripples` | The route as light on black water, broken into level strokes that widen towards you. |
| `far-shore` | The route seen edge-on as a far shore, under a great deal of sky, with its echo in the water. |
| `overprint` | Two inks, out and back, each printed as the ground it encloses; a third colour where they meet. |
| `gouge` | A woodblock: the route is what the knife went around, clear beside it and rough further off. |
| `blotted` | The sheet folded while still wet: the route on one side, a patchy memory of it on the other. |
| `resist` | The route drawn in wax, unseen until a few wide strokes of colour pass over it. |
| `counterchange` | Half the page is ink: the route runs in black, meets the dark, and carries on in white. |
| `torn` | The route's whole shape torn from one sheet of coloured paper, its white fibre showing. |
| `crooks` | No line at all: only the ground held in the crook of each bend, cut off by the short way across. |
| `lone-mark` | The whole route written small, once, in a very large field. |

Make wrapper: `make render-sketches [STYLES=letter,rain]` (the working set in `gpx/`) writes to `images-sketches/`.

---

## `scripts/time-art.py`

Timestamp styles. Same directory contract as `ground-art.py`, separate registry.

```bash
uv run python scripts/time-art.py <gpx_dir> <images_dir> [--styles ma,score]
```

| Style | What it draws |
|---|---|
| `ma` | Stops longer than 20 s as ink pools sized by dwell; the moving line a hair. |
| `score` | Local solar clock time across, compass heading (8 lines) as pitch; quarter-hour bar lines. |
| `kintsugi` | Gold seams on signal gaps only; the rest of the track in ink. |
| `chladni` | Square-plate nodal lines from the two strongest periods (30 s – 20 min) in the run's speed. |
| `study` | The slowest stretch finished in ink; the rest a few searching lines that stop early. |
| `canal` | The route above still water. An even pace keeps its echo whole; stops and surges break it. |

- A stop is a run of segments under 0.4 m/s and 40 m. A signal gap is a segment of ≥ 90 s and ≥ 80 m whose chord speed is under half or over 1.6× the pace of the segments around it.
- Tracks without `<time>` are skipped. Output: `<style>-<track>.png`.

Make wrapper: `make render-time` (the working set in `gpx/`) writes to `images-time/`.

---

## `scripts/series.py`

Find walks that repeat in one city of the personal parquet, and write a chosen set as GPX.

```bash
uv run python scripts/series.py report <parquet_dir> --city "Ho Chi Minh City"
uv run python scripts/series.py select <parquet_dir> --city "Ho Chi Minh City" --clusters 1,3,4 <destination>
```

- Only timed tracks are used. Two recordings of one walk (start within 30 min, shared ground) keep the denser one.
- Clusters group walks by shared 30 m cells; `report` ranks them by size, and `select` takes those ranks or `all`.

Make wrappers: `make series-report CITY=…`, `make series CITY=… CLUSTERS=1,3,4 SERIES=hcmc` (selects into `series/<SERIES>/`, then renders), `make city` (every walk in `CITY` into `series/<SERIES>-city/`, rendered as `remembered-city` and `year-lines`).

---

## `scripts/series-art.py`

Many walks onto one sheet. Separate registry; styles take every timed walk in the directory, oldest first.

```bash
uv run python scripts/series-art.py <gpx_dir> <images_dir> [--styles palimpsest]
```

| Style | What it draws |
|---|---|
| `palimpsest` | Repetition sets pressure, recency sets wetness; streets walked once fray. |
| `desordres` | One cell per walk, same frame, oldest first; how far a day strayed from the others sets pressure. Best on one cluster. |
| `remembered-city` | Walked streets as a 45° transit diagram, centre enlarged; weight is how many walks used a street. Meant for every walk in a city. |
| `year-lines` | The calendar year with the most walked days, one line per day; wobble is that day's speed against the year's median. Meant for every walk in a city. |

Output: `<style>-<dir name>.png`. Make wrapper: `make render-series SERIES_DIR=…` writes to `images-series/`.

---

## `scripts/dtw-select.py`

Select a diverse subset of long tracks from a GPX library.

```bash
uv run python scripts/dtw-select.py <gpx_directory> <num_files> <destination_directory>
```

**Pipeline**

1. Parse all GPX files (or every city parquet under the tree).
2. Filter tracks shorter than 10 km.
3. Downsample + normalize trajectories.
4. If the source is parquet, take one qualifying track from each file, then fill with FastDTW.
5. FastDTW also stays away from any GPX already in the destination directory.
6. Replace the destination GPX set with the winners.

Make wrapper: `make dtwselect SOURCE_DIR=... NUMBER_OF_GPX=20`.

---

## `scripts/sample-tracks.py`

Personal ingest: sample from the private parquet tree, written as GPX. Drops tracks shorter than 10 km, then takes at least one track from each city file before filling remaining slots.

```bash
uv run python scripts/sample-tracks.py <parquet_dir> <num_files> <destination_directory>
```

Make wrapper: `make random-parquet` (default 100).

---

## `scripts/plot-gpx.py`

Quick visual sanity check of the working set.

```bash
uv run python scripts/plot-gpx.py <gpx_directory>
```

- Builds a grid of valid tracks.
- Skips degenerate or blank tracks.
- Opens an interactive matplotlib window.

Make wrapper: `make plot`.

---

## `scripts/utils.py`

Shared helpers:

- `get_files(input_dir)` — enumerate GPX files as `(name, path)` pairs.
- `get_df(filepath)` — parse track points into a pandas DataFrame (`time`, `lat`, `lon`, `elevation`).
- `get_lon_lat(filepath)` — lon/lat lists from a GPX file.
- `path_length_km(lons, lats)` — haversine length. Tracks shorter than `MIN_TRACK_LENGTH_KM` (10) are not used for art.

---

## `scripts/parquet_tracks.py`

Helpers for the personal parquet ingest lane (`load_tracks`, `sample_tracks`, `write_tracks`). `sample_tracks` enforces the 10 km floor and covers every city file. Not used by the public GPX path.

---

## `scripts/render.py`

One track, one style, reproducible. Generic entry point for pipelines that drive gpx-art from outside.

```bash
uv run python scripts/render.py --seed 7 --params params.json --out out/ --inputs track.gpx [--size preview|full]
uv run python scripts/render.py --list-styles
```

- `params.json` is `{"style": "<name>"}`; any style from `gpx-art.py`, `sketch-art.py`, `ground-art.py` or `time-art.py`.
- Seeds `random` and `numpy.random`, so the same seed, params and track give the same PNG.
- Writes `<out>/render.png`. `preview` is ~1024 px on the long side; `full` is 300 dpi.
- Exits 3 without writing a PNG when the style has nothing to draw, such as `breath` or `stone` on a flat track.
- `--list-styles` prints `[{name, input, description}]` as JSON.
- Installed as a package (`pip install git+…`), the same CLI is `gpx-art-render` or `python -m gpx_art.render`.

---

## `scripts/gallery.py`

Draws one track as a plain line and in every kept lon/lat style, with one fixed seed. `make gallery` runs it on `samples/vmm-100-mile.gpx`.

```bash
uv run python scripts/gallery.py track.gpx out/
```

After adding or cutting a lon/lat style, run `make gallery`, delete the image of a cut style and update the README grid; `tests/test_gallery.py` fails until they match.
