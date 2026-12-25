import unittest

import numpy as np
from _module_loader import load_script_module

ink = load_script_module("ink.py", "ink_script")
time_art = load_script_module("time-art.py", "time_art_ink")
ground = load_script_module("ground-art.py", "ground_art_ink")


class TestInk(unittest.TestCase):
    def test_fit_keeps_proportion_and_flips_north_up(self) -> None:
        page = ink.fit(np.array([0.0, 2.0]), np.array([0.0, 1.0]))
        width, height = np.ptp(page, axis=0)
        self.assertAlmostEqual(width / height, 2.0)
        self.assertGreater(page[0, 1], page[1, 1])

    def test_a_dry_brush_leaves_more_paper_than_a_full_one(self) -> None:
        path, _ = ink.brush_path(np.array([[300.0, 700.0], [1500.0, 700.0]]))
        covered = []
        for load in (1.0, 0.4):
            sheet = ink.Sheet(1)
            sheet.stroke(path, 14.0, load)
            covered.append(sheet.tone[690:710, 400:1400].mean())
        self.assertGreater(covered[0], 0.9)
        self.assertLess(covered[1], 0.7)

    def test_a_pool_stays_near_where_it_fell(self) -> None:
        sheet = ink.Sheet(1)
        sheet.pool(900, 700, 40, 0.5)
        sheet.bleed()
        self.assertGreater(sheet.tone[700, 900], 0.2)
        self.assertEqual(sheet.tone[:500].max(), 0.0)


class TestInkStyles(unittest.TestCase):
    def test_slowest_stretch_finds_the_dip(self) -> None:
        speed = np.full(100, 3.0)
        speed[40:60] = 1.0
        self.assertEqual(time_art.slowest_stretch(speed, 0.2), (40, 60))

    def test_unsteadiness_is_zero_at_an_even_pace_and_full_at_a_stop(self) -> None:
        t = np.arange(40) * 30.0
        lat = np.concatenate([np.arange(20), np.full(5, 19), np.arange(20, 35)]) * 0.0009
        track = time_art.Track(np.zeros(40), lat, t, time_art.pd.Timestamp("2026-01-01", tz="UTC"))
        swing = time_art.unsteadiness(track)
        self.assertAlmostEqual(float(swing[5]), 0.0, places=3)
        self.assertEqual(float(swing[22]), 1.0)

    def test_climb_catch_ignores_descents(self) -> None:
        n = 200
        elev = np.concatenate([np.linspace(0, 300, n // 2), np.linspace(300, 0, n // 2)])
        track = ground.Track(np.zeros(n), np.linspace(0, 0.05, n), elev, np.linspace(0, 6000, n))
        catch = ground.climb_catch(track)
        self.assertGreater(float(catch[40]), 0.8)
        self.assertEqual(float(catch[150]), 0.0)


if __name__ == "__main__":
    unittest.main()
