"""Roads meet their bridges on a vertical curve, not at a kink.

A road's ground comes from the elevation model and a bridge's deck runs straight between the heights found at its two
ends. Where the model dips beside an abutment (it has the bridge taken out, so it falls toward the water), the road
ran flat, dropped, then climbed onto the deck: a small ramp at each end (measured 2026-12-06 near 56.351 N 5.078 W:
about 1 % to 9 % within 2 m).

UK practice (DMRB CD 109, Highway link design: "Vertical curves shall be provided at all changes in gradient"; a
curve's length is K x the change of gradient in %, Table 2.10) gives the rule. Here the approach before a bridge, the
bridge and the approach after it are one line, and the ground is only ever raised: to the lowest profile at or above
today's whose upward bend (the sag) nowhere exceeds 1 / (100 K) a metre. The deck then takes its end heights from
that ground. Crests are left as they are (a mapped humpback keeps its hump).

Off unless BNE_JOIN_CURVE=on: at the A85 rail bridge at Lochawe it raised the ground beside the road's end by up to
a metre, a lump into the carriageway (measured with it on and off, 2026-12-06). A road plan raised here also lifts
the ground its slopes grade, with no regard to the other roads and the deck beside it; that needs solving first.

Pure: numpy only."""
import math
import os

import numpy as np

import dnp

ON = os.environ.get("BNE_JOIN_CURVE", "off") == "on"
TAG = "joincurve1"          # the plans made with it are keyed apart (plancache): bump when its heights change
WINDOW_M = 150.0            # m of road each side of the bridge taken into the curve
TOUCH_M = 2.5               # m: a road end this near a bridge end leads onto it
CHAIN_M = 1.0               # m: bridge parts this near end to end are one bridge
MAX_FILL_M = 3.0            # m the ground is raised at most; a deeper hollow is real (the fill scaled down to this)
MAX_BRIDGE_M = 400.0        # longer bridges: each end on its own
# CD 109 Table 2.10 desirable minimum sag K by design speed: 120 km/h 37, 100 26, 85 and 70 20, 60 13, 50 9
SAG_K = {"motorway": 37.0, "trunk": 26.0, "primary": 26.0, "secondary": 20.0, "tertiary": 20.0,
         "unclassified": 13.0}
SAG_K_OTHER = 9.0


def tags():
    return (TAG,) if ON else ()


def sag_fill(s, z, k):
    """The lowest profile at or above z (heights at stations s, strictly increasing) with the same two end heights whose
    slope grows by no more than 1 / (100 k) a metre. z - c s^2 / 2 of such a profile is concave, so it is the upper
    concave hull of today's, plus c s^2 / 2 back."""
    s, z = np.asarray(s, np.float64), np.asarray(z, np.float64)
    if len(s) < 3:
        return z.copy()
    c = 1.0 / (100.0 * k)
    x = s - s[0]
    w = z - 0.5 * c * x * x
    hull = []
    for i in range(len(x)):
        while len(hull) >= 2:
            a, b = hull[-2], hull[-1]
            if (x[b] - x[a]) * (w[i] - w[a]) - (w[b] - w[a]) * (x[i] - x[a]) >= 0.0:
                hull.pop()          # b lies under the line from a to i
            else:
                break
        hull.append(i)
    out = np.maximum(z, dnp.interp(x, x[hull], w[hull]) + 0.5 * c * x * x)
    out[0], out[-1] = z[0], z[-1]
    return out


def _arc(xy):
    return np.r_[0.0, np.cumsum(dnp.hypot(*np.diff(xy, axis=0).T))]


def far_end(bridges, i, at_end):
    """From bridge line i, entered at its first (at_end False) or last point: (the far end's point, the bridge's length)
    following the parts that carry on from it."""
    used, length = {i}, 0.0
    line = bridges[i][::-1] if at_end else bridges[i]
    while True:
        length += float(_arc(line)[-1])
        tip = line[-1]
        for j, other in enumerate(bridges):
            if j in used:
                continue
            if math.hypot(*(other[0] - tip)) <= CHAIN_M:
                line = other
            elif math.hypot(*(other[-1] - tip)) <= CHAIN_M:
                line = other[::-1]
            else:
                continue
            used.add(j)
            break
        else:
            return tip, length


def apply(plans, classes, bridges):
    """plans: [(xy (n, 2), z (n,), (leads onto a bridge at its first point, at its last))] of a map cell's roads;
    classes: each one's road class; bridges: its bridge lines [(k, 2)] in the same frame. -> {plan index: new z}."""
    bridges = [np.asarray(b, np.float64)[:, :2] for b in bridges if len(b) >= 2]
    ends = []                                   # (plan, at its last point?, the point)
    for p, (xy, _z, abut) in enumerate(plans):
        for last in (False, True):
            if abut[int(last)] and len(xy) >= 3:
                ends.append((p, last, np.asarray(xy[-1 if last else 0], np.float64)[:2]))
    if not ends or not bridges:
        return {}
    heights = {}

    def side(p, last):
        """Plan p's stretch within WINDOW_M of that end, nearest the bridge first: (indices, distance from the end)."""
        xy = np.asarray(plans[p][0], np.float64)[:, :2]
        s = _arc(xy)
        d = s[-1] - s if last else s
        order = np.argsort(d, kind="stable")
        order = order[d[order] <= WINDOW_M]
        return order, d[order]

    def nearest_end(point, skip):
        best, bd = None, TOUCH_M
        for p, last, at in ends:
            dd = math.hypot(*(at - point))
            if p != skip and dd <= bd:
                best, bd = (p, last), dd
        return best

    done = set()
    for p, last, at in ends:                    # (the cell's order: deterministic)
        if (p, last) in done:
            continue
        hit = None
        for i, b in enumerate(bridges):
            for at_end in (False, True):
                if math.hypot(*(b[-1 if at_end else 0] - at)) <= TOUCH_M:
                    hit = (i, at_end)
                    break
            if hit:
                break
        if hit is None:
            continue
        tip, length = far_end(bridges, *hit)
        other = nearest_end(tip, p) if length <= MAX_BRIDGE_M else None
        ia, da = side(p, last)
        k = SAG_K.get(classes[p], SAG_K_OTHER)
        za = np.asarray(heights.get(p, plans[p][1]), np.float64)
        if other is not None:
            q, qlast = other
            done.add((q, qlast))
            ib, db = side(q, qlast)
            zb = np.asarray(heights.get(q, plans[q][1]), np.float64)
            gap = max(length, 0.5)
            s = np.r_[-da[::-1], gap + db]
            z = np.r_[za[ia][::-1], zb[ib]]
        else:                                   # (only this approach known: its own dips)
            s, z = -da[::-1], za[ia][::-1]
        done.add((p, last))
        keep = np.r_[True, np.diff(s) > 1e-6]
        filled = z.copy()
        filled[keep] = sag_fill(s[keep], z[keep], k)
        fill = filled - z
        if fill.max() <= 0.01:
            continue
        if fill.max() > MAX_FILL_M:
            fill *= MAX_FILL_M / fill.max()
        new = z + fill
        out = za.copy()
        out[ia] = new[:len(ia)][::-1]
        heights[p] = out
        if other is not None:
            out = np.asarray(heights.get(q, plans[q][1]), np.float64).copy()
            out[ib] = new[len(ia):]
            heights[q] = out
    return heights
