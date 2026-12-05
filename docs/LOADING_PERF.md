# Loading and pre-cache performance

What was measured on the development machine (RTX 3060 Ti, 31.9 GB RAM), and the fixes for the two things that
made every anchor rebuild the world.

## 1. The far-field cache could never heal (`farfin2`)

The far field's finished shapes are kept in the revisit cache as `farfin` items (`server/farrestore.py`). An item's
key held:

- the tile's own revisit key,
- the texture size,
- the material name's length.

It did **not** hold the LOD grid shape. After the game update the kept shapes' `L-1` grid no longer matched the
requested one, so `far_restore` rejected every tile:

```text
far restore: 0 of 8 tiles in 3616 ms; not kept: {'L-1 shape': 8}
```

Worse, `keep()` saw that the stale key already existed (`farrestore.has`) and skipped storing the new shape. Deleting
the `revisit/farfin/` sidecar directory did not help: the records live in the revisit packs, not that folder. Every
anchor therefore rebuilt all ~463 far tiles for ever.

Fix: bump the cache kind to `farfin2` (the old items become invisible). A rebuilt field stores current shapes, and
the next anchor restores instead of regenerating. The proper follow-up is to put the grid shape into
`farrestore.key` itself so a future LOD change invalidates automatically.

**The `farfin2` bump alone was not enough (2026-12-05):** `revisit.SIDE_KINDS` still held `farfin`, so every kept
`farfin2` shape was stored without its `tex.dds`/`mask.dds` sides; `farrestore.locate` found the shape but no
texture and the restore failed (`0 of 32 tiles ... not kept: {'L-1 shape': 32}`). The far field rebuilt at every
anchor and the lookup could stall for 84 s under memory pressure. The kind is now `farfin3`, in `SIDE_KINDS`; a
rebuilt tile also always replaces its kept shape (`blockworker._keep_fin`): skipping the store when the key existed
is what kept a rejected shape for ever.

**What `L-1 shape` actually means (found in the native source):** `native/earthfast/src/host/restore_tiles.rs`
prints that reason when `far_restore_find` returned **None** for the tile — there is no kept `farfin` item under
that tile's key — naming the tile's level; it is not a grid validation. With the sides fix the items are stored
(795 `farfin3` side files from one cold field), so a remaining `0 of N` means the pose/anchor frame or the texture
px differs from the kept tile, not that the shape is bad. A same-anchor reload is the test of the bulk restore.

**Same-frame warm reload (2026-12-05):** the restore chunks put back **28/32, 57/96, 58/96 and 50/53** tiles in
2-5 s each (find 0.2-2.9 s, write 1.4-2.6 s); the whole 474-tile far field was ready in **81.19 s** (build median
1335 ms) against **407 s** cold. That is the `farfin3` fix doing its job: the earlier `0 of 32` was a different
anchor frame, where none of the kept tiles exist. The per-tile `far` cache still serves anything the bulk restore
misses.

## 2. The far field was 537 tiles

The launcher could pass `--far-radius` (server argument). The default radius is ~166 km; the development run asked
for 537 tiles and could take minutes under memory pressure. The fixed launchers use:

```bat
-- --workers 3 --far-radius 90000
```

90 km cuts the field to roughly a third of the tiles while keeping a long distant view.

## 3. Memory / worker layout

- **14 GB** server limit for driving (10 GB and 11 GB were both too tight on a cold rebuild: at 11 GB the server
  reached 13.2 GB, a road-tile worker hit 1461 MB against its 1083 MB ceiling and was replaced mid-job, which stalls
  roads; at 14 GB there are no replacements), 16 GB for Fast pre-cache. 31.9 GB of RAM on the test PC: the game
  keeps ~5 GB. The 140 km/h drive ran at 6.9 GB (peak 7.6), 0 sheds, 0 replacements.
- `--workers 3` for the far-tile pool (the argument's own help: keep <= 3).
- With 20 processes a 10 GB budget gives ~640 MB per worker; far workers using 1-1.3 GB are shed or replaced, so
  fewer, larger workers are better than many small ones.

## 4. Code updates invalidate the pre-cache (now per kind)

The revisit cache's signature includes the server modules' code hash. It used to be one global hash: any edit to
`server/*.py` (even a comment in one module) made every previously done area "done with other cache formats or plan
inputs", so roads, plans and far shapes were rebuilt on the next load.

`revisit.kind_closures()` now fingerprints each cached kind from the modules that name it (`revisit.key("roads", ...)`)
and their imports. A module can declare `REVISIT_KINDS = (...)` when it serves only some kinds:

- `farrestore.py` serves `farfin3` (the far tiles' restore shapes)
- `farfield.py` serves the far kinds (`far`, `fargeo`, `bldfar`, `bldsky`, `brfar`, `farfin3`)

So a far-only edit moves the far items' keys alone; the roads, their plans and the cell facts stay warm. `tools/
build_app.py` writes `REVISIT_IDS` (one fingerprint a kind) so the built exe gets the same behaviour. Do the code
edits first, then the pre-cache: one rebuild, not one per experiment.

Note: a packaged app with no `.py` beside it reads `REVISIT_IDS`; a dev tree always hashes the live sources, so a
stale build-time fingerprint beside the sources can never make an edited kind wrongly warm.

## 5. The menu stayed over a level started from Lua

`core_levels.startLevel` leaves the stock main menu up (the level runs behind it, and its UI pause holds streaming).
`tools/mcp.py:quiet_ui()` now navigates to the `play` route (`ui_router.navigate('play')`, the old
`guihooks ChangeState` without it) as well as closing the BeamNG.Earth welcome page. Every harness calls it.

## 6. High-speed place-to-place stress at 140 km/h

`tools/stress_fast.py` teleports/waits for the world, then repeatedly picks the straightest loaded road 0.7-2.2 km
ahead (Dijkstra on the game navgraph, chord deviation <= 60 m, fastest limit), sets it as the GPS destination and
drives at a fixed speed with the bridge slow-down and soft drag off (we measure streaming, not the guards). It
retargets as new blocks load, writes `samples.jsonl` / `summary.json`, and screenshots every 45 s:

```bash
python tools/stress_fast.py --out C:\Users\Novo\Downloads\BeamNGearth\stress_fast --minutes 8 --kmh 140
```

The summary reports fps, p95/p99, frames over 50/100 ms, average/peak km/h, peak backlog and the road lead
(`lead_road_p10_m`: how far ahead the road tiles were ready; 0 means no road under the car at that poll).

**Result (2026-12-05, patched source, A14/Glen Fruin, 14 GB, guards off):** peak **139.8 km/h** on a 406 m
straight (chord deviation 3 m). The 16 polls at >=120 km/h had **992-1344 m of road ready ahead** and backlog
**0**; the whole run averaged 107.5 fps, p95 13.4 ms. One crash at 31.6 s just past the straight (the road bends;
the deck/edge guards were off by design), then the car stopped. That is the no-slowdown-for-load test: the
streamer kept ahead; what stopped the car was the road, not the loading.

A second run on the far-pump-fixed source (386 polls, 8.8 min of driving) peaked at **139.8 km/h**, had 21 polls
at >=120 km/h with 448-1344 m of road ready and backlog 0, 100.1 fps and p95 14.5 ms over the run. Its cold world
was ready after **457 s**: far **437/437**, roads 61/61, backlog 0. Before `self.s.far_limit()`, the same build
sat at far 0/47 with the far pump dead.

**Final code (also with the imagery set at 192 and the map-data versions memoized):** cold world ready after
**407 s** (far **467/467**, roads 61/61, backlog 0). The drive peaked at **139.1 km/h** on a 525 m straight
(chord deviation 6 m), then 137.2 km/h on a 315 m one; 15 polls were at >=120 km/h with 224-704 m of road ready
and a peak backlog of 27 (the drive was pulling the next tiles itself), average moving speed 104.4 km/h. Frames
at that edge are 20-38 fps (the tile loads), not the 100+ of the fully-loaded stretch.

**Rebuilt player exe (2026-12-05, `E7A5DFF8…397BDF`, 1.10.1-beta):** `tools/build_app.py` bundles the server and
`mod/beamng_earth`, so it carries the Python and Lua fixes. The full offline Lua suite passed (**168/168 modules**).
On that exe: cold world **437 s** (far **437/437**, roads 62/63, backlog 0); the drive peaked at **138.6 km/h**
on a 440 m straight (deviation 4 m), lead 384-992 m and backlog 151 while pulling the next tiles (30.8 fps, p95
46.6 at that edge); the same-anchor reload restored **24/32, 40/96, 65/96, 58/66** tiles in 2-4 s chunks.

**Per-kind index in the player exe (`F83BB276…3E299`):** cold world **478 s** (far **458/458**, roads 62/62,
backlog 0) while the full server suite ran alongside; the short drive peaked at **137.7 km/h** on 303-321 m
straights (deviation 8-10 m), road lead p10 **384 m**, median **576 m**, max 1120 m, zero polls with no road
under the car, backlog 0 then **94** while pulling the next tiles, one crash past the third straight (32.4 fps
under the suite's CPU share). The live cache gained **139 `<pack>.k<tag>.ix`** side indexes (71 non-empty; the
open ones lag a directory listing, the reader uses `os.fstat`).

In the source tree's `detail` near visual the anchor's far-tile layer read 0/47 (its near mesh covers those tiles);
the distant land itself was built as `bldpack` geotiles, 0.01-5 s each, and the drive's road lead/backlog is the
near-streaming measure. The bulk far restore (`farfin3`) was exercised by its unit tests, not by this detail-mode
drive (the mod does not request the anchor far tiles there).

Cold A14/M9 evidence: the first cold road geotiles dominate, not the far field. On the M9 at 56.14,-3.92 the first
geotile took 392.5 s (powerlines 199.5 s, items 88.1 s, build_tile 67.4 s): a cold motorway block is hours of
powerline/OSM work, so the 140 km/h test runs on a warm area (A14) and lets the drive load the next blocks.

## 7. Other loading speed-ups in this pass

- **Graded far tiles**: the graded cap was sized from the whole far pool (`workers * GRADED_SHARE`), so on a big
  machine it reserved 5 slots of the 3 that may actually run while driving; graded tiles wait 6-25 s on map data.
  It now sizes from `min(workers, far_limit())`. The first form called `self.far_limit()` inside
  `Connection._stream` (the far pump) where `self` is the connection, not the server: the AttributeError killed
  the pump and `far_done` never came (test_credits timeouts; the source world stuck at far 0/47). It is
  `self.s.far_limit()`; test_credits is the regression gate for it.
- **Generated-ground memo**: `genground.FAR_SQ_MAX` 32 -> 96. One 1024 m square feeds many adjacent far tiles; at 32
  a cold field re-rendered the forest floor/canopy for its neighbours (~70-100 MB a worker at 96).
- **Fast pre-cache pool**: sized from `BNGE_SERVER_CORES` (the assigned budget) rather than the logical CPU count;
  on SMT or a pinned set the old size oversubscribed every world-phase road geotile.
- **Windows autodrive harness**: `tools/autodrive_perf.py` no longer crashes on `/proc` (the CPU sampler is Linux
  only; on Windows the game's own polls are the measurement).
- **Map-data versions memoized** (`blockworker._md_versions`): every far tile, its restore lookup and every road
  tile asked `MapData.versions()` and several identity functions again; the releases are fixed for the session, so
  it is cached by (map-data object, buildings).
- **Far worker imagery set** 96 -> 192 decoded tiles: one far texture reads 9-16 source tiles and 96 thrashed the
  set on a cold field; ~300-500 MB a worker, inside the 14 GB cap.
- **Elastic pool partial bursts** (`pools.burst_room`): a burst used to start only if *all* its extras fit under
  the memory limit; now it starts `min(extra_n, room // mb)` of them (a big-RAM box under a lower cap could start
  none when two fit). Each extra is still the pool's biggest process estimate, conservatively.
- **Fast pre-cache thread count** (`areas.FAST_THREADS`) comes from `BNGE_PRECACHE_THREADS` (the launchers' own
  setting) instead of a fixed 24, so a 14-core budget runs 14 steps, not 24.
- **Far gate fetch outside the slot** (`earthd.Server.make_tile`): an anchor far tile's photo tiles are fetched
  before `far_gate` is taken. A missing photo used to be downloaded inside the gate and held one of the three
  driving slots for the whole download; the tile's own fetch then hits the imagery cache. Global tiles keep their
  Mercator-frame fetch in the worker.
- **Far import picker** (`farfield.lua` `peekImport`): the queued group tiles are scored and sorted once per
  frame/camera/queue tail, then the imports pop from the sorted list; the old form rescored every queued tile on
  every import (several a frame in a cover, O(n^2)). Settings that move the order reset the cache.
- **Road walk picker** (`roads.lua` `nextWalk`): each queue entry is scored once per player/direction/view and
  its result reused while the caller removes entries one at a time; the old form rescored the whole queue after
  every mesh. An entry whose `what`/`renderOnly` or whose tile was not there yet is scored again.
- **Per-kind, lazy pack index** (`revisitpack`): each pack writes a small `<pack>.k<tag>.ix` side index beside
  the main `.rix`; a process loads only the kinds it asks for (`Store._load_kind`), the main staying canonical
  for prune/merge and for packs written before the side files (filtered on first use). Measured on the 92-pack /
  1.28 GB cache: a far worker (far, fargeo, farfin3) loads **6,801 items in ~60 ms at 21.9 MB RSS**; all nine
  kinds load 10,523 items / 23 MB, where the old all-kind index held **27,599** entries. `tools/measure_pack_index.py`
  prints it.

## Cold vs warm stress test

`tools/ad_stress.py` drives the game's traffic AI through MCP:

```bash
python tools/ad_stress.py --from 56.060377,-4.739258 --via 56.030253,-4.668162 \
    --seconds 90 --speed 30 --out C:\path\to\ad_stress
```

- **cold**: teleport to `--from`, wait for `far.done`, drive at 30 m/s (67 mph) for 90 s, sampling 1 s.
- **via**: teleport elsewhere to evict the first anchor from memory.
- **warm**: teleport back to `--from` and drive again; the `farfin3` restore should make the load much shorter.

`tools/ad_exp.py` is the same idea for one run (parked / legal / fast speed). Both write `samples.jsonl` and
`summary.json`; the summary has load seconds, FPS, p95/p99, frames over 33/50/100 ms, miles, hitch causes and the
peak server backlog.

## Tests

```text
test_decisions 18      OK
test_lidarscot 9       OK
test_roadz_scot 3      OK
test_gpu_service 15    OK (2 skipped without the rebuilt module)
```
