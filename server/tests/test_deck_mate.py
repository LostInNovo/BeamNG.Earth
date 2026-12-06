"""A short deck takes a smooth curve between its ends at the approaches' slopes (roads.mate_deck). Pure."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import roads  # noqa: E402


def deck(n=22, length=42.0):
    return np.c_[np.linspace(0.0, length, n), np.zeros(n)]


class MateDeckTest(unittest.TestCase):
    def ground(self, left_slope, right_slope, z0, zl, floor=-50.0):
        """A road rising at left_slope before x = 0 and at right_slope after x = 42, a deep hollow under the deck."""
        def f(p):
            x = np.asarray(p, np.float64)[:, 0]
            return np.where(x <= 0, z0 + left_slope * x, np.where(x >= 42, zl + right_slope * (x - 42), floor))
        return f

    def test_a_hump_over_the_ends_is_taken_out_and_the_slopes_meet(self):
        line = deck()
        s = line[:, 0]
        hump = -1.9 + 0.0225 * s + 1.4 * np.sin(np.pi * s / 42.0)            # ends -1.9 and -0.96 with a 1.4 m hump
        got = roads.mate_deck(line, hump, self.ground(0.06, 0.03, -1.9, -0.96), 1.0)
        self.assertAlmostEqual(got[0], hump[0], places=6)
        self.assertAlmostEqual(got[-1], hump[-1], places=6)
        self.assertLess(float(got.max() - max(hump[0], hump[-1])), 0.5)       # no 1.4 m hump
        g = np.diff(got) / np.diff(s)
        self.assertAlmostEqual(float(g[0]), 0.06, delta=0.02)               # leaves at the approach's slope
        self.assertAlmostEqual(float(g[-1]), 0.03, delta=0.02)
        self.assertLess(float(np.abs(np.diff(g)).max()), 0.02)              # and bends gently in between

    def test_a_deck_over_a_hollow_the_curve_would_dip_into_is_left_alone(self):
        line = deck()
        z = np.linspace(10.0, 10.0, len(line)) + 2.0 * np.sin(np.pi * np.linspace(0, 1, len(line)))
        ground = lambda p: np.where((np.asarray(p)[:, 0] > 0) & (np.asarray(p)[:, 0] < 42), 11.5, 10.0)   # a rise under it
        np.testing.assert_array_equal(roads.mate_deck(line, z, ground, 1.0), z)

    def test_long_decks_and_flat_decks_are_left_alone(self):
        long_line = deck(61, 300.0)
        z = np.sin(np.linspace(0, np.pi, 61))
        np.testing.assert_array_equal(roads.mate_deck(long_line, z, lambda p: np.full(len(p), -9.0), 1.0), z)
        flat = np.linspace(0.0, 0.5, 22)
        np.testing.assert_array_equal(roads.mate_deck(deck(), flat, self.ground(0.012, 0.012, 0.0, 0.5), 1.0), flat)

    def test_a_deck_with_something_crossing_under_it_is_left(self):
        line = deck()
        z = 1.4 * np.sin(np.pi * line[:, 0] / 42.0)
        g = self.ground(0.0, 0.0, 0.0, 0.0)
        self.assertFalse(np.array_equal(roads._mate_decks([line], [z], g, (), 1.0)[0], z))
        np.testing.assert_array_equal(roads._mate_decks([line], [z], g, [(0, 20.0, 5.0)], 1.0)[0], z)
        # (parts of one level are each shaped; of different levels, the solver's)
        self.assertFalse(np.array_equal(roads._mate_decks([line, line], [z, z], g, (), 1.0, [1.0, 1.0])[1], z))
        np.testing.assert_array_equal(roads._mate_decks([line, line], [z, z], g, (), 1.0, [1.0, 2.0])[0], z)


if __name__ == "__main__":
    unittest.main()
