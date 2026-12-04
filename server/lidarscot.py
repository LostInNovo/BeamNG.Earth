"""Scotland's open LiDAR terrain and surface models (Scottish Remote Sensing Portal), for the near terrain.

Why: Mapterhorn's heights over Scotland are a mix of coarse models and national lidar; where the public
sector's 0.5-1 m DTM/DSM exists it is the better ground, and the DSM minus the DTM gives trees and roofs.

Data: the public S3 bucket `srsp-open-data` (eu-west-2, no credentials), prefix `lidar/`, from
https://remotesensingdata.gov.scot (Open Government Licence v3 unless noted). `lidarscot_index.json.gz`
is built by tools/build_lidarscot_index.py and lists the DTM/DSM GeoTIFFs by their OS grid square:
phases 1-6, the National Land LiDAR Programme (2025-27), the 2025-26 coastal survey, the Outer Hebrides
2019 and Orkney 2023. The HES sites (some non-commercial) are not in the index; add them deliberately.

    ls = LidarScot(cache_dir, fetcher)
    got = ls.tile(z, x, y)              # None, or (heights float32 [512, 512], valid bool [512, 512])
    h, ok = ls.canopy(lat, lon)         # DSM - DTM (trees and roofs), where both cover the points

Only the COG blocks under the tile's sample points are fetched (`cog.Cog.sample_bilinear`), and
`rangeread` keeps them on disk, so a place is fetched once. `BNE_LIDARSCOT=off` turns it off; the
index is read from the package, so nothing is listed at startup.

The files are in EPSG:27700 (OSGB36 National Grid); scotproj.py projects WGS 84 to it with the OSGB36
Helmert transform (2-5 m; OSTN15 would be finer but is not carried). Heights are metres above the
OSGB36 datum the publishers used (OSGM15 / Newlyn in the newer products): good for terrain, not a
survey-grade geoid conversion.
"""
import gzip
import json
import logging
import os
import threading
from collections import OrderedDict

import numpy as np

import cog as cogmod
import dmath
import hrdem
import lidarbc
import rangeread
import scotproj

log = logging.getLogger("earthd.lidarscot")

INDEX_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lidarscot_index.json.gz")
BASE_URL = "https://srsp-open-data.s3.eu-west-2.amazonaws.com/"
HOST = "srsp-open-data.s3.eu-west-2.amazonaws.com"
MIN_ZOOM = 15                       # the near terrain (dem.FINE_MIN_ZOOM); the far rings keep Mapterhorn
TILE = 512
NODATA_LIMIT = -1000.0
COGS = 128                          # parsed file headers kept
TILE_CACHE_BYTES = 128 * 1024 * 1024
CHM_MAX = 254                       # uint8 metres (255: nodata, as the Meta / WRI canopy model)
# (south, west, north, east) WGS84: Great Britain north of the Solway, the Hebrides and Shetland
SCOTLAND = (54.5, -8.9, 61.1, -0.5)
# Non-commercial HES surveys (2010/2016/2016-17) are indexed but off unless asked; OGL entries are always used.
NC = os.environ.get("BNE_LIDARSCOT_NC", "0").strip().lower() in ("1", "on", "yes", "true")
# Dataset preference at the same resolution: the national programme first, then newer phases, then
# the coastal/orkney/outer surveys. Resolution is the first key, then the year (newer first).
RANK = {"national": 0, "phase-6": 1, "phase-5": 2, "phase-4": 3, "phase-3": 4, "phase-2": 5,
        "phase-1": 6, "coastal": 7, "orkney": 8, "outer-hebrides": 9}


def _rank(entry):
    """(resolution, -year, dataset rank) of an index entry, best first."""
    return entry[3], -entry[4], RANK.get(entry[2], 99)


def _intersects(e, n, size, e0, e1, n0, n1):
    return e < e1 and e + size > e0 and n < n1 and n + size > n0


class LidarScot:
    def __init__(self, cache_dir, fetcher, index_path=INDEX_PATH, block=None,
                 tile_cache_bytes=TILE_CACHE_BYTES):
        self.cache_dir, self.fetcher, self.block = cache_dir, fetcher, block
        self._lock = threading.Lock()
        self._cogs = OrderedDict()
        self._tiles = cogmod.TileCache(tile_cache_bytes)
        self._index_path = index_path
        self._idx = None
        self.stats = {"tiles": 0, "empty": 0, "files": 0, "points": 0}

    # --- the index ------------------------------------------------------------------------------------------------
    def _index(self):
        if self._idx is None:
            with self._lock:
                if self._idx is None:
                    try:
                        with gzip.open(self._index_path, "rt", encoding="utf-8") as f:
                            doc = json.load(f)
                        self._idx = [tuple(e) for e in doc.get("entries", ())]
                    except (OSError, ValueError, TypeError) as e:
                        log.warning("Scottish LiDAR index unavailable (%s): off", e)
                        self._idx = []
        return self._idx

    def covers(self, z, x, y):
        """Whether near-terrain tile (z, x, y) meets Scotland (and has a lidar index at all)."""
        if z < MIN_ZOOM:
            return False
        s, w, n, e = hrdem.tile_bounds(z, x, y)
        S, W, N, E = SCOTLAND
        return s < N and n > S and w < E and e > W

    # --- files ----------------------------------------------------------------------------------------------------
    def _cog(self, entry):
        key = entry[0]
        with self._lock:
            c = self._cogs.get(key)
            if c is not None:
                self._cogs.move_to_end(key)
                return c
        remote = rangeread.RemoteFile(BASE_URL + key, None,
                                      os.path.join(self.cache_dir, key.replace("/", "_")),
                                      self.fetcher, block=self.block)
        try:
            c = cogmod.Cog(remote, "demand", tiles=self._tiles)
        except rangeread.Missing:
            c = None                                    # (gone from the bucket since the index was built)
        except cogmod.CogError as e:
            log.info("lidarscot %s: %s", key, e)
            c = None
        if c is not None and c.epsg not in (None, 27700):
            log.info("lidarscot %s: CRS %s, not 27700", key, c.epsg)
            c = None
        if c is not None and c.sx is None:
            log.info("lidarscot %s: no georeferencing", key)
            c = None
        with self._lock:
            first = self.stats["files"] == 0
            self._cogs[key] = c
            self.stats["files"] += 1
            while len(self._cogs) > COGS:
                self._cogs.popitem(last=False)
        if first and c is not None:
            log.info("lidarscot: first file %s (%s, %s m)", key, entry[2], entry[3])
        return c

    def _candidates(self, product, e0, e1, n0, n1):
        out = [x for x in self._index()
               if x[1] == product and (x[5] == "OGL" or NC)
               and _intersects(x[6], x[7], x[8], e0, e1, n0, n1)]
        out.sort(key=_rank)
        return out

    # --- sampling -------------------------------------------------------------------------------------------------
    def sample(self, lat, lon, product="dtm", files=None):
        """Values (m) at WGS84 points (any shape) and their validity from the best file covering each,
        newer/lower-resolution first and older ones filling its gaps; None where no file has data."""
        lat, lon = np.broadcast_arrays(np.asarray(lat, np.float64), np.asarray(lon, np.float64))
        shape = lat.shape
        e, n = scotproj.grid(lat, lon)
        e, n = np.asarray(e, np.float64).ravel(), np.asarray(n, np.float64).ravel()
        cands = self._candidates(product, float(e.min()), float(e.max()), float(n.min()), float(n.max()))
        out = np.zeros(e.shape, np.float32)
        ok = np.zeros(e.shape, bool)
        for entry in cands:
            if ok.all():
                break
            c = self._cog(entry)
            if c is None:
                continue
            sel = ~ok
            if not sel.any():
                break
            col, row = c.pixel_of(e[sel], n[sel])
            v, good = c.sample_bilinear(col - 0.5, row - 0.5)
            if good.any():
                idx = np.nonzero(sel)[0][good]
                out[idx] = v[good]
                ok[idx] = v[good] > NODATA_LIMIT
                if ok[idx].any() and files is not None:
                    files.append(entry[0])
        if not ok.any():
            return None
        return out.reshape(shape), ok.reshape(shape)

    def tile(self, z, x, y, product="dtm", size=TILE):
        """Heights and their validity on dem.py's tile (z, x, y), or None where no file has data there.
        Network failures raise netfetch.FetchError."""
        if not self.covers(z, x, y):
            return None
        lat, lon = hrdem.tile_lat_lon(z, x, y, size)
        got = self.sample(lat, lon, product)
        with self._lock:
            self.stats["tiles"] += 1
            if got is None:
                self.stats["empty"] += 1
        if got is None:
            return None
        h, ok = got
        if not ok.any():
            return None
        return np.ascontiguousarray(h, np.float32), np.ascontiguousarray(ok)

    def road_profile(self, lat, lon, product="dtm", files=None):
        """DTM (or DSM) heights (m) at road-centreline points, and validity; None where no file covers them.
        `dem._scotland` blends the DTM into the near terrain, which grading reads for road grades; this is
        the same reader exposed for a route or a probe."""
        return self.sample(lat, lon, product, files)

    def canopy(self, lat, lon, files=None):
        """Measured canopy height (m: DSM - DTM, trees and roofs) at WGS84 points, and validity; None where
        both products do not cover them."""
        dsm = self.sample(lat, lon, "dsm", files)
        if dsm is None:
            return None
        dem = self.sample(lat, lon, "dtm", files)
        if dem is None:
            return None
        hs, oks = dsm
        hg, okg = dem
        ok = oks & okg
        if not ok.any():
            return None
        h = np.clip(hs - hg, 0.0, float(CHM_MAX)).astype(np.float32)
        return lidarbc.despike(h, ok), ok

    def sparse(self, box, step_m=64.0):
        """Ground points (lat, lon, h) on a regular grid over a lat / lon box (south, west, north, east),
        where the DTM covers them. For a regional bias or a probe; no map-cache writes."""
        s, w, n, e = box
        dlat = step_m / 110540.0
        dlon = step_m / (111320.0 * max(0.05, abs(dmath.cos(dmath.radians((s + n) / 2)))))
        lats = np.arange(s, n + dlat / 2, dlat)
        lons = np.arange(w, e + dlon / 2, dlon)
        lat, lon = np.meshgrid(lats, lons)
        got = self.sample(lat, lon)
        if got is None:
            return np.array([]), np.array([]), np.array([])
        h, ok = got
        return lat[ok], lon[ok], h[ok]
