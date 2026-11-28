from pathlib import Path

import pytest

from blindspot.config import BBox, Period

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "synthetic"


@pytest.fixture
def bbox():
    return BBox(-74.0, 40.74, -73.98, 40.76)


@pytest.fixture
def period():
    from datetime import date

    return Period(date(2022, 1, 1), date(2025, 12, 31))


def row(
    crash_id="X", day="2023-01-01", lat="40.75", lon="-73.99", killed="0", injured="1"
):
    return {
        "crash_id": crash_id,
        "crash_date": day,
        "latitude": lat,
        "longitude": lon,
        "persons_killed": killed,
        "persons_seriously_injured": injured,
    }
