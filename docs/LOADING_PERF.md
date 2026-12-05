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

## 2. The far field was 537 tiles

The launcher could pass `--far-radius` (server argument). The default radius is ~166 km; the development run asked
for 537 tiles and could take minutes under memory pressure. The fixed launchers use:

```bat
-- --workers 3 --far-radius 90000
```

90 km cuts the field to roughly a third of the tiles while keeping a long distant view.

## 3. Memory / worker layout

- **11 GB** server limit for driving (10 GB was too tight: far-tile workers reached 1046 MB against a 985 MB
  ceiling and the watchdog replaced them mid-job, stalling the far field at 121/491; with 11 GB there are no
  replacements and the backlog fell from 379 to 38 at the same point), 16 GB for Fast pre-cache.
- `--workers 3` for the far-tile pool (the argument's own help: keep <= 3).
- With 20 processes a 10 GB budget gives ~640 MB per worker; far workers using 1-1.3 GB are shed or replaced, so
  fewer, larger workers are better than many small ones.

## 4. Code updates invalidate the pre-cache

The revisit cache's signature includes the server modules' code hash. Any edit to `server/*.py` (even a comment in
one module) makes every previously done area “done with other cache formats or plan inputs”, so roads, plans and
far shapes are rebuilt on the next load. The a14 world pass is the fast way to redo that on the final build:

```text
close the game, run Run built exe (Pre-cache FAST, GPU fix).bat, then Pre-cache → Fast + Build world 0.4 km
```

Do the code edits first, then the pre-cache: one rebuild, not one per experiment.

## Cold vs warm stress test

`tools/ad_stress.py` drives the game's traffic AI through MCP:

```bash
python tools/ad_stress.py --from 56.060377,-4.739258 --via 56.030253,-4.668162 \
    --seconds 90 --speed 30 --out C:\path\to\ad_stress
```

- **cold**: teleport to `--from`, wait for `far.done`, drive at 30 m/s (67 mph) for 90 s, sampling 1 s.
- **via**: teleport elsewhere to evict the first anchor from memory.
- **warm**: teleport back to `--from` and drive again; the `farfin2` restore should make the load much shorter.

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
