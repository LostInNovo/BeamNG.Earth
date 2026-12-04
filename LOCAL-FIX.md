# Local fixes (temporary test patches)

A set of local, opt-in workarounds and speedups are applied to this source tree:

1. `server/cip.py` — read the CDN's prebuilt CIP build even though it predates this client's DEM/LiDAR bump.
2. `server/dem.py` — let a data-mode pre-cache use the live Mapterhorn endpoint for z16 DEM tiles instead of
   raising `Unpinned` and retrying 240 times per tile.
3. `server/areas.py`, `server/netfetch.py`, `server/blockcache.py` — parallel idle pre-cache (the "max speed"
   patch) plus its safety fixes.
4. `server/decisions.py` — serialize the shared `pins.json` read-modify-write (the parallel `dec` steps raced).

## 1. CIP override (`server/cip.py`)

The CDN's prebuilt CIP build `77daf2a0b48781b2` (release `2026-11-18.0`) was made before the dev.665
DEM/LiDAR bump. `cip.Archive._check` therefore refuses it with `built by other code (dem, lidar differ)`.
`server/data/cip_pin.json` documents this as a pending rebuild (`tq228`).

`BNE_CIP_ACCEPT_OTHER_CODE=1` makes `Archive._check` log a warning and accept the build; unset, the
behaviour is exactly upstream (refused).

## 2. DEM pre-download endpoint fallback (`server/dem.py`)

The regional Mapterhorn archive for this place (`6-31-19.pmtiles`) is not bound to a readable copy, so the
run is an "endpoint session". For a **pre-download**, the old code refused to take a tile from the
unversioned live endpoint and raised `Unpinned`. Because `Unpinned` subclasses `netfetch.Deferred`, the area
worker retried each z16 tile `FAST_DEFER_TRIES = 240` times at `FAST_DEFER_S = 0.25 s` on 24 threads — which
looked like a freeze at ~80%.

The patch removes `"predownload"` from the two `Unpinned` guards:

- `Dem._fetch_raw` (`dem.py`, the `kind in SPECULATIVE + ("predownload",)` check)
- `Dem._endpoint_standin` (the same check)

so a pre-download falls through to `_endpoint_standin` and fetches the tile from the live endpoint (kept in
the in-memory stand-in cache; the derived mapdata cell is what gets stored). A 404 is remembered as a miss
instead of being retried.

## 3. Idle pre-cache speedups (`server/areas.py`, `server/netfetch.py`, `server/blockcache.py`)

Slow-mode pre-cache was one request at a time. The patch:

- `areas.IDLE_THREADS` (env `BNGE_PRECACHE_THREADS`, default 6; `1` = old behavior): while the player is
  parked, data and lidar steps run up to that many at once. While driving it is one at a time, paced.
- `Areas._run_slow`: the new parked/driving worker pool; geotiles stay serial after data + lidar.
- `netfetch.POOL_IDLE_MAX` 16 → 32: the busiest tile hosts allow 32 concurrent requests.
- `blockcache._ENV_IGNORED` gains `BNGE_PRECACHE_THREADS`: it is scheduling-only and must not change block
  cache keys (otherwise the first max-speed run cold-starts the block cache).
- Safety fixes from review: parked `Deferred` retries use the fast 0.25 s cadence (no false failures from
  sibling workers taking a host slot); `_wait` only extends a longer retry; `_changed`'s throttle is locked;
  fast mode is ended when a slow pass stops early; pool width is capped at 64.
- `server/tests/test_areas.py`: `test_idle_downloads_overlap_and_driving_ones_do_not`.

`run_server_max_speed.bat` (source tree) and `Run built exe (max speed).bat` (built exe) set
`BNGE_SERVER_CORES=8`, `BNGE_CATCHUP_LEND=0.5`, `BNGE_PRECACHE_THREADS=6`, and the road lead 45 s / 7000 m.

## 4. `decisions/pins.json` lock (`server/decisions.py`)

`decisions.pin()` reads, appends and rewrites the shared `pins.json`. The new parallel `dec` steps hit it
together and two `os.replace` calls raced → `[WinError 5] Access is denied` on the `decisions` folder and
false pass failures. A module-level `_PINS_LOCK` now serializes the read-modify-write (50-thread probe: 0
errors, all 50 regions kept).

## Run it

Close BeamNG.Earth **and** BeamNG.drive first, then double-click:

```
Run built exe (max speed).bat
```

(For the CIP/DEM fixes without the speed tuning: `Run built exe (CIP override).bat`.)

It launches the rebuilt one-file app:

```
repo\dist\BeamNG.Earth-1.10.1-beta.exe
```

with `BNE_V2_CIP=on`, the pinned build, and `BNE_CIP_ACCEPT_OTHER_CODE=1`.

The source-tree equivalent is `Run patched source (CIP override).bat`.

Expected in the log:

```
WARNING earthd.cip: cip 77daf2a0b48781b2: reading a build made by other code (dem, lidar differ): BNE_CIP_ACCEPT_OTHER_CODE
```

Prebuilt cells appear under
`%USERPROFILE%\.cache\beamng-earth\mapdata\raw\cip\2026-11-18.0\77daf2a0b48781b2\cells\tiles\`.

## Caveats

- The prebuilt CIP build's DEM/LiDAR are older than this client's; layers the build has no section for
  still fall back to the sources (normal).
- The DEM tiles fetched for a pre-download come from the unversioned endpoint, so they are not part of the
  pinned release. That is deliberate here (it is what live driving already uses).
- These are test workarounds. The real fixes are the pending CIP rebuild (`tq228`) and binding the
  regional Mapterhorn archive / fixing the `Unpinned` retry classification upstream.

## Revert

```
git -C repo checkout -- server/cip.py server/dem.py server/areas.py server/netfetch.py server/blockcache.py server/decisions.py server/tests/test_areas.py
```

`run_server_max_speed.bat` is untracked; delete it too if you do not want the tuning launcher.
