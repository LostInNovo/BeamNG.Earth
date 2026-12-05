#!/usr/bin/env python3
"""Cold-vs-warm far-field stress test through BeamNG's MCP server.

    python tools/ad_stress.py --from 56.060377,-4.739258 --via 56.030253,-4.668162 --seconds 120 --speed 30 --out C:\\...\\ad_stress

Cold: teleport to --from, wait for far.done, then drive the traffic AI at --speed m/s for --seconds, sampling 1 s.
Then teleport to --via (a different anchor, evicting --from's far field from memory), wait for far.done, teleport
back to --from, wait for far.done (the farfin2 cache's restore), and drive again. The two load times and frame
statistics are the comparison: uncached generation vs the cached restore.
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
import ad_exp                   # noqa: E402


def lua(code):
    return mcp.call("run_lua", {"code": code})


def status():
    """Progress from beamngEarth_core._state(): status() itself returns nil while a level reloads, _state() keeps
    the loadProgress (far / roads / trees) and the server backlog."""
    try:
        return json.loads(lua(
            "local s=beamngEarth_core and beamngEarth_core._state and beamngEarth_core._state(); "
            "if not s then return '{}' end "
            "local far=s.loadProgress and s.loadProgress.far; local st=tostring(s.status or ''); "
            "local rd=s.loadProgress and s.loadProgress.roads; "
            "local done=(((far and far[2] and far[2] > 0 and far[1] >= 0.9*far[2]) or not far) "
            "and ((not rd) or rd[2] == 0 or rd[1] >= 0.9*rd[2])) or not st:lower():find('loading'); "
            "return jsonEncode({done=done, status=st, backlog=tonumber(s.serverBacklog) or 0, far=far, "
            "roads=s.loadProgress and s.loadProgress.roads or nil, "
            "trees=s.loadProgress and s.loadProgress.trees or nil})"))
    except Exception:
        return {"done": False, "status": "no status", "backlog": 0}


def wait_level(timeout=300):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            lev = lua("return tostring(getCurrentLevelIdentifier and getCurrentLevelIdentifier())")
            veh = lua("return getPlayerVehicle(0) and 'v' or 'nil'")
            if "beamng_earth" in lev and "v" in veh:
                return time.time() - t0
        except Exception:
            pass
        time.sleep(5)
    return None


def wait_far(timeout=600):
    t0 = time.time()
    st = status()
    while time.time() - t0 < timeout:
        st = status()
        if st.get("done"):
            return time.time() - t0, st
        time.sleep(2)
    return None, st


def drive(seconds, speed, out_rows):
    ad_exp.set_ai("fast", speed)
    t0 = time.time()
    while time.time() - t0 < seconds:
        t = time.time()
        try:
            r = json.loads(lua(ad.LUA_POLL))
        except Exception as e:
            r = {"error": str(e), "v": 0, "perf": {}, "gps": {}, "hitches": {}}
        r["t"] = round(t - t0, 2)
        r["state"] = status()
        out_rows.append(r)
        print("%4.0f s  %5.1f mph  %5.1f fps  p95 %5.1f  backlog %s  far %s" % (
            r["t"], r.get("v", 0) * 2.23694,
            1000 / r["perf"]["avgMs"] if r.get("perf", {}).get("avgMs") else 0,
            r.get("perf", {}).get("p95") or 0, r["state"].get("backlog"),
            r["state"].get("far")))
        # a crash or a lost vehicle: put it back at the phase's start and carry on
        if r.get("error") or r.get("damage", 0) > 1500:
            print("  reset:", r.get("error") or ("damage %.0f" % r["damage"]))
            try:
                lua("local v=getPlayerVehicle(0); if v then v:queueLuaCommand('ai.setMode(\"stop\")') end")
            except Exception:
                pass
            ad_exp.teleport(*STARTPOINT[0:2])
            time.sleep(4)
            ad_exp.set_ai("fast", speed)
        time.sleep(max(0.0, 1.0 - (time.time() - t)))


def stats(rows, load_s):
    frames = sum((r.get("perf", {}).get("frames") or 0) for r in rows)
    def wavg(k):
        n = sum((r["perf"].get("frames") or 0) for r in rows if r.get("perf", {}).get(k) is not None)
        return sum((r["perf"].get(k) or 0) * (r["perf"].get("frames") or 0) for r in rows) / n if n else None
    avg = wavg("avgMs")
    moving = [r for r in rows if r.get("v", 0) >= 0.5]
    dist = sum(math.hypot(b["x"] - a["x"], b["y"] - a["y"]) for a, b in zip(rows, rows[1:])
               if a.get("anchor") == b.get("anchor") and math.hypot(b["x"] - a["x"], b["y"] - a["y"]) < 200)
    causes = {}
    for r in rows:
        hs = r.get("hitches") or []
        for h in (hs.values() if isinstance(hs, dict) else hs):
            mod = h.get("mod") or {}
            c = ("mod." + max(mod, key=mod.get)) if mod and max(mod.values()) >= 0.4 * h["ms"] else "engine"
            n, w = causes.get(c, (0, 0))
            causes[c] = (n + 1, max(w, h["ms"]))
    return {
        "load_s": round(load_s, 1) if load_s is not None else None,
        "seconds": round(rows[-1]["t"] - rows[0]["t"], 1) if len(rows) > 1 else 0,
        "frames": frames, "fps": round(1000 / avg, 1) if avg else None,
        "ms": {"avg": avg and round(avg, 2), "p95": wavg("p95") and round(wavg("p95"), 2),
               "p99": wavg("p99") and round(wavg("p99"), 2)},
        "over": {k: sum((r.get("perf", {}).get(k) or 0) for r in rows) for k in ("over33", "over50", "over100")},
        "miles": round(dist / 1609.344, 2), "mph": round(sum(r["v"] for r in moving) / len(moving) * 2.23694, 1) if moving else 0,
        "peak_backlog": max((r.get("state", {}).get("backlog") or 0) for r in rows),
        "far_progress": (rows[-1].get("state", {}).get("far") if rows else None),
        "hitches": {k: list(v) for k, v in sorted(causes.items(), key=lambda kv: -kv[1][0])},
    }


STARTPOINT = [0.0, 0.0]


def phase(a, label, point):
    STARTPOINT[0], STARTPOINT[1] = point
    print("=== %s: teleport to %s,%s ===" % (label, point[0], point[1]))
    for _ in range(10):
        r = ad_exp.teleport(point[0], point[1])
        if r and "teleported" in r:
            break
        time.sleep(4)
    load_s, st = wait_far()
    print("=== %s: far ready in %s s: %s ===" % (label, load_s, st))
    rows = []
    drive(a.seconds, a.speed, rows)
    s = stats(rows, load_s)
    s["label"] = label
    with open(os.path.join(a.out, label + "_samples.jsonl"), "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    return s


def main():
    global STARTPOINT
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="start", type=ad.latlon, required=True)
    ap.add_argument("--via", dest="via", type=ad.latlon, required=True)
    ap.add_argument("--seconds", type=float, default=120.0)
    ap.add_argument("--speed", type=float, default=30.0, help="m/s (30 = 67 mph)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    w = wait_level()
    print("level ready after", w, "s")
    cold = phase(a, "cold", a.start)
    print("warming with", a.via)
    phase(a, "via", a.via)
    warm = phase(a, "warm", a.start)
    summary = {"cold": cold, "warm": warm}
    with open(os.path.join(a.out, "summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=1)
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
