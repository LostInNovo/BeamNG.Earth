"""roads.Placement.corners: a deck and the road it meets leave their joint along the bisector of their headings."""
import math
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import roads  # noqa: E402
from test_roads import FRAME, LAT, LON, M_LAT, M_LON, features  # noqa: E402


def heading(p, q):
    return math.degrees(math.atan2(q[0] - p[0], q[1] - p[1])) % 360.0


def build(turn_deg, bridge_first=False):
    """A road from (-100, 0) east to the joint at (0, 0), a 60 m bridge on from it turning left by turn_deg."""
    t = math.radians(turn_deg)
    road = [(x, 0.0) for x in np.linspace(-100, 0, 21)]
    deck = [(60.0 * math.cos(t) * u, 60.0 * math.sin(t) * u) for u in np.linspace(0, 1, 13)]
    lines, ids, flags = [road, deck], ["rd", "br"], [(1, "is_bridge", 0.0, 1.0)]
    return features(lines, ["trunk", "trunk"], ids=ids, flags=flags)


def run(f, i, spec):
    """Feature i's line sampled every metre as the shift moves it: (n, 2) metres east / north."""
    a, b = f.coord_off[f.ring_off[f.part_off[i]]], f.coord_off[f.ring_off[f.part_off[i + 1]]]
    ll = f.lonlat[a:b]
    xy = np.c_[(ll[:, 0] - LON) * M_LON, (ll[:, 1] - LAT) * M_LAT]
    s = np.r_[0.0, np.cumsum(np.hypot(*np.diff(xy, axis=0).T))]
    t = np.arange(0.0, s[-1], 1.0)
    d = np.c_[np.interp(t, s, xy[:, 0]), np.interp(t, s, xy[:, 1])]
    pl = roads.placement_context([f])
    sh = pl.shift(f, i, LON + d[:, 0] / M_LON, LAT + d[:, 1] / M_LAT, spec, str(f.ids[i]))
    if sh is None:
        return d
    return roads.offset_polyline(np.c_[d, np.zeros(len(d))], sh)[:, :2]


class CornerTest(unittest.TestCase):
    def setUp(self):
        self.f = build(22.0)
        self.road_spec = roads.road_specs(self.f)[0]
        self.deck_spec = roads.bridge_specs(self.f)[1]

    def test_headings_meet_at_the_joint(self):
        a = run(self.f, 0, self.road_spec)
        b = run(self.f, 1, self.deck_spec)
        ha = heading(a[-2], a[-1])              # (the road arriving)
        hb = heading(b[0], b[1])                # (the deck leaving)
        self.assertLess(abs(hb - ha), 7.0)      # (22 degrees apart as mapped)
        self.assertAlmostEqual(ha, 90.0 - 11.0, delta=4.0)      # (turned about half toward the deck: heading 90 is east)

    def test_the_joint_and_far_ends_stay(self):
        a = run(self.f, 0, self.road_spec)
        b = run(self.f, 1, self.deck_spec)
        self.assertLess(float(np.hypot(*(a[-1] - (0.0, 0.0)))), 1.2)
        self.assertLess(float(np.hypot(*(b[0] - (0.0, 0.0)))), 0.05)
        self.assertLess(abs(a[0][1]), 1e-6)
        self.assertLess(float(np.hypot(*(b[-1] - (60 * math.cos(math.radians(22)), 60 * math.sin(math.radians(22)))))), 1.5)

    def test_the_move_is_small(self):
        a = run(self.f, 0, self.road_spec)
        self.assertLess(float(np.abs(a[:, 1]).max()), 0.6)

    def test_straight_joint_and_real_turns_are_left(self):
        for turn in (1.0, 70.0):
            f = build(turn)
            a = run(f, 0, roads.road_specs(f)[0])
            self.assertLess(float(np.abs(a[:, 1]).max()), 1e-9, turn)

    def test_off(self):
        old = roads.CORNER_ON
        roads.CORNER_ON = False
        try:
            f = build(22.0)
            a = run(f, 0, roads.road_specs(f)[0])
            self.assertLess(float(np.abs(a[:, 1]).max()), 1e-9)
        finally:
            roads.CORNER_ON = old


if __name__ == "__main__":
    unittest.main()
