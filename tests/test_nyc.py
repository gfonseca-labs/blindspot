import csv
import json

import pytest

from blindspot.cli import main
from blindspot.nyc import match, normalize_street, prepare, street_of_address, validate
from blindspot.records import InputError

SIRTA_HEAD = (
    "open_data_crash_id,crash_date,crash_time,latitude,longitude,total_fatalities,"
    "total_severe_injuries,on_street,cross_street,address\n"
)
NYPD_HEAD = (
    "collision_id,crash_date,crash_time,on_street_name,cross_street_name,"
    "off_street_name,latitude,longitude\n"
)


def sirta(cid, day, time, lat="", lon="", on="", cross="", address="", k="0", s="1"):
    return {
        "open_data_crash_id": cid,
        "crash_date": f"{day}T00:00:00.000",
        "crash_time": time,
        "latitude": lat,
        "longitude": lon,
        "total_fatalities": k,
        "total_severe_injuries": s,
        "on_street": on,
        "cross_street": cross,
        "address": address,
    }


def nypd(cid, day, time, on="", cross="", off="", lat="40.75", lon="-73.99"):
    return {
        "collision_id": cid,
        "crash_date": f"{day}T00:00:00.000",
        "crash_time": time,
        "on_street_name": on,
        "cross_street_name": cross,
        "off_street_name": off,
        "latitude": lat,
        "longitude": lon,
    }


def write(path, head, rows):
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=head.strip().split(","))
        w.writeheader()
        w.writerows(rows)
    return path


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("EAST 183 STREET", "E 183 ST"),
        ("E. 183rd St", "E 183 ST"),
        ("  JEROME   AVENUE ", "JEROME AVE"),
        ("Brooklyn Queens Expressway", "BROOKLYN QUEENS EXPY"),
        ("1st Ave", "1 AVE"),
    ],
)
def test_normalize_street(raw, expected):
    assert normalize_street(raw) == expected


def test_street_of_address():
    assert street_of_address("3207       WALLACE AVENUE") == "WALLACE AVENUE"
    assert street_of_address("201-40  EPSOM CRSE") == "EPSOM CRSE"
    assert street_of_address("BROADWAY") == "BROADWAY"


def test_match_statuses():
    s = [
        sirta("1", "2023-01-01", "01:28", on="JEROME AVENUE", cross="EAST 183 STREET"),
        sirta("2", "2023-01-01", "4:33", on="JEROME AVENUE"),
        sirta("3", "2023-01-01", "05:55", address="3207 WALLACE AVENUE"),
        sirta("4", "2023-01-02", "10:00", on="MAIN ST"),
        sirta("5", "2023-01-03", "11:00", on="BROADWAY"),
        sirta("6", "2023-01-04", "12:00", on="ELM ST"),
        sirta("7", "2023-01-05", "13:00", on="OAK ST"),
        sirta("8", "2023-01-05", "13:00", on="OAK STREET"),
        sirta("9", "2023-01-06", "14:00", on="PINE ST"),
        sirta("", "", "", on="X"),
    ]
    n = [
        nypd(
            "a",
            "2023-01-01",
            "01:28",
            on="JEROME AVENUE",
            cross="EAST 183 STREET",
            lat="40.8587",
            lon="-73.9037",
        ),
        nypd("b", "2023-01-01", "04:33", on="JEROME AVENUE", cross="EAST 177 STREET"),
        nypd("c", "2023-01-01", "05:55", off="3207       WALLACE AVENUE"),
        nypd("d", "2023-01-02", "10:00", on="OTHER ST"),
        nypd("e", "2023-01-04", "12:00", on="ELM STREET"),
        nypd("f", "2023-01-04", "12:00", cross="ELM ST"),
        nypd("g", "2023-01-05", "13:00", on="OAK ST"),
        nypd("h", "2023-01-06", "14:00", on="PINE ST", lat="", lon=""),
    ]
    got = {k: v.status for k, v in match(s, n).items()}
    assert got == {
        "1": "matched",
        "2": "matched",
        "3": "matched",
        "4": "no_street_match",
        "5": "no_time_candidate",
        "6": "multiple",
        "7": "shared",
        "8": "shared",
        "9": "no_coordinates",
    }
    assert match(s, n)["1"].point == (40.8587, -73.9037)


def test_prepare_fills_only_unique_matches(tmp_path):
    s = write(
        tmp_path / "s.csv",
        SIRTA_HEAD,
        [
            sirta("10", "2023-01-01", "01:00", lat="40.7", lon="-73.9", on="A ST"),
            sirta("11", "2023-01-01", "02:00", on="B AVENUE", k="1", s="0"),
            sirta("12", "2023-01-01", "03:00", on="C ST"),
            sirta("", "", ""),
        ],
    )
    n = write(
        tmp_path / "n.csv",
        NYPD_HEAD,
        [
            nypd("x", "2023-01-01", "02:00", on="B AVE", lat="40.71", lon="-73.91"),
        ],
    )
    counts = prepare(s, tmp_path / "out.csv", n)
    assert counts == {
        "sirta": 1,
        "nypd_match": 1,
        "none:no_time_candidate": 1,
        "none": 1,
    }
    rows = {r["crash_id"]: r for r in csv.DictReader((tmp_path / "out.csv").open())}
    assert (
        rows["11"]["latitude"] == "40.7100000"
        and rows["11"]["location_source"] == "nypd_match"
    )
    assert rows["10"]["latitude"] == "40.7" and rows["12"]["latitude"] == ""
    assert rows["11"]["crash_date"] == "2023-01-01"


def test_prepare_without_nypd(tmp_path):
    s = write(
        tmp_path / "s.csv", SIRTA_HEAD, [sirta("1", "2023-01-01", "01:00", on="A")]
    )
    assert prepare(s, tmp_path / "o.csv") == {"none": 1}


def test_validate_measures_distance_on_geocoded_rows(tmp_path):
    s = write(
        tmp_path / "s.csv",
        SIRTA_HEAD,
        [
            sirta("1", "2023-01-01", "01:00", lat="40.75", lon="-73.99", on="A ST"),
            sirta("2", "2023-01-01", "02:00", lat="40.75", lon="-73.99", on="B ST"),
            sirta(
                "3", "2023-01-01", "03:00", on="C ST"
            ),  # no coordinates: not validated
        ],
    )
    n = write(
        tmp_path / "n.csv",
        NYPD_HEAD,
        [
            nypd(
                "x", "2023-01-01", "01:00", on="A ST", lat="40.7501", lon="-73.99"
            ),  # ~11 m
            nypd(
                "y", "2023-01-01", "02:00", on="B ST", lat="40.7600", lon="-73.99"
            ),  # ~1.1 km
            nypd("z", "2023-01-01", "03:00", on="C ST"),
        ],
    )
    v = validate(s, n, 30.0)
    assert v["rows_with_coordinates"] == 2 and v["matched_with_coordinates"] == 2
    assert v["within_threshold"] == 1 and v["share_within_threshold"] == 0.5


def test_missing_column_and_cli(tmp_path, capsys):
    (tmp_path / "bad.csv").write_text("open_data_crash_id,crash_date\n1,2023-01-01\n")
    with pytest.raises(InputError, match="crash_time"):
        prepare(tmp_path / "bad.csv", tmp_path / "o.csv")
    s = write(
        tmp_path / "s.csv",
        SIRTA_HEAD,
        [sirta("1", "2023-01-01", "01:00", lat="40.75", lon="-73.99", on="A ST")],
    )
    n = write(
        tmp_path / "n.csv", NYPD_HEAD, [nypd("x", "2023-01-01", "01:00", on="A ST")]
    )
    assert main(["validate-nyc-match", str(s), str(n)]) == 0
    assert json.loads(capsys.readouterr().out)["within_threshold"] == 1
    assert (
        main(
            ["prepare-nyc", str(s), "--nypd", str(n), "--out", str(tmp_path / "c.csv")]
        )
        == 0
    )
