"""Every considered free elevation source has an explicit licence and decision (no silent omissions)."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
POLICY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "elevation_policy.json")


class ElevationPolicyTest(unittest.TestCase):
    def setUp(self):
        with open(POLICY, encoding="utf-8") as f:
            self.sources = json.load(f)["sources"]

    def test_every_source_has_a_decision(self):
        self.assertIn("scot-lidar", self.sources)
        for name, s in self.sources.items():
            for key in ("status", "licence", "why"):
                self.assertTrue(s.get(key), f"{name}: no {key}")
            self.assertIn(s["status"], ("integrated", "gated", "deferred", "out-of-scope"))

    def test_decisions(self):
        self.assertEqual(self.sources["scot-lidar"]["status"], "integrated")
        self.assertEqual(self.sources["hes-ogl-2017"]["status"], "integrated")
        self.assertEqual(self.sources["hes-noncommercial"]["status"], "gated")
        self.assertEqual(self.sources["os-terrain-50"]["status"], "deferred")
        self.assertEqual(self.sources["copernicus-glo-30"]["status"], "deferred")
        self.assertIn("non-commercial", self.sources["fabdem"]["licence"].lower())
        self.assertEqual(self.sources["gedi-l2a-l3"]["status"], "deferred")
        self.assertEqual(self.sources["icesat-2-atl08"]["status"], "deferred")
        self.assertEqual(self.sources["ea-nrw-ni-lidar"]["status"], "out-of-scope")


if __name__ == "__main__":
    unittest.main()
