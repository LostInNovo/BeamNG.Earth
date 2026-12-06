"""Scotland's roadz source: map road parts at DTM/DSM heights, and observed() using it. No network."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import geodesy  # noqa: E402
import mapcells  # noqa: E402
import mapgeom  # noqa: E402
import roadz  # noqa: E402

FRAME = geodesy.EnuFrame(56.18, -3.93, 0.0)


class FakeScot:
    def sample(self, lat, lon, product="dtm", files=None):
        h = np.arange(len(lat), dtype=np.float64) + (50.0 if product == "dsm" else 100.0)
        return h, np.ones(h.shape, bool)


def features():
    lonlat = np.array([[-3.931, 56.180], [-3.930, 56.180], [-3.929, 56.180]])
    return mapgeom.Features("roads", np.array(["r1"]), np.array([1], np.uint8),
                            np.array([0, 1]), np.array([0, 1]), np.array([0, 3]), lonlat,
                            attrs={"name": np.array(["Test road"])})


class FakeMD:
    def cell(self, key, layers=None, kind=None):
        class C:
            layers = {"roads": features()}
        return C()


class FakeDem:
    z = 100.0

    def sample(self, la, lo, zoom):
        return np.full(np.shape(la), self.z, np.float64)


class FakeMDem:
    dem = FakeDem()


class CrestScot:
    """A crest midway between two map vertices: 0 m at both, 10 m between."""
    def sample(self, lat, lon, product="dtm", files=None):
        h = 10.0 * np.clip(1.0 - np.abs(np.asarray(lon) + 3.9305) / 0.0005, 0.0, 1.0)
        return h, np.ones(h.shape, bool)


class ScotSourceTest(unittest.TestCase):
    def test_scot_lines_from_map_and_dtm(self):
        rz = roadz.RoadZ(None, object(), FakeMD())
        rz.scot = FakeScot()
        ln = rz._scot(mapcells.CellKey(14, 7990, 4980))
        self.assertEqual(len(ln), 1)
        self.assertEqual(int(ln.level[0]), 0)
        # the map's vertices kept, and read in between at least every SCOT_STEP_M
        self.assertGreater(len(ln.z), 3)
        for v in (-3.931, -3.930, -3.929):
            self.assertLess(np.abs(ln.lonlat[:, 0] - v).min(), 1e-9)
        gap = np.abs(np.diff(ln.lonlat[:, 0])) * 111320.0 * np.cos(np.radians(56.18))
        self.assertLessEqual(float(gap.max()), roadz.SCOT_STEP_M + 1e-6)
        self.assertEqual(ln.name[0], "Test road")

    def test_a_crest_between_two_map_vertices_is_kept(self):
        rz = roadz.RoadZ(None, object(), FakeMD())
        rz.scot = CrestScot()
        ln = rz._scot(mapcells.CellKey(14, 7990, 4980))
        self.assertGreater(float(np.nanmax(ln.z)), 9.0)

    def test_a_deck_runs_between_the_roads_heights_outside_its_ends(self):
        class Ends(FakeScot):
            def sample(self, lat, lon, product="dtm", files=None):
                lon = np.asarray(lon)
                z = np.where(lon < -3.9305, 100.0, 104.0) + 0 * lon          # 100 m west of the middle, 104 east
                return z, np.ones(z.shape, bool)
        rz = roadz.RoadZ(None, object(), FakeMD())
        rz.scot = Ends()
        deck = [(np.array([[-3.9310, 56.18], [-3.9300, 56.18]]), "Test road")]
        (ll, z, level, _ref, _name), = rz._scot_decks(deck)
        self.assertEqual(level, 1)
        self.assertAlmostEqual(float(z[0]), 100.0, places=6)
        self.assertAlmostEqual(float(z[-1]), 104.0, places=6)
        np.testing.assert_allclose(np.diff(z), (104.0 - 100.0) / (len(z) - 1), atol=1e-6)

    def test_a_cell_with_a_bridge_reads(self):
        """A bridge part made the cell's read fail with a KeyError (the level-1 list was missing): no Scottish road cell
        with a bridge read for a session, 2026-12-06."""
        from test_roads import features as road_features
        lines = [[(x, 0.0) for x in np.linspace(-120, 120, 25)]]

        class MD:
            def cell(self, key, layers=None, kind=None):
                class C:
                    layers = {"roads": road_features(lines, ["trunk"], flags=[(0, "is_bridge", 0.4, 0.6)])}
                return C()
        rz = roadz.RoadZ(None, object(), MD())
        rz.scot = FakeScot()
        ln = rz._scot(mapcells.CellKey(14, 7990, 4980))
        self.assertGreaterEqual(len(ln), 2)
        self.assertIn(1, {int(v) for v in ln.level})
        self.assertIn(0, {int(v) for v in ln.level})

    def test_bridge_decks_are_not_read_from_the_surface_model(self):
        asked = []

        class Spy(FakeScot):
            def sample(self, lat, lon, product="dtm", files=None):
                asked.append(product)
                return super().sample(lat, lon, product, files)
        rz = roadz.RoadZ(None, object(), FakeMD())
        rz.scot = Spy()
        ln = rz._scot(mapcells.CellKey(14, 7990, 4980))
        self.assertEqual(set(asked), {"dtm"})
        self.assertTrue((ln.level == 0).all())

    def test_observed_uses_scot(self):
        old = roadz.sources_at
        roadz.sources_at = lambda lat, lon, lidar=None: ["scot"]
        try:
            ln = roadz.Lines.build([(np.array([[-3.940, 56.180], [-3.920, 56.180]]),
                                     np.array([120.0, 125.0]), 0, "", "Test road")], corrected=True)
            rz = roadz.RoadZ(None, object(), FakeMDem())
            rz.enabled = True
            rz.scot = FakeScot()
            rz.lines = lambda s, key: ln if s == "scot" else roadz.Lines.build([])
            xy = np.c_[np.linspace(-1000.0, 1000.0, 21), np.zeros(21)]
            z = rz.observed(FRAME, xy, 4.0, 0, "Test road")
            self.assertIsNotNone(z)
            # the line's 120..125 m is fitted along the 2 km part; every station has a height
            self.assertTrue(np.isfinite(z).any())
            self.assertGreaterEqual(float(np.nanmax(z)), 119.0)
        finally:
            roadz.sources_at = old

    def test_scot_at_bounds(self):
        rz = roadz.RoadZ(None, object(), FakeMDem())
        rz.scot = FakeScot()
        self.assertTrue(rz.scot_at(mapcells.CellKey(14, 7990, 4980)))
        self.assertFalse(rz.scot_at(mapcells.CellKey(14, 4683, 6266)))     # Baltimore


if __name__ == "__main__":
    unittest.main()
