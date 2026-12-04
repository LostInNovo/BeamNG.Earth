"""Live covered-route test: roadz builds Scotland's `scot` lines from the DTM and observed() uses them.
Skipped unless BNE_LIVE_LIDAR=1 (it fetches a few COG ranges from the public bucket)."""
import os
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import geodesy  # noqa: E402
import lidarscot  # noqa: E402
import mapcells  # noqa: E402
import mapgeom  # noqa: E402
import netfetch  # noqa: E402
import roadz  # noqa: E402

LIVE = os.environ.get("BNE_LIVE_LIDAR") == "1"
FRAME = geodesy.EnuFrame(56.18, -3.93, 0.0)


def features():
    # a straight 2 km line east-west through 56.18, -3.93; lon/lat order as the map's
    lon = np.linspace(-3.945, -3.915, 9)
    lat = np.full(len(lon), 56.180)
    lonlat = np.c_[lon, lat]
    return mapgeom.Features("roads", np.array(["r1"]), np.array([1], np.uint8),
                            np.array([0, 1]), np.array([0, 1]), np.array([0, len(lon)]), lonlat,
                            attrs={"name": np.array(["Live test road"])})


class FakeMD:
    def cell(self, key, layers=None, kind=None):
        class C:
            layers = {"roads": features()}
        return C()


@unittest.skipUnless(LIVE, "set BNE_LIVE_LIDAR=1 for the live bucket test")
class LiveScotRoadzTest(unittest.TestCase):
    def test_scot_lines_and_observed_heights(self):
        old = roadz.sources_at
        roadz.sources_at = lambda lat, lon, lidar=None: ["scot"]
        try:
            with tempfile.TemporaryDirectory() as cache:
                f = netfetch.Fetcher(stats_dir=os.path.join(cache, "netstats"), offline=False)
                ls = lidarscot.LidarScot(cache, f)
                rz = roadz.RoadZ(None, f, FakeMD())
                rz.enabled = True
                rz.scot = ls
                rz._lidar_skipped = lambda keys, src: False
                key = mapcells.CellKey(14, 7990, 4980)
                ln = rz._scot(key)
                self.assertGreaterEqual(len(ln), 1, "no road line measured")
                self.assertEqual(int(ln.level[0]), 0)
                self.assertTrue(np.isfinite(ln.z).any())
                xy = np.c_[np.linspace(-1000.0, 1000.0, 21), np.zeros(21)]
                z = rz.observed(FRAME, xy, 4.0, 0, "Live test road")
                self.assertIsNotNone(z)
                ok = np.isfinite(z)
                self.assertTrue(ok.any(), "observed() had no measured road heights")
                # the DTM there is ~178-181 m; the profile must be on it, not the coarse global model
                self.assertGreater(float(np.nanmedian(z[ok])), 150.0)
                self.assertLess(float(np.nanmedian(z[ok])), 220.0)
                print("observed road heights:", [round(float(v), 2) for v in z[ok][:10]])
        finally:
            roadz.sources_at = old


if __name__ == "__main__":
    unittest.main()
