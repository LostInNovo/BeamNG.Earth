#!/usr/bin/env python3
"""Build server/lidarscot_index.json.gz: the Scottish Remote Sensing Portal's public LiDAR DTM/DSM
GeoTIFFs, indexed by their OS-grid square.

    python tools/build_lidarscot_index.py [--out PATH]

Source: the public S3 bucket `srsp-open-data` (eu-west-2, no credentials), prefix `lidar/`.
Only the DTM and DSM products are indexed (the LAZ point clouds are not read yet). The index is a
gzipped JSON {"built": <epoch>, "entries": [[key, product, dataset, res_m, year, licence, e, n, size],
...]}, the boxes in EPSG:27700. Re-run this when the portal publishes new blocks; the app also reads
a stale index until this is refreshed.

The filenames name their OS grid square: `NN80SW_50CM_DTM_PHASE4.tif` is the 5 km SW quadrant of the
10 km square NN80; `NG2004_50cm_DTM_ScotlandNationalLiDAR.tif` is the 1 km square NG 20 04.
"""
import argparse
import gzip
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "server", "lidarscot_index.json.gz")
BASE = "https://srsp-open-data.s3.eu-west-2.amazonaws.com/"
NS = "{http://s3.amazonaws.com/doc/2006-03-01/}"
UA = "BeamNG.Earth lidarscot index builder"

sys.path.insert(0, os.path.join(ROOT, "server"))
from scotgrid import grid_box       # noqa: E402

# (dataset, S3 prefix, year, licence, default resolution m). HES is left out: its sites are small and
# mostly under the Non-Commercial Government Licence; add it with a licence check if you want it.
DATASETS = [
    ("phase-1", "lidar/phase-1", 2012, "OGL", 1.0),
    ("phase-2", "lidar/phase-2", 2014, "OGL", 1.0),
    ("phase-3", "lidar/phase-3", 2019, "OGL", 1.0),
    ("phase-4", "lidar/phase-4", 2020, "OGL", 0.5),
    ("phase-5", "lidar/phase-5", 2021, "OGL", 0.5),
    ("phase-6", "lidar/phase-6", 2022, "OGL", 0.5),
    ("national", "lidar/national-lidar-programme", 2026, "OGL", 0.5),
    ("coastal", "lidar/coastal/coastal-2025-2026", 2026, "OGL", 0.5),
    ("outer-hebrides", "lidar/outer-hebrides/2019", 2019, "OGL", 0.25),
    ("orkney", "lidar/orkney-islands-council-23", 2023, "OGL", 0.5),
    # Historic Environment Scotland (Rae Project): the 2017 and 2017-sp3 surveys are OGL v3; the
    # 2010/2016/2016-17 Fugro/Blom surveys are Non-Commercial Government Licence, kept in the index
    # but gated by BNE_LIDARSCOT_NC (off by default).
    ("hes-2017", "lidar/hes/hes-2017", 2017, "OGL", 0.25),
    ("hes-2017sp3", "lidar/hes/hes-2017sp3", 2017, "OGL", 0.5),
    ("hes-2016", "lidar/hes/hes-2016", 2016, "NC", 0.25),
    ("hes-2016-2017", "lidar/hes/hes-2016-2017", 2017, "NC", 0.25),
    ("hes-2010", "lidar/hes/hes_2010", 2010, "NC", 0.25),
    ("hes-2010s10", "lidar/hes/hes-2010s10", 2010, "NC", 0.5),
]


def _listing(prefix):
    """The keys under a prefix (paginated S3 ListObjectsV2)."""
    token = None
    while True:
        q = {"list-type": "2", "prefix": prefix, "max-keys": "1000"}
        if token:
            q["continuation-token"] = token
        req = urllib.request.Request(BASE + "?" + urllib.parse.urlencode(q),
                                     headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=60) as r:
            root = ET.fromstring(r.read())
        for c in root.findall(NS + "Contents"):
            yield c.findtext(NS + "Key") or ""
        token = root.findtext(NS + "NextContinuationToken")
        if root.findtext(NS + "IsTruncated") != "true" or not token:
            return


def _entry(key, dataset, year, licence, default_res, product):
    name = key.rsplit("/", 1)[-1]
    if not name.lower().endswith((".tif", ".tiff")):
        return None
    box = grid_box(name.split("_", 1)[0])
    if box is None:
        return None
    res = default_res
    for part in name.split("_"):
        m = re.fullmatch(r"(\d+(?:\.\d+)?)(CM|M)", part, re.I)
        if m:
            res = float(m.group(1)) / (100.0 if m.group(2).upper() == "CM" else 1.0)
            break
    return [key, product, dataset, res, year, licence, box[0], box[1], box[2]]


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default=OUT)
    a = ap.parse_args()
    entries = []
    for dataset, base, year, licence, res in DATASETS:
        for product in ("dtm", "dsm"):
            prefix = f"{base}/{product}/"
            got = 0
            for key in _listing(prefix):
                e = _entry(key, dataset, year, licence, res, product)
                if e is not None:
                    entries.append(e)
                    got += 1
            print(f"{dataset:15s} {product}: {got}", flush=True)
    entries.sort(key=lambda e: (e[1], e[2], e[0]))
    with gzip.open(a.out, "wt", encoding="utf-8") as f:
        json.dump({"built": int(time.time()), "entries": entries}, f, separators=(",", ":"))
    print(f"{len(entries)} entries -> {a.out} ({os.path.getsize(a.out) / 1024:.0f} kB)")


if __name__ == "__main__":
    sys.exit(main())
