"""Physical measurements in displayed page points (1/72 inch, after UserUnit)."""
from __future__ import annotations

import math

from ..errors import PDFOperationError
from ..localization import tr

UNITS = {"mm": 25.4, "cm": 2.54, "m": .0254, "in": 1.0}
LIMITS = {"distance": (2, 2), "rectangle": (2, 2), "angle": (3, 3),
          "polyline": (2, 256), "perimeter": (3, 256), "area": (3, 256)}
MAX_MEASURES = 200
MAX_POINTS = 4096


def invalid():
    return PDFOperationError(tr("Misura non valida. Controlla i punti e la scala."))


def check_scale(value):
    if type(value) not in (int, float) or not math.isfinite(value) or not .000001 <= value <= 1000000:
        raise invalid()
    return value


def calibration(points, length, unit):
    distance = math.dist(*points)
    if not distance:
        raise invalid()
    return check_scale(length * 72 / (UNITS[unit] * distance))


def outline(kind, points):
    if kind == "rectangle":
        (x, y), (a, b) = points
        return [(x, y), (a, y), (a, b), (x, b), (x, y)]
    if kind in ("perimeter", "area"):
        return [*points, points[0]]
    return points


def _cross(a, b, p):
    return (b[0]-a[0])*(p[1]-a[1]) - (b[1]-a[1])*(p[0]-a[0])


def _simple(edges):
    for i, (a, b) in enumerate(edges):
        for j in range(i+2, len(edges)):
            if not i and j == len(edges)-1:
                continue
            c, d = edges[j]
            if any(max(a[k], b[k]) < min(c[k], d[k]) or max(c[k], d[k]) < min(a[k], b[k])
                   for k in (0, 1)):
                continue
            if _cross(a,b,c)*_cross(a,b,d) <= 0 and _cross(c,d,a)*_cross(c,d,b) <= 0:
                raise PDFOperationError(tr("Il contorno si incrocia. Correggi i vertici."))


def measure(kind, points, unit, scale, *, preview=False):
    """Return lengths, area or degrees. Recompute from the vertices when exporting."""
    if kind not in LIMITS or unit not in UNITS or not LIMITS[kind][0] <= len(points) <= LIMITS[kind][1]:
        raise invalid()
    factor = UNITS[unit] * check_scale(scale) / 72
    path = outline(kind, points)
    edges = list(zip(path, path[1:]))
    if any(math.dist(a, b) < 1e-6 for a, b in edges):
        raise invalid()
    if kind == "angle":
        a, b, c = points
        dot = (a[0]-b[0])*(c[0]-b[0]) + (a[1]-b[1])*(c[1]-b[1])
        return (math.degrees(math.atan2(abs(_cross(b, a, c)), dot)),)
    if kind == "rectangle":
        w = abs(points[1][0]-points[0][0])*factor
        h = abs(points[1][1]-points[0][1])*factor
        return w, h, w*h
    if kind in ("area", "perimeter"):
        if not preview:
            _simple(edges)
        area = abs(math.fsum(_cross(points[0], a, b) for a, b in edges)) / 2
        if not area:
            raise invalid()
        if kind == "area":
            return (area*factor*factor,)
    return (math.fsum(math.dist(a, b) for a, b in edges)*factor,)


def label(kind, points, unit, scale, *, preview=False):
    values = measure(kind, points, unit, scale, preview=preview)

    def number(value):
        if 0 < value < 1:
            return f"{value:.4g}"
        if value >= 1e8:
            return f"{value:.6g}"
        return f"{value:.2f}"

    if kind == "angle":
        return number(values[0]) + "°"
    if kind == "rectangle":
        return f"{number(values[0])} × {number(values[1])} {unit} · {number(values[2])} {unit}²"
    return f"{number(values[0])} {unit}" + ("²" if kind == "area" else "")
