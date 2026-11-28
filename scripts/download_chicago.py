"""Download the Chicago inputs for Blindspot into DEST.

Usage: python scripts/download_chicago.py DEST [crashes] [centerline]

- Chicago Traffic Crashes - Crashes (85ca-t3if), 2022-01-01 to 2026-06-30:
  crashes.csv, the fields used for severity, location and date.
- Chicago Street Center Lines (9p6u-2jwe): centerline.json, the segment
  fields used to derive intersections. This is the 2014 edition, the newest
  published as a queryable table; Chicago's street network has changed little
  since, but new or removed streets will be missing or stale.

manifest.json records URLs, retrieval time, row counts and SHA-256 of every
file. Requires only the standard library (uses `truststore`, if installed, for
the operating system's certificate store).
"""

from __future__ import annotations

import hashlib
import json
import sys
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

try:
    import truststore

    truststore.inject_into_ssl()
except ImportError:
    pass

CRASHES_URL = "https://data.cityofchicago.org/resource/85ca-t3if.csv"
CRASH_FIELDS = (
    "crash_record_id",
    "crash_date",
    "latitude",
    "longitude",
    "injuries_fatal",
    "injuries_incapacitating",
    "injuries_total",
    "most_severe_injury",
)
CRASH_WHERE = "crash_date between '2022-01-01T00:00:00' and '2026-06-30T23:59:59'"
CENTERLINE_URL = "https://data.cityofchicago.org/resource/9p6u-2jwe.json"
CENTERLINE_FIELDS = (
    "trans_id",
    "fnode_id",
    "tnode_id",
    "class",
    "status",
    "pre_dir",
    "street_nam",
    "street_typ",
    "oneway_dir",
    "f_zlev",
    "t_zlev",
    "the_geom",
)
PAGE = 50_000


def fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "blindspot-download"})
    with urllib.request.urlopen(request, timeout=300) as response:
        return response.read()


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def crashes(dest: Path) -> dict:
    header = None
    lines: list[str] = []
    while True:
        query = urllib.parse.urlencode(
            {
                "$select": ",".join(CRASH_FIELDS),
                "$where": CRASH_WHERE,
                "$order": "crash_record_id",
                "$limit": str(PAGE),
                "$offset": str(len(lines)),
            }
        )
        page = fetch(f"{CRASHES_URL}?{query}").decode("utf-8").splitlines()
        header, rows = page[0], page[1:]
        lines += rows
        if len(rows) < PAGE:
            break
    data = ("\n".join([header, *lines]) + "\n").encode()
    (dest / "crashes.csv").write_bytes(data)
    return {
        "url": CRASHES_URL,
        "select": ",".join(CRASH_FIELDS),
        "where": CRASH_WHERE,
        "rows": len(lines),
        "sha256": {"crashes.csv": sha256(data)},
    }


def centerline(dest: Path) -> dict:
    rows: list = []
    while True:
        query = urllib.parse.urlencode(
            {
                "$select": ",".join(CENTERLINE_FIELDS),
                "$order": "trans_id,:id",
                "$limit": str(PAGE),
                "$offset": str(len(rows)),
            }
        )
        page = json.loads(fetch(f"{CENTERLINE_URL}?{query}"))
        rows += page
        if len(page) < PAGE:
            break
    data = (json.dumps(rows, separators=(",", ":"), sort_keys=True) + "\n").encode()
    (dest / "centerline.json").write_bytes(data)
    return {
        "url": CENTERLINE_URL,
        "select": ",".join(CENTERLINE_FIELDS),
        "rows": len(rows),
        "sha256": {"centerline.json": sha256(data)},
    }


SOURCES = {"crashes": crashes, "centerline": centerline}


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
