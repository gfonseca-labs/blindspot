"""Download the San Francisco inputs for Blindspot into DEST.

Usage: python scripts/download_sf.py DEST [crashes] [streets]

- Traffic Crashes Resulting in Injury (DataSF ubvf-ztfx), every year
  published (2005 on): crashes.csv, the fields used for severity, location,
  date and road user. Every row is an injury crash; "Fatal" and
  "Injury (Severe)" are KSI.
- Streets - Active and Retired (DataSF 3psu-pn9h): streets.json, the street
  segments with their from and to node ids, class and one-way direction.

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

CRASHES_URL = "https://data.sfgov.org/resource/ubvf-ztfx.csv"
CRASH_FIELDS = (
    "unique_id",
    "collision_datetime",
    "tb_latitude",
    "tb_longitude",
    "collision_severity",
    "number_killed",
    "number_injured",
    "mviw",
)
STREETS_URL = "https://data.sfgov.org/resource/3psu-pn9h.json"
STREET_FIELDS = (
    "cnn",
    "f_node_cnn",
    "t_node_cnn",
    "classcode",
    "layer",
    "active",
    "streetname",
    "oneway",
    "line",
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
                "$order": "unique_id",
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
        "rows": len(lines),
        "sha256": {"crashes.csv": sha256(data)},
    }


def streets(dest: Path) -> dict:
    rows: list = []
    while True:
        query = urllib.parse.urlencode(
            {
                "$select": ",".join(STREET_FIELDS),
                "$order": "cnn,:id",
                "$limit": str(PAGE),
                "$offset": str(len(rows)),
            }
        )
        page = json.loads(fetch(f"{STREETS_URL}?{query}"))
        rows += page
        if len(page) < PAGE:
            break
    data = (json.dumps(rows, separators=(",", ":"), sort_keys=True) + "\n").encode()
    (dest / "streets.json").write_bytes(data)
    return {
        "url": STREETS_URL,
        "select": ",".join(STREET_FIELDS),
        "rows": len(rows),
        "sha256": {"streets.json": sha256(data)},
    }


SOURCES = {"crashes": crashes, "streets": streets}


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
