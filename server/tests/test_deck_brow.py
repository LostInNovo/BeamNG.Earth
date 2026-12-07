"""A lone deck climbs to a brow a third of the way along, then runs level (roads.brow_deck). Pure."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import roads  # noqa: E402


def deck(n=22, length=42.0):
    return np.c_[np.linspace(0.0, length, n), np.zeros(n)]


def ground(approach_slope=0.06, base=0.0):
    def f(p):
        x = np.asarray(p, np.float64)[:, 0]
        return np.where(x < 0, base + approach_slope * x, base - 50.0)      # a hollow under it, the road before it
    return f


class BrowTest(unittest.TestCase):
    def test_climbs_to_the_third_then_levels_and_keeps_its_ends(self):
        line = deck()
        s = line[:, 0]
        straight = -0.14 + (1.44 + 0.14) * s / 42.0                                      # the solver's line
        got = roads.brow_deck(line, straight, ground(), 0.05)
        self.assertAlmostEqual(got[0], straight[0], places=6)
        self.assertAlmostEqual(got[-1], straight[-1], places=6)
        crest = int(np.argmax(got))
        self.assertAlmostEqual(s[crest], 14.0, delta=2.1)                                 # the brow a third along
        self.assertAlmostEqual(float(got.max()), 1.44 + roads.DECK_BROW_OVER_M, delta=0.02)
        g = np.diff(got) / np.diff(s)
        self.assertGreater(float(g[:6].max()), 0.08)                                      # steep on the way up
        self.assertLess(float(np.abs(g[-6:]).max()), 0.03)                                # level past it
        self.assertLess(float(np.abs(np.diff(g)).max()), 0.08)                            # and no kink

    def test_the_lower_end_is_the_last_one_when_the_deck_goes_down(self):
        line = deck()
        s = line[:, 0]
        got = roads.brow_deck(line, 1.44 - 1.58 * s / 42.0, lambda p: np.where(np.asarray(p)[:, 0] > 42, -0.14 + 0.06 * (42 - np.asarray(p)[:, 0]), -50.0), 0.05)
        self.assertAlmostEqual(s[int(np.argmax(got))], 28.0, delta=2.1)

    def test_left_alone_when_short_flat_over_ground_or_missing_a_crossing_height(self):
        line = deck()
        z = np.linspace(0.0, 1.6, len(line))
        np.testing.assert_array_equal(roads.brow_deck(line, np.full(len(line), 0.5), ground(), 0.05), np.full(len(line), 0.5))
        np.testing.assert_array_equal(roads.brow_deck(deck(30, 300.0), np.linspace(0, 3, 30), ground(), 0.05), np.linspace(0, 3, 30))
        high = lambda p: np.where(np.asarray(p)[:, 0] < 0, 0.0, 5.0)                      # ground standing over the curve
        np.testing.assert_array_equal(roads.brow_deck(line, z, high, 0.05), z)
        s = line[:, 0]
        got = roads.brow_deck(line, z, ground(), 0.05, [(0, 5.0, 9.0)])                  # (part, arc, ...) the solved deck is higher there? no: lower than new
        self.assertFalse(np.array_equal(got, z))

    def test_a_deck_with_level_ends_never_sags_between_them(self):
        line = deck()
        s = line[:, 0]
        z = 0.1 * s / 42.0 - 0.25 * np.sin(np.pi * s / 42.0)             # ends 0.1 m apart, a 0.25 m sag between
        got = roads.brow_deck(line, z, ground(), 0.05)
        self.assertTrue((got >= z - 1e-12).all())
        self.assertTrue((got >= z[0] + (z[-1] - z[0]) * s / 42.0 - 1e-9).all())
        self.assertEqual(float(got[0]), float(z[0]))
        self.assertEqual(float(got[-1]), float(z[-1]))

    def test_a_short_deck_with_gentle_ends_gets_no_brow(self):
        """The Bridge of Awe's 14 m deck: 0.27 m between its ends (about 2 %), the brow made a 7-10 % ramp onto it."""
        line = deck(8, 14.0)
        s = line[:, 0]
        z = -0.30 + 0.27 * s / 14.0
        np.testing.assert_array_equal(roads.brow_deck(line, z, ground(0.022), 0.05), z)

    def test_a_steep_deck_is_the_straight_line_between_its_ends(self):
        """The A82 near Glenachulish: 24.3 m, 4.1 m between its ends. The solver's deck bumped 0.8 m three metres from its
        high end then fell 25-30 % onto a flat road."""
        s = np.linspace(0.0, 24.3, 9)
        line = np.c_[s, np.zeros(9)]
        z = np.array([17.51, 18.32, 17.43, 16.54, 16.06, 15.59, 15.11, 14.22, 13.41])
        got = roads.brow_deck(line, z, lambda p: np.full(len(p), 12.0), 0.05)
        np.testing.assert_allclose(got, 17.51 + (13.41 - 17.51) * s / 24.3, atol=1e-9)

    def test_the_land_standing_over_a_deck_is_a_hole(self):
        from collections import namedtuple
        spec = namedtuple("spec", "width")(9.6)
        n, sq = 64, 1.0
        u = np.zeros((n, n))                                  # sample (ix, iy) at (ix, iy) m, the block's centre (32, 32)
        u[30:34, 20:30] = 5.0                                 # a bank across the deck's line, 3.5 m over it
        u[40, 40] = 5.0                                       # a hill far from it
        xy = np.array([[10.0, 32.0], [54.0, 32.0]])
        mask = roads.deck_hole_mask([("a", spec, xy, np.full(2, 1.5), 0.0)], u, 32.0, 32.0, sq)
        self.assertTrue(mask[30:34, 20:30].all())
        self.assertFalse(mask[40, 40])
        self.assertFalse(mask[5:60, 5:60][u[5:60, 5:60] == 0.0].any())                    # nothing where the ground is under it
        narrow = namedtuple("spec", "width")(3.5)                                          # (a service track's deck: none)
        self.assertFalse(roads.deck_hole_mask([("a", narrow, xy, np.full(2, 1.5), 0.0)], u, 32.0, 32.0, sq).any())
        bent = np.array([[10.0, 32.0], [12.2, 32.0], [30.0, 36.0], [54.0, 36.0]])           # (the second segment's corner: no hole off the end)
        u3 = np.full((n, n), 50.0)
        m3 = roads.deck_hole_mask([("a", spec, bent, np.full(4, 1.5), 0.0)], u3, 32.0, 32.0, sq)
        iy, ix = np.nonzero(m3)
        self.assertGreaterEqual(float(ix.min()), 10.0 + 4.0 - 1.0)
        short = np.array([[10.0, 32.0], [13.0, 32.0]])                                    # (ends: no hole within 2 m of them)
        u2 = np.full((n, n), 5.0)
        m2 = roads.deck_hole_mask([("a", spec, short, np.full(2, 1.5), 0.0)], u2, 32.0, 32.0, sq)
        self.assertFalse(m2[:, :11].any())


    def test_a_steep_deck_over_something_keeps_the_solvers_clearance(self):
        line = deck(12, 24.0)
        s = line[:, 0]
        z = 4.4 - 4.4 * s / 24.0 + 1.5 * np.sin(np.pi * s / 24.0)                         # higher than the S at mid span
        got = roads.brow_deck(line, z, ground(0.09), 0.05, [(0, 12.0, 9.0)])
        np.testing.assert_array_equal(got, z)


if __name__ == "__main__":
    unittest.main()
