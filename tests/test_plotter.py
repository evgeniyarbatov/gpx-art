import tempfile
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import numpy as np
from _module_loader import load_script_module
from defusedxml import ElementTree as ET

plotter = load_script_module("plotter.py", "plotter_script")


def route(day: int) -> str:
    points = "".join(
        f'<trkpt lat="{45 + abs(i - 10) / 1000}" lon="{7 + i / 500}">'
        f"<ele>{1000 + min(i, 20 - i) * 30}</ele>"
        f"<time>2025-01-{day:02}T09:{i:02}:00Z</time></trkpt>"
        for i in range(21)
    )
    return f'<gpx version="1.1" creator="test"><trk><trkseg>{points}</trkseg></trk></gpx>'


class TestPlotter(unittest.TestCase):
    def test_cli_only_writes_svg(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "test.gpx"
            source.write_text(route(1))
            out = source.with_suffix(".svg")
            with patch("sys.argv", ["plotter.py", "terrace", str(source), str(out)]):
                plotter.main()
            self.assertTrue(out.exists())
            for style, target in (("terrace", source), ("palimpsest", out)):
                with (
                    patch("sys.argv", ["plotter.py", style, str(source), str(target)]),
                    redirect_stderr(StringIO()),
                    self.assertRaises(SystemExit) as exc,
                ):
                    plotter.main()
                self.assertEqual(exc.exception.code, 2)
            self.assertEqual(source.read_text(), route(1))

    def test_all_styles_emit_only_pen_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)
            track = source / "day1.gpx"
            track.write_text(route(1))
            (source / "day2.gpx").write_text(route(2))
            for style in ("terrace", "stone", "palimpsest"):
                with self.subTest(style=style):
                    lines = list(
                        plotter.strokes(style, source if style == "palimpsest" else track)
                    )
                    self.assertTrue(any(count == 1 for _, count in lines))
                    self.assertTrue(any(count > 1 for _, count in lines))
                    out = source / "draw" / f"{style}.svg"
                    plotter.export(lines, out)
                    root = ET.parse(out).getroot()
                    self.assertEqual(root.get("width"), "200mm")
                    self.assertEqual(root.get("viewBox"), "0 0 200 200")
                    self.assertEqual(len(root), sum(count for _, count in lines))
                    for path in root:
                        self.assertEqual(path.tag, "{http://www.w3.org/2000/svg}path")
                        self.assertEqual(path.get("fill"), "none")
                        points = path.attrib["d"][1:].split(" L")
                        self.assertGreater(len(points), 1)
                        for pt in points:
                            self.assertTrue(all(0 <= float(v) <= 200 for v in pt.split(",")))

    def test_passes_retrace_without_connecting_across_gaps(self) -> None:
        first = np.array([[0.0, 0.0], [1.0, 1.0]])
        second = first + 10
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "passes.svg"
            plotter.export([(first, 2), (second, 1)], out)
            paths = [p.attrib["d"] for p in ET.parse(out).getroot()]
            self.assertEqual(
                paths,
                [
                    "M0.000,0.000 L1.000,1.000",
                    "M1.000,1.000 L0.000,0.000",
                    "M10.000,10.000 L11.000,11.000",
                ],
            )

    def test_rejects_empty_or_invalid_geometry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "invalid.svg"
            with self.assertRaisesRegex(ValueError, "timed"):
                plotter.export(plotter.strokes("palimpsest", Path(tmp)), out)
            with self.assertRaisesRegex(ValueError, "no drawable"):
                plotter.export([(np.zeros((2, 2)), 1)], out)
            with self.assertRaisesRegex(ValueError, "non-finite"):
                plotter.export([(np.full((2, 2), np.nan), 1)], out)
            self.assertFalse(out.exists())
