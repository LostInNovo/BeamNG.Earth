"""The smoothed road profile keeps its hilltops (grading.crest_keep). Pure."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import grading  # noqa: E402

STEP = 2.0


def hill(height=3.0, half_len=15.0, n=121):
    x = np.arange(n) * STEP
    c = x[len(x) // 2]
    return x, np.maximum(0.0, height - height * np.abs(x - c) / half_len)        # a tent: 3 m over 30 m, flat beyond


class CrestKeepTest(unittest.TestCase):
    def test_a_hilltop_cut_by_smoothing_comes_back(self):
        x, z = hill()
        smooth = grading.smooth_profile(z, STEP, 12.0)
        self.assertLess(float(smooth.max()), 2.0)                                  # 12 m smoothing cut over a metre off
        kept = grading.crest_keep(z, smooth, STEP, frac=0.1, window=30.0, cap=2.0)
        self.assertGreater(float(kept.max()), 2.7)                                 # the top within ~10 % of the real crest
        self.assertLessEqual(float(kept.max()), float(z.max()) + 1e-9)             # never above it
        self.assertEqual(float(kept[0]), float(smooth[0]))                         # the ends keep their heights
        self.assertEqual(float(kept[-1]), float(smooth[-1]))
        self.assertTrue((kept >= smooth - 1e-12).all())                            # only ever raised

    def test_a_slope_and_a_dip_are_left_alone(self):
        x = np.arange(121) * STEP
        for z in (0.06 * x, 3.0 * np.abs(x - 120.0) / 120.0 * 0 + 0.05 * (x - 120.0) ** 2 / 120.0):
            smooth = grading.smooth_profile(z, STEP, 12.0)
            np.testing.assert_allclose(grading.crest_keep(z, smooth, STEP, frac=0.1, window=30.0, cap=2.0), smooth, atol=0.05)

    def test_off_by_default_and_capped(self):
        x, z = hill(height=10.0)
        smooth = grading.smooth_profile(z, STEP, 12.0)
        np.testing.assert_array_equal(grading.crest_keep(z, smooth, STEP, frac=0.0), smooth)
        kept = grading.crest_keep(z, smooth, STEP, frac=0.1, window=30.0, cap=1.0)
        self.assertLessEqual(float((kept - smooth).max()), 1.0 + 1e-9)


if __name__ == "__main__":
    unittest.main()
