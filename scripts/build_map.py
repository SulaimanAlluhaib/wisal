"""Turn the geoBoundaries Saudi ADM1 GeoJSON into ready-to-draw SVG paths: console/data/saudi.json.

Source: geoBoundaries SAU ADM1 (simplified), from OpenStreetMap. Licence: ODbL 1.0, attribution required
("© OpenStreetMap contributors, geoBoundaries"). Run once:

    python -m scripts.build_map path/to/geoBoundaries-SAU-ADM1_simplified.geojson
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "console" / "data" / "saudi.json"
LAT0 = 24.0
SCALE = 20.0  # SVG units per degree of latitude
TOLERANCE = 0.02  # degrees, Douglas-Peucker

#: geoBoundaries ISO code -> our region key and display names
REGIONS = {
    "SA-01": ("riyadh", "Riyadh", "الرياض"), "SA-02": ("makkah", "Makkah", "مكة المكرمة"),
    "SA-03": ("madinah", "Madinah", "المدينة المنورة"), "SA-04": ("eastern", "Eastern Province", "الشرقية"),
    "SA-05": ("qassim", "Al-Qassim", "القصيم"), "SA-06": ("hail", "Ha'il", "حائل"),
    "SA-07": ("tabuk", "Tabuk", "تبوك"), "SA-08": ("northern", "Northern Borders", "الحدود الشمالية"),
    "SA-09": ("jazan", "Jazan", "جازان"), "SA-10": ("najran", "Najran", "نجران"),
    "SA-11": ("baha", "Al-Baha", "الباحة"), "SA-12": ("jouf", "Al-Jouf", "الجوف"),
    "SA-14": ("asir", "Asir", "عسير"),
}


def dp(points: list[tuple[float, float]], tol: float) -> list[tuple[float, float]]:
    if len(points) < 3:
        return points
    (x1, y1), (x2, y2) = points[0], points[-1]
    dx, dy = x2 - x1, y2 - y1
    norm = math.hypot(dx, dy) or 1e-12
    far, idx = 0.0, 0
    for i in range(1, len(points) - 1):
        x, y = points[i]
        d = abs(dy * x - dx * y + x2 * y1 - y2 * x1) / norm
        if d > far:
            far, idx = d, i
    if far <= tol:
        return [points[0], points[-1]]
    return dp(points[: idx + 1], tol)[:-1] + dp(points[idx:], tol)


def project(lon: float, lat: float) -> tuple[float, float]:
    return lon * math.cos(math.radians(LAT0)) * SCALE, -lat * SCALE


def main(src: str) -> None:
    data = json.loads(Path(src).read_text(encoding="utf-8"))
    regions, xs, ys = [], [], []
    for f in data["features"]:
        iso = f["properties"]["shapeISO"]
        key, en, ar = REGIONS[iso]
        geom = f["geometry"]
        polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
        parts, area_pts = [], []
        for poly in polys:
            raw = [tuple(p[:2]) for p in poly[0]]
            # A closed ring starts and ends on the same point, so split it in half before simplifying.
            half = len(raw) // 2
            ring = dp(raw[: half + 1], TOLERANCE)[:-1] + dp(raw[half:], TOLERANCE)
            if len(ring) < 4:
                continue
            pts = [project(*p) for p in ring]
            xs += [p[0] for p in pts]
            ys += [p[1] for p in pts]
            area_pts.append(pts)
            parts.append("M" + "L".join(f"{x:.1f},{y:.1f}" for x, y in pts) + "Z")
        biggest = max(area_pts, key=len)
        cx = sum(p[0] for p in biggest) / len(biggest)
        cy = sum(p[1] for p in biggest) / len(biggest)
        regions.append({"key": key, "iso": iso, "en": en, "ar": ar, "d": "".join(parts),
                        "cx": round(cx, 1), "cy": round(cy, 1)})
    pad = 4
    box = [min(xs) - pad, min(ys) - pad, max(xs) - min(xs) + 2 * pad, max(ys) - min(ys) + 2 * pad]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"viewBox": " ".join(f"{v:.1f}" for v in box), "regions": regions,
                               "attribution": "© OpenStreetMap contributors, geoBoundaries (ODbL)"},
                              ensure_ascii=False), encoding="utf-8")
    print(OUT, len(regions), "regions", OUT.stat().st_size, "bytes")


if __name__ == "__main__":
    main(sys.argv[1])
