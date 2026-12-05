#!/usr/bin/env python3
"""Time the world server's GPU raster kernels against their CPU paths.

    cd server && python ../tools/bench_gpu_raster.py [--images 2048] [--seam 1024]

Needs the server's modules (`fast`, `colormatch`, `bc7`, `lidarbc`) on the path, which run from `server/`. The
numbers depend on the adapter (print the GPU name first, as the server does) and the GPU's clock: compare ratios
within one run, not across runs. Seam detection is the heavy one (36 rotations); keep it small unless you have
seconds to spare.
"""
import argparse
import logging
import os
import sys
import time
from unittest import mock

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "server"))

import bc7  # noqa: E402
import colormatch as cm  # noqa: E402
import fast  # noqa: E402
import lidarbc  # noqa: E402

EF = fast._ef


def timed(fn, *a, **kw):
    t = time.perf_counter()
    out = fn(*a, **kw)
    return out, time.perf_counter() - t


def bench_bc7(n):
    rng = np.random.default_rng(1)
    rgb = rng.integers(0, 255, (n, n, 3), dtype=np.uint8)
    rgba = np.concatenate([rgb, np.full((n, n, 1), 255, np.uint8)], axis=2)
    _, cpu = timed(bc7.encode, rgb)
    if getattr(EF, "bc7_encode_gpu", None) is None:
        print(f"bc7 {n}^2: CPU {cpu*1e3:.0f} ms")
        return
    _, first = timed(EF.bc7_encode_gpu, [np.ascontiguousarray(rgba)])
    _, warm = timed(EF.bc7_encode_gpu, [np.ascontiguousarray(rgba)])
    print(f"bc7 {n}^2: CPU {cpu*1e3:.0f} ms | GPU {first*1e3:.0f} ms cold, {warm*1e3:.0f} ms warm "
          f"({cpu/warm:.1f}x warm)")


def bench_seam(n):
    rng = np.random.default_rng(3)
    lu = (rng.standard_normal((n, n, 3)) * 0.05 + 0.1).astype(np.float32)
    ls = (lu + rng.standard_normal((n, n, 3)) * 0.02).astype(np.float32)
    w = np.ones((n, n), np.float32)
    if fast.gpu() and getattr(EF, "seam_detect_gpu", None) is not None:
        _, gpu = timed(cm.detect_seams, lu, ls, w)
    else:
        gpu = None
    with mock.patch.object(cm, "_seams_gpu", lambda *a: None):
        _, cpu = timed(cm.detect_seams, lu, ls, w)
    if gpu is None:
        print(f"seams {n}^2 (36 angles): CPU {cpu:.2f} s (no GPU)")
    else:
        print(f"seams {n}^2 (36 angles): CPU {cpu:.2f} s | GPU {gpu:.2f} s ({cpu/gpu:.1f}x)")


def bench_despike(n):
    rng = np.random.default_rng(7)
    h = (rng.random((n, n)) * 30).astype(np.float32)
    h[h > 29.5] = 120.0
    h[::97, ::89] += 40.0
    ok = rng.random(h.shape) > 0.05
    h[~ok] = np.nan
    args = (h, ok, lidarbc.SPIKE_M, lidarbc.TREE_CAP_M)
    _, cpu = timed(fast._ef.dem_despike, *args)
    if getattr(EF, "dem_despike_gpu", None) is None:
        print(f"despike {n}^2: CPU {cpu*1e3:.1f} ms (the module has no GPU despike: rebuild earthfast)")
        return
    for _ in range(2):                       # (the service keeps its buffers: warm is the steady state)
        EF.dem_despike_gpu(*args)
    _, gpu = timed(EF.dem_despike_gpu, *args)
    print(f"despike {n}^2: CPU {cpu*1e3:.1f} ms | GPU {gpu*1e3:.2f} ms ({cpu/gpu:.1f}x)")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--images", type=int, default=2048, help="BC7 image size")
    ap.add_argument("--seam", type=int, default=1024, help="seam detection grid size")
    ap.add_argument("--despike", type=int, default=2048, help="canopy grid size")
    a = ap.parse_args()
    logging.basicConfig(level=logging.WARNING)
    print("gpu:", fast.gpu() or "none (CPU paths)")
    if fast.gpu():
        try:
            print(EF.gpu_info()["describe"])
        except Exception:
            pass
    bench_bc7(a.images)
    bench_seam(a.seam)
    bench_despike(a.despike)


if __name__ == "__main__":
    main()
