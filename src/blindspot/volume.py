"""Measured traffic volume from NYC DOT Automated Traffic Volume Counts.

ATVC (NYC Open Data 7ym2-wayt) records 15-minute vehicle counts at a few
hundred locations, usually for a week or two. Locations are points in New York
State Plane, Long Island zone (EPSG:2263, US survey feet).

A location's average daily volume is the mean, over days counted completely
(96 intervals) in every direction counted that day, of the day's total. A
count is attached to the nearest street segment within the radius whose name
shares a word with the count's street, and an intersection takes the largest
daily volume among counted segments that end within the radius of it.

Coverage is a small, non-random subset of intersections (DOT counts where it
has a reason to), so this supports a comparison on that subset, not a
citywide covariate.
"""

from __future__ import annotations

import json
import math
import re
from collections import defaultdict
from pathlib import Path

from .records import InputError

# EPSG:2263 parameters (Lambert conformal conic, two standard parallels, GRS80).
_A = 6378137.0
_F = 1 / 298.257222101
_E = math.sqrt(2 * _F - _F * _F)
_LAT1, _LAT2, _LAT0 = (
    math.radians(v) for v in (41 + 2 / 60, 40 + 40 / 60, 40 + 10 / 60)
)
_LON0 = math.radians(-74.0)
_X0 = 300000.0  # metres
_FTUS = 1200 / 3937


def _m(phi: float) -> float:
    return math.cos(phi) / math.sqrt(1 - (_E * math.sin(phi)) ** 2)


def _t(phi: float) -> float:
    s = _E * math.sin(phi)
    return math.tan(math.pi / 4 - phi / 2) / ((1 - s) / (1 + s)) ** (_E / 2)


_N = (math.log(_m(_LAT1)) - math.log(_m(_LAT2))) / (
    math.log(_t(_LAT1)) - math.log(_t(_LAT2))
)
_FF = _m(_LAT1) / (_N * _t(_LAT1) ** _N)
_RHO0 = _A * _FF * _t(_LAT0) ** _N


def state_plane_to_lat_lon(x_ft: float, y_ft: float) -> tuple[float, float]:
    """EPSG:2263 (feet) to WGS84-equivalent latitude and longitude (NAD83)."""
    x = x_ft * _FTUS - _X0
    y = _RHO0 - y_ft * _FTUS
    rho = math.copysign(math.hypot(x, y), _N)
    theta = math.atan2(x, y)
    t = (rho / (_A * _FF)) ** (1 / _N)
    phi = math.pi / 2 - 2 * math.atan(t)
    for _ in range(10):
        s = _E * math.sin(phi)
        phi = math.pi / 2 - 2 * math.atan(t * ((1 - s) / (1 + s)) ** (_E / 2))
    return math.degrees(phi), math.degrees(theta / _N + _LON0)


_POINT = re.compile(r"POINT\s*\(\s*([-0-9.eE]+)\s+([-0-9.eE]+)\s*\)")


def daily_volumes(path: Path) -> list[dict]:
    """Average daily volume per count location (segment id and point)."""
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise InputError(f"input file not found: {path}") from exc
    days: dict = defaultdict(lambda: defaultdict(list))
    meta = {}
    for r in rows:
        match = _POINT.match(r.get("wktgeom", ""))
        if not match:
            continue
        key = (r["segmentid"], r["wktgeom"])
        meta[key] = (float(match.group(1)), float(match.group(2)), r.get("street", ""))
        day = (r["yr"], r["m"], r["d"])
        days[key][day].append((int(r["intervals"]), float(r["volume"])))
    out = []
    for key, by_day in sorted(days.items()):
        totals = [
            sum(v for _, v in dirs)
            for dirs in by_day.values()
            if all(n == 96 for n, _ in dirs)
        ]
        if not totals:
            continue
        x, y, street = meta[key]
        lat, lon = state_plane_to_lat_lon(x, y)
        out.append(
            {
                "segmentid": key[0],
                "lat": lat,
                "lon": lon,
                "street": street,
                "days": len(totals),
                "daily_volume": sum(totals) / len(totals),
            }
        )
    return out


def _words(name: str) -> set[str]:
    from .nyc import normalize_street

    return set(normalize_street(name).split()) - {"ST", "AVE", "E", "W", "N", "S"}


def attach(counts, segments, shapes, seg_index, node_index) -> dict[str, float]:
    """Intersection id -> largest daily volume on an adjoining counted segment."""
    labels = {s.id: s.label for s in segments}
    best: dict[str, float] = {}
    for c in counts:
        candidates = [
            (d, sid)
            for d, sid in seg_index.within(c["lat"], c["lon"])
            if _words(labels.get(sid, "")) & _words(c["street"])
        ]
        if not candidates:
            continue
        sid = min(candidates)[1]
        shape = shapes[sid]
        for lat, lon in (shape[0], shape[-1]):
            for _, node_id in node_index.within(lat, lon)[:1]:
                best[node_id] = max(best.get(node_id, 0.0), c["daily_volume"])
    return best
