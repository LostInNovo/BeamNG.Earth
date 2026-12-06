"""roads._side_road_tapers: a road that runs on to a deck of another width tapers to it though a service way leaves the
joint too (the A85 at Loch Awe: a 9.6 m approach met the 5.8 m deck head on, 2026-12-06)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import roads  # noqa: E402
from test_roads import features  # noqa: E402


def build(side_class="service", side_is_bridge=False):
    """A 100 m 9.6 m trunk road to the joint (0, 0), a 40 m 5.8 m trunk deck on from it, a service way off it."""
    lines = [[(x, 0.0) for x in range(-100, 1, 10)], [(x, 0.0) for x in range(0, 41, 10)],
             [(0.0, 0.0), (20.0, -15.0), (40.0, -30.0)]]
    flags = [(1, "is_bridge", 0.0, 1.0)] + ([(2, "is_bridge", 0.0, 1.0)] if side_is_bridge else [])
    return features(lines, ["trunk", "trunk", side_class], widths=[(0, 9.6), (1, 5.8)], flags=flags,
                    ids=["road", "deck", "side"])


def joint_rows(f, i=0):
    return list(roads.road_tapers(f)[i] or ())


class SideTaperTest(unittest.TestCase):
    def test_a_service_way_at_the_joint_does_not_stop_the_taper(self):
        f = build()
        rows = joint_rows(f)
        self.assertEqual(len(rows), 1)
        self.assertAlmostEqual(rows[0][2], 5.8, places=3)       # (the deck's width at the joint)
        self.assertGreaterEqual(rows[0][3], 15.0)

    def test_a_service_bridge_too(self):
        self.assertEqual(len(joint_rows(build(side_is_bridge=True))), 1)

    def test_a_real_junction_is_left(self):
        self.assertEqual(len(joint_rows(build("secondary"))), 0)

    def test_off(self):
        old = roads.SIDE_TAPER_ON
        roads.SIDE_TAPER_ON = False
        try:
            self.assertEqual(len(joint_rows(build())), 0)
        finally:
            roads.SIDE_TAPER_ON = old


if __name__ == "__main__":
    unittest.main()
