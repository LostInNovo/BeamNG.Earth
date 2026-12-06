"""The Scottish LiDAR's speedups: coarse-grid projection, finished tiles kept on disk, files skipped. No network."""
import os
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import hrdem  # noqa: E402
import lidarscot  # noqa: E402
import scotproj  # noqa: E402


class ProjectTest(unittest.TestCase):
    def test_coarse_grid_matches_every_pixel(self):
        for z, x, y in ((15, 15945, 10194), (16, 31897, 20382)):
            lat, lon = hrdem.tile_lat_lon(z, x, y, 512)
            e, n = scotproj.grid(lat, lon)
            e2, n2 = lidarscot.project(lat, lon)
            self.assertLess(float(np.abs(e - e2).max()), 0.005)
            self.assertLess(float(np.abs(n - n2).max()), 0.005)


class KeptTileTest(unittest.TestCase):
    def make(self, d, answer):
        ls = lidarscot.LidarScot(d, object())
        calls = []

        def sample(lat, lon, product="dtm", files=None):
            calls.append(1)
            return answer(lat.shape)
        ls.sample = sample
        return ls, calls

    def test_a_tile_is_built_once_and_read_back_the_same(self):
        def answer(shape):
            h = np.linspace(-3.0, 900.0, shape[0] * shape[1], dtype=np.float32).reshape(shape)
            ok = np.ones(shape, bool)
            ok[:7] = False
            return h, ok
        with tempfile.TemporaryDirectory() as d:
            ls, calls = self.make(d, answer)
            self.assertFalse(ls.has_tile(15, 15945, 10194))
            h1, ok1 = ls.tile(15, 15945, 10194)
            other, calls2 = self.make(d, answer)       # (another server process, the same cache)
            self.assertTrue(other.has_tile(15, 15945, 10194))
            h2, ok2 = other.tile(15, 15945, 10194)
            self.assertEqual((len(calls), len(calls2)), (1, 0))
            np.testing.assert_array_equal(h1, h2)
            np.testing.assert_array_equal(ok1, ok2)
            self.assertLess(float(np.abs(h1 - answer(h1.shape)[0])[ok1].max()), 0.0051)

    def test_an_empty_tile_is_remembered(self):
        with tempfile.TemporaryDirectory() as d:
            ls, calls = self.make(d, lambda shape: None)
            self.assertIsNone(ls.tile(15, 15945, 10194))
            self.assertIsNone(ls.tile(15, 15945, 10194))
            self.assertEqual(len(calls), 1)


class SkipFilesTest(unittest.TestCase):
    def test_a_file_away_from_the_points_is_not_opened(self):
        ls = lidarscot.LidarScot(None, object())
        e, n = scotproj.grid(56.08, -4.79)
        e, n = float(e), float(n)
        far = ("far.tif", "dtm", "phase-3", 0.5, 2012, "OGL", e + 5000, n, 1000)
        near = ("near.tif", "dtm", "phase-3", 1.0, 2012, "OGL", e - 500, n - 500, 1000)
        ls._candidates = lambda *a: [far, near]
        opened = []
        ls._cog = lambda entry: opened.append(entry[0])
        self.assertIsNone(ls.sample(56.08, -4.79))
        self.assertEqual(opened, ["near.tif"])


if __name__ == "__main__":
    unittest.main()
