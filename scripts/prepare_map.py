"""Germany outline for the dashboard map (offline, embedded in dashboard.html).

  python scripts/prepare_map.py <ne_10m_admin_1_states_provinces.geojson or a Germany-only extract>
      [--out data/geo/de_states.json] [--tol 0.01]

Source: Natural Earth 10m admin-1 states and provinces (public domain,
https://www.naturalearthdata.com). Keeps the 16 German states, simplifies every
ring with Ramer-Douglas-Peucker (tolerance in degrees) and drops tiny islands.
Output: {"source": ..., "states": [{"name", "rings": [[[lon, lat], ...], ...]}]}.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def rdp(pts: list, tol: float) -> list:
    if len(pts) < 3:
        return pts
    (x1, y1), (x2, y2) = pts[0], pts[-1]
    dx, dy = x2 - x1, y2 - y1
    n = (dx * dx + dy * dy) ** .5 or 1e-12
    dmax, idx = -1.0, 0
    for i in range(1, len(pts) - 1):
        x0, y0 = pts[i]
        d = abs(dy * x0 - dx * y0 + x2 * y1 - y2 * x1) / n
        if d > dmax:
            dmax, idx = d, i
    if dmax <= tol:
        return [pts[0], pts[-1]]
    return rdp(pts[:idx + 1], tol)[:-1] + rdp(pts[idx:], tol)


def area(r: list) -> float:
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(r, r[1:] + r[:1]))) / 2


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src", type=Path)
    ap.add_argument("--out", type=Path, default=ROOT / "data/geo/de_states.json")
    ap.add_argument("--tol", type=float, default=0.01)
    ap.add_argument("--min-area", type=float, default=0.003, help="drop rings smaller than this (deg^2)")
    a = ap.parse_args()
    d = json.loads(a.src.read_text(encoding="utf-8"))
    states = []
    for f in d["features"]:
        p = f["properties"]
        if p.get("iso_a2", "DE") != "DE":
            continue
        g = f["geometry"]
        polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        rings = []
        for poly in polys:
            outer = [[round(x, 4), round(y, 4)] for x, y in poly[0]]
            if area(outer) < a.min_area:
                continue
            mid = len(outer) // 2               # closed ring: simplify the two halves separately
            s = rdp(outer[:mid + 1], a.tol)[:-1] + rdp(outer[mid:], a.tol)
            if len(s) >= 4:
                rings.append(s)
        states.append({"name": p["name"], "rings": rings})
    out = {"source": "Natural Earth 10m admin-1 states and provinces (public domain), simplified", "states": states}
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{len(states)} states, {sum(len(r) for s in states for r in s['rings'])} points -> {a.out}")


if __name__ == "__main__":
    main()
