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
import hashlib
import json
import logging
import os
import threading
import zlib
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
COARSE_PX = 32                      # grids are projected every this many pixels and interpolated between
COARSE_MIN = 96                     # (smaller grids, and scattered points, are projected point by point)
TILE_VERSION = 1                    # of the finished tiles kept on disk (tile()): bump when their values change
NODATA_CM = np.int32(-2 ** 31)      # (a pixel no file covers, in a kept tile)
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


def _axis(n):
    """The coarse indices 0, COARSE_PX, ..., n - 1 of an axis of n pixels, and for each pixel its segment and share."""
    at = np.unique(np.r_[np.arange(0, n, COARSE_PX), n - 1])
    i = np.arange(n)
    seg = np.clip(np.searchsorted(at, i, side="right") - 1, 0, len(at) - 2)
    return at, seg, (i - at[seg]) / (at[seg + 1] - at[seg])


def project(lat, lon):
    """scotproj.grid, for a 2-D grid of points through a coarse grid of exact projections with bilinear interpolation
    between (under 1 mm off at the tiles' pixel size; ~50x less work than every pixel)."""
    if lat.ndim != 2 or min(lat.shape) < COARSE_MIN:
        return scotproj.grid(lat, lon)
    ra, rs, rf = _axis(lat.shape[0])
    ca, cs, cf = _axis(lat.shape[1])
    pick = np.ix_(ra, ca)
    out = []
    for v in scotproj.grid(lat[pick], lon[pick]):
        rows = v[rs] + (v[rs + 1] - v[rs]) * rf[:, None]
        out.append(rows[:, cs] + (rows[:, cs + 1] - rows[:, cs]) * cf[None, :])
    return out[0], out[1]


class LidarScot:
    def __init__(self, cache_dir, fetcher, index_path=INDEX_PATH, block=None,
                 tile_cache_bytes=TILE_CACHE_BYTES, kind="demand"):
        self.cache_dir, self.fetcher, self.block = cache_dir, fetcher, block
        self.kind = kind            # netfetch's priority of its reads
        self._lock = threading.Lock()
        self._cogs = OrderedDict()
        self._tiles = cogmod.TileCache(tile_cache_bytes)
        self._index_path = index_path
        self._idx = None
        self._tag = None
        self.stats = {"tiles": 0, "empty": 0, "files": 0, "points": 0, "kept": 0}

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
            c = cogmod.Cog(remote, self.kind, tiles=self._tiles)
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
        e, n = project(lat, lon)
        e, n = np.asarray(e, np.float64).ravel(), np.asarray(n, np.float64).ravel()
        cands = self._candidates(product, float(e.min()), float(e.max()), float(n.min()), float(n.max()))
        out = np.zeros(e.shape, np.float32)
        ok = np.zeros(e.shape, bool)
        for entry in cands:
            if ok.all():
                break
            # (only the points still missing that lie in this file's square: a file that has none of them is not
            # even opened, where each one cost a header read from the bucket)
            at = np.flatnonzero(~ok)
            e_at, n_at, size = e[at], n[at], entry[8]
            at = at[(e_at >= entry[6]) & (e_at < entry[6] + size) & (n_at >= entry[7]) & (n_at < entry[7] + size)]
            if not at.size:
                continue
            c = self._cog(entry)
            if c is None:
                continue
            col, row = c.pixel_of(e[at], n[at])
            v, good = c.sample_bilinear(col - 0.5, row - 0.5)
            if good.any():
                idx = at[good]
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
        path = self._tile_path(z, x, y, product, size)
        kept = self._read_tile(path, size)
        if kept is not None:
            with self._lock:
                self.stats["kept"] += 1
            return kept or None
        lat, lon = hrdem.tile_lat_lon(z, x, y, size)
        got = self.sample(lat, lon, product)        # (a FetchError leaves here: nothing kept, asked again)
        with self._lock:
            self.stats["tiles"] += 1
            if got is None:
                self.stats["empty"] += 1
        if got is None or not got[1].any():
            self._write_tile(path, None)
            return None
        h, ok = got
        # (to whole centimetres, as kept: the first build and every later read give the same heights)
        cm = np.where(ok, np.rint(h.astype(np.float64) * 100.0), NODATA_CM).astype(np.int32)
        self._write_tile(path, cm)
        return self._unpack(cm)

    # --- finished tiles kept on disk: every server process (and every later start) read them in ms ------------------
    def _tile_path(self, z, x, y, product, size):
        if self._tag is None:
            try:
                with open(self._index_path, "rb") as f:
                    digest = hashlib.sha1(f.read()).hexdigest()[:10]
            except OSError:
                digest = "none"
            self._tag = "v%d-%s%s" % (TILE_VERSION, digest, "-nc" if NC else "")
        return os.path.join(self.cache_dir, "tiles", self._tag, product, "%d_%d" % (z, size), str(x), "%d.z" % y)

    def has_tile(self, z, x, y, product="dtm", size=TILE):
        """Is this finished tile kept already?"""
        return os.path.exists(self._tile_path(z, x, y, product, size))

    @staticmethod
    def _unpack(cm):
        ok = cm != NODATA_CM
        return np.ascontiguousarray(np.where(ok, cm / 100.0, 0.0), np.float32), np.ascontiguousarray(ok)

    def _read_tile(self, path, size):
        """The kept tile: (heights, valid); () for one with nothing in it; None where none is kept."""
        try:
            with open(path, "rb") as f:
                data = f.read()
            if not data:
                return ()
            d = np.frombuffer(zlib.decompress(data), np.int32).reshape(size, size)
        except (OSError, ValueError, zlib.error):
            return None
        return self._unpack(np.cumsum(d, axis=1, dtype=np.int32))

    def _write_tile(self, path, cm):
        tmp = "%s.%d.%d.tmp" % (path, os.getpid(), threading.get_ident())
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(tmp, "wb") as f:
                if cm is not None:      # (row differences, wrapping as int32 does: cumsum undoes them)
                    d = cm.copy()
                    d[:, 1:] = cm[:, 1:] - cm[:, :-1]
                    f.write(zlib.compress(d.tobytes(), 1))
            os.replace(tmp, path)
        except OSError as e:
            log.debug("lidarscot: tile not kept: %s", e)
            try:
                os.remove(tmp)
            except OSError:
                pass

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
