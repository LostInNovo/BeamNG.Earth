"""OS National Grid tokens (the Scottish LiDAR files' names) -> EPSG:27700 boxes.

Two letters name a 100 km square (A-Z without I, the 500 km squares as the OS defines them); the digits
are pairs of 10 km, 1 km, 100 m, ... units; an optional quadrant (SW/SE/NW/NE) halves the square.

    grid_box("NN80SW")  -> (280000, 700000, 5000)     # the 5 km SW quadrant of NN80
    grid_box("NG2004")  -> (120000, 804000, 1000)     # a 1 km national-programme tile
"""
import re

LETTERS = "ABCDEFGHJKLMNOPQRSTUVWXYZ"        # I is not used


def grid_box(token):
    """(easting, northing, size) of a grid token at its own precision, or None."""
    m = re.fullmatch(r"([A-Z]{2})(\d{2,10})([NSEW]{2})?", str(token).strip().upper())
    if not m or len(m.group(2)) % 2:
        return None
    l1, l2 = LETTERS.index(m.group(1)[0]), LETTERS.index(m.group(1)[1])
    e100 = ((l1 - 2) % 5) * 5 + (l2 % 5)
    n100 = (19 - (l1 // 5) * 5) - (l2 // 5)
    k = len(m.group(2)) // 2
    unit = 100000 // (10 ** k)                # 2 digits 10 km, 4 1 km, 6 100 m, ...
    east, north = int(m.group(2)[:k]) * unit, int(m.group(2)[k:]) * unit
    size = unit
    q = m.group(3)
    if q:
        size = unit / 2
        east += size if "E" in q else 0
        north += size if "N" in q else 0
    return e100 * 100000 + east, n100 * 100000 + north, size
