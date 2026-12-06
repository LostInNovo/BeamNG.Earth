# This fork

This is a working fork of [TecnaGamer/BeamNG.Earth](https://github.com/TecnaGamer/BeamNG.Earth).

Its focus is the **available data for Switzerland and Scotland**:

- **Switzerland** — the Swiss sources BeamNG.Earth can use (swisstopo elevation / orthophoto
  coverage where the app supports it).
- **Scotland** — the Scottish sources that are actually reachable (OSM, Scottish LiDAR / DEM
  coverage, and the regional elevation data), plus the fixes needed to pre-cache those areas.

The `precache-fixes` branch holds the local fixes used for those regions:

1. **CIP overflow** — accept the CDN's prebuilt CIP build while it awaits its rebuild
   (upstream issue #1626).
2. **DEM pre-download fallback** — use the live Mapterhorn endpoint for z16 DEM tiles instead
   of raising `Unpinned` and retrying 240 times per tile (upstream issue #1627).
3. **Parallel idle pre-cache** — `IDLE_THREADS` / `BNGE_PRECACHE_THREADS` (default 6) while
   parked, one at a time while driving; larger HTTP idle pool.
4. **`decisions/pins.json` lock** — the parallel `dec` steps no longer race `os.replace`.
5. **`BNGE_PRECACHE_THREADS` cache-key exemption** — the scheduling setting does not cold-start
   the block cache.
6. **Scottish LiDAR terrain, canopy and road heights** — the public-sector DTM/DSM from the Scottish
   Remote Sensing Portal's `srsp-open-data` bucket, read by COG ranges and cached; index in
   `server/lidarscot_index.json.gz`, reader in `server/lidarscot.py`, a `roadz` `scot` source for the
   map's ground/bridge lines, docs in `docs/SCOTLAND_LIDAR.md`.
7. **Loading speed** — the far-field cache kind `farfin2` (the old `farfin` shapes were rejected as `L-1 shape`
   and `keep()` then skipped storing new ones, so every anchor rebuilt ~463 tiles), a 90 km `--far-radius` in the
   launchers, and the cold/warm stress harness in `tools/ad_stress.py`; docs in `docs/LOADING_PERF.md`.

8. **Bridges that join the road (2026-12, branch `claude/scotland-bridges-perf`, on 1.11.1-beta)** — a deck
   keeps the height of the road beside each end (Scottish LiDAR), climbs to a brow a third of the way along and
   never sags (`BNE_DECK_BROW`, `roads.brow_deck`); trunk and motorway ends keep the abutment fill so the road
   climbs on to the bridge (`BNE_ABUT_FILL_MAJOR`); a bridge and the road it meets leave their joint along one
   heading (`BNE_CORNER_ROUND`, `roads.Placement.corners`); hilltops keep their crest (`BNE_CREST_KEEP`); a stream
   under a road gets a culvert, not a launch ramp (`riverlines._culverts`); a Scottish road cell with a bridge no
   longer fails to read (`roadz._scot`). `tools/air_tracker.py` logs every launch into the air.

These are local workarounds, not upstream releases; the two upstream issues have the real fixes.

## Working on this fork

```bash
git clone https://github.com/LostInNovo/BeamNG.Earth.git
cd BeamNG.Earth
git checkout precache-fixes
```

The upstream repository is `TecnaGamer/BeamNG.Earth` (keep it as `upstream`). The fixes are based on
`v1.10.1-beta.dev.671`, the build they were tested with.

9. **A road meets a deck of another width tapers to it, with a service way at the joint too** (`roads._side_road_tapers`,
   `BNE_SIDE_TAPER`). The A85 at Loch Awe: a 9.6 m, two lane approach met the mapped 5.8 m one lane (alternating)
   deck head on because a 200 m service road's bridge starts at the same vertex, which the taper kernel counts as a
   junction. Service ways and tracks no longer count; the road tapers to the deck's width over 12 m per metre of change.
