"""Scotland's roadz source: map road parts at DTM/DSM heights, and observed() using it. No network."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import geodesy  # noqa: E402
import mapcells  # noqa: E402
import mapgeom  # noqa: E402
import roadz  # noqa: E402

FRAME = geodesy.EnuFrame(56.18, -3.93, 0.0)


class FakeScot:
    def sample(self, lat, lon, product="dtm", files=None):
        h = np.arange(len(lat), dtype=np.float64) + (50.0 if product == "dsm" else 100.0)
        return h, np.ones(h.shape, bool)


def features():
    lonlat = np.array([[-3.931, 56.180], [-3.930, 56.180], [-3.929, 56.180]])
    return mapgeom.Features("roads", np.array(["r1"]), np.array([1], np.uint8),
                            np.array([0, 1]), np.array([0, 1]), np.array([0, 3]), lonlat,
                            attrs={"name": np.array(["Test road"])})


class FakeMD:
    def cell(self, key, layers=None, kind=None):
        class C:
            layers = {"roads": features()}
        return C()


class FakeDem:
    z = 100.0

    def sample(self, la, lo, zoom):
        return np.full(np.shape(la), self.z, np.float64)


class FakeMDem:
    dem = FakeDem()


class ScotSourceTest(unittest.TestCase):
    def test_scot_lines_from_map_and_dtm(self):
        rz = roadz.RoadZ(None, object(), FakeMD())
        rz.scot = FakeScot()
        ln = rz._scot(mapcells.CellKey(14, 7990, 4980))
        self.assertEqual(len(ln), 1)
        self.assertEqual(int(ln.level[0]), 0)
        np.testing.assert_allclose(ln.z, [100.0, 101.0, 102.0])
        self.assertEqual(ln.name[0], "Test road")

    def test_observed_uses_scot(self):
        old = roadz.sources_at
        roadz.sources_at = lambda lat, lon, lidar=None: ["scot"]
        try:
            ln = roadz.Lines.build([(np.array([[-3.940, 56.180], [-3.920, 56.180]]),
                                     np.array([120.0, 125.0]), 0, "", "Test road")], corrected=True)
            rz = roadz.RoadZ(None, object(), FakeMDem())
            rz.enabled = True
            rz.scot = FakeScot()
            rz.lines = lambda s, key: ln if s == "scot" else roadz.Lines.build([])
            xy = np.c_[np.linspace(-1000.0, 1000.0, 21), np.zeros(21)]
            z = rz.observed(FRAME, xy, 4.0, 0, "Test road")
            self.assertIsNotNone(z)
            # the line's 120..125 m is fitted along the 2 km part; every station has a height
            self.assertTrue(np.isfinite(z).any())
            self.assertGreaterEqual(float(np.nanmax(z)), 119.0)
        finally:
            roadz.sources_at = old

    def test_scot_at_bounds(self):
        rz = roadz.RoadZ(None, object(), FakeMDem())
        rz.scot = FakeScot()
        self.assertTrue(rz.scot_at(mapcells.CellKey(14, 7990, 4980)))
        self.assertFalse(rz.scot_at(mapcells.CellKey(14, 4683, 6266)))     # Baltimore


if __name__ == "__main__":
    unittest.main()
