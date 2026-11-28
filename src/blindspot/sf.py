"""San Francisco inputs: injury crashes (DataSF ubvf-ztfx) and streets (3psu-pn9h).

Every row of the crash table is an injury crash. A crash is KSI if its
`collision_severity` is "Fatal" or "Injury (Severe)" (the California "severe
injury" level, KABCO A). The table gives people killed and people injured in
total, not the number severely injured, so a severe-injury crash is written
with `persons_seriously_injured` = 1 (at least one) and a fatal crash with 0.
Crash counts, which Blindspot ranks, are unaffected.

Road user comes from `mviw` ("motor vehicle involved with"): Pedestrian ->
pedestrian, Bicycle -> cyclist, a motor vehicle, object or non-collision ->
motorist, "Not Stated" -> unknown. Unlike NYC, this describes the crash type,
not who was hurt.

Streets: active segments in the STREETS, FREEWAYS and island/development
street layers. Class codes, as inferred from the street names in each class:
1 freeway, 2 major arterial, 3 arterial, 4 collector, 5 residential, 6 ramp,
0 minor or other.
"""

from __future__ import annotations

import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

from . import nodes
from .config import BBox
from .records import COLLISION_COLUMNS, InputError

KSI = {"Fatal", "Injury (Severe)"}
LAYERS = {"STREETS", "FREEWAYS", "STREETS_TI", "STREETS_HUNTERSP", "STREETS_YBI"}
ROAD_USER = {"Pedestrian": "pedestrian", "Bicycle": "cyclist", "Not Stated": "unknown"}
ATTRIBUTE_COLUMNS = ("legs", "major", "arterial", "collector", "oneway", "freeway")
CONTEXT_COLUMNS = (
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


def _int(text: str) -> int:
    try:
        return int(float(text))
    except ValueError:
        return 0


def prepare(crashes: Path, out: Path, context_out: Path | None = None) -> Counter:
    try:
        handle = crashes.open(newline="", encoding="utf-8")
    except FileNotFoundError as exc:
        raise InputError(f"input file not found: {crashes}") from exc
    counts: Counter = Counter()
    ksi, context = [], []
    with handle:
        reader = csv.DictReader(handle)
        need = {
            "unique_id",
            "collision_datetime",
            "tb_latitude",
            "tb_longitude",
            "collision_severity",
            "number_killed",
            "number_injured",
            "mviw",
        }
        missing = need - set(reader.fieldnames or [])
        if missing:
            raise InputError(
                f"{crashes.name}: missing columns {', '.join(sorted(missing))}"
            )
        for row in reader:
            counts["rows_read"] += 1
            day = row["collision_datetime"][:10]
            lat, lon = row["tb_latitude"].strip(), row["tb_longitude"].strip()
            killed = _int(row["number_killed"])
            injured = _int(row["number_injured"])
            user = ROAD_USER.get(row["mviw"], "motorist")
            severity = row["collision_severity"]
            if severity in KSI:
                counts["ksi"] += 1
                serious = 1 if severity == "Injury (Severe)" else 0
                ksi.append((row["unique_id"], day, lat, lon, killed, serious, user))
            context.append(
                (
                    row["unique_id"],
                    day,
                    lat,
                    lon,
                    killed,
                    max(injured, 1),
                    int(user == "pedestrian"),
                    int(user == "cyclist"),
                    int(user == "motorist"),
                )
            )
    for path, columns, rows in (
        (out, (*COLLISION_COLUMNS, "road_user"), ksi),
        (context_out, CONTEXT_COLUMNS, context),
    ):
        if path is None:
            continue
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(columns)
            writer.writerows(sorted(rows))
    return counts


def intersections(
    path: Path, bbox: BBox, out: Path, consolidate_m: float = 15.0
) -> Counter:
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise InputError(f"input file not found: {path}") from exc
    counts: Counter = Counter()
    ends: dict[str, list[nodes.End]] = defaultdict(list)
    point: dict[str, tuple[float, float]] = {}
    for row in rows:
        counts["segments_read"] += 1
        if row.get("layer") not in LAYERS or row.get("active") is not True:
            counts["dropped_layer_or_inactive"] += 1
            continue
        line = (row.get("line") or {}).get("coordinates") or []
        if len(line) < 2:
            counts["dropped_geometry"] += 1
            continue
        klass = str(row.get("classcode") or "0")
        oneway = row.get("oneway") in ("F", "T")
        for node, (lon, lat) in (
            (row.get("f_node_cnn"), line[0][:2]),
            (row.get("t_node_cnn"), line[-1][:2]),
        ):
            if not node:
                continue
            key = str(int(float(node)))
            ends[key].append(nodes.End(klass, row.get("streetname") or "", oneway))
            point[key] = (float(lat), float(lon))
        counts["segments_kept"] += 1
    clusters, extra = nodes.derive(ends, point, bbox, consolidate_m)
    counts.update(extra)
    out_rows = []
    for ids, lat, lon in clusters:
        segs = [e for n in ids for e in ends[n]]
        out_rows.append(
            (
                f"sf_{ids[0]}",
                f"{lat:.7f}",
                f"{lon:.7f}",
                " & ".join(sorted({e.name for e in segs if e.name})),
                nodes.legs(ends, ids),
                sum(1 for e in segs if e.klass == "2"),
                sum(1 for e in segs if e.klass == "3"),
                sum(1 for e in segs if e.klass == "4"),
                sum(1 for e in segs if e.oneway),
                int(any(e.klass in ("1", "6") for e in segs)),
            )
        )
    counts["intersections"] = len(out_rows)
    nodes.write(out, ATTRIBUTE_COLUMNS, out_rows)
    return counts
