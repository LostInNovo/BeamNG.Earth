# Scotland's LiDAR (Scottish Remote Sensing Portal)

BeamNG.Earth's near terrain (z15 and deeper) over Scotland now reads the public-sector LiDAR instead of
Mapterhorn's mix of coarse models where the files exist, and the DSM minus the DTM gives measured tree
and roof heights for the canopy layer.

## Data

Source: the public S3 bucket `srsp-open-data` in `eu-west-2` (no credentials), prefix `lidar/`, from
<https://remotesensingdata.gov.scot>. The files are GeoTIFFs/COGs in EPSG:27700, named by their OS grid
square (`NN80SW_50CM_DTM_PHASE4.tif`: the 5 km SW quadrant of NN80; `NG2004_50cm_DTM_ScotlandNationalLiDAR.tif`:
the 1 km square NG 20 04).

Indexed products:

| Prefix | Product | Coverage |
|---|---|---|
| `lidar/phase-1` … `phase-6` | DTM, DSM (1 m and 0.5 m) | the public-sector phases, 2012-2022 |
| `lidar/national-lidar-programme` | DTM, DSM (0.5 m), LAZ 10 ppm | National Land LiDAR Programme 2025-27, released in blocks |
| `lidar/coastal/coastal-2025-2026` | DTM, DSM | the 2025-26 coastal survey |
| `lidar/outer-hebrides/2019` | DTM, DSM (25 cm) | the settled areas, Outer Hebrides |
| `lidar/orkney-islands-council-23` | DTM, DSM (0.5 m) | Orkney 2023 |

Historic Environment Scotland is indexed by dataset: the 2017 and 2017-sp3 surveys are Open Government
Licence v3 and used by default; the 2010/2016/2016-17 Fugro/Blom surveys are under the Non-Commercial
Government Licence, kept in the index but off unless `BNE_LIDARSCOT_NC=1`. The phase-2 LAZ files are
non-commercial too; the DTM/DSM used here are OGL v3.

## Index

`server/lidarscot_index.json.gz` is built by:

```bash
python tools/build_lidarscot_index.py
```

It lists every DTM/DSM key with its product, dataset, resolution, year, licence and OS-grid box
(23,814 entries, ~137 kB). Re-run it when the portal publishes a block (the national programme releases
about every six months). `server/scotgrid.py` parses the OS grid tokens; `server/scotproj.py` converts
WGS 84 to EPSG:27700 with the OSGB36 Helmert transform (checked against PROJ at five points; 2-5 m,
because OSTN15 is not carried). The COG reader (`server/cog.py`) reads only the blocks under the points,
and `rangeread` keeps them on disk.

## Wiring

- `server/lidarscot.py`: `LidarScot.tile(z, x, y)` returns `(heights float32 [512, 512], valid bool)` on
  the DEM's grid; `canopy(lat, lon)` returns DSM - DTM. It prefers the lowest resolution, then the newest
  file, and fills gaps from older/coarser files. Files outside EPSG:27700 are skipped.
- `server/dem.py`: `_scotland` blends the DTM into the near terrain (`z >= 15`), only where
  `LidarScot.covers` says the tile meets Scotland. It never loads the index outside Scotland.
- `server/maprasters.py`: `scot_canopy` fills the canopy raster from DSM - DTM where both cover a cell.
- `server/roadz.py`: the `scot` source builds `Lines` from the map's own ground parts at the DTM and its
  bridge parts at the DSM (OS grid + road geometry, no point clouds); `grading._obs_measured` uses it for
  Scottish cells, and `observed()` matches it along a route.
- `server/netfetch.py`: the bucket is a range-read host (6 concurrent, optional, cached).
- Credit ids: `dem:lidarscot`, `canopy:lidarscot` (`server/credits.py`); the full attributions are in
  `CREDITS.md` and `SOURCES.md`.

Switches:

- `BNE_LIDARSCOT=off`: Mapterhorn only.
- `BNE_SCOT_CANOPY=off`: the Meta / WRI canopy only.
- `BNE_LIDARSCOT_NC=1`: include the non-commercial HES 2010/2016/2016-17 surveys (off by default).
- `BNE_LIDARSCOT_INDEX=<path>` is not a switch; point `LidarScot`'s `index_path` at another index in code.

## Road heights

`roadz`'s `scot` source turns the map's own road parts into `Lines`: ground parts at the DTM, bridge parts
at the DSM. `grading._obs_measured` uses it for Scottish cells (the measured ground road heights); the
built road heights therefore come from the LiDAR, and `observed()` matches the source along a route.
A live test over a covered phase-4 segment at 56.18, -3.93:

```bash
cd server && BNE_LIVE_LIDAR=1 python -m unittest tests.test_roadz_scot_live -v
```

observed road heights `130.88, 136.34, 141.79, 146.27, 150.73, 154.97, 159.10, 164.04, 170.64, 177.23 m`
along the 2 km line, i.e. the profile is on the DTM (the same run's `test_lidarscot_live` gives
`177.23 .. 180.61 m` on its centreline). The LAZ point clouds (exact road/bridge decks) are **not** read
yet; see the roadmap issue.

## Other free elevation sources (deferred)

These were checked for this fork and are not adapters yet:

- **OS Terrain 50** (OGL, 50 m DTM, all GB): a coarse fallback; Mapterhorn and the Scottish DTM are
  better wherever they exist, so no adapter.
- **Copernicus DEM GLO-30** (free DSM, 30 m): Mapterhorn already incorporates Copernicus; a separate
  read would only duplicate it.
- **FABDEM** (CC BY-NC-SA, 30 m bare earth): non-commercial and coarser than the Scottish DTM; deferred
  on both licence and resolution.
- **GEDI L2A/L3 and ICESat-2 ATL08** (NASA, sparse ground/canopy): research-grade sampling, not a
  terrain source at the resolution the road grading needs; deferred.
- **EA / NRW / Northern Ireland LiDAR**: outside Scotland (and Northern Ireland is sparse), so not in
  this fork's focus.
- **HES site surveys**: the 2017 / 2017-sp3 surveys are integrated (OGL); the 2010/2016/2016-17 surveys
  are non-commercial and gated (`BNE_LIDARSCOT_NC=1`).

The decisions are machine-readable in `server/data/elevation_policy.json` and checked by
`tests.test_elevation_policy`.

The roadmap issue tracks these and the LAZ road/bridge-deck work:
<https://github.com/LostInNovo/BeamNG.Earth/issues/1>.

## Tests

```bash
cd server && python -m unittest tests.test_lidarscot -v
cd server && python -m unittest tests.test_roadz_scot -v
cd server && python -m unittest tests.test_elevation_policy -v
cd server && BNE_LIVE_LIDAR=1 python -m unittest tests.test_lidarscot_live tests.test_roadz_scot_live -v
```

The unit tests cover the OS-grid boxes, the projection against PROJ values, Scotland-only coverage, the
dataset preference and gap filling, a z15 tile's shape, canopy = DSM - DTM, the `roadz` `scot` Lines built
from map parts + DTM/DSM, and `observed()` using them. The live tests read a real phase-4 tile and prove
the DTM road profile and the observed road heights.

```python
import lidarscot, netfetch
ls = lidarscot.LidarScot(cache_dir, netfetch.Fetcher(stats_dir=...))
print(ls.sample(56.18, -3.93))       # e.g. (177.2 m, True) from phase 4
```

## Limits / next

- Coverage is patchy, as the publishers' programme is: check the index for a place. `56.18, -3.93`
  (NN80SW) is covered by phase 4 (DTM and DSM), while `56.4, -4.8` is a gap in the current index there,
  so Mapterhorn's heights remain. `LidarScot.covers`/`_candidates` decide before any request.
- The `scot` roadz source measures the map's ground and bridge lines from the DTM/DSM. The LAZ point
  clouds (exact bridge decks and road surfaces) are not read yet; the roadmap issue tracks that.
- The Helmert datum shift is 2-5 m; OSTN15 would need a grid file.
- The files are rehosted nowhere: each player fetches and caches its own copy.
