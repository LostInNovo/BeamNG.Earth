#!/usr/bin/env python3
"""Autodrive performance experiments on Windows through BeamNG's MCP server.

The repo's tools/autodrive_perf.py needs the game navgraph (0 nodes on this custom map) and /proc (Linux); this
drives the player vehicle with the game's own traffic AI instead, polls the mod's perfmon once a second, and
writes samples/summary.

    python tools/ad_exp.py --name parked --mode park --seconds 30 --out C:\\...\\ad_parked
    python tools/ad_exp.py --name legal  --mode legal --seconds 120 --out C:\\...\\ad_legal
    python tools/ad_exp.py --name fast   --mode fast --speed 30 --seconds 120 --out C:\\...\\ad_fast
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
import autodrive_perf as ad     # noqa: E402  (LUA_POLL, latlon)


def lua(code):
    return mcp.call("run_lua", {"code": code})


AI = {
    "park": 'ai.setMode("stop")',
    "legal": 'ai.setMode("traffic"); ai.setSpeedMode("legal"); ai.setAggression(0.6)',
    "fast": 'ai.setMode("traffic"); ai.setSpeedMode("set"); ai.setSpeed({speed}); ai.setAggression(0.6)',
}


def set_ai(mode, speed):
    code = AI[mode].format(speed=float(speed))
    return lua("local v=getPlayerVehicle(0); if not v then return 'no veh' end "
               "v:queueLuaCommand(%r); return 'ok'" % code)


def teleport(lat, lon):
    """Teleport, then keep the car on the surface: the height sampled before the uncached ground exists can be
    hundreds of metres off (-1343 m against a 126 m surface at the first stress point), and the car then floats or
    falls through the void until the terrain arrives."""
    r = lua(r"""
local v = getPlayerVehicle(0)
local st = beamngEarth_core and beamngEarth_core._state and beamngEarth_core._state()
local a = st and st.anchor
if not (v and a and a.geodeticToEnu) then return 'no anchor' end
local x, y = a:geodeticToEnu(%r, %r, 0)
local z = be:getSurfaceHeightBelow(vec3(x, y, 1000))
spawn.safeTeleport(v, vec3(x, y, ((z and z > -1e6) and z or 0) + 2), quatFromDir(vec3(1,0,0), vec3(0,0,1)))
return 'teleported'
""" % (lat, lon))
    for _ in range(60):
        s = lua(r"""
local v = getPlayerVehicle(0)
if not v then return 'no veh' end
local p = v:getPosition()
local z = be:getSurfaceHeightBelow(vec3(p.x, p.y, 1000))
if not z or z < -1e6 then return 'wait' end
if math.abs(p.z - z) > 3 then
  spawn.safeTeleport(v, vec3(p.x, p.y, z + 2), quatFromDir(vec3(1,0,0), vec3(0,0,1)))
  return 'lift'
end
return 'ok'
""")
        if s in ("ok", "no veh"):
            return r + " / " + s
        time.sleep(1.0)
    return r + " / unsettled"


def summarize(rows):
    frames = sum(r.get("perf", {}).get("frames") or 0 for r in rows)
    def wavg(k):
        n = sum(r["perf"].get("frames") or 0 for r in rows if r["perf"].get(k) is not None)
        return sum((r["perf"].get(k) or 0) * (r["perf"].get("frames") or 0) for r in rows) / n if n else None
    dist = sum(math.hypot(b["x"] - a["x"], b["y"] - a["y"]) for a, b in zip(rows, rows[1:])
               if a.get("anchor") == b.get("anchor") and math.hypot(b["x"] - a["x"], b["y"] - a["y"]) < 200)
    avg = wavg("avgMs")
    moving = [r for r in rows if r["v"] >= 0.5]
    causes = {}
    for r in rows:
        hs = r.get("hitches") or []
        for h in (hs.values() if isinstance(hs, dict) else hs):
            mod = h.get("mod") or {}
            cause = ("mod." + max(mod, key=mod.get)) if mod and max(mod.values()) >= 0.4 * h["ms"] else "engine"
            n, w = causes.get(cause, (0, 0))
            causes[cause] = (n + 1, max(w, h["ms"]))
    return {
        "polls": len(rows), "seconds": round(rows[-1]["t"] - rows[0]["t"], 1) if len(rows) > 1 else 0,
        "frames": frames, "fps": round(1000 / avg, 1) if avg else None,
        "ms": {"avg": avg and round(avg, 2), "p50": wavg("p50") and round(wavg("p50"), 2),
               "p95": wavg("p95") and round(wavg("p95"), 2), "p99": wavg("p99") and round(wavg("p99"), 2),
               "max": max((r["perf"].get("maxMs") or 0) for r in rows)},
        "over": {k: sum(r["perf"].get(k) or 0 for r in rows) for k in ("over33", "over50", "over100")},
        "miles": round(dist / 1609.344, 2),
        "mph": round(sum(r["v"] for r in moving) / len(moving) * 2.23694, 1) if moving else 0,
        "hitches": {k: list(v) for k, v in sorted(causes.items(), key=lambda kv: -kv[1][0])},
        "lead_m": round(min((r["lead"]["arrived"] for r in rows if r.get("lead")), default=-1)),
        "backlog": max((r.get("backlog") or 0) for r in rows),
        "guard": {m: sum(1 for r in rows if r.get("guard") == m) for m in ("warn", "hold")},
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--mode", choices=sorted(AI), default="legal")
    ap.add_argument("--speed", type=float, default=25.0, help="m/s for --mode fast")
    ap.add_argument("--seconds", type=float, default=120.0)
    ap.add_argument("--from", dest="start", type=ad.latlon, help="lat,lon to teleport to first")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    if a.start:
        print(teleport(*a.start))
        time.sleep(3)
    print(set_ai(a.mode, a.speed))
    rows = []
    t0 = time.time()
    with open(os.path.join(a.out, "samples.jsonl"), "w", encoding="utf-8") as f:
        while time.time() - t0 < a.seconds:
            t = time.time()
            try:
                r = json.loads(lua(ad.LUA_POLL))
            except Exception as e:
                print("poll failed:", e)
                break
            r["t"] = round(t - t0, 2)
            rows.append(r)
            f.write(json.dumps(r) + "\n")
            f.flush()
            print("%5.0f s  %5.1f mph  %5.1f fps  p95 %5.1f ms  backlog %s  lead %s" % (
                r["t"], r["v"] * 2.23694, 1000 / r["perf"]["avgMs"] if r["perf"].get("avgMs") else 0,
                r["perf"].get("p95") or 0, r.get("backlog"), (r.get("lead") or {}).get("arrived")))
            time.sleep(max(0.0, 1.0 - (time.time() - t)))
    summary = summarize(rows)
    summary["name"] = a.name
    with open(os.path.join(a.out, "summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=1)
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
