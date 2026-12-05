#!/usr/bin/env python3
"""Run the full server unittest discovery, excluding one module that hangs on an external dependency.

test_cip_world's setUp imports duckdb through pois_parquet; on this Windows box that import sits in
importlib._path_stat for over 20 minutes (py-spy stack), so the module is skipped here and reported.
Everything else runs in one process; the exit status is 0 only when every run test passed.

    python tools/run_server_tests.py [--skip name ...]
"""
import argparse
import os
import sys
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER = os.path.join(HERE, "server")
TESTS = os.path.join(SERVER, "tests")


def walk(suite):
    for t in suite:
        if isinstance(t, unittest.TestSuite):
            yield from walk(t)
        else:
            yield t


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip", action="append", default=[])
    a = ap.parse_args()
    skip = [s if not s.startswith("test_") else s for s in a.skip] or ["test_cip_world"]
    if "test_cip_world" not in skip:
        skip.append("test_cip_world")
    sys.path.insert(0, SERVER)
    sys.path.insert(0, TESTS)
    os.chdir(SERVER)
    loader = unittest.TestLoader()
    suite = loader.discover(TESTS, pattern="test_*.py", top_level_dir=TESTS)
    tests = [t for t in walk(suite) if not any(t.id().startswith(s + ".") for s in skip)]
    print(f"running {len(tests)} tests; skipped: {', '.join(skip)}", flush=True)
    result = unittest.TextTestRunner(verbosity=1).run(unittest.TestSuite(tests))
    print(f"SUMMARY tests={result.testsRun} failures={len(result.failures)} errors={len(result.errors)} "
          f"skipped={len(result.skipped)}", flush=True)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
