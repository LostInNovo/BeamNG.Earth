"""WGS 84 -> Ordnance Survey National Grid (EPSG:27700), pure NumPy (no PROJ in the app).

The OSGB36 datum shift is the 7-parameter Helmert transform EPSG:1314 (WGS 84 -> OSGB36), then the
Ordnance Survey's Transverse Mercator on Airy 1830 (true origin 49 N, 2 W; false origin 400 km east,
100 km south; F0 0.9996012717), by the OS Guide's series. Accuracy is the Helmert transform's, about
2-5 m over Great Britain; OSTN15 would be better but is a grid the app does not carry. That is enough
for terrain heights read from a 0.5 m DTM (a nearby pixel), which is what lidarscot.py asks for.

    e, n = grid(lat, lon)       # WGS84 degrees (arrays) -> easting / northing (m)
"""
import math

import numpy as np

# Airy 1830 (OSGB36) and the National Grid's projection constants
A = 6377563.396
B = 6356256.909
F0 = 0.9996012717
LAT0 = math.radians(49.0)
LON0 = math.radians(-2.0)
E0 = 400000.0
N0 = -100000.0
E2 = (A * A - B * B) / (A * A)

# WGS 84 ellipsoid
AW = 6378137.0
FW = 1 / 298.257223563
E2W = FW * (2 - FW)

# EPSG:1314, WGS 84 -> OSGB36, as its inverse applies the rotations (metres / arc-seconds / ppm).
# (The signs were checked against PROJ: 0.0 m at Greenwich, Edinburgh, Ben Nevis and Inverness.)
TX, TY, TZ = -446.448, 125.157, -542.060
S = 20.4894e-6
RX, RY, RZ = (math.radians(v / 3600.0) for v in (-0.1502, -0.2470, -0.8421))

_N = (A - B) / (A + B)


def _meridian(phi):
    """The meridian arc from the true origin to latitude phi (OS Guide's series, to n^3)."""
    d = phi - LAT0
    return B * F0 * (
        (1 + _N + 5 / 4 * _N ** 2 + 5 / 4 * _N ** 3) * d
        - (3 * _N + 3 * _N ** 2 + 21 / 8 * _N ** 3) * np.sin(d) * np.cos(phi + LAT0)
        + (15 / 8 * _N ** 2 + 15 / 8 * _N ** 3) * np.sin(2 * d) * np.cos(2 * (phi + LAT0))
        - 35 / 24 * _N ** 3 * np.sin(3 * d) * np.cos(3 * (phi + LAT0)))


def grid(lat, lon):
    """OSGB36 National Grid easting, northing (m) of WGS 84 lat / lon (degrees; arrays or scalars)."""
    lat, lon = np.broadcast_arrays(np.asarray(lat, np.float64), np.asarray(lon, np.float64))
    phi, lam = np.radians(lat), np.radians(lon)
    sp, cp = np.sin(phi), np.cos(phi)

    # WGS 84 geodetic -> cartesian
    nu = AW / np.sqrt(1 - E2W * sp * sp)
    x = nu * cp * np.cos(lam)
    y = nu * cp * np.sin(lam)
    z = nu * (1 - E2W) * sp

    # Helmert to OSGB36 (EPSG:1314)
    s = 1 + S
    x2 = TX + s * (x - RZ * y + RY * z)
    y2 = TY + s * (RZ * x + y - RX * z)
    z2 = TZ + s * (-RY * x + RX * y + z)

    # OSGB36 cartesian -> geodetic (Airy 1830), iterated
    p = np.hypot(x2, y2)
    phi2 = np.arctan2(z2, p * (1 - E2))
    for _ in range(6):
        nu2 = A / np.sqrt(1 - E2 * np.sin(phi2) ** 2)
        phi2 = np.arctan2(z2 + E2 * nu2 * np.sin(phi2), p)
    lam2 = np.arctan2(y2, x2)

    # Transverse Mercator (OS Guide, Annex C)
    sp, cp = np.sin(phi2), np.cos(phi2)
    tp = np.tan(phi2)
    nu = A * F0 / np.sqrt(1 - E2 * sp * sp)
    rho = A * F0 * (1 - E2) / (1 - E2 * sp * sp) ** 1.5
    eta2 = nu / rho - 1
    m = _meridian(phi2)
    d = lam2 - LON0
    i = m + N0
    ii = nu / 2 * sp * cp
    iii = nu / 24 * sp * cp ** 3 * (5 - tp * tp + 9 * eta2)
    iiia = nu / 720 * sp * cp ** 5 * (61 - 58 * tp * tp + tp ** 4)
    iv = nu * cp
    v = nu / 6 * cp ** 3 * (nu / rho - tp * tp)
    vi = nu / 120 * cp ** 5 * (5 - 18 * tp * tp + tp ** 4 + 14 * eta2 - 58 * tp * tp * eta2)
    east = E0 + iv * d + v * d ** 3 + vi * d ** 5
    north = i + ii * d ** 2 + iii * d ** 4 + iiia * d ** 6
    return east, north


if __name__ == "__main__":       # a quick check against the OS's Greenwich example
    e, n = grid(51.4779, -0.0015)
    print(f"Greenwich: {float(e):.1f}, {float(n):.1f}  (expected ~538890, 177320)")
