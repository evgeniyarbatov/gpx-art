# GPX Art

[![tests](https://github.com/evgeniyarbatov/gpx-art/actions/workflows/tests.yml/badge.svg)](https://github.com/evgeniyarbatov/gpx-art/actions/workflows/tests.yml)

Generate artistic images from GPX tracks.

This project takes a set of GPX files, renders each route in multiple visual styles, and saves PNG outputs.

## One route, eleven readings

The Vietnam Mountain Marathon 100-mile course: first as the GPS line, then in each of the eleven main styles.

<table>
<tr>
<td width="33%" align="center" valign="top"><a href="docs/gallery/track.png"><img src="docs/gallery/track.png" alt="The plain GPS line of the route" width="100%"></a><br><sub><b>plain track</b><br>the GPS line, before any style</sub></td>
<td width="33%" align="center" valign="top"><a href="docs/gallery/stitch.png"><img src="docs/gallery/stitch.png" alt="The same route in the stitch style: dashes, like thread" width="100%"></a><br><sub><b>stitch</b><br>dashes, like thread</sub></td>
<td width="33%" align="center" valign="top"><a href="docs/gallery/shodo.png"><img src="docs/gallery/shodo.png" alt="The same route in the shodo style: brush pressure at the turns" width="100%"></a><br><sub><b>shodo</b><br>brush pressure at the turns</sub></td>
</tr>
<tr>
<td width="33%" align="center" valign="top"><a href="docs/gallery/simplify.png"><img src="docs/gallery/simplify.png" alt="The same route in the simplify style: ever-simpler outlines, stacked" width="100%"></a><br><sub><b>simplify</b><br>ever-simpler outlines, stacked</sub></td>
<td width="33%" align="center" valign="top"><a href="docs/gallery/sumi-wet.png"><img src="docs/gallery/sumi-wet.png" alt="The same route in the sumi-wet style: wet ink pooling along a broken line" width="100%"></a><br><sub><b>sumi-wet</b><br>wet ink pooling along a broken line</sub></td>
<td width="33%" align="center" valign="top"><a href="docs/gallery/suminagashi.png"><img src="docs/gallery/suminagashi.png" alt="The same route in the suminagashi style: marbled ink, combed by the route" width="100%"></a><br><sub><b>suminagashi</b><br>marbled ink, combed by the route</sub></td>
</tr>
<tr>
<td width="33%" align="center" valign="top"><a href="docs/gallery/painting.png"><img src="docs/gallery/painting.png" alt="The same route in the painting style: blots of ink wash" width="100%"></a><br><sub><b>painting</b><br>blots of ink wash</sub></td>
<td width="33%" align="center" valign="top"><a href="docs/gallery/scaffold.png"><img src="docs/gallery/scaffold.png" alt="The same route in the scaffold style: route propped on a ground line" width="100%"></a><br><sub><b>scaffold</b><br>route propped on a ground line</sub></td>
<td width="33%" align="center" valign="top"><a href="docs/gallery/network.png"><img src="docs/gallery/network.png" alt="The same route in the network style: waypoints wired to their neighbours" width="100%"></a><br><sub><b>network</b><br>waypoints wired to their neighbours</sub></td>
</tr>
<tr>
<td width="33%" align="center" valign="top"><a href="docs/gallery/corridor.png"><img src="docs/gallery/corridor.png" alt="The same route in the corridor style: the ground between the paths, filled" width="100%"></a><br><sub><b>corridor</b><br>the ground between the paths, filled</sub></td>
<td width="33%" align="center" valign="top"><a href="docs/gallery/notan-fill.png"><img src="docs/gallery/notan-fill.png" alt="The same route in the notan-fill style: the route as a skyline" width="100%"></a><br><sub><b>notan-fill</b><br>the route as a skyline</sub></td>
<td width="33%" align="center" valign="top"><a href="docs/gallery/tempo-grid.png"><img src="docs/gallery/tempo-grid.png" alt="The same route in the tempo-grid style: the route cut into twelve strokes" width="100%"></a><br><sub><b>tempo-grid</b><br>the route cut into twelve strokes</sub></td>
</tr>
</table>

Every image comes from [the same file](samples/vmm-100-mile.gpx) with one fixed seed; `make gallery` redraws them. For your own track: `make art-file GPX=/path/track.gpx`.

## Why

A GPS track is usually a thin line on a map. Here the route is the mark itself — ink, pressure, silence — so the walk can be seen as a drawing rather than a dataset.

**Purpose:** turn personal tracks into quiet images worth keeping: one path, many readings (calligraphy, wash, silhouette, stone and sand).

**Style:** Japanese ink and calligraphy as a *grammar*, not decoration. Favor a living hand — variable pressure, brush lifts, attack and release, accident — over a uniform polyline. Empty space is part of the composition. Quiet is fine; a dead continuous gray line is not.

Taste criteria and how they map to code: [docs/artistic-direction.md](docs/artistic-direction.md).

## Running

```bash
make setup
```

Output goes to `~/Documents/data/gpx-art/` (`gpx/`, `images/`, `images-ground/`, `images-time/`, `images-sketches/`, `images-series/`), not into the repo. Override with `DATA_ROOT=/other/root` (keeps the `gpx-art` subfolder) or `DATA_DIR=/exact/path`.

There are four ways in, from one track to everything:

| Goal | Command | Writes |
|---|---|---|
| One track, every style | `make art-file GPX=/path/track.gpx [STYLES=shodo,suminagashi]` | `images/` |
| A sample from a GPX folder | `make art SOURCE_DIR=/path/to/gpx NUMBER_OF_GPX=20` | `gpx/`, `images/` |
| Diverse sample, preview first | `make dtwselect SOURCE_DIR=…` → `make plot` → `make render` | `gpx/`, `images/` |
| Everything from the personal parquet | `make pipeline` | every folder |

`make art` picks tracks at random; `make dtwselect` picks tracks that differ in shape. Either way, `make render` re-renders whatever is in `gpx/`.

### Full pipeline

`make pipeline` clones the private track archive (needs GitHub access to it). One run:

1. `art-parquet` — DTW-selects 100 tracks from the parquet into `gpx/` and renders every style to `images/`.
2. `render-ground` — elevation styles on the same tracks into `images-ground/`.
3. `render-time` — timestamp styles on the same tracks into `images-time/`.
4. `series` — the repeated walks of one city (`CLUSTERS`) onto one sheet each, into `images-series/`.
5. `city` — every walk in the city as one `remembered-city` map and one `year-lines` sheet.

Defaults are `CITY="Ho Chi Minh City"`, `CLUSTERS=1,3,4`, `SERIES=hcmc`, `NUMBER_OF_GPX=100`. Each step also runs on its own:

```bash
make pipeline CITY="Hà Nội" SERIES=hanoi NUMBER_OF_GPX=40
make art-parquet                                # step 1 only
make series-report                              # rank the city's repeated-walk clusters
make series CLUSTERS=1 SERIES=hcmc-c1           # one cluster; best for desordres
make city                                       # step 5 only
```

### Elevation

Three styles read the elevation already stored in the GPX. They need an `<ele>` stream. A track without one is skipped.

```bash
make ground-file GPX=/absolute/path/to/track.gpx [STYLES=breath,stone]
make render-ground                              # whatever is in gpx/
```

| Style | What it draws |
|---|---|
| `breath` | Distance across, elevation up. The brush presses on the climbs and the ink drains down. Skips runs under 40 m of relief. |
| `terrace` | The map cut into shelves keyed to elevation. |
| `stone` | The route lifted off its own shadow, as high as the hill was. Skips runs under 40 m of relief. |
| `rubbing` | Paper laid over the ground and rubbed: climbs catch dark, the flat stays a bare groove. |

### Time

Four styles read the timestamps in the GPX. A track without `<time>` is skipped.

```bash
make render-time                                # whatever is in gpx/
```

| Style | What it draws |
|---|---|
| `ma` | Each stop a pool sized by how long you stood; the moving line a hair. |
| `score` | Clock time across, compass heading as pitch; each straight is a held note, rests are paper. |
| `kintsugi` | Gold only where the signal dropped while you kept moving. Most tracks have none. |
| `chladni` | The run's two strongest rhythms drive a square plate; sand settles on the still lines. |
| `study` | The slowest stretch finished in ink; the rest a few searching lines that stop early. |
| `canal` | The route above still water. An even pace keeps its echo whole; stops and surges break it. |

### Sketches

Thirty-eight newer styles waiting to be kept or cut, listed in [docs/scripts.md](docs/scripts.md#scriptssketch-artpy). They read only the route, so any GPX works.

```bash
make render-sketches [STYLES=letter,rain]       # whatever is in gpx/
```

### Series

Many walks of the same ground on one sheet. Input is a folder of timed GPX: `make series` and `make city` write one, or point at your own with `make render-series SERIES_DIR=/path [STYLES=palimpsest]`.

| Style | What it draws |
|---|---|
| `palimpsest` | Repetition sets pressure, recency sets wetness. |
| `desordres` | One cell per day in the same frame; only the drift from the other days is inked. |
| `remembered-city` | Every walked street as a 45° transit diagram; weight is how often. |
| `year-lines` | One faint line per walked day of the busiest year, wobbling with that day's pace. |

All Make targets and variables: [docs/usage.md](docs/usage.md).

## Documentation

| Doc | Contents |
|---|---|
| [docs/architecture.md](docs/architecture.md) | End-to-end flow, style system, layout |
| [docs/artistic-direction.md](docs/artistic-direction.md) | Taste, what works / fails, style grammar and families |
| [docs/scripts.md](docs/scripts.md) | How each script works, CLI flags, style list |
| [docs/usage.md](docs/usage.md) | Setup, dependencies, Make targets |

## License

See [LICENSE.md](LICENSE.md).
