"""Chicago inputs: crash records and intersections from the street centerline.

Crashes (Chicago Data Portal 85ca-t3if) carry a location and the number of
people with fatal and incapacitating injuries. An incapacitating injury is the
"A" level of the KABCO scale, the same level NYC DOT counts as a serious
injury, so a crash with either is a KSI crash. Every crash with any injury is
also written to the context table for the injury-crash covariate. Chicago's
crash table has no road-user breakdown, so road-user rankings are NYC only.

Intersections come from the street centerline (9p6u-2jwe): segment ends are
joined by node id, and a node with three or more ends of public street
segments is an intersection. Classes kept: 1 expressway, 2 arterial,
3 collector, 4 neighbourhood street; others (ramps, alleys, rivers and
unclassified lines) are dropped. Nodes within 15 m are merged as in NYC.
"""

from __future__ import annotations

import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

from . import nodes
from .config import BBox
from .records import COLLISION_COLUMNS, InputError

CLASSES = {"1": "expressway", "2": "arterial", "3": "collector", "4": "street"}
ATTRIBUTE_COLUMNS = ("legs", "arterial", "collector", "oneway", "expressway")
CONTEXT_COLUMNS = (
    "crash_id",
    "crash_date",
    "latitude",
    "longitude",
    "persons_killed",
    "persons_injured",
)


def _int(text: str) -> int:
    try:
        return int(float(text))
    except ValueError:
        return 0


def prepare(crashes: Path, out: Path, context_out: Path | None = None) -> Counter:
    """Write the KSI collision table (and optionally the injury-crash table)."""
    try:
        handle = crashes.open(newline="", encoding="utf-8")
    except FileNotFoundError as exc:
        raise InputError(f"input file not found: {crashes}") from exc
    with handle:
        reader = csv.DictReader(handle)
        need = {
            "crash_record_id",
            "crash_date",
            "latitude",
            "longitude",
            "injuries_fatal",
            "injuries_incapacitating",
            "injuries_total",
        }
        missing = need - set(reader.fieldnames or [])
        if missing:
            raise InputError(
                f"{crashes.name}: missing columns {', '.join(sorted(missing))}"
            )
        counts: Counter = Counter()
        ksi, context = [], []
        for row in reader:
            killed = _int(row["injuries_fatal"])
            serious = _int(row["injuries_incapacitating"])
            injured = _int(row["injuries_total"])
            day = row["crash_date"][:10]
            lat, lon = row["latitude"].strip(), row["longitude"].strip()
            if killed or serious:
                counts["ksi"] += 1
                ksi.append((row["crash_record_id"], day, lat, lon, killed, serious))
            if killed or injured:
                counts["any_injury"] += 1
                context.append((row["crash_record_id"], day, lat, lon, killed, injured))
            counts["rows_read"] += 1
    for path, columns, rows in (
        (out, COLLISION_COLUMNS, ksi),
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
    """Derive intersections from centerline segments; write the table."""
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise InputError(f"input file not found: {path}") from exc
    counts: Counter = Counter()
    ends: dict[str, list[tuple]] = defaultdict(list)  # node id -> segment ends
    point: dict[str, tuple[float, float]] = {}
    for row in rows:
        counts["segments_read"] += 1
        klass = str(row.get("class", ""))
        if klass not in CLASSES:
            counts["dropped_class"] += 1
            continue
        geom = row.get("the_geom") or {}
        lines = geom.get("coordinates") or []
        if geom.get("type") != "MultiLineString" or not lines or not lines[0]:
            counts["dropped_geometry"] += 1
            continue
        name = " ".join(
            p
            for p in (row.get("pre_dir"), row.get("street_nam"), row.get("street_typ"))
            if p
        )
        oneway = bool((row.get("oneway_dir") or "").strip())
        for node, (lon, lat) in (
            (row.get("fnode_id"), lines[0][0][:2]),
            (row.get("tnode_id"), lines[-1][-1][:2]),
        ):
            if not node:
                continue
            ends[str(node)].append((klass, name, oneway))
            point[str(node)] = (float(lat), float(lon))
        counts["segments_kept"] += 1

    clusters, extra = nodes.derive(
        {n: [nodes.End(k, name, o) for k, name, o in e] for n, e in ends.items()},
        point,
        bbox,
        consolidate_m,
    )
    counts.update(extra)
    out_rows = []
    for ids, lat, lon in clusters:
        segs = [e for n in ids for e in ends[n]]
        names = sorted({name for _, name, _ in segs if name})
        out_rows.append(
            (
                f"chi_{ids[0]}",
                f"{lat:.7f}",
                f"{lon:.7f}",
                " & ".join(names),
                nodes.legs({n: ends[n] for n in ids}, ids),
                sum(1 for k, _, _ in segs if k == "2"),
                sum(1 for k, _, _ in segs if k == "3"),
                sum(1 for _, _, o in segs if o),
                int(any(k == "1" for k, _, _ in segs)),
            )
        )
    counts["intersections"] = len(out_rows)
    nodes.write(out, ATTRIBUTE_COLUMNS, out_rows)
    return counts
