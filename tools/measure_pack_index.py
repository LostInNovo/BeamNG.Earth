#!/usr/bin/env python3
"""Measure the revisit pack index: what one kind loads, its time, and the process RSS.

    python tools/measure_pack_index.py [cache_dir]

The per-kind .ix files mean a far worker reads only the far kinds; older packs (main .rix only) are filtered.
Prints the pack count/bytes, each kind's loaded item count, seconds and working set.
"""
import ctypes
import os
import sys
import time
from ctypes import wintypes

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, "server"))
import revisitpack as rp  # noqa: E402


class _PMC(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]


def rss_mb():
    if os.name != "nt":
        import resource
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0
    c = _PMC()
    c.cb = ctypes.sizeof(c)
    psapi = ctypes.WinDLL("psapi")
    kernel32 = ctypes.WinDLL("kernel32")
    psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PMC), wintypes.DWORD]
    psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    if not psapi.GetProcessMemoryInfo(kernel32.GetCurrentProcess(), ctypes.byref(c), c.cb):
        raise ctypes.WinError()
    return c.WorkingSetSize / 1e6


def main():
    cache = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.expanduser("~"), ".cache", "beamng-earth")
    rp.reset()
    packs, _ = rp.list_packs(cache)
    print(f"cache {cache}")
    print(f"packs {len(packs):,}  index+pack bytes {sum(s for _n, s, _m in packs) / 1e6:,.1f} MB")
    print(f"rss before {rss_mb():,.1f} MB")
    store = rp.store_for(cache)
    loaded = {}
    for kind in ("far", "fargeo", "farfin3", "roads", "roadsg", "plans", "cellfacts", "block", "basephoto"):
        tag = rp.kind_tag(kind)
        if tag in store.kinds:
            continue
        t0 = time.perf_counter()
        store._load_kind(tag)
        dt = time.perf_counter() - t0
        n = len(store.index.get(tag) or {})
        loaded[kind] = n
        print(f"{kind:10s} items {n:8,d}  {dt * 1000:8.1f} ms  rss {rss_mb():,.1f} MB")
    total = sum(loaded.values())
    print(f"loaded kinds {len(loaded)}: {total:,} items, {rss_mb():,.1f} MB working set")
    # (the old index: every entry of the main .rix, all kinds)
    every = sum(len(rp.entries_of(cache, name)) for name, _s, _m in packs)
    print(f"all main .rix entries {every:,} (the pre-per-kind index would hold these)")


if __name__ == "__main__":
    main()
