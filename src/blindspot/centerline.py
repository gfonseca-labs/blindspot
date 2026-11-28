"""Derive intersection points from NYC Street Centerline (CSCL) segments.

CSCL (NYC Open Data inkn-q76z) publishes street segments without node IDs.
An endpoint is identified by its coordinate and the segment's grade level at
that end, so streets that cross on different levels never form a node.

Rules, applied in order:

1. Keep constructed (status 2) vehicular segments: Street, Highway, Bridge,
   Tunnel and Ramp. Paths, boardwalks, step streets, driveways, alleys,
   non-physical segments, U-turn connectors and ferry routes are dropped.
2. A node is a (coordinate, level) pair shared by segment ends.
3. A node is an intersection when at least three segment ends meet there and
   at least one of those segments is a Street. Two ends are a bend or a name
   change; nodes touching only highways, ramps, bridges or tunnels are merges.
4. Intersection nodes closer than the consolidation distance are merged
   (single linkage), so a cross street meeting both carriageways of a divided
   road becomes one intersection at the centroid. Clusters wider than twice
   that distance are kept but counted, because chaining can join neighbours.

Each intersection also gets attributes describing its approaches, used by the
crash model (see model.py):

- legs: segment ends meeting the intersection, not counting segments wholly
  inside it (connectors between the carriageways of a divided road); 3 to 6.
- max_lanes (capped at 6) and sum_lanes (capped at 20) of travel lanes, with a
  missing value counted as absent; max_lanes defaults to 2.
- log_width: natural log of the widest approach in feet, clipped to 10–120.
- max_speed: highest posted speed limit in mph; 25 (the citywide default)
  when none is recorded.
- oneway: number of one-way segments (traffic direction FT or TF).
- truck_route, bike_lane, highway: 1 if any segment is a designated truck
  route, has a bike facility, or is a highway, bridge, tunnel or ramp.
- borough: the most common borough among the segments.
"""

from __future__ import annotations

import csv
import json
import math
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

from .config import BBox
from .geo import LocalPlane
from .records import InputError

CONSTRUCTED = "2"
STREET = 1
VEHICULAR = {1: "street", 2: "highway", 3: "bridge", 4: "tunnel", 9: "ramp"}
BOROUGHS = {
    "1": "Manhattan",
    "2": "Bronx",
    "3": "Brooklyn",
    "4": "Queens",
    "5": "Staten Island",
}
ATTRIBUTE_COLUMNS = (
    "legs",
    "max_lanes",
    "sum_lanes",
    "log_width",
    "max_speed",
    "oneway",
    "truck_route",
    "bike_lane",
    "highway",
    "borough",
)
COORD_DECIMALS = 7  # about 1 cm; CSCL endpoints that join are bit-identical


@dataclass(frozen=True)
class Segment:
    id: str
    rw_type: int
    name: str
    start: tuple[float, float]  # (lon, lat)
    end: tuple[float, float]
    start_level: str
    end_level: str
    lanes: float | None = None
    width: float | None = None
    speed: float | None = None
    oneway: bool = False
    truck: bool = False
    bike: bool = False
    borough: str = ""
    points: tuple[tuple[float, float], ...] = ()  # (lon, lat) vertices


@dataclass
class Derivation:
    # id, lat, lon, label, attributes
    intersections: list[tuple[str, float, float, str, dict[str, str]]]
    counts: Counter


def _number(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _endpoint(coords: list) -> tuple[float, float]:
    lon, lat = coords[0], coords[1]
    return (round(float(lon), COORD_DECIMALS), round(float(lat), COORD_DECIMALS))


def read_segments(path: Path) -> tuple[list[Segment], Counter]:
    """Read CSCL rows (a JSON list as served by the Socrata API)."""
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise InputError(f"input file not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise InputError(f"{path.name}: not valid JSON: {exc}") from exc
    if not isinstance(rows, list):
        raise InputError(f"{path.name}: expected a JSON list of segments")

    counts: Counter = Counter()
    segments = []
    for row in rows:
        counts["segments_read"] += 1
        if row.get("status") != CONSTRUCTED:
            counts["dropped_not_constructed"] += 1
            continue
        try:
            rw_type = int(row.get("rw_type", ""))
        except ValueError:
            counts["dropped_invalid_rw_type"] += 1
            continue
        if rw_type not in VEHICULAR:
            counts["dropped_non_vehicular"] += 1
            continue
        geom = row.get("the_geom") or {}
        lines = geom.get("coordinates") or []
        if (
            geom.get("type") != "MultiLineString"
            or not lines
            or not lines[0]
            or not lines[-1]
        ):
            counts["dropped_invalid_geometry"] += 1
            continue
        segments.append(
            Segment(
                id=str(row.get("physicalid", "")),
                rw_type=rw_type,
                name=" ".join((row.get("full_street_name") or "").split()),
                start=_endpoint(lines[0][0]),
                end=_endpoint(lines[-1][-1]),
                start_level=str(row.get("from_level_code", "")),
                end_level=str(row.get("to_level_code", "")),
                lanes=_number(row.get("number_travel_lanes")),
                width=_number(row.get("streetwidth")),
                speed=_number(row.get("posted_speed")),
                oneway=row.get("trafdir") in ("FT", "TF"),
                truck=bool(row.get("truck_route_type")),
                bike=bool(row.get("bike_lane")),
                borough=BOROUGHS.get(str(row.get("boroughcode", "")), ""),
                points=tuple(_endpoint(c) for line in lines for c in line),
            )
        )
    counts["segments_kept"] = len(segments)
    return segments, counts


def derive(segments: list[Segment], bbox: BBox, consolidate_m: float) -> Derivation:
    counts: Counter = Counter()
    ends: dict[tuple, list[Segment]] = defaultdict(list)
    for seg in segments:
        ends[(seg.start, seg.start_level)].append(seg)
        ends[(seg.end, seg.end_level)].append(seg)
    counts["nodes"] = len(ends)

    nodes = []
    for (point, level), segs in ends.items():
        if len(segs) < 3:
            continue
        if not any(s.rw_type == STREET for s in segs):
            counts["nodes_without_street"] += 1
            continue
        lon, lat = point
        if not bbox.contains(lon, lat):
            counts["nodes_outside_bbox"] += 1
            continue
        nodes.append((point, level, segs))
    counts["intersection_nodes"] = len(nodes)

    # Deterministic order before clustering.
    nodes.sort(key=lambda n: (n[0][1], n[0][0], n[1]))
    plane = LocalPlane(bbox)
    xy = [plane.xy(p[1], p[0]) for p, _, _ in nodes]
    parent = list(range(len(nodes)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    cell = consolidate_m
    grid: dict[tuple[int, int], list[int]] = defaultdict(list)
    for i, (x, y) in enumerate(xy):
        grid[(math.floor(x / cell), math.floor(y / cell))].append(i)
    for (cx, cy), members in grid.items():
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for j in grid.get((cx + dx, cy + dy), ()):
                    for i in members:
                        if i < j and math.dist(xy[i], xy[j]) <= consolidate_m:
                            parent[find(j)] = find(i)

    clusters: dict[int, list[int]] = defaultdict(list)
    for i in range(len(nodes)):
        clusters[find(i)].append(i)

    result = []
    for members in clusters.values():
        lat = sum(nodes[i][0][1] for i in members) / len(members)
        lon = sum(nodes[i][0][0] for i in members) / len(members)
        names = sorted({s.name for i in members for s in nodes[i][2] if s.name})
        first = min(members)
        point, level, _ = nodes[first]
        node_id = f"{point[1]:.6f}_{point[0]:.6f}_{level}"
        if len(members) > 1:
            counts["consolidated_clusters"] += 1
            counts["nodes_merged"] += len(members)
            width = max(math.dist(xy[a], xy[b]) for a in members for b in members)
            if width > 2 * consolidate_m:
                counts["clusters_wider_than_2x"] += 1
        result.append(
            (node_id, lat, lon, " & ".join(names), _attributes(nodes, members))
        )
    result.sort(key=lambda r: r[0])
    counts["intersections"] = len(result)
    return Derivation(result, counts)


def _attributes(nodes, members) -> dict[str, str]:
    keys = {(nodes[i][0], nodes[i][1]) for i in members}
    segments = {s.id: s for i in members for s in nodes[i][2]}
    legs = sum(
        1
        for s in segments.values()
        if ((s.start, s.start_level) in keys) + ((s.end, s.end_level) in keys) == 1
    )
    lanes = [s.lanes for s in segments.values() if s.lanes is not None]
    widths = [s.width for s in segments.values() if s.width is not None]
    speeds = [s.speed for s in segments.values() if s.speed is not None]
    boroughs = Counter(s.borough for s in segments.values() if s.borough)
    # Most common borough; ties go to the alphabetically first name.
    borough = min(boroughs, key=lambda b: (-boroughs[b], b)) if boroughs else "Unknown"
    width = min(max(max(widths, default=30.0), 10.0), 120.0)
    return {
        "legs": str(min(max(legs, 3), 6)),
        "max_lanes": f"{min(max(lanes, default=2.0), 6.0):g}",
        "sum_lanes": f"{min(sum(lanes), 20.0):g}",
        "log_width": f"{math.log(width):.6f}",
        "max_speed": f"{max(speeds, default=25.0):g}",
        "oneway": str(sum(1 for s in segments.values() if s.oneway)),
        "truck_route": str(int(any(s.truck for s in segments.values()))),
        "bike_lane": str(int(any(s.bike for s in segments.values()))),
        "highway": str(int(any(s.rw_type in (2, 3, 4, 9) for s in segments.values()))),
        "borough": borough,
    }


def write_intersections(path: Path, derivation: Derivation) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(
            ("intersection_id", "latitude", "longitude", "label", *ATTRIBUTE_COLUMNS)
        )
        for node_id, lat, lon, label, attrs in derivation.intersections:
            writer.writerow(
                (
                    node_id,
                    f"{lat:.7f}",
                    f"{lon:.7f}",
                    label,
                    *(attrs[c] for c in ATTRIBUTE_COLUMNS),
                )
            )


SEGMENT_ATTRIBUTE_COLUMNS = (
    "length_m",
    "log_length_km",
    "lanes",
    "log_width",
    "speed",
    "oneway",
    "truck_route",
    "bike_lane",
    "highway",
    "borough",
)


def _length_m(points, plane: LocalPlane) -> float:
    xy = [plane.xy(lat, lon) for lon, lat in points]
    return sum(math.dist(xy[i], xy[i + 1]) for i in range(len(xy) - 1))


def write_segments(
    path: Path, segments: list[Segment], bbox: BBox, min_length_m: float = 1.0
) -> Counter:
    """Write vehicular segments inside the bbox as sites for mid-block crashes."""
    plane = LocalPlane(bbox)
    counts: Counter = Counter()
    rows = []
    for seg in sorted(segments, key=lambda s: s.id):
        points = seg.points or (seg.start, seg.end)
        mid_lon = sum(p[0] for p in points) / len(points)
        mid_lat = sum(p[1] for p in points) / len(points)
        if not bbox.contains(mid_lon, mid_lat):
            counts["segments_outside_bbox"] += 1
            continue
        length = _length_m(points, plane)
        if length < min_length_m or len(points) < 2:
            counts["segments_too_short"] += 1
            continue
        width = min(max(seg.width or 30.0, 10.0), 120.0)
        rows.append(
            (
                seg.id,
                f"{mid_lat:.7f}",
                f"{mid_lon:.7f}",
                seg.name,
                ";".join(f"{lat:.7f} {lon:.7f}" for lon, lat in points),
                f"{length:.1f}",
                f"{math.log(length / 1000):.6f}",
                f"{min(seg.lanes or 2.0, 6.0):g}",
                f"{math.log(width):.6f}",
                f"{seg.speed or 25.0:g}",
                int(seg.oneway),
                int(seg.truck),
                int(seg.bike),
                int(seg.rw_type != STREET),
                seg.borough or "Unknown",
            )
        )
    ids = [r[0] for r in rows]
    if len(ids) != len(set(ids)):
        # Several CSCL rows can share a physical id; keep each once.
        seen, unique = set(), []
        for r in rows:
            if r[0] not in seen:
                seen.add(r[0])
                unique.append(r)
        counts["duplicate_ids_dropped"] = len(rows) - len(unique)
        rows = unique
    counts["segments_written"] = len(rows)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(
            (
                "segment_id",
                "latitude",
                "longitude",
                "label",
                "geometry",
                *SEGMENT_ATTRIBUTE_COLUMNS,
            )
        )
        writer.writerows(rows)
    return counts
