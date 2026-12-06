"""Roads meet bridges on a vertical curve (joincurve.py). Pure."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import joincurve  # noqa: E402


def bend(s, z):
    """The change of slope per metre at every inner station."""
    g = np.diff(z) / np.diff(s)
    return np.diff(g) / (0.5 * (s[2:] - s[:-2]))


def approach(x0, x1, dip_at):
    """A flat road at 10 m from x0 to x1 that drops 1.5 m over the 10 m beside dip_at."""
    x = np.arange(x0, x1 + 1e-9, 2.0)
    z = 10.0 - 1.5 * np.clip(1.0 - np.abs(x - dip_at) / 10.0, 0.0, 1.0)
    return np.c_[x, np.zeros_like(x)], z


class SagFillTest(unittest.TestCase):
    def test_a_kink_becomes_a_curve_and_nothing_is_cut(self):
        s = np.arange(0.0, 301.0, 2.0)
        z = np.where(s < 150, 0.01 * s, 1.5 + 0.09 * (s - 150))      # 1 % then 9 %
        out = joincurve.sag_fill(s, z, 26.0)
        self.assertTrue((out >= z - 1e-9).all())
        self.assertEqual((out[0], out[-1]), (z[0], z[-1]))
        self.assertLessEqual(float(bend(s, out).max()), 1.0 / 2600.0 + 1e-9)
        self.assertGreater(float(bend(s, z).max()), 0.03)

    def test_a_crest_is_left_alone(self):
        s = np.arange(0.0, 101.0, 2.0)
        z = 5.0 - ((s - 50.0) / 25.0) ** 2
        np.testing.assert_allclose(joincurve.sag_fill(s, z, 9.0), z)


class ApplyTest(unittest.TestCase):
    def test_both_ends_of_a_bridge_come_up(self):
        a_xy, a_z = approach(0.0, 200.0, 200.0)            # dips into the abutment at x = 200
        b_xy, b_z = approach(220.0, 420.0, 220.0)          # ... and out of it at x = 220
        bridge = np.array([[200.0, 0.0], [220.0, 0.0]])
        got = joincurve.apply([(a_xy, a_z, (False, True)), (b_xy, b_z, (True, False))],
                              ["primary", "primary"], [bridge])
        za, zb = got[0], got[1]
        self.assertGreater(za[-1], a_z[-1] + 1.0)          # the abutments raised to meet the road
        self.assertGreater(zb[0], b_z[0] + 1.0)
        self.assertTrue((za >= a_z - 1e-9).all() and (zb >= b_z - 1e-9).all())
        self.assertLess(float(np.abs(np.diff(za) / 2.0).max()), 0.02)

    def test_a_bridge_in_two_parts(self):
        a_xy, a_z = approach(0.0, 200.0, 200.0)
        b_xy, b_z = approach(240.0, 440.0, 240.0)
        parts = [np.array([[200.0, 0.0], [220.0, 0.0]]), np.array([[240.0, 0.0], [220.0, 0.0]])]
        got = joincurve.apply([(a_xy, a_z, (False, True)), (b_xy, b_z, (True, False))],
                              ["primary", "primary"], parts)
        self.assertEqual(sorted(got), [0, 1])

    def test_no_bridge_no_change_and_a_deep_hollow_is_capped(self):
        a_xy, a_z = approach(0.0, 200.0, 200.0)
        self.assertEqual(joincurve.apply([(a_xy, a_z, (False, False))], ["primary"], []), {})
        x = np.arange(0.0, 301.0, 2.0)
        z = 40.0 - 30.0 * np.clip(1.0 - np.abs(x - 150.0) / 60.0, 0.0, 1.0)
        got = joincurve.apply([(np.c_[x, 0 * x], z, (True, False))], ["residential"],
                              [np.array([[0.0, 0.0], [-20.0, 0.0]])])
        for out in got.values():
            self.assertLessEqual(float((out - z).max()), joincurve.MAX_FILL_M + 1e-9)


if __name__ == "__main__":
    unittest.main()
