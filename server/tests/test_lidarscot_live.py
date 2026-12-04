"""Live (network) check of a covered Scottish LiDAR road profile. Skipped unless BNE_LIVE_LIDAR=1.

    cd server && BNE_LIVE_LIDAR=1 python -m unittest tests.test_lidarscot_live -v

Point 56.18, -3.93 is in phase 4's NN80SW 5 km tile (DTM and DSM). It is not a unit test: it fetches
a few COG ranges from the public bucket and keeps them in a temporary cache.
"""
import os
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import lidarscot  # noqa: E402
import netfetch  # noqa: E402

LIVE = os.environ.get("BNE_LIVE_LIDAR") == "1"


@unittest.skipUnless(LIVE, "set BNE_LIVE_LIDAR=1 for the live bucket test")
class LiveRoadProfileTest(unittest.TestCase):
    def test_covered_road_profile_dtm_and_dsm(self):
        with tempfile.TemporaryDirectory() as cache:
            f = netfetch.Fetcher(stats_dir=os.path.join(cache, "netstats"), offline=False)
            ls = lidarscot.LidarScot(cache, f)
            # a short road segment around 56.18, -3.93 (NN80SW, phase 4: 280-285 km E, 700-705 km N)
            lat = np.array([56.1800, 56.1801, 56.1802, 56.1803, 56.1804])
            lon = np.array([-3.9300, -3.9301, -3.9302, -3.9303, -3.9304])
            got = ls.road_profile(lat, lon, "dtm")
            self.assertIsNotNone(got, "no Scottish LiDAR covers the road segment")
            h, ok = got
            self.assertTrue(ok.all(), "part of the road segment has no DTM")
            self.assertTrue(np.isfinite(h).all())
            self.assertGreater(float(h.max() - h.min()), 0.0)
            sd = ls.road_profile(lat, lon, "dsm")
            self.assertIsNotNone(sd)
            self.assertTrue(sd[1].all())
            self.assertGreater(float(np.nanmin(sd[0] - h)), -5.0)   # DSM is the surface, not below the ground
            print("road DTM:", [round(float(v), 2) for v in h],
                  "DSM:", [round(float(v), 2) for v in sd[0]])


if __name__ == "__main__":
    unittest.main()
