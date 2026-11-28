"""Download a dated snapshot of the NYC inputs.

Usage: python scripts/download_nyc.py DEST_DIR [DATASET ...]

DATASET is any of sirta, cscl, nypd, atvc, nypd_history, priority and sip.
With no dataset names, all of them are downloaded. The main run needs only
sirta, cscl and nypd. manifest.json is updated per dataset, so one source can
be refreshed without touching the others.

- NYC DOT SIRTA crash records (xeqp-qz8h): sirta.json (raw API response) and
  sirta.csv (selected fields).
- NYC Street Centerline, CSCL (inkn-q76z): cscl.json, the segment fields used
  to derive intersections, fetched in pages and concatenated.
- NYC DOT Automated Traffic Volume Counts (7ym2-wayt), 2019 onward, summed
  per count location, direction and day: atvc.json (optional; used only by
  scripts/volume_study.py).
- NYPD Motor Vehicle Collisions - Crashes (h9gi-nx95) for the SIRTA date
  range: nypd.csv, the fields used to recover locations of SIRTA crashes
  published without coordinates, road users and injury crashes.
- The same NYPD table from July 2012 to 2021: nypd_history.csv, for the long
  fatal-crash backtest and the street-project study.
- Vision Zero priority intersections (tmt9-43em) and Street Improvement
  Projects (shr7-eqdc, if4c-w48d): priority_intersections.json,
  sip_intersections.json and sip_corridors.json.

manifest.json records URLs, retrieval time, row counts and SHA-256 of every
file. The NYC Open Data API serves the current version of each dataset, so a
later download can differ; the manifest identifies the snapshot analysed.

If certificate verification fails with a python.org build of Python, install
the optional `truststore` package so the system trust store is used.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import sys
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

try:  # optional: verify TLS against the operating system's trust store
    import truststore

    truststore.inject_into_ssl()
except ImportError:
    pass

SIRTA_URL = (
    "https://data.cityofnewyork.us/resource/xeqp-qz8h.json?$limit=1000000&$order=:id"
)
SIRTA_FIELDS = (
    "open_data_crash_id",
    "crash_date",
    "crash_time",
    "latitude",
    "longitude",
    "total_fatalities",
    "total_severe_injuries",
    "total_non_severe_injuries",
    "highway_reference_marker",
    "on_street",
    "cross_street",
    "address",
)
CSCL_URL = "https://data.cityofnewyork.us/resource/inkn-q76z.json"
CSCL_FIELDS = (
    "physicalid",
    "status",
    "rw_type",
    "from_level_code",
    "to_level_code",
    "full_street_name",
    "the_geom",
    "number_travel_lanes",
    "streetwidth",
    "posted_speed",
    "trafdir",
    "truck_route_type",
    "bike_lane",
    "boroughcode",
)
NYPD_URL = "https://data.cityofnewyork.us/resource/h9gi-nx95.csv"
NYPD_FIELDS = (
    "collision_id",
    "crash_date",
    "crash_time",
    "on_street_name",
    "cross_street_name",
    "off_street_name",
    "latitude",
    "longitude",
    "number_of_persons_killed",
    "number_of_persons_injured",
    "number_of_pedestrians_killed",
    "number_of_pedestrians_injured",
    "number_of_cyclist_killed",
    "number_of_cyclist_injured",
    "number_of_motorist_killed",
    "number_of_motorist_injured",
)
NYPD_WHERE = "crash_date between '2022-01-01T00:00:00' and '2026-06-30T23:59:59'"
PAGE = 50_000


def fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "blindspot-download"})
    with urllib.request.urlopen(request, timeout=300) as response:
        return response.read()


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sirta(dest: Path) -> dict:
    raw = fetch(SIRTA_URL)
    rows = json.loads(raw)
    if len(rows) >= 1_000_000:
        raise SystemExit("SIRTA export hit the row limit; raise $limit")
    table = io.StringIO()
    writer = csv.writer(table, lineterminator="\n")
    writer.writerow(SIRTA_FIELDS)
    for row in rows:
        writer.writerow([row.get(field, "") for field in SIRTA_FIELDS])
    selected = table.getvalue().encode()
    (dest / "sirta.json").write_bytes(raw)
    (dest / "sirta.csv").write_bytes(selected)
    return {
        "url": SIRTA_URL,
        "rows": len(rows),
        "sha256": {"sirta.json": sha256(raw), "sirta.csv": sha256(selected)},
    }


def cscl(dest: Path) -> dict:
    rows: list = []
    while True:
        query = urllib.parse.urlencode(
            {
                "$select": ",".join(CSCL_FIELDS),
                "$order": "physicalid,:id",
                "$limit": str(PAGE),
                "$offset": str(len(rows)),
            }
        )
        page = json.loads(fetch(f"{CSCL_URL}?{query}"))
        rows += page
        if len(page) < PAGE:
            break
    data = (json.dumps(rows, separators=(",", ":"), sort_keys=True) + "\n").encode()
    (dest / "cscl.json").write_bytes(data)
    return {
        "url": CSCL_URL,
        "select": ",".join(CSCL_FIELDS),
        "rows": len(rows),
        "sha256": {"cscl.json": sha256(data)},
    }


def nypd(dest: Path) -> dict:
    header = None
    lines: list[str] = []
    while True:
        query = urllib.parse.urlencode(
            {
                "$select": ",".join(NYPD_FIELDS),
                "$where": NYPD_WHERE,
                "$order": "collision_id",
                "$limit": str(PAGE),
                "$offset": str(len(lines)),
            }
        )
        page = fetch(f"{NYPD_URL}?{query}").decode("utf-8").splitlines()
        header, rows = page[0], page[1:]
        lines += rows
        if len(rows) < PAGE:
            break
    data = ("\n".join([header, *lines]) + "\n").encode()
    (dest / "nypd.csv").write_bytes(data)
    return {
        "url": NYPD_URL,
        "select": ",".join(NYPD_FIELDS),
        "where": NYPD_WHERE,
        "rows": len(lines),
        "sha256": {"nypd.csv": sha256(data)},
    }


ATVC_URL = "https://data.cityofnewyork.us/resource/7ym2-wayt.json"
ATVC_SELECT = (
    "segmentid,wktgeom,street,direction,yr,m,d,count(*) as intervals,sum(vol) as volume"
)
ATVC_GROUP = "segmentid,wktgeom,street,direction,yr,m,d"
ATVC_WHERE = "yr >= 2019"


def atvc(dest: Path) -> dict:
    """NYC DOT Automated Traffic Volume Counts, summed per location, direction and day."""
    rows: list = []
    while True:
        query = urllib.parse.urlencode(
            {
                "$select": ATVC_SELECT,
                "$group": ATVC_GROUP,
                "$where": ATVC_WHERE,
                "$order": ATVC_GROUP,
                "$limit": str(PAGE),
                "$offset": str(len(rows)),
            }
        )
        page = json.loads(fetch(f"{ATVC_URL}?{query}"))
        rows += page
        if len(page) < PAGE:
            break
    data = (json.dumps(rows, separators=(",", ":"), sort_keys=True) + "\n").encode()
    (dest / "atvc.json").write_bytes(data)
    return {
        "url": ATVC_URL,
        "select": ATVC_SELECT,
        "group": ATVC_GROUP,
        "where": ATVC_WHERE,
        "rows": len(rows),
        "sha256": {"atvc.json": sha256(data)},
    }


NYPD_HISTORY_WHERE = (
    "crash_date between '2012-07-01T00:00:00' and '2021-12-31T23:59:59'"
)


def nypd_history(dest: Path) -> dict:
    """NYPD crashes before the SIRTA period, for the long fatal-crash backtest."""
    header = None
    lines: list[str] = []
    while True:
        query = urllib.parse.urlencode(
            {
                "$select": ",".join(NYPD_FIELDS),
                "$where": NYPD_HISTORY_WHERE,
                "$order": "collision_id",
                "$limit": str(PAGE),
                "$offset": str(len(lines)),
            }
        )
        page = fetch(f"{NYPD_URL}?{query}").decode("utf-8").splitlines()
        header, rows = page[0], page[1:]
        lines += rows
        if len(rows) < PAGE:
            break
    data = ("\n".join([header, *lines]) + "\n").encode()
    (dest / "nypd_history.csv").write_bytes(data)
    return {
        "url": NYPD_URL,
        "select": ",".join(NYPD_FIELDS),
        "where": NYPD_HISTORY_WHERE,
        "rows": len(lines),
        "sha256": {"nypd_history.csv": sha256(data)},
    }


def _socrata_json(dest: Path, name: str, url: str) -> dict:
    rows = json.loads(fetch(f"{url}?$limit=100000&$order=:id"))
    data = (json.dumps(rows, separators=(",", ":"), sort_keys=True) + "\n").encode()
    (dest / name).write_bytes(data)
    return {"url": url, "rows": len(rows), "sha256": {name: sha256(data)}}


def priority(dest: Path) -> dict:
    """Vision Zero priority intersections (NYC DOT, 2015 action plans)."""
    return _socrata_json(
        dest,
        "priority_intersections.json",
        "https://data.cityofnewyork.us/resource/tmt9-43em.json",
    )


def sip(dest: Path) -> dict:
    """Street Improvement Projects: intersections and corridors, with end dates."""
    a = _socrata_json(
        dest,
        "sip_intersections.json",
        "https://data.cityofnewyork.us/resource/shr7-eqdc.json",
    )
    b = _socrata_json(
        dest,
        "sip_corridors.json",
        "https://data.cityofnewyork.us/resource/if4c-w48d.json",
    )
    return {"intersections": a, "corridors": b}


SOURCES = {
    "sirta": sirta,
    "cscl": cscl,
    "nypd": nypd,
    "atvc": atvc,
    "nypd_history": nypd_history,
    "priority": priority,
    "sip": sip,
}


def main(dest: Path, names: list[str]) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    path = dest / "manifest.json"
    manifest = json.loads(path.read_text()) if path.exists() else {}
    for name in names or list(SOURCES):
        entry = SOURCES[name](dest)
        entry["retrieved_utc"] = datetime.now(UTC).replace(microsecond=0).isoformat()
        manifest[name] = entry
    path.write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    if len(sys.argv) < 2 or any(n not in SOURCES for n in sys.argv[2:]):
        sys.exit(__doc__)
    main(Path(sys.argv[1]), sys.argv[2:])
