import pytest
from conftest import row

from blindspot.records import (
    InputError,
    read_collision_rows,
    read_intersections,
    screen,
)


def reasons(rows, period, bbox):
    s = screen(rows, period, bbox)
    return {r: n for r, n in s.excluded.items() if n}, s


def test_valid_severe_record_is_eligible(period, bbox):
    excluded, s = reasons([row()], period, bbox)
    assert excluded == {}
    assert [c.id for c in s.eligible] == ["X"]
    assert s.eligible[0].seriously_injured == 1


def test_fatal_only_record_is_ksi(period, bbox):
    _, s = reasons([row(killed="1", injured="0")], period, bbox)
    assert s.eligible[0].killed == 1


def test_non_ksi_record_is_counted_not_excluded(period, bbox):
    excluded, s = reasons([row(injured="0")], period, bbox)
    assert excluded == {} and s.eligible == [] and s.non_ksi_in_period == 1


@pytest.mark.parametrize(
    "fields, reason",
    [
        ({"crash_id": ""}, "missing_id"),
        ({"day": "2023-02-30"}, "invalid_date"),
        ({"day": ""}, "invalid_date"),
        ({"day": "2021-12-31"}, "out_of_period"),
        ({"day": "2026-01-01"}, "out_of_period"),
        ({"injured": ""}, "invalid_severity"),
        ({"injured": "-1"}, "invalid_severity"),
        ({"killed": "1.0"}, "invalid_severity"),
        ({"lat": ""}, "missing_coordinates"),
        ({"lat": "0", "lon": "0"}, "missing_coordinates"),
        ({"lat": "abc"}, "invalid_coordinates"),
        ({"lat": "95"}, "invalid_coordinates"),
        ({"lat": "nan"}, "invalid_coordinates"),
        ({"lat": "41.5"}, "outside_study_area"),
    ],
)
def test_exclusion_reasons(period, bbox, fields, reason):
    excluded, s = reasons([row(**fields)], period, bbox)
    assert excluded == {reason: 1}
    assert s.eligible == []


def test_period_bounds_are_inclusive(period, bbox):
    _, s = reasons(
        [row("A", day="2022-01-01"), row("B", day="2025-12-31")], period, bbox
    )
    assert [c.id for c in s.eligible] == ["A", "B"]


def test_non_ksi_with_missing_coordinates_is_not_a_location_exclusion(period, bbox):
    excluded, s = reasons([row(injured="0", lat="")], period, bbox)
    assert excluded == {} and s.non_ksi_in_period == 1


def test_identical_duplicates_are_kept_once(period, bbox):
    excluded, s = reasons([row(), row()], period, bbox)
    assert excluded == {} and len(s.eligible) == 1 and s.duplicate_rows_dropped == 1


def test_conflicting_duplicates_are_all_excluded(period, bbox):
    excluded, s = reasons([row(), row(killed="1")], period, bbox)
    assert excluded == {"conflicting_duplicate": 2} and s.eligible == []


def test_missing_collision_column_is_fatal(tmp_path):
    path = tmp_path / "c.csv"
    path.write_text("crash_id,crash_date\nA,2023-01-01\n")
    with pytest.raises(InputError, match="missing columns"):
        read_collision_rows(path)


@pytest.mark.parametrize(
    "body, message",
    [
        ("", "no intersections"),
        ("A,40.75,-73.99,a\nA,40.751,-73.99,b\n", "duplicate intersection_id"),
        (",40.75,-73.99,a\n", "empty intersection_id"),
        ("A,,-73.99,a\n", "invalid coordinates"),
        ("A,41.5,-73.99,a\n", "outside analysis.bbox"),
    ],
)
def test_bad_intersections_are_fatal(tmp_path, bbox, body, message):
    path = tmp_path / "i.csv"
    path.write_text("intersection_id,latitude,longitude,label\n" + body)
    with pytest.raises(InputError, match=message):
        read_intersections(path, bbox)


def test_missing_file_is_input_error(tmp_path, bbox):
    with pytest.raises(InputError, match="not found"):
        read_intersections(tmp_path / "absent.csv", bbox)
