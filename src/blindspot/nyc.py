"""Normalize NYC DOT SIRTA records into the Blindspot collision table.

SIRTA (NYC Open Data xeqp-qz8h) lists crashes with at least one fatality or
NYS DMV "A" (severe) injury. Many rows, especially fatal ones, are published
without coordinates. SIRTA's numeric "Collision ID" cannot be joined to the
NYPD crash table (h9gi-nx95), which publishes hashed IDs, so locations are
recovered by matching on date, time and street name instead:

1. Candidates are NYPD crashes with the same date and the same HH:MM time.
2. A candidate passes if it shares at least one normalized street name with
   the SIRTA row (on street, cross street, or the street part of an address).
3. A match is accepted only if exactly one candidate passes, that NYPD crash
   is claimed by no other SIRTA row, and it has coordinates.

`validate` applies the same rule to SIRTA rows that do have coordinates and
reports how far the matched NYPD location lies from SIRTA's own.

SIRTA does not say who was hurt. The matched NYPD record does, by road user,
for all injuries (not severity), so each matched crash is labelled by the
first of pedestrian, cyclist or motorist with anyone killed or injured. The
label means "a crash in which a pedestrian was hurt", not that the seriously
injured person was the pedestrian. Unmatched crashes are "unknown".
"""

from __future__ import annotations

import csv
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

from .records import COLLISION_COLUMNS, InputError

SIRTA_COLUMNS = (
    "open_data_crash_id",
    "crash_date",
    "crash_time",
    "latitude",
    "longitude",
    "total_fatalities",
    "total_severe_injuries",
    "on_street",
    "cross_street",
    "address",
)
NYPD_COLUMNS = (
    "collision_id",
    "crash_date",
    "crash_time",
    "on_street_name",
    "cross_street_name",
    "off_street_name",
    "latitude",
    "longitude",
)
ROAD_USER_FIELDS = {
    "pedestrian": ("number_of_pedestrians_killed", "number_of_pedestrians_injured"),
    "cyclist": ("number_of_cyclist_killed", "number_of_cyclist_injured"),
    "motorist": ("number_of_motorist_killed", "number_of_motorist_injured"),
}
NYPD_ROAD_USER_COLUMNS = tuple(f for pair in ROAD_USER_FIELDS.values() for f in pair)
OUTPUT_COLUMNS = (*COLLISION_COLUMNS, "location_source", "road_user")
CONTEXT_OUTPUT_COLUMNS = (
    "crash_id",
    "crash_date",
    "latitude",
    "longitude",
    "persons_killed",
    "persons_injured",
    "pedestrian",
    "cyclist",
    "motorist",
)

_WORDS = {
    "STREET": "ST",
    "AVENUE": "AVE",
    "AV": "AVE",
    "BOULEVARD": "BLVD",
    "ROAD": "RD",
    "PLACE": "PL",
    "PARKWAY": "PKWY",
    "EXPRESSWAY": "EXPY",
    "EXPWY": "EXPY",
    "DRIVE": "DR",
    "LANE": "LN",
    "COURT": "CT",
    "TERRACE": "TER",
    "HIGHWAY": "HWY",
    "BRIDGE": "BR",
    "EAST": "E",
    "WEST": "W",
    "NORTH": "N",
    "SOUTH": "S",
    "SAINT": "ST",
}


def normalize_street(text: str) -> str:
    """Uppercase, drop punctuation and ordinal suffixes, abbreviate common words."""
    words = re.sub(r"[^A-Z0-9 ]", " ", text.upper()).split()
    words = [re.sub(r"^(\d+)(ST|ND|RD|TH)$", r"\1", w) for w in words]
    return " ".join(_WORDS.get(w, w) for w in words)


def street_of_address(text: str) -> str:
    """Strip a leading house number such as '3207' or '201-40'."""
    return re.sub(r"^\s*\d+[A-Z]?(-\d+[A-Z]?)?\s+", "", text.upper())


def _streets(*names: str, address: str = "") -> frozenset[str]:
    found = {normalize_street(n) for n in names if n}
    if address:
        found.add(normalize_street(street_of_address(address)))
    return frozenset(s for s in found if s)


def _rows(
    path: Path, required: tuple[str, ...], optional: tuple[str, ...] = ()
) -> list[dict[str, str]]:
    try:
        with path.open(newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle)
            fields = {(f or "").strip().lower(): f for f in reader.fieldnames or []}
            missing = [c for c in required if c not in fields]
            if missing:
                raise InputError(f"{path.name}: missing columns {', '.join(missing)}")
            wanted = required + tuple(c for c in optional if c in fields)
            return [
                {c: (row[fields[c]] or "").strip() for c in wanted} for row in reader
            ]
    except FileNotFoundError as exc:
        raise InputError(f"input file not found: {path}") from exc


def _coordinates(lat: str, lon: str) -> tuple[float, float] | None:
    try:
        point = (float(lat), float(lon))
    except ValueError:
        return None
    return point if point[0] != 0 and point[1] != 0 else None


def _key(day: str, time: str) -> tuple[str, str]:
    hour, _, minute = time.partition(":")
    return (day[:10], f"{hour.zfill(2)}:{minute[:2]}")


@dataclass(frozen=True)
class Match:
    crash_id: str
    status: str  # matched, no_time_candidate, no_street_match, multiple, shared, no_coordinates
    point: tuple[float, float] | None
    record: dict[str, str] | None = None  # the matched NYPD row, if unique


def _int(text: str) -> int:
    return int(text) if text.isdigit() else 0


def road_user(record: dict[str, str] | None) -> str:
    """First road-user group with anyone killed or injured, else unknown."""
    if record is None:
        return "unknown"
    for group, fields in ROAD_USER_FIELDS.items():
        if any(_int(record.get(f, "")) > 0 for f in fields):
            return group
    return "unknown"


def match(sirta: list[dict[str, str]], nypd: list[dict[str, str]]) -> dict[str, Match]:
    """Match every SIRTA row with an ID; returns crash_id -> Match."""
    by_time: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
    for row in nypd:
        by_time[_key(row["crash_date"], row["crash_time"])].append(row)

    chosen: dict[str, dict[str, str] | None] = {}
    status: dict[str, str] = {}
    for row in sirta:
        crash_id = row["open_data_crash_id"]
        if not crash_id:
            continue
        candidates = by_time.get(_key(row["crash_date"], row["crash_time"]), [])
        if not candidates:
            status[crash_id] = "no_time_candidate"
            continue
        wanted = _streets(row["on_street"], row["cross_street"], address=row["address"])
        passing = [
            c
            for c in candidates
            if wanted
            & _streets(
                c["on_street_name"],
                c["cross_street_name"],
                address=c["off_street_name"],
            )
        ]
        if not passing:
            status[crash_id] = "no_street_match"
        elif len(passing) > 1:
            status[crash_id] = "multiple"
        else:
            chosen[crash_id] = passing[0]
            status[crash_id] = "matched"

    claims = Counter(c["collision_id"] for c in chosen.values() if c)
    result = {}
    for crash_id, state in status.items():
        point = record = None
        if state == "matched":
            candidate = chosen[crash_id]
            if claims[candidate["collision_id"]] > 1:
                state = "shared"
            else:
                record = candidate
                point = _coordinates(candidate["latitude"], candidate["longitude"])
                if point is None:
                    state = "no_coordinates"
        result[crash_id] = Match(crash_id, state, point, record)
    return result


def _distance_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat = math.radians((a[0] + b[0]) / 2)
    dy = (a[0] - b[0]) * 111_195.0
    dx = (a[1] - b[1]) * 111_195.0 * math.cos(lat)
    return math.hypot(dx, dy)


def validate(sirta_path: Path, nypd_path: Path, threshold_m: float = 30.0) -> dict:
    """Apply the matcher to SIRTA rows that have coordinates; compare locations."""
    sirta = _rows(sirta_path, SIRTA_COLUMNS)
    matches = match(sirta, _rows(nypd_path, NYPD_COLUMNS))
    distances = []
    statuses: Counter = Counter()
    for row in sirta:
        own = _coordinates(row["latitude"], row["longitude"])
        m = matches.get(row["open_data_crash_id"])
        if own is None or m is None:
            continue
        statuses[m.status] += 1
        if m.point is not None:
            distances.append(_distance_m(own, m.point))
    distances.sort()
    within = sum(d <= threshold_m for d in distances)
    return {
        "rows_with_coordinates": sum(statuses.values()),
        "status": dict(sorted(statuses.items())),
        "matched_with_coordinates": len(distances),
        "within_threshold": within,
        "threshold_m": threshold_m,
        "share_within_threshold": within / len(distances) if distances else None,
        "median_distance_m": distances[len(distances) // 2] if distances else None,
        "p95_distance_m": distances[int(len(distances) * 0.95)] if distances else None,
    }


def prepare(sirta: Path, out: Path, nypd: Path | None = None) -> Counter:
    """Write the normalized table; return counts by location source.

    With `nypd`, SIRTA rows without coordinates take the location of a unique
    NYPD match. Every output row records its location source.
    """
    rows = _rows(sirta, SIRTA_COLUMNS)
    matches = (
        match(rows, _rows(nypd, NYPD_COLUMNS, NYPD_ROAD_USER_COLUMNS))
        if nypd is not None
        else {}
    )
    counts: Counter = Counter()
    output = []
    for row in rows:
        crash_id = row["open_data_crash_id"]
        lat, lon = row["latitude"], row["longitude"]
        if _coordinates(lat, lon) is not None:
            source = "sirta"
        else:
            m = matches.get(crash_id)
            if m is not None and m.point is not None:
                lat, lon = f"{m.point[0]:.7f}", f"{m.point[1]:.7f}"
                source = "nypd_match"
            else:
                lat, lon = "", ""
                source = f"none:{m.status}" if m is not None else "none"
        counts[source] += 1
        output.append(
            (
                crash_id,
                row["crash_date"][:10],  # source carries a midnight timestamp
                lat,
                lon,
                row["total_fatalities"],
                row["total_severe_injuries"],
                source,
                road_user(matches[crash_id].record if crash_id in matches else None),
            )
        )

    output.sort()
    with out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(OUTPUT_COLUMNS)
        writer.writerows(output)
    return counts


def prepare_context(
    nypd: Path | list[Path], out: Path, fatal_out: Path | None = None
) -> Counter:
    """Write every NYPD crash with anyone killed or injured; return counts.

    Several files (for example the 2012-2021 history and the current
    download) are read in turn; a collision id seen twice is kept once. With
    `fatal_out`, crashes with anyone killed are also written as a collision
    table (persons_seriously_injured 0: NYPD does not record severity).
    """
    rows = []
    seen: set[str] = set()
    for path in nypd if isinstance(nypd, list) else [nypd]:
        for row in _rows(
            path,
            NYPD_COLUMNS + ("number_of_persons_killed", "number_of_persons_injured"),
            NYPD_ROAD_USER_COLUMNS,
        ):
            if row["collision_id"] not in seen:
                seen.add(row["collision_id"])
                rows.append(row)
    counts: Counter = Counter()
    output = []
    for row in rows:
        killed = _int(row["number_of_persons_killed"])
        injured = _int(row["number_of_persons_injured"])
        if killed + injured == 0:
            counts["no_casualty"] += 1
            continue
        point = _coordinates(row["latitude"], row["longitude"])
        counts[
            "written_with_coordinates" if point else "written_without_coordinates"
        ] += 1
        output.append(
            (
                row["collision_id"],
                row["crash_date"][:10],
                f"{point[0]:.7f}" if point else "",
                f"{point[1]:.7f}" if point else "",
                killed,
                injured,
                *(
                    int(any(_int(row.get(f, "")) > 0 for f in fields))
                    for fields in ROAD_USER_FIELDS.values()
                ),
            )
        )
    output.sort()
    with out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(CONTEXT_OUTPUT_COLUMNS)
        writer.writerows(output)
    if fatal_out is not None:
        fatal = [r[:5] + (0, "unknown") for r in output if r[4] > 0]
        counts["fatal"] = len(fatal)
        with fatal_out.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow((*COLLISION_COLUMNS, "road_user"))
            writer.writerows(fatal)
    return counts
