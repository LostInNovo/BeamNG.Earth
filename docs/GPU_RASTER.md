# GPU raster work in the world server

The server already has a headless **wgpu** service (`native/earthfast/src/gpu.rs`: Vulkan / DX12 / Metal, no CUDA
dependency) with a CPU fallback. This page records what runs there, what was measured on the development machine,
and which map-making passes are worth moving next.

## What already runs on the GPU

| Kernel | Caller | Work |
|---|---|---|
| `seam_detect` | `server/colormatch.py` (`detect_seams`) | the 36-angle rotated step filter, box sums, segment medians, agreement and S2 gate, best angle per cell |
| `bc7_encode` | `server/bc7.py` (`encode`, `dds`) | BC7 mode-6 blocks of the terrain base-colour photo |
| `bc1_encode` | far textures | BC1 blocks of mip levels |
| `mips` | `server/bc7.py` | RGBA integer mip chains |

Everything is gated: `BNGE_GPU=0` turns the device off; `BNGE_GPU_OWNER` keeps the device in the server's main
process only; on a Steam Deck the kernels run only while parked or loading (`gpu_allowed`). Submissions are kept
short and waited for, so the game's frames get the GPU between them.

## Measured on an RTX 3060 Ti (2026-12-04, Windows, Vulkan)

| Pass | Size | CPU | GPU | Speed-up |
|---|---|---|---|---|
| `seam_detect` (36 angles) | 1024² | 26.98 s | 0.79 s | **34×** |
| `seam_detect` (36 angles) | 2048² | 109.9 s | 2.05 s | **54×** |
| BC7 encode | 2048² photo | 20 ms | 175 ms cold / **8 ms warm** | 2.6× warm (first call builds the device + buffers) |
| canopy despike (prototype, same rule) | 512² | 22.7 ms | 0.07 ms kernel / 0.68 ms incl. copy | 10–34× incl. copy |
| canopy despike (prototype) | 2048² | 325 ms | 0.54 ms kernel / 6.9 ms incl. copy | **47× incl. copy** |
| canopy despike (prototype) | 4096² | 1209 ms | 1.80 ms kernel / 18.2 ms incl. copy | **66× incl. copy** |

The canopy prototype was first written as a CUDA kernel (cuPy) and then as the same WGSL in a standalone wgpu
program; the WGSL output is **bit-identical** to `regionaldem.rs`'s `dem_despike` (max difference 0.0, same NaNs),
which is why it can replace the CPU path without changing the terrain.

### The integrated kernel (Rust service, measured warm, 2026-12-05)

| Size | CPU | `dem_despike_gpu` | Speed-up |
|---|---|---|---|
| 512² | 28.5 ms | 9.4 ms | 3.0× |
| 1024² | 113.4 ms | 32.0 ms | 3.5× |
| 2048² | 425.4 ms | 109.6 ms | 3.9× |
| 4096² | 1673.4 ms | 424.8 ms | 3.9× |

That is lower than the prototype because each Python call still uploads the heights and validity grid and downloads
the result (~48 MB round trip at 2048²); the kernel itself is ~1 ms. A fused `DSM − DTM → clip → despike` kernel
would keep the arrays on the device and remove the round trip — the next step, not this one. The prototype's higher
figures (15–47×) are with resident buffers, which is what a fused kernel would see.

## The kernel added to the service

`dem_despike` (`gpu.rs`, binding `earthfast.dem_despike_gpu`, Python glue `lidarbc.despike`) is the canopy filter:

* for each pixel, the median of the valid 3 × 3 neighbourhood;
* a value more than `SPIKE_M` above that median, or above `TREE_CAP_M`, is replaced by the median (capped);
* invalid cells and NaNs are skipped, the same as the Rust CPU kernel.

`server/lidarbc.py` uses it when the module has the binding and the device is allowed, and falls back to
`earthfast.dem_despike` on any failure. `server/maprasters.py`'s Scottish canopy (`DSM − DTM` per cell band) goes
through the same function, so a 2048² canopy cell no longer spends ~0.3 s in the filter (and 4096² ~1.2 s).

## Candidate inventory (2026-12-05)

The rule that decides these: a kernel wins on the GPU only when its per-pixel maths is heavy enough to pay the
upload/download, or when several steps are **fused** so the arrays never leave the device. Small elementwise passes
lose to Rust/ISPC on the CPU.

| Pass | Where | Why it is / is not a candidate |
|---|---|---|
| BC7 terrain base photo | `imagery` → `bc7` | **already GPU** |
| Seam detection (36 angles) | `colormatch` | **already GPU** (34–54×) |
| Canopy DSM−DTM + despike | `lidarscot` / `lidarbc` | **already GPU** (despike; ~3–4× warm, transfer-bound) |
| Far-texture BC1 blocks + mips | `imagery.encode_dds` / `bc1fast.rs` | **not a candidate: tried and reverted.** The docstring records that ISPC on the CPU beats the GPU round trip (“no GPU here since 287”). |
| DEM blend | `dem._blend` (Rust) | no: ~3 ms per 512² tile; transfer would dominate |
| LiDAR / DEM COG sampling | `lidarscot`, `dem` | no: compressed-block decode and network are the cost, not the sampling maths |
| Ground shading / relight (`gen_ground_pair`, `gg_relight`) | `genground.rs`, `ggshade.rs` | **best remaining candidate**: 0.4–2.5 s of CPU per 512² far tile, per-pixel noise / sun sweep / unsharp; the input is ~1 MB. Worth a fused GPU prototype. |
| Region masks, box/region means | `gg_regions`, `ggshade` | possible (separable box sums, morphology), but transfer-heavy unless fused into the shading pass |
| Land-cover / vegetation masks | `landcover`, `vegmask`, `natural` | possible; small rasters, transfer likely wins for the CPU |
| Snow fields | `snowground`, `snowpack`, `snowfield` | possible; optional (winter) and raster-shaped |
| Deshadow / shadow maps | `deshadow.rs` | possible; raster sweep, measure first |
| Cliff / terrain shading | `cliff*`, `terrainblock` | mostly geometry; only the raster shading parts are GPU-shaped |
| Road / tree topology, junctions, grading, deck seating, route planning | `roadsys`, `grading`, `decks`, `junctions`, `areas` | **no**: branchy, pointer-heavy, sequential graph work |
| Overture / OSM parsing, parquet row groups | `overture`, `osm*` | no: I/O and parsing |
| Network, COG ranges, disk cache | `netfetch`, `rangeread` | no GPU work at all |

### What that means for “make preloading fast”

The far-tile log makes the split visible:

```text
genground: far render 512 px in 4088 ms (process cpu 734 ms): inputs 3547 ms, gen_ground_pair 434 ms
genground: far render 512 px in 5468 ms (process cpu 828 ms): inputs 3604 ms, gen_ground_pair 1299 ms
```

Even if the shading kernel became free, the wall time is dominated by **inputs** (network, DEM/imagery, other
workers) and by road/tree topology. The preload speed-up comes from the FAST profile (cores, RAM, CIP accepted,
decisions fix), not from the GPU. The GPU can remove the 0.4–2.5 s shading tail and smooth the far field while
driving; it cannot remove the input waits or the road graph.

## What is not worth moving

* **Road / building topology** (Overture parsing, junctions, level ranges, grading, bridge seating) is branchy,
  pointer-heavy and sequential. It stays in Rust on the CPU.
* **Network and disk** (Overture row groups, OSM shards, COG ranges, tile downloads) are not GPU work. They dominate
  a fresh area's wall time.
* **`dem_blend`** is already only ~2.9 ms for a 512² tile and ~8.2 ms for 1024² (Rust, CPU): moving it would mostly
  add transfer latency. The canopy filter was the meaningful regular-grid cost.

## Running the benchmark

```bash
cd server && python ../tools/bench_gpu_raster.py
```

It prints the CPU and GPU times for seam detection, BC7 and (when the built module has it) the canopy despike.
The GPU despike test is `server/tests/test_gpu_service.py::DespikeTest` (skipped until `earthfast` is rebuilt with
the binding).
