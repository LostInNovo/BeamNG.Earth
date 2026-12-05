#!/usr/bin/env python3
"""Drive Route 14 by chaining the game's drive_to AI along the route's road points.

    python tools/ad_route.py --area a14 --seconds 240 --speed 25 --step 3 --out C:\\...\\ad_route

The mod's GPS route planner needs map.getMap().nodes; the game builds that navgraph only as the roads arrive, and
`drive_to` snaps to the nearest *loaded* node. So this walks the saved area's route in order, asking the AI to drive
to each road point (skipping a point whose node is not loaded yet), and samples once a second.
"""
import argparse
import json
import math
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import mcp                      # noqa: E402
import autodrive_perf as ad     # noqa: E402


# Route 14's road points, used when the saved area is absent (the game update rewrote the area list).
DEFAULT_ROUTE = [
    (56.030253, -4.668162), (56.032449, -4.673683), (56.033594, -4.67641), (56.03762, -4.691113),
    (56.043696, -4.713214), (56.050231, -4.723783), (56.060377, -4.739258), (56.0673, -4.764278),
    (56.072564, -4.81605),
]


def lua(code):
    return mcp.call("run_lua", {"code": code})


def world_pos(lat, lon):
    return json.loads(lua(r"""
local a = require('beamngEarth/core')._state().anchor
local x, y = a:geodeticToEnu(%r, %r, 0)
local z = be:getSurfaceHeightBelow(vec3(x, y, 1000))
return jsonEncode({x = x, y = y, z = z or 0})
""" % (lat, lon)))


def haversine(a, b, c, d):
    r = 6371000.0
    p1, p2 = math.radians(a), math.radians(c)
    dp, dl = p2 - p1, math.radians(d - b)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--area", default="a14")
    ap.add_argument("--seconds", type=float, default=240.0)
    ap.add_argument("--speed", type=float, default=25.0)
    ap.add_argument("--step", type=int, default=3, help="use every Nth route point")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    areas = os.path.join(os.environ["USERPROFILE"], ".cache", "beamng-earth", "areas", "areas.json")
    doc = (json.load(open(areas, encoding="utf-8")).get("areas") or [])
    area = next((x for x in doc if x.get("id") == a.area), None)
    if area and (area.get("route") or {}).get("lat"):
        lat, lon = area["route"]["lat"], area["route"]["lon"]
    else:
        print("area %s is not in the saved list; using the built-in Route 14 waypoints" % a.area)
        lat = [p[0] for p in DEFAULT_ROUTE]
        lon = [p[1] for p in DEFAULT_ROUTE]
    targets = list(range(0, len(lat), a.step))
    rows = []
    t0 = time.time()
    i = 0
    while time.time() - t0 < a.seconds and i < len(targets):
        k = targets[i]
        try:
            pos = world_pos(lat[k], lon[k])
            r = mcp.call("drive_to", {"pos": pos, "routeSpeed": float(a.speed), "routeSpeedMode": "set",
                                      "driveInLane": "on", "avoidCars": "on", "aggression": 0.6})
            print("target %d/%d (%s): %s" % (k, len(lat) - 1, rows[-1].get("t") if rows else 0, r))
            if "error" in r.lower():
                i += 1
                continue
        except Exception as e:
            print("target %d failed: %s" % (k, e))
            i += 1
            continue
        tgt = (lat[k], lon[k])
        t1 = time.time()
        while time.time() - t1 < 30 and time.time() - t0 < a.seconds:
            t = time.time()
            try:
                p = json.loads(lua(ad.LUA_POLL))
            except Exception as e:
                print("poll failed:", e)
                break
            p["t"] = round(time.time() - t0, 1)
            rows.append(p)
            print("%5.1f s  %5.1f mph  %5.1f fps  p95 %5.1f  backlog %s" % (
                p["t"], p["v"] * 2.23694, 1000 / p["perf"]["avgMs"] if p["perf"].get("avgMs") else 0,
                p["perf"].get("p95") or 0, p.get("backlog")))
            if p.get("lat") and haversine(p["lat"], p["lon"], tgt[0], tgt[1]) < 80:
                break
            time.sleep(max(0.0, 1.0 - (time.time() - t)))
        i += 1
    frames = sum((r["perf"].get("frames") or 0) for r in rows)
    def wavg(k):
        n = sum((r["perf"].get("frames") or 0) for r in rows if r["perf"].get(k) is not None)
        return sum((r["perf"].get(k) or 0) * (r["perf"].get("frames") or 0) for r in rows) / n if n else None
    avg = wavg("avgMs")
    dist = sum(haversine(a1["lat"], a1["lon"], b1["lat"], b1["lon"]) for a1, b1 in zip(rows, rows[1:])
               if a1.get("lat") and b1.get("lat")) if rows else 0
    moving = [r for r in rows if r["v"] >= 0.5]
    summary = {
        "seconds": round(rows[-1]["t"] - rows[0]["t"], 1) if len(rows) > 1 else 0,
        "frames": frames, "fps": round(1000 / avg, 1) if avg else None,
        "p95": wavg("p95") and round(wavg("p95"), 2), "p99": wavg("p99") and round(wavg("p99"), 2),
        "over50": sum((r["perf"].get("over50") or 0) for r in rows),
        "over100": sum((r["perf"].get("over100") or 0) for r in rows),
        "miles": round(dist / 1609.344, 2),
        "mph": round(sum(r["v"] for r in moving) / len(moving) * 2.23694, 1) if moving else 0,
        "peak_backlog": max((r.get("backlog") or 0) for r in rows),
        "targets_done": i,
    }
    with open(os.path.join(a.out, "samples.jsonl"), "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    with open(os.path.join(a.out, "summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=1)
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
