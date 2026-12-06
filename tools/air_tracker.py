#!/usr/bin/env python3
"""Log every time the player's car gets launched into the air (goofy bridges, steps in the road, bad seams).

    python tools/air_tracker.py --out C:\\...\\air_log [--seconds 0]

Needs BeamNG's MCP server. A small per-frame watcher is put into the running game (an extension proxy, as
tools/drive_driver.lua; removed when this script ends): it rays the static collision under the car every frame.
A launch is the car clear of the ground by AIR_M more than it sits at rest for MIN_AIR_S, or thrown upward at
KICK_MS or more while off its ride height. Each one goes to <out>/launches.jsonl with the place, speed, airtime, height and damage, and a
screenshot. Teleports and resets are not counted.
"""
import argparse
import base64
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mcp                      # noqa: E402

INSTALL = r"""
local AIR_M, MIN_AIR_S, KICK_MS = 0.5, 0.25, 4.0
local old = rawget(_G, 'bneAirTracker')
if old and old.proxy then pcall(function() old.proxy:destroy() end) end
local T = { events = {}, rest = nil, last = nil, air = nil, quiet = 0, frames = 0, errors = 0 }
rawset(_G, 'bneAirTracker', T)

local function damageOf(veh)
  local o = map and map.objects and map.objects[veh:getId()]
  return o and o.damage or 0
end

local function where(p)
  local a = require('beamngEarth/core')._state().anchor
  if not a then return 0, 0 end
  return a:worldToGeodetic(p.x, p.y, p.z)
end

local function tick(dtReal, dtSim)
  local veh = getPlayerVehicle(0)
  if not veh or not dtSim or dtSim <= 0 then return end
  T.frames = T.frames + 1
  local p, v = veh:getPosition(), veh:getVelocity()
  local last = T.last
  T.last = { x = p.x, y = p.y, z = p.z }
  -- a teleport or a reset: forget what was going on, and let the car settle
  if last and ((p.x - last.x)^2 + (p.y - last.y)^2 + (p.z - last.z)^2) > 15 * 15 then
    T.air, T.quiet = nil, 1.5
    return
  end
  if T.quiet > 0 then T.quiet = T.quiet - dtSim return end
  local d = castRayStatic(vec3(p.x, p.y, p.z + 1), vec3(0, 0, -1), 80)
  local clear = (d and d < 80) and (d - 1) or 80
  local speed = math.sqrt(v.x * v.x + v.y * v.y)
  -- how high the car's reference point sits with its wheels down: followed while it rides smoothly
  if math.abs(v.z) < 1.0 and clear < 2 and (not T.rest or clear < T.rest + AIR_M) then
    T.rest = T.rest and (T.rest + (clear - T.rest) * math.min(1, dtSim)) or clear
  end
  if not T.rest then return end
  local up = clear - T.rest
  -- (upward speed alone also means a steep climb taken fast: only with the car off its ride height)
  local flying = up > AIR_M or (v.z > KICK_MS and up > 0.2)
  if flying then
    if not T.air then
      local lat, lon = where(p)
      T.air = { t = 0, lat = lat, lon = lon, kmh = speed * 3.6, upMs = v.z, maxUpMs = v.z, height = up,
                z = p.z, damage = damageOf(veh) }
    end
    local a = T.air
    a.t = a.t + dtSim
    a.height = math.max(a.height, math.min(up, 79))
    a.maxUpMs = math.max(a.maxUpMs, v.z)
    a.settle = 0
  elseif T.air then
    local a = T.air
    a.settle = (a.settle or 0) + dtSim
    if a.settle > 0.4 then            -- (down again, and the landing's damage counted)
      local airtime = a.t
      if airtime >= MIN_AIR_S and a.height >= 0.2 then
        local lat, lon = where(p)
        T.events[#T.events + 1] = { lat = a.lat, lon = a.lon, landLat = lat, landLon = lon, kmh = a.kmh,
          airtime = airtime, heightM = a.height, maxUpMs = a.maxUpMs, damage = damageOf(veh) - a.damage,
          fellThrough = a.height >= 20 }
      end
      T.air = nil
    end
  end
end

local sink = {}
function sink:onPreRender(dtReal, dtSim)
  if not pcall(tick, dtReal, dtSim) then T.errors = T.errors + 1 end
end
T.proxy = newExtensionProxy(nil, 'bneAirTracker')
T.proxy:submitEventSinks({ sink }, {})
return 'installed'
"""

DRAIN = ("local T=rawget(_G,'bneAirTracker') if not T then return 'gone' end local e=T.events T.events={} "
         "return jsonEncode({events=e, frames=T.frames, errors=T.errors, rest=T.rest})")
REMOVE = ("local T=rawget(_G,'bneAirTracker') if T and T.proxy then T.proxy:destroy() end "
          "rawset(_G,'bneAirTracker',nil) return 'removed'")


def shot(path):
    res = mcp.rpc("tools/call", {"name": "screenshot_image", "arguments": {}})
    for c in res.get("content", []):
        if c.get("type") == "image":
            with open(path, "wb") as f:
                f.write(base64.b64decode(c["data"]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--seconds", type=float, default=0.0, help="0: until the game closes")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    print(mcp.lua(INSTALL), flush=True)
    t0, fails, n = time.time(), 0, 0
    try:
        while not a.seconds or time.time() - t0 < a.seconds:
            time.sleep(2)
            try:
                got = mcp.lua(DRAIN)
                if got == "gone":           # (a level load took it: put back)
                    mcp.lua(INSTALL)
                    continue
                doc = json.loads(got)
                fails = 0
            except (Exception, SystemExit):
                fails += 1
                if fails > 60:
                    break
                continue
            events = doc.get("events") or []
            for e in (events.values() if isinstance(events, dict) else events):
                n += 1
                e["n"], e["time"] = n, time.strftime("%H:%M:%S")
                e["map"] = "https://www.openstreetmap.org/?mlat=%.6f&mlon=%.6f#map=18/%.6f/%.6f" % (
                    e["lat"], e["lon"], e["lat"], e["lon"])
                with open(os.path.join(a.out, "launches.jsonl"), "a", encoding="utf-8") as f:
                    f.write(json.dumps(e) + "\n")
                print("%s LAUNCH #%d at %.5f,%.5f  %.0f km/h  %.2f s airtime  %.1f m up  damage %.0f" % (
                    e["time"], n, e["lat"], e["lon"], e["kmh"], e["airtime"], e["heightM"], e["damage"]), flush=True)
                try:
                    shot(os.path.join(a.out, "launch_%03d.jpg" % n))
                except (Exception, SystemExit):
                    pass
    finally:
        try:
            mcp.lua(REMOVE)
        except (Exception, SystemExit):
            pass


if __name__ == "__main__":
    main()
