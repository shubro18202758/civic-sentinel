"""Ward polygons without PostGIS: an administrator uploads the official ward GeoJSON; locality centroids get their ward by point-in-polygon."""

from __future__ import annotations

import re

from . import db

WARD_KEYS = ("ward", "ward_no", "wardno", "ward_number", "WARD", "WARD_NO", "WardNo", "Ward_No", "name", "NAME", "Name")


def _rings(geometry: dict) -> list[list[list[list[float]]]]:
    if geometry.get("type") == "Polygon":
        polygons = [geometry.get("coordinates")]
    elif geometry.get("type") == "MultiPolygon":
        polygons = geometry.get("coordinates")
    else:
        raise ValueError("each ward must be a Polygon or MultiPolygon")
    # Everything is checked here, before anything is stored, so that a bad file cannot replace good boundaries.
    if not isinstance(polygons, list) or not polygons:
        raise ValueError("a ward has no coordinates")
    for poly in polygons:
        if not isinstance(poly, list) or not poly:
            raise ValueError("a ward polygon has no rings")
        for ring in poly:
            valid = (
                isinstance(ring, list) and len(ring) >= 4 and all(isinstance(pt, list) and len(pt) >= 2 and all(isinstance(c, (int, float)) and not isinstance(c, bool) for c in pt[:2]) for pt in ring)
            )
            if not valid:
                raise ValueError("a ward polygon ring must be at least four [longitude, latitude] positions")
    return polygons


def _in_ring(lon: float, lat: float, ring: list[list[float]]) -> bool:
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def point_in_geometry(lon: float, lat: float, geometry: dict) -> bool:
    for poly in _rings(geometry):
        if poly and _in_ring(lon, lat, poly[0]) and not any(_in_ring(lon, lat, hole) for hole in poly[1:]):
            return True
    return False


def ward_number(props: dict) -> int | None:
    for k in WARD_KEYS:
        if props.get(k) is None:
            continue
        m = re.search(r"\d+", str(props[k]))
        if m:
            return int(m.group())
    return None


async def load_wards(doc: dict, source: str) -> dict:
    """Stores the polygons, assigns each gazetteer place with coordinates to its ward, and reports what did not fit. Rajkot has 18 wards."""
    if not isinstance(doc, dict) or doc.get("type") != "FeatureCollection" or not isinstance(doc.get("features"), list):
        raise ValueError("expected a GeoJSON FeatureCollection")
    wards: dict[int, dict] = {}
    skipped = 0
    for f in doc["features"]:
        if not isinstance(f, dict):
            raise ValueError("every feature must be an object")
        n = ward_number(f.get("properties") or {})
        geometry = f.get("geometry") or {}
        if n is None or not 1 <= n <= 99:
            skipped += 1
            continue
        _rings(geometry)
        wards[n] = geometry
    if not wards:
        raise ValueError("no feature had a ward number in its properties (ward, ward_no or name)")
    async with db.transaction() as c:
        await c.execute("DELETE FROM ward_boundaries")
        for n, geometry in wards.items():
            await c.execute("INSERT INTO ward_boundaries(ward_id, name, geometry, source) VALUES ($1,$2,$3,$4)", f"ward-{n:02d}", f"Ward {n}", geometry, source)
    assigned = 0
    places = await db.fetch("SELECT id, lat, lon FROM gazetteer WHERE lat IS NOT NULL AND lon IS NOT NULL AND kind NOT IN ('city','ward')")
    for p in places:
        ward = next((n for n, g in wards.items() if point_in_geometry(p["lon"], p["lat"], g)), None)
        await db.execute("UPDATE gazetteer SET ward=$2 WHERE id=$1", p["id"], str(ward) if ward else None)
        assigned += ward is not None
    return {"wards": len(wards), "features_skipped": skipped, "places": len(places), "places_assigned": assigned}
