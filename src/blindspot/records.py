"""Read and validate normalized collision and intersection tables.

Intersection problems are fatal: the reference geometry must be clean.
Collision problems are per-record exclusions with a recorded reason, because
administrative crash data routinely contains unusable rows.
"""

from __future__ import annotations

import csv
import math
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .config import BBox, Period

COLLISION_COLUMNS = (
    "crash_id",
    "crash_date",
    "latitude",
    "longitude",
    "persons_killed",
    "persons_seriously_injured",
)
INTERSECTION_COLUMNS = ("intersection_id", "latitude", "longitude", "label")

# Exclusion reasons in the order they are tested. A record gets the first one.
EXCLUSION_REASONS = (
    "missing_id",
    "conflicting_duplicate",
    "invalid_date",
    "out_of_period",
    "invalid_severity",
    "missing_coordinates",
    "invalid_coordinates",
    "outside_study_area",
    "no_intersection_within_radius",
    "ambiguous_intersection",
)


class InputError(ValueError):
    """An input table cannot be used at all."""


@dataclass(frozen=True)
class Intersection:
    id: str
    lat: float
    lon: float
    label: str
    # Extra columns of the intersections table, used as model covariates.
    attributes: dict[str, str] = field(default_factory=dict, hash=False)


@dataclass(frozen=True)
class KsiCrash:
    """A killed-or-seriously-injured crash event that passed record checks."""

    id: str
    day: date
    lat: float
    lon: float
    killed: int
    seriously_injured: int


@dataclass
class Screening:
    """Outcome of record checks for one collision table and one period."""

    rows_read: int
    duplicate_rows_dropped: int
    non_ksi_in_period: int
    excluded: Counter
    eligible: list[KsiCrash]
    excluded_ids: dict[str, list[str]]


def _read_rows(path: Path, required: tuple[str, ...]) -> list[dict[str, str]]:
    try:
        with path.open(newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            missing = [c for c in required if c not in (reader.fieldnames or [])]
            if missing:
                raise InputError(f"{path.name}: missing columns {', '.join(missing)}")
            return [
                {k: (v or "").strip() for k, v in row.items() if k} for row in reader
            ]
    except FileNotFoundError as exc:
        raise InputError(f"input file not found: {path}") from exc
    except UnicodeDecodeError as exc:
        raise InputError(f"{path.name}: not UTF-8 text") from exc


def _coordinate(text: str) -> float | None:
    try:
        value = float(text)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def _valid_lat_lon(lat: float | None, lon: float | None) -> bool:
    return (
        lat is not None and lon is not None and -90 <= lat <= 90 and -180 <= lon <= 180
    )


def read_intersections(path: Path, bbox: BBox) -> list[Intersection]:
    rows = _read_rows(path, INTERSECTION_COLUMNS)
    if not rows:
        raise InputError(f"{path.name}: no intersections")
    seen: set[str] = set()
    result = []
    for line, row in enumerate(rows, start=2):
        node_id = row["intersection_id"]
        if not node_id:
            raise InputError(f"{path.name}:{line}: empty intersection_id")
        if node_id in seen:
            raise InputError(f"{path.name}:{line}: duplicate intersection_id {node_id}")
        seen.add(node_id)
        lat, lon = _coordinate(row["latitude"]), _coordinate(row["longitude"])
        if not _valid_lat_lon(lat, lon):
            raise InputError(f"{path.name}:{line}: invalid coordinates for {node_id}")
        if not bbox.contains(lon, lat):
            raise InputError(
                f"{path.name}:{line}: {node_id} lies outside analysis.bbox"
            )
        extra = {k: v for k, v in row.items() if k not in INTERSECTION_COLUMNS}
        result.append(Intersection(node_id, lat, lon, row["label"], extra))
    return sorted(result, key=lambda n: n.id)


def read_collision_rows(path: Path) -> list[dict[str, str]]:
    return _read_rows(path, COLLISION_COLUMNS)


def _count(text: str) -> int | None:
    if not text.isdigit():  # rejects blanks, signs, decimals
        return None
    return int(text)


def screen(rows: list[dict[str, str]], period: Period, bbox: BBox) -> Screening:
    """Deduplicate, validate and classify collision rows for one period."""
    excluded: Counter = Counter()
    excluded_ids: dict[str, list[str]] = {}

    def exclude(reason: str, crash_id: str) -> None:
        excluded[reason] += 1
        excluded_ids.setdefault(reason, []).append(crash_id)

    by_id: dict[str, list[dict[str, str]]] = {}
    for row in rows:
        if not row["crash_id"]:
            exclude("missing_id", "")
            continue
        by_id.setdefault(row["crash_id"], []).append(
            {c: row[c] for c in COLLISION_COLUMNS}
        )

    duplicates = 0
    eligible = []
    non_ksi = 0
    for crash_id in sorted(by_id):
        group = by_id[crash_id]
        if any(r != group[0] for r in group[1:]):
            for _ in group:
                exclude("conflicting_duplicate", crash_id)
            continue
        duplicates += len(group) - 1
        row = group[0]

        try:
            day = date.fromisoformat(row["crash_date"])
        except ValueError:
            exclude("invalid_date", crash_id)
            continue
        if not period.contains(day):
            exclude("out_of_period", crash_id)
            continue

        killed = _count(row["persons_killed"])
        injured = _count(row["persons_seriously_injured"])
        if killed is None or injured is None:
            exclude("invalid_severity", crash_id)
            continue
        if killed == 0 and injured == 0:
            non_ksi += 1
            continue

        if not row["latitude"] or not row["longitude"]:
            exclude("missing_coordinates", crash_id)
            continue
        lat, lon = _coordinate(row["latitude"]), _coordinate(row["longitude"])
        if lat == 0 and lon == 0:  # common placeholder for "not geocoded"
            exclude("missing_coordinates", crash_id)
            continue
        if not _valid_lat_lon(lat, lon):
            exclude("invalid_coordinates", crash_id)
            continue
        if not bbox.contains(lon, lat):
            exclude("outside_study_area", crash_id)
            continue
        eligible.append(KsiCrash(crash_id, day, lat, lon, killed, injured))

    return Screening(
        rows_read=len(rows),
        duplicate_rows_dropped=duplicates,
        non_ksi_in_period=non_ksi,
        excluded=excluded,
        eligible=eligible,
        excluded_ids=excluded_ids,
    )


CONTEXT_COLUMNS = (
    "crash_id",
    "crash_date",
    "latitude",
    "longitude",
    "persons_killed",
    "persons_injured",
)
ROAD_USERS = ("pedestrian", "cyclist", "motorist")


def read_context_rows(path: Path) -> list[dict[str, str]]:
    """Read all injury crashes, shaped like collision rows.

    `persons_injured` stands in for `persons_seriously_injured`, so the same
    screening keeps every crash with any casualty. Road-user flag columns
    (pedestrian, cyclist, motorist) are kept when present.
    """
    rows = _read_rows(path, CONTEXT_COLUMNS)
    for row in rows:
        row["persons_seriously_injured"] = row.pop("persons_injured")
    return rows


def for_road_user(
    rows: list[dict[str, str]], group: str, context: bool = False
) -> list[dict[str, str]]:
    """KSI rows whose road_user is `group`, or context rows flagged for it."""
    if group not in ROAD_USERS:
        raise InputError(f"unknown road user group {group!r}")
    if context:
        return [r for r in rows if r.get(group) == "1"]
    if rows and "road_user" not in rows[0]:
        raise InputError("collisions table has no road_user column")
    return [r for r in rows if r.get("road_user") == group]


SEGMENT_COLUMNS = ("segment_id", "latitude", "longitude", "label", "geometry")


def read_segments(
    path: Path, bbox: BBox
) -> tuple[list[Intersection], dict[str, list[tuple[float, float]]]]:
    """Street segments as sites (at their midpoints) plus their geometry.

    `geometry` is a list of "lat lon" vertices separated by semicolons.
    """
    rows = _read_rows(path, SEGMENT_COLUMNS)
    sites, shapes = [], {}
    for line, row in enumerate(rows, start=2):
        seg_id = row["segment_id"]
        if not seg_id or seg_id in shapes:
            raise InputError(f"{path.name}:{line}: empty or duplicate segment_id")
        try:
            points = [
                tuple(float(v) for v in vertex.split())
                for vertex in row["geometry"].split(";")
            ]
            lat, lon = float(row["latitude"]), float(row["longitude"])
        except ValueError as exc:
            raise InputError(f"{path.name}:{line}: invalid geometry") from exc
        if len(points) < 2 or any(len(p) != 2 for p in points):
            raise InputError(f"{path.name}:{line}: geometry needs two or more points")
        shapes[seg_id] = points
        extra = {k: v for k, v in row.items() if k not in SEGMENT_COLUMNS}
        sites.append(Intersection(seg_id, lat, lon, row["label"], extra))
    return sorted(sites, key=lambda n: n.id), shapes
