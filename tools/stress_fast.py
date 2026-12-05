#!/usr/bin/env python3
"""High-speed place-to-place stress: wait for the cold world, pick the straightest loaded road ahead, drive it at
140 km/h with the bridge slow-down off, and retarget as the world loads new blocks. Samples fps/p95/backlog/lead.

    python stress_fast.py --out C:\\...\\stress_fast --minutes 6 --kmh 140

Writes samples.jsonl / summary.json under --out; screenshots are the game's own mcp captures.
"""
import argparse
import heapq
import json
import math
import os
import sys
import time

repo = r"C:\Users\Novo\Downloads\BeamNGearth\repo"
sys.path.insert(0, repo + r"\tools")
import mcp
import autodrive_perf as ad

NODES_LUA = r"""
local m = map.getMap()
local v = getPlayerVehicle(0)
local a = require('beamngEarth/core')._state().anchor
if not (m and m.nodes and v and a) then return '{}' end
local p = v:getPosition()
local out = {}
for id, n in pairs(m.nodes) do
  if n.pos then
    local links = {}
    for other, e in pairs(n.links or {}) do
      local o = m.nodes[other]
      if o and o.pos then
        links[#links+1] = {to=tostring(other), x=o.pos.x, y=o.pos.y, speed=tonumber(e.speedLimit) or 0}
      end
    end
    out[#out+1] = {id=tostring(id), x=n.pos.x, y=n.pos.y, z=n.pos.z, links=links}
  end
end
local la, lo = a:enuToGeodetic(p.x, p.y, 0)
return jsonEncode({player={x=p.x, y=p.y, z=p.z, lat=la, lon=lo}, nodes=out})
"""

STATE_LUA = r"""
local s = (beamngEarth_core and beamngEarth_core._state and beamngEarth_core._state()) or {}
local lp = s.loadProgress or {}
local m = map.getMap()
local n = 0
for _ in pairs((m and m.nodes) or {}) do n = n + 1 end
local v = getPlayerVehicle(0)
local p = v and v:getPosition()
local ob = v and map.objects and map.objects[v:getId()]
return jsonEncode({anchor=s.anchorId, far=lp.far, roads=lp.roads, backlog=s.serverBacklog, status=tostring(s.status),
  nodes=n, x=p and p.x, y=p and p.y, z=p and p.z, surf=p and be:getSurfaceHeightBelow(vec3(p.x,p.y,1000)),
  speed=v and math.sqrt(v:getVelocity().x^2+v:getVelocity().y^2) or 0, damage=ob and ob.damage or 0})
"""


def lua(code):
    return mcp.call("run_lua", {"code": code})


def state():
    try:
        got = json.loads(lua(STATE_LUA))
        return got if isinstance(got, dict) else {}
    except BaseException:
        return {}


def graph():
    got = json.loads(lua(NODES_LUA))
    if isinstance(got, str):
        got = json.loads(got)
    return got


def dijkstra(by, start, cap=2500.0):
    dist, prev = {start["id"]: 0.0}, {}
    pq = [(0.0, start["id"])]
    while pq:
        d, u = heapq.heappop(pq)
        if d > dist.get(u, 1e30) + 1e-9 or d > cap:
            continue
        for ln in by[u]["links"]:
            v = ln["to"]
            if v not in by:
                continue
            length = math.hypot(ln["x"] - by[u]["x"], ln["y"] - by[u]["y"])
            nd = d + length
            if nd < dist.get(v, 1e30) - 1e-9:
                dist[v] = nd
                prev[v] = (u, ln["speed"])
                heapq.heappush(pq, (nd, v))
    return dist, prev


def path_to(prev, v):
    out = [v]
    while out[-1] in prev:
        out.append(prev[out[-1]][0])
    return list(reversed(out))


def chord_dev(nodes):
    ax, ay, bx, by = nodes[0]["x"], nodes[0]["y"], nodes[-1]["x"], nodes[-1]["y"]
    dx, dy = bx - ax, by - ay
    L = math.hypot(dx, dy)
    if L < 1:
        return 0.0
    ux, uy = dx / L, dy / L
    worst = 0.0
    for n in nodes:
        px, py = n["x"] - ax, n["y"] - ay
        t = px * ux + py * uy
        if 0 <= t <= L:
            worst = max(worst, abs(px * uy - py * ux))
    return worst


def pick_route(by, p, min_len=300.0, max_len=1800.0):
    start = min(by.values(), key=lambda n: (n["x"] - p["x"]) ** 2 + (n["y"] - p["y"]) ** 2)
    dist, prev = dijkstra(by, start, max_len)
    cands = []
    for v, d in dist.items():
        if d < min_len:
            continue
        ids = path_to(prev, v)
        nodes = [by[i] for i in ids]
        speeds = [prev[ids[k]][1] for k in range(1, len(ids))]
        lo = min(speeds) if speeds else 0
        if lo < 12.0:                 # keep >= ~43 km/h: a slow lane is not a speed test
            continue
        dev = chord_dev(nodes)
        cands.append((dev / max(d, 1.0), -d, -lo, nodes, ids, dev))
    # the straightest run per metre first, then the longest/fastest
    cands.sort()
    if not cands:
        return None
    straight = [c for c in cands if c[5] <= 40]
    pool = straight or cands
    pool.sort()
    ratio, nd, nlo, nodes, ids, dev = pool[0]
    return {"dev": dev, "len": -nd, "limit": -nlo, "end": nodes[-1], "ids": ids}


def latlon(world):
    return json.loads(lua(
        "local a=require('beamngEarth/core')._state().anchor local la,lo=a:enuToGeodetic(%r,%r,0) "
        "return jsonEncode({lat=la, lon=lo})" % (world["x"], world["y"])))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--minutes", type=float, default=6.0)
    ap.add_argument("--kmh", type=float, default=140.0)
    ap.add_argument("--wait", type=float, default=900.0)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    speed = a.kmh / 3.6
    print("speed %.1f m/s (%.0f km/h)" % (speed, a.kmh), flush=True)

    # (no slow-down for a late bridge/block: this measures the streaming itself)
    lua("pcall(function() require('beamngEarth/deckguard').setEnabled(false) end) "
        "pcall(function() require('beamngEarth/softdrag').setEnabled(false) end) return 'guards off'")
    mcp.quiet_ui()

    t0 = time.time()
    while time.time() - t0 < a.wait:
        s = state()
        lp = s.get("roads") or [0, 1]
        fp = s.get("far") or [0, 1]
        backlog = s.get("backlog")
        if backlog is None:
            backlog = 99
        print("load: roads %s/%s far %s/%s backlog %s nodes %s %s" % (
            lp[0], lp[1], fp[0], fp[1], s.get("backlog"), s.get("nodes"), s.get("status")), flush=True)
        if lp[1] and lp[0] >= 0.6 * lp[1] and fp[1] and fp[0] >= 0.2 * fp[1] and (s.get("nodes") or 0) >= 60 \
                and backlog < 30:
            break
        # (or as soon as the near block has a usable road graph and the backlog is small: the drive then loads
        # the next blocks itself)
        if (s.get("nodes") or 0) >= 60 and lp[1] and lp[0] >= 8 and backlog < 60:
            break
        time.sleep(5)
    print("world ready after %.0f s" % (time.time() - t0), flush=True)

    rows = []
    evf = open(os.path.join(a.out, "events.jsonl"), "w")
    end = time.time() + a.minutes * 60
    last_target = None
    last_shot = 0.0
    last_retarget = 0.0
    next_retarget = 0.0
    while time.time() < end:
        now = time.time()
        s = state()
        d_to_target = None
        if last_target:
            e = last_target["end"]
            d_to_target = math.hypot((s.get("x") or 0) - e["x"], (s.get("y") or 0) - e["y"])
        # retarget only after the target has had time to be driven (a 300-1800 m target takes 8-45 s), or when
        # the car is at it. Never on a short Euclidean distance alone: a hairpin can put the target 300 m along
        # the road and 80 m across it, and retargeting there reset the AI before the car moved.
        if (last_target is None or now >= next_retarget
                or (d_to_target is not None and d_to_target < 60 and now - last_retarget > 15)):
            g = graph()
            by = {n["id"]: n for n in g.get("nodes") or []}
            p = (g.get("player") or {})
            if by and p:
                pick = pick_route(by, p)
                if pick:
                    e = pick["end"]
                    try:
                        ans = mcp.call("drive_to", {"pos": {"x": e["x"], "y": e["y"], "z": e["z"]},
                                                    "routeSpeed": float(speed), "routeSpeedMode": "set",
                                                    "driveInLane": "on", "avoidCars": "on", "aggression": 0.6})
                        print("target: %.0f m (dev %.0f, limit %.0f km/h): %s" % (
                            pick["len"], pick["dev"], pick["limit"] * 3.6, ans), flush=True)
                        last_target = pick
                        last_retarget = now
                        next_retarget = now + 45.0
                    except BaseException as e:
                        # ("no navgraph node near the target": its block is not loaded yet)
                        evf.write(json.dumps({"t": round(now - t0, 1), "kind": "retarget_failed", "error": str(e)}) + "\n")
                        evf.flush()
                        next_retarget = now + 5
        try:
            r = json.loads(lua(ad.LUA_POLL))
        except BaseException as e:
            evf.write(json.dumps({"t": round(now - t0, 1), "kind": "poll_error", "error": str(e)}) + "\n")
            evf.flush()
            time.sleep(1)
            continue
        r["t"] = round(now - t0, 1)
        r["target"] = None if not last_target else {
            "len": round(last_target["len"]), "dev": round(last_target["dev"]),
            "limit_kmh": round(last_target["limit"] * 3.6)}
        rows.append(r)
        with open(os.path.join(a.out, "samples.jsonl"), "a") as f:
            f.write(json.dumps(r) + "\n")
        print("%6.1f s  %5.1f km/h  %5.1f fps  p95 %5.1f  backlog %s  lead %s  %s" % (
            r["t"], (r.get("v") or 0) * 3.6,
            1000 / r["perf"]["avgMs"] if (r.get("perf") or {}).get("avgMs") else 0,
            (r.get("perf") or {}).get("p95") or 0, r.get("backlog"),
            (r.get("lead") or {}).get("road"), (r.get("gps") or {}).get("remaining")), flush=True)
        # screenshots now and then (the menu is closed by quiet_ui)
        if now - last_shot > 45:
            try:
                mcp.call("screenshot_image", {})
                time.sleep(1.5)
                mcp.call("screenshot_image", {})
            except BaseException:
                pass
            last_shot = now
        # crash: reset once, then carry on
        if (r.get("damage") or 0) > 0 and rows and len(rows) > 2 and \
                (r["damage"] - (rows[-2].get("damage") or 0)) > 1500:
            evf.write(json.dumps({"t": r["t"], "kind": "crash", "damage": r["damage"]}) + "\n")
            evf.flush()
            print("CRASH at %.1f s: damage %s" % (r["t"], r["damage"]), flush=True)
            try:
                mcp.call("recover_vehicle", {})
            except BaseException:
                pass
            lua("local v=getPlayerVehicle(0); if v then v:queueLuaCommand('obj:setDamage(0)') "
                "v:queueLuaCommand('obj:requestReset(RESET_PHYSICS)') end return 1")
            time.sleep(2)
            last_target = None      # (the old target was the crash site: pick a fresh run)
            next_retarget = 0
        time.sleep(1)

    frames = sum((r.get("perf") or {}).get("frames") or 0 for r in rows)
    def wavg(k):
        n = sum((r["perf"].get("frames") or 0) for r in rows if (r.get("perf") or {}).get(k) is not None)
        return sum((r["perf"].get(k) or 0) * (r["perf"].get("frames") or 0) for r in rows) / n if n else None
    avg = wavg("avgMs")
    mov = [r for r in rows if (r.get("v") or 0) >= 5]
    leads = [r["lead"]["road"] for r in rows if isinstance(r.get("lead"), dict)]
    summary = {
        "seconds": round(rows[-1]["t"] - rows[0]["t"], 1) if len(rows) > 1 else 0,
        "frames": frames,
        "fps": round(1000 / avg, 1) if avg else None,
        "p95": wavg("p95") and round(wavg("p95"), 2),
        "p99": wavg("p99") and round(wavg("p99"), 2),
        "over50": sum((r["perf"].get("over50") or 0) for r in rows),
        "over100": sum((r["perf"].get("over100") or 0) for r in rows),
        "kmh_avg": round(sum(r["v"] for r in mov) / len(mov) * 3.6, 1) if mov else 0,
        "kmh_peak": round(max((r.get("v") or 0) for r in rows) * 3.6, 1) if rows else 0,
        "polls": len(rows),
        "peak_backlog": max((r.get("backlog") or 0) for r in rows) if rows else 0,
        "lead_road_p10_m": sorted(leads)[len(leads) // 10] if leads else None,
        "lead_road_median_m": sorted(leads)[len(leads) // 2] if leads else None,
        "lead_missing_s": sum(1 for x in leads if x == 0),
        "crashes": sum(1 for line in open(os.path.join(a.out, "events.jsonl")) if '"crash"' in line),
    }
    with open(os.path.join(a.out, "summary.json"), "w") as f:
        json.dump(summary, f, indent=1)
    evf.close()
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
