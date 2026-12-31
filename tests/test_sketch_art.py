import tempfile
import unittest
from functools import partial
from pathlib import Path
from unittest.mock import patch

import matplotlib.pyplot as plt
import numpy as np
from _module_loader import load_script_module

sketch = load_script_module("sketch-art.py", "sketch_art_script")

SMALL = (480, 360)
T = np.linspace(0, 1, 160)
LOOP = (106.7 + 0.02 * np.sin(5 * T) + 0.004 * np.sin(31 * T), 10.8 + 0.015 * np.sin(8 * T))
STRAIGHT = (106.7 + 0.02 * T, 10.8 + 0 * T)
TWO_POINTS = (np.array([106.70, 106.72]), np.array([10.80, 10.81]))


class TestSketches(unittest.TestCase):
    def setUp(self) -> None:
        small = {"PAGE": SMALL, "WIDTH": SMALL[0], "HEIGHT": SMALL[1]}
        small["Sheet"] = partial(sketch.Sheet, size=SMALL)
        change = patch.multiple(sketch, **small)
        change.start()
        self.addCleanup(change.stop)
        self.addCleanup(plt.close, "all")

    def test_every_sketch_marks_the_page_for_any_shape_of_track(self) -> None:
        for name, draw in sketch.STYLES.items():
            for shape, track in (("loop", LOOP), ("straight", STRAIGHT), ("short", TWO_POINTS)):
                with self.subTest(style=name, track=shape):
                    fig, bg = draw(*track)
                    page = fig.axes[0].images[0].get_array()
                    self.assertTrue(np.isfinite(page).all())
                    self.assertRegex(bg, "^#[0-9a-f]{6}$")
                    if shape == "loop":
                        self.assertGreater(float(np.ptp(page)), 0.2)
                    plt.close(fig)

    def test_main_writes_the_chosen_sketches_and_skips_an_empty_track(self) -> None:
        points = "".join(f'<trkpt lat="{y}" lon="{x}"/>' for x, y in zip(*LOOP, strict=True))
        with tempfile.TemporaryDirectory() as tmp:
            for name, body in (("run", points), ("empty", "")):
                (Path(tmp) / f"{name}.gpx").write_text(
                    '<gpx version="1.1" creator="t" xmlns="http://www.topografix.com/GPX/1/1">'
                    f"<trk><trkseg>{body}</trkseg></trk></gpx>"
                )
            sketch.main(tmp, f"{tmp}/out", ["letter", "taiko"])
            made = {p.name for p in Path(tmp, "out").iterdir()}
        self.assertEqual(made, {"letter-run.png", "taiko-run.png"})


class TestRoute(unittest.TestCase):
    def test_bones_keep_the_corner_and_drop_the_straights(self) -> None:
        path = np.array([[0, 0], [5, 0.1], [10, 0], [10, 5], [10, 10]], dtype=float)
        self.assertEqual(sketch.bones(path, 1.0), [0, 2, 4])

    def test_corners_stay_apart(self) -> None:
        path = np.column_stack([np.arange(100.0), np.zeros(100)])
        chosen = sketch.corners(path, np.linspace(0, 1, 100), 5, 30)
        self.assertEqual(chosen, [99, 69, 39, 9])


if __name__ == "__main__":
    unittest.main()
