"""Scotland's LiDAR reader: grid boxes, projection, coverage, dataset preference and canopy (no network)."""
import gzip
import json
import math
import os
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import lidarscot  # noqa: E402
import scotgrid  # noqa: E402
import scotproj  # noqa: E402


class GridTest(unittest.TestCase):
    def test_grid_boxes(self):
        self.assertEqual(scotgrid.grid_box("NN80SW"), (280000, 700000, 5000))
        self.assertEqual(scotgrid.grid_box("NG2004"), (120000, 804000, 1000))
        self.assertEqual(scotgrid.grid_box("NT2573"), (325000, 673000, 1000))
        self.assertEqual(scotgrid.grid_box("NO10NE"), (315000, 705000, 5000))
        self.assertIsNone(scotgrid.grid_box("not-a-grid"))


class ProjectionTest(unittest.TestCase):
    def test_known_points_against_proj(self):
        # (WGS84 lat, lon) -> EPSG:27700 from PROJ 9; the OSGB36 Helmert + National Grid series.
        for lat, lon, e, n in ((51.4779, -0.0015, 538882.9, 177331.4),
                               (55.9533, -3.1883, 325897.2, 674001.2),
                               (56.7969, -5.0036, 216671.8, 771287.3),
                               (57.4778, -4.2247, 266700.2, 845245.4),
                               (56.42418, -4.83572, 225205.5, 729381.9)):
            ge, gn = scotproj.grid(lat, lon)
            self.assertAlmostEqual(float(ge), e, delta=1.0)
            self.assertAlmostEqual(float(gn), n, delta=1.0)


def _xy(lat, lon, z=15):
    n = 1 << z
    return int((lon + 180.0) / 360.0 * n), int((1 - math.log(math.tan(math.radians(lat))
                                                              + 1 / math.cos(math.radians(lat))) / math.pi) / 2 * n)


class ReaderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.index = os.path.join(self.tmp.name, "index.json.gz")
        entries = [
            ["lidar/fine/dtm.tif", "dtm", "national", 0.5, 2026, "OGL", 225000, 729000, 10000],
            ["lidar/coarse/dtm.tif", "dtm", "phase-1", 1.0, 2012, "OGL", 225000, 729000, 10000],
            ["lidar/fine/dsm.tif", "dsm", "national", 0.5, 2026, "OGL", 225000, 729000, 10000],
        ]
        with gzip.open(self.index, "wt", encoding="utf-8") as f:
            json.dump({"entries": entries}, f)
        self.ls = lidarscot.LidarScot(self.tmp.name, None, index_path=self.index)

    def test_covers_scotland_only(self):
        x, y = _xy(56.18, -3.93)
        self.assertTrue(self.ls.covers(15, x, y))
        self.assertFalse(self.ls.covers(14, x, y))              # near terrain only
        lx, ly = _xy(51.50, -0.12)                              # London
        self.assertFalse(self.ls.covers(15, lx, ly))
        vx, vy = _xy(49.28, -123.12)                            # Vancouver
        self.assertFalse(self.ls.covers(15, vx, vy))

    def test_lower_resolution_wins_and_gaps_fill(self):
        class Fake:
            def __init__(self, value):
                self.value = value

            def pixel_of(self, e, n):
                return np.zeros(len(e)), np.zeros(len(e))

            def sample_bilinear(self, col, row):
                return (np.full(col.shape, self.value, np.float32), np.ones(col.shape, bool))

        self.ls._cog = lambda entry: Fake(10.0 if entry[3] == 0.5 else 20.0)
        h, ok = self.ls.sample(56.42418, -4.83572)
        self.assertTrue(ok.all())
        self.assertAlmostEqual(float(h), 10.0)

        # a nodata from the 0.5 m file lets the 1 m file fill the point
        self.ls._cog = lambda entry: Fake(-9999.0 if entry[3] == 0.5 else 20.0)
        h, ok = self.ls.sample(56.42418, -4.83572)
        self.assertTrue(ok.all())
        self.assertAlmostEqual(float(h), 20.0)

    def test_tile_shape(self):
        self.assertTrue(self.ls.covers(15, 16026, 10174))
        self.ls.sample = lambda lat, lon, product="dtm", files=None: (
            np.zeros(np.shape(lat), np.float32), np.ones(np.shape(lat), bool))
        h, ok = self.ls.tile(15, 16026, 10174)
        self.assertEqual(h.shape, (512, 512))
        self.assertEqual(h.dtype, np.float32)
        self.assertEqual(ok.shape, (512, 512))

    def test_canopy_is_dsm_minus_dtm(self):
        def fake_sample(lat, lon, product="dtm", files=None):
            v = 20.0 if product == "dsm" else 5.0
            return np.full(np.shape(lat), v, np.float32), np.ones(np.shape(lat), bool)
        self.ls.sample = fake_sample
        h, ok = self.ls.canopy(56.18, -3.93)
        self.assertTrue(ok.all())
        self.assertAlmostEqual(float(h), 15.0)

    def test_missing_index_is_empty_not_fatal(self):
        ls = lidarscot.LidarScot(self.tmp.name, None, index_path=os.path.join(self.tmp.name, "nope.gz"))
        self.assertEqual(ls._index(), [])
        self.assertIsNone(ls.sample(56.18, -3.93))

    def test_noncommercial_hes_gate(self):
        index = os.path.join(self.tmp.name, "licences.json.gz")
        entries = [["hes/ogl.tif", "dtm", "hes-2017", 0.25, 2017, "OGL", 225000, 729000, 10000],
                   ["hes/nc.tif", "dtm", "hes-2016", 0.25, 2016, "NC", 225000, 729000, 10000]]
        with gzip.open(index, "wt", encoding="utf-8") as f:
            json.dump({"entries": entries}, f)
        ls = lidarscot.LidarScot(self.tmp.name, None, index_path=index)
        old = lidarscot.NC
        try:
            lidarscot.NC = False
            self.assertEqual({e[0] for e in ls._candidates("dtm", 225000, 226000, 729000, 730000)},
                             {"hes/ogl.tif"})
            lidarscot.NC = True
            self.assertEqual({e[0] for e in ls._candidates("dtm", 225000, 226000, 729000, 730000)},
                             {"hes/ogl.tif", "hes/nc.tif"})
        finally:
            lidarscot.NC = old

    def test_shipped_index_has_hes_licences(self):
        idx = lidarscot.LidarScot(self.tmp.name, None)._index()
        datasets = {e[2]: e[5] for e in idx}
        self.assertEqual(datasets.get("hes-2017"), "OGL")
        self.assertEqual(datasets.get("hes-2017sp3"), "OGL")
        self.assertEqual(datasets.get("hes-2016"), "NC")
        self.assertEqual(datasets.get("hes-2010s10"), "NC")


if __name__ == "__main__":
    unittest.main()
