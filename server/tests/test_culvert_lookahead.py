"""Rivers end at a road's edges instead of running over it; the look-ahead asks the endpoint only in an endpoint
session, builds Scotland's LiDAR ahead, and the GPS route's download rolls forward. No network."""
import os
import sys
import unittest
from concurrent.futures import Future
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import dem  # noqa: E402
import earthd  # noqa: E402
import geodesy  # noqa: E402
import riverlines  # noqa: E402


def river(n=9, step=10.0, width=6.4):
    """A river running east along y = 0, a node every step m."""
    xy = np.c_[np.arange(n) * step, np.zeros(n)]
    return xy, xy.copy(), np.linspace(47.0, 46.0, n), np.full(n, width), np.full(n, 1.0), np.zeros(n, bool)


def road(x, half=3.5):
    return riverlines.RoadClearance([(x, -50.0, x, 50.0, half)])


class CulvertTest(unittest.TestCase):
    def wet_segments(self, rc, **kw):
        out = riverlines._culverts(rc, *river(**kw))
        pts, centre, z, width, depth, wet, off = out
        rv = {"ids": ["a"], "kind": "stream", "pts": pts, "centre": centre, "z": z, "width": width, "depth": depth,
              "wet": wet, "into": np.zeros(len(pts), bool), "road": off}
        segs = []
        for r in riverlines._pieces(rv, 40.0, 0.0, 500.0):
            segs += [(a[0], b[0]) for a, b in zip(r.nodes, r.nodes[1:])]
        return segs

    def test_no_water_over_a_road_crossing_between_two_nodes(self):
        segs = self.wet_segments(road(44.0))
        for a, b in segs:                          # the pavement (40.5 .. 47.5) and its margin stay dry
            self.assertTrue(b <= 40.5 + 1e-6 or a >= 47.5 - 1e-6, (a, b))
        left = max(b for a, b in segs if b <= 44.0)
        right = min(a for a, b in segs if a >= 44.0)
        self.assertGreater(left, 35.0)             # ... and the water still comes up to it from both sides
        self.assertLess(right, 53.0)

    def test_a_road_on_a_node(self):
        for a, b in self.wet_segments(road(40.0)):
            self.assertTrue(b <= 36.5 + 1e-6 or a >= 43.5 - 1e-6, (a, b))

    def test_no_road_no_change(self):
        got = riverlines._culverts(road(500.0), *river())
        np.testing.assert_array_equal(got[0], river()[0])
        self.assertFalse(got[6].any())


class LookAheadTest(unittest.TestCase):
    def test_guesses_only_in_an_endpoint_session(self):
        with mock.patch.object(dem.revisit, "endpoint_session", return_value=False):
            self.assertFalse(dem.Dem._guesses_kept())
        with mock.patch.object(dem.revisit, "endpoint_session", return_value=True):
            self.assertTrue(dem.Dem._guesses_kept())
            with mock.patch.object(dem, "STANDIN_DISK", False):
                self.assertFalse(dem.Dem._guesses_kept())

    def test_prefetch_builds_the_lidar_tile_once(self):
        built = []

        class Scot:
            def covers(self, z, x, y):
                return True

            def has_tile(self, z, x, y):
                return (z, x, y) in built

            def tile(self, z, x, y):
                built.append((z, x, y))
                return True
        d = dem.Dem.__new__(dem.Dem)
        d.lidarscot_ahead, d.archives, d._path = Scot(), None, lambda *a: "kept"
        with mock.patch.object(dem.os.path, "exists", return_value=True):
            self.assertEqual(d.prefetch([(16, 1, 2)]), (1, False))
            self.assertEqual(d.prefetch([(16, 1, 2)]), (0, False))


class RouteRollTest(unittest.TestCase):
    def conn(self, car_m):
        frame = geodesy.EnuFrame(56.0, -5.0, 0.0)
        c = earthd.Connection.__new__(earthd.Connection)
        c.s = mock.Mock()
        c.s.anchors = {1: mock.Mock(frame=frame)}
        c.focus = (0.0, car_m)
        c.route_dl_version = 3
        c.route_points = [[56.0 + 0.01 * i, -5.0] for i in range(30)]     # north, ~1.1 km apart
        done = Future()
        done.set_result(None)
        c.route_roll = [56.0, -5.0, done]
        calls = []
        c.route_download = lambda version, pts, mode: calls.append((version, pts, mode))
        return c, calls

    def test_rolls_after_the_distance_from_the_car_onward(self):
        c, calls = self.conn(1000.0)
        c.route_roll_check(1)
        self.assertEqual(calls, [])
        c, calls = self.conn(9000.0)
        c.route_roll_check(1)
        (version, pts, mode), = calls
        self.assertEqual((version, mode), (3, "ahead"))
        self.assertAlmostEqual(pts[0][0], 56.0808, places=3)
        self.assertGreater(pts[1][0], 56.08)
        self.assertAlmostEqual(pts[-1][0], 56.29)

    def test_waits_for_the_running_job(self):
        c, calls = self.conn(9000.0)
        c.route_roll[2] = Future()
        c.route_roll_check(1)
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
