"""Injury-crash covariate, calibration, coefficient uncertainty, road users,
street segments, traffic volume, Chicago and charts."""

import csv
import json
import math
import random
from datetime import date
from pathlib import Path
from xml.dom import minidom

import pytest
from conftest import row

from blindspot import chicago, config
from blindspot.analysis import (
    ValidationRow,
    analyse,
    calibration_factors,
    rank_uncertainty,
    with_injury_covariate,
)
from blindspot.cli import main
from blindspot.config import BBox, ConfigError, Period
from blindspot.geo import LocalPlane, SegmentIndex
from blindspot.model import Design, fit
from blindspot.nyc import prepare_context, road_user
from blindspot.records import (
    InputError,
    Intersection,
    for_road_user,
    read_context_rows,
    read_segments,
)
from blindspot.volume import daily_volumes, state_plane_to_lat_lon

FULL = Path(__file__).resolve().parents[1] / "examples" / "synthetic-full"
P1 = Period(date(2022, 1, 1), date(2023, 12, 31))
P2 = Period(date(2024, 1, 1), date(2025, 12, 31))


# ---------------------------------------------------------------- model


def test_offset_recovers_rate_per_unit_exposure():
    rng = random.Random(5)
    lengths = [0.1, 0.2, 0.5, 1.0, 2.0] * 40
    counts = []
    for length in lengths:  # Poisson with mean 3 per km
        lam, k, p = 3.0 * length, 0, 1.0
        while True:
            p *= rng.random()
            if p <= math.exp(-lam):
                break
            k += 1
        counts.append(k)
    attrs = [{"log_km": str(math.log(x))} for x in lengths]
    m = fit(Design.build(attrs, (), (), "log_km"), counts)
    assert math.exp(m.beta[0]) == pytest.approx(3.0, rel=0.15)


def test_offset_must_be_numeric():
    with pytest.raises(ValueError, match="offset"):
        Design.build([{"o": "x"}], (), (), "o")


def test_covariance_matches_standard_errors_and_draws_centre_on_beta():
    attrs = [{"x": str(i % 3)} for i in range(90)]
    counts = [i % 3 + (i % 5 == 0) for i in range(90)]
    m = fit(Design.build(attrs, ("x",), ()), counts)
    for i, se in enumerate(m.std_err):
        assert math.sqrt(m.covariance[i][i]) == pytest.approx(se)
        assert m.covariance[i][1 - i] == pytest.approx(m.covariance[1 - i][i])
    rng = random.Random(1)
    draws = [m.draw_beta(rng) for _ in range(4000)]
    for i, b in enumerate(m.beta):
        mean = sum(d[i] for d in draws) / len(draws)
        sd = math.sqrt(sum((d[i] - mean) ** 2 for d in draws) / len(draws))
        assert mean == pytest.approx(b, abs=4 * m.std_err[i] / math.sqrt(4000) + 1e-9)
        assert sd == pytest.approx(m.std_err[i], rel=0.06)


# ---------------------------------------------------------------- analysis


def test_injury_covariate_subtracts_ksi_and_floors_at_zero():
    sites = [Intersection("A", 0, 0, "", {}), Intersection("B", 0, 0, "", {})]
    out = with_injury_covariate(sites, "c", {"A": 5, "B": 1}, [2, 3])
    assert float(out[0]["c"]) == pytest.approx(math.log(4))
    assert float(out[1]["c"]) == 0.0


def _two_sites(bbox):
    a = Intersection("A", 40.745, -73.99, "a", {})
    b = Intersection("B", 40.755, -73.99, "b", {})
    ksi = [row("K1", lat="40.745"), row("K2", lat="40.755"), row("K3", lat="40.755")]
    ctx = [row(f"X{i}", lat="40.745") for i in range(9)] + [row("X9", lat="40.755")]
    return [a, b], ksi, ctx


def test_analyse_reports_other_injury_crashes(bbox, period):
    sites, ksi, ctx = _two_sites(bbox)
    res = analyse(ksi, sites, period, bbox, 30, 5, 0.05, (), (), ctx, "c")
    by_id = {r.intersection.id: r for r in res.ranking}
    assert by_id["A"].other_injury_crashes == 8  # 9 injury crashes - 1 KSI
    assert by_id["B"].other_injury_crashes == 0  # 1 - 2, floored
    assert "c" in res.model.names


def test_injury_covariate_requires_context(bbox, period):
    sites, ksi, _ = _two_sites(bbox)
    with pytest.raises(ValueError, match="context"):
        analyse(ksi, sites, period, bbox, 30, 5, 0.05, (), (), None, "c")


def _vrow(train, test, n, eb, predicted):
    return ValidationRow(train, test, n, 0, 0, eb, 0, 0, 0, predicted)


def test_calibration_factors_are_band_ratios_pooled_over_splits():
    rows = [
        _vrow(P1, P2, 10, 6, 10),
        _vrow(P1, P2, 20, 10, 20),
        _vrow(P2, P1, 10, 8, 10),
        _vrow(P2, P1, 20, 14, 20),
        _vrow(P1, Period(date(2026, 1, 1), date(2026, 6, 30)), 10, 0, 50),
    ]
    factors = calibration_factors(rows, ((P1, P2), (P2, P1)))
    assert factors == [
        (1, 10, pytest.approx(14 / 20)),
        (11, 20, pytest.approx(10 / 20)),
    ]


def _spread(bbox, period):
    nodes = [
        Intersection(f"N{i:02d}", 40.745 + i * 0.0005, -73.99, "", {"busy": str(i % 2)})
        for i in range(30)
    ]
    rng = random.Random(2)
    rows = []
    for i in range(30):
        for j in range(rng.randint(0, 6) if i % 2 else rng.randint(0, 2)):
            rows.append(row(f"C{i}-{j}", lat=f"{40.745 + i * 0.0005:.4f}"))
    return analyse(rows, nodes, period, bbox, 30, 5, 0.05, numeric=("busy",))


def test_coefficient_uncertainty_is_reproducible_and_flagged(bbox, period):
    res = _spread(bbox, period)
    a = rank_uncertainty(res, 5, 30, 300, 9, coefficients=True)
    b = rank_uncertainty(res, 5, 30, 300, 9, coefficients=True)
    plain = rank_uncertainty(res, 5, 30, 300, 9)
    assert a == b and a.coefficients and not plain.coefficients
    assert sum(a.p_top.values()) == pytest.approx(5)


# ---------------------------------------------------------------- inputs


def test_road_user_label_order_and_unknown():
    assert road_user(None) == "unknown"
    assert (
        road_user(
            {"number_of_pedestrians_injured": "1", "number_of_motorist_injured": "2"}
        )
        == "pedestrian"
    )
    assert road_user({"number_of_cyclist_killed": "1"}) == "cyclist"
    assert road_user({"number_of_motorist_injured": "0"}) == "unknown"


def test_prepare_context_and_road_user_filters(tmp_path):
    head = (
        "collision_id,crash_date,crash_time,on_street_name,cross_street_name,"
        "off_street_name,latitude,longitude,number_of_persons_killed,"
        "number_of_persons_injured,number_of_pedestrians_injured,number_of_cyclist_injured"
    )
    src = tmp_path / "nypd.csv"
    with src.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(head.split(","))
        w.writerow(
            [
                "b",
                "2023-01-02T00:00:00.000",
                "10:00",
                "",
                "",
                "",
                "40.75",
                "-73.99",
                "0",
                "2",
                "1",
                "0",
            ]
        )
        w.writerow(
            [
                "a",
                "2023-01-01T00:00:00.000",
                "10:00",
                "",
                "",
                "",
                "",
                "",
                "0",
                "0",
                "0",
                "0",
            ]
        )
        w.writerow(
            [
                "c",
                "2023-01-03T00:00:00.000",
                "10:00",
                "",
                "",
                "",
                "0",
                "0",
                "1",
                "0",
                "0",
                "0",
            ]
        )
    out = tmp_path / "ctx.csv"
    counts = prepare_context(src, out)
    assert counts == {
        "no_casualty": 1,
        "written_with_coordinates": 1,
        "written_without_coordinates": 1,
    }
    rows = read_context_rows(out)
    assert [r["crash_id"] for r in rows] == ["b", "c"]
    assert rows[0]["persons_seriously_injured"] == "2"
    assert [r["crash_id"] for r in for_road_user(rows, "pedestrian", context=True)] == [
        "b"
    ]
    with pytest.raises(InputError):
        for_road_user(rows, "skateboarder")
    with pytest.raises(InputError, match="road_user"):
        for_road_user([row()], "pedestrian")


def test_segment_index_uses_distance_to_the_line(bbox):
    shapes = {
        "S1": [(40.750, -73.995), (40.750, -73.985)],  # east-west, about 840 m
        "S2": [(40.7504, -73.995), (40.7504, -73.985)],  # 44 m north
    }
    index = SegmentIndex(shapes, LocalPlane(bbox), 30)
    found = index.within(40.7501, -73.990)  # mid-way, 11 m from S1
    assert [s for _, s in found] == ["S1"]
    assert found[0][0] == pytest.approx(11.1, abs=0.3)
    assert index.within(40.7520, -73.990) == []


def test_read_segments_validates_geometry(tmp_path):
    good = tmp_path / "s.csv"
    good.write_text(
        "segment_id,latitude,longitude,label,geometry,x\n"
        "S1,40.75,-73.99,Main,40.75 -73.995;40.75 -73.985,1\n"
    )
    sites, shapes = read_segments(good, BBox(-74, 40.7, -73.9, 40.8))
    assert sites[0].attributes == {"x": "1"} and len(shapes["S1"]) == 2
    bad = tmp_path / "b.csv"
    bad.write_text(
        "segment_id,latitude,longitude,label,geometry\nS1,40.75,-73.99,M,40.75 -73.995\n"
    )
    with pytest.raises(InputError, match="two or more"):
        read_segments(bad, BBox(-74, 40.7, -73.9, 40.8))


def test_config_new_sections(tmp_path):
    cfg = config.load(FULL / "config.toml")
    assert cfg.injury_covariate == "log_other_injury_crashes"
    assert cfg.calibration_splits == cfg.validation_splits
    assert cfg.road_user_groups == ("pedestrian", "motorist")
    assert cfg.segment_offset == "log_length_km" and cfg.uncertainty_coefficients
    text = (FULL / "config.toml").read_text()
    for broken, message in (
        (text.replace('context = "injury_crashes.csv"\n', ""), "needs inputs.context"),
        (text.replace("calibrate = [0, 1]", "calibrate = [5]"), "calibrate"),
        (
            text.replace('groups = ["pedestrian", "motorist"]', 'groups = ["bus"]'),
            "road_users",
        ),
        (text.replace("coefficients = true", 'coefficients = "yes"'), "coefficients"),
        (text.replace('segments = "segments.csv"\n', ""), "inputs.segments"),
    ):
        path = tmp_path / "c.toml"
        path.write_text(broken)
        with pytest.raises(ConfigError, match=message):
            config.load(path)


# ---------------------------------------------------------------- volume


def test_state_plane_origin_and_a_known_point():
    lat, lon = state_plane_to_lat_lon(984250.0, 0.0)
    assert (lat, lon) == (pytest.approx(40 + 10 / 60), pytest.approx(-74.0))
    # Regression value for a Midtown Manhattan point; the conversion is checked
    # against real data by how many ATVC points land on their named street.
    lat, lon = state_plane_to_lat_lon(988000.0, 214000.0)
    assert lat == pytest.approx(40.7541, abs=2e-4) and lon == pytest.approx(
        -73.9865, abs=2e-4
    )


def test_daily_volume_uses_complete_days_only(tmp_path):
    rows = [
        {
            "segmentid": "1",
            "wktgeom": "POINT (988000 214000)",
            "street": "A",
            "direction": "NB",
            "yr": "2020",
            "m": "1",
            "d": "1",
            "intervals": "96",
            "volume": "1000",
        },
        {
            "segmentid": "1",
            "wktgeom": "POINT (988000 214000)",
            "street": "A",
            "direction": "SB",
            "yr": "2020",
            "m": "1",
            "d": "1",
            "intervals": "96",
            "volume": "500",
        },
        {
            "segmentid": "1",
            "wktgeom": "POINT (988000 214000)",
            "street": "A",
            "direction": "NB",
            "yr": "2020",
            "m": "1",
            "d": "2",
            "intervals": "40",
            "volume": "300",
        },
    ]
    path = tmp_path / "atvc.json"
    path.write_text(json.dumps(rows))
    (only,) = daily_volumes(path)
    assert only["days"] == 1 and only["daily_volume"] == 1500


# ---------------------------------------------------------------- Chicago


def test_chicago_prepare_and_intersections(tmp_path):
    crashes = tmp_path / "crashes.csv"
    crashes.write_text(
        "crash_record_id,crash_date,latitude,longitude,injuries_fatal,injuries_incapacitating,injuries_total,most_severe_injury\n"
        "b,2023-05-01T10:00:00.000,41.88,-87.63,0,1,2,INCAPACITATING INJURY\n"
        "a,2023-05-02T10:00:00.000,41.88,-87.63,0,0,1,NONINCAPACITATING INJURY\n"
        "c,2023-05-03T10:00:00.000,41.88,-87.63,0,0,0,NO INDICATION OF INJURY\n"
    )
    out, ctx = tmp_path / "k.csv", tmp_path / "x.csv"
    counts = chicago.prepare(crashes, out, ctx)
    assert counts == {"rows_read": 3, "ksi": 1, "any_injury": 2}
    assert out.read_text().splitlines()[1] == "b,2023-05-01,41.88,-87.63,0,1"
    assert len(ctx.read_text().splitlines()) == 3

    def seg(i, f, t, a, b, klass="4", oneway=""):
        return {
            "trans_id": str(i),
            "fnode_id": f,
            "tnode_id": t,
            "class": klass,
            "street_nam": f"S{i}",
            "oneway_dir": oneway,
            "the_geom": {"type": "MultiLineString", "coordinates": [[a, b]]},
        }

    centre = [-87.63, 41.88]
    lines = [
        seg(1, "n0", "n1", centre, [-87.631, 41.88], klass="2"),
        seg(2, "n0", "n2", centre, [-87.629, 41.88], klass="2", oneway="E"),
        seg(3, "n0", "n3", centre, [-87.63, 41.881]),
        seg(4, "n4", "n5", [-87.62, 41.87], [-87.621, 41.87], klass="RIV"),
    ]
    src = tmp_path / "cl.json"
    src.write_text(json.dumps(lines))
    table = tmp_path / "i.csv"
    counts = chicago.intersections(src, BBox(-87.7, 41.8, -87.5, 41.9), table)
    assert counts["intersections"] == 1 and counts["dropped_class"] == 1
    (node,) = list(csv.DictReader(table.open()))
    assert (node["legs"], node["arterial"], node["oneway"], node["expressway"]) == (
        "3",
        "2",
        "1",
        "0",
    )


# ---------------------------------------------------------------- full run


def test_full_example_writes_every_output_reproducibly(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    assert main(["run", str(FULL / "config.toml"), "--out", str(a)]) == 0
    assert main(["run", str(FULL / "config.toml"), "--out", str(b)]) == 0
    files = sorted(p.relative_to(a) for p in a.rglob("*") if p.is_file())
    assert files == sorted(p.relative_to(b) for p in b.rglob("*") if p.is_file())
    for f in files:
        assert (a / f).read_bytes() == (b / f).read_bytes(), f
    names = {str(f) for f in files}
    for sub in ("", "road_users/pedestrian/", "road_users/motorist/", "segments/"):
        for name in (
            "ranking.csv",
            "validation.svg",
            "uncertainty.svg",
            "map.html",
            "ranking.geojson",
        ):
            assert sub + name in names
    for f in files:
        if f.suffix == ".svg":
            minidom.parse(str(a / f))  # well-formed XML
        if f.suffix == ".geojson":
            assert json.loads((a / f).read_text())["type"] == "FeatureCollection"
    html = (a / "map.html").read_text()
    assert "<script" in html and "http" not in html.split("<script>")[1].split(
        "</script>"
    )[0].replace("http://www.w3.org/2000/svg", "")
    evidence = json.loads((a / "evidence.json").read_text())
    assert (
        evidence["calibration"]
        and evidence["rank_uncertainty"]["includes_coefficient_uncertainty"]
    )
    assert set(evidence["secondary"]) == {
        "road_user:pedestrian",
        "road_user:motorist",
        "segments",
        "severity",
    }
    header = (a / "segments" / "ranking.csv").read_text().splitlines()[0]
    assert header.startswith("rank,segment_id,")
    ranking = list(csv.DictReader((a / "ranking.csv").open()))
    assert all(r["other_injury_crashes"] != "" for r in ranking)
    assert ranking[0]["calibrated_estimate"] != ""
    # Mid-block crashes are excluded from intersections and counted on segments.
    assert (
        evidence["secondary"]["segments"]["ksi_assigned"]
        == evidence["primary"]["excluded"]["no_intersection_within_radius"]
    )
