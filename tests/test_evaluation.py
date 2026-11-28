"""Dispersion uncertainty, two-level injury terms, backtest, severity,
before/after evaluation, the San Francisco adapter and the website."""

import csv
import json
import math
import random
from datetime import date
from pathlib import Path

import pytest
from conftest import row

from blindspot import backtest, before_after, config, nodes, severity, sf, site
from blindspot.analysis import analyse, injury_attributes, rank_uncertainty
from blindspot.cli import main
from blindspot.config import BBox, ConfigError, Period
from blindspot.geo import IntersectionIndex, LocalPlane
from blindspot.model import Design, ModelError, fit
from blindspot.records import Intersection

FULL = Path(__file__).resolve().parents[1] / "examples" / "synthetic-full"


def _poisson(rng, lam):
    k, p = 0, 1.0
    while True:
        p *= rng.random()
        if p <= math.exp(-lam):
            return k
        k += 1


# ---------------------------------------------------------------- model


def test_log_alpha_se_is_positive_and_shrinks_with_more_data():
    rng = random.Random(3)

    def se(n):
        counts = [_poisson(rng, rng.gammavariate(2.0, 0.5)) for _ in range(n)]
        return fit(Design.build([{}] * n, (), ()), counts).log_alpha_se

    small, large = se(300), se(3000)
    assert 0 < large < small


def test_rank_uncertainty_draws_alpha_reproducibly(bbox, period):
    nodes_ = [
        Intersection(f"N{i:02d}", 40.745 + i * 0.0005, -73.99, "", {"busy": str(i % 2)})
        for i in range(30)
    ]
    rng = random.Random(2)
    rows = [
        row(f"C{i}-{j}", lat=f"{40.745 + i * 0.0005:.4f}")
        for i in range(30)
        for j in range(rng.randint(0, 6) if i % 2 else rng.randint(0, 2))
    ]
    res = analyse(rows, nodes_, period, bbox, 30, 5, 0.05, numeric=("busy",))
    assert res.model.log_alpha_se > 0
    a = rank_uncertainty(res, 5, 30, 200, 4, coefficients=True)
    assert a == rank_uncertainty(res, 5, 30, 200, 4, coefficients=True)


# ---------------------------------------------------------------- injury terms


def test_injury_attributes_neighbourhood_counts_only_the_ring(bbox, period):
    sites = [
        Intersection("A", 40.7500, -73.99, "", {"x": "0"}),
        Intersection("B", 40.7520, -73.99, "", {"x": "1"}),
    ]
    # 5 at A, 3 about 100 m north of A (in A's ring, not within 30 m of A or B).
    ctx = [row(f"a{i}", lat="40.7500") for i in range(5)]
    ctx += [row(f"r{i}", lat="40.7509") for i in range(3)]
    index = IntersectionIndex(sites, LocalPlane(bbox), 30)
    attrs, names, raw = injury_attributes(
        sites,
        [0, 0],
        ctx,
        period,
        bbox,
        index,
        5,
        "inj",
        neighbourhood_m=150,
        radius_m=30,
    )
    assert names == ("inj", "inj_neighbourhood")
    assert float(attrs[0]["inj"]) == pytest.approx(math.log(6))
    assert float(attrs[0]["inj_neighbourhood"]) == pytest.approx(math.log(4))
    assert float(attrs[1]["inj_neighbourhood"]) == pytest.approx(math.log(4))
    assert raw["A"] == 5


def test_injury_smoothing_pulls_toward_similar_sites(bbox, period):
    sites = [
        Intersection(f"S{i}", 40.745 + i * 0.001, -73.99, "", {}) for i in range(10)
    ]
    ctx = []
    for i in range(10):
        ctx += [
            row(f"c{i}-{j}", lat=f"{40.745 + i * 0.001:.4f}")
            for j in range(20 if i == 0 else 2)
        ]
    index = IntersectionIndex(sites, LocalPlane(bbox), 30)
    raw, _, _ = injury_attributes(sites, [0] * 10, ctx, period, bbox, index, 5, "inj")
    smooth, _, _ = injury_attributes(
        sites, [0] * 10, ctx, period, bbox, index, 5, "inj", smoothing=True
    )
    assert float(smooth[0]["inj"]) < float(raw[0]["inj"])  # extreme site pulled down


def test_config_rejects_bad_05_options(tmp_path):
    text = (FULL / "config.toml").read_text()
    for broken, message in (
        (
            text.replace("injury_smoothing = true", 'injury_smoothing = "yes"'),
            "injury_smoothing",
        ),
        (
            text.replace("neighbourhood_radius_m = 150", "neighbourhood_radius_m = -1"),
            "neighbourhood",
        ),
        (text.replace("train_years = 2", "train_years = 0"), "train_years"),
        (text.replace("enabled = true", 'enabled = "yes"'), "severity"),
    ):
        path = tmp_path / "c.toml"
        path.write_text(broken)
        with pytest.raises(ConfigError, match=message):
            config.load(path)


# ---------------------------------------------------------------- backtest


def test_backtest_scores_every_method_and_year():
    cfg = config.load(FULL / "config.toml")
    from blindspot.records import (
        read_collision_rows,
        read_context_rows,
        read_intersections,
    )

    sites = read_intersections(cfg.intersections, cfg.bbox)
    index = IntersectionIndex(sites, LocalPlane(cfg.bbox), cfg.radius_m)
    scores, calib = backtest.run(
        read_collision_rows(cfg.collisions),
        sites,
        read_context_rows(cfg.context),
        cfg.bbox,
        index,
        cfg.radius_m,
        cfg.ambiguity_margin_m,
        cfg.model_numeric,
        cfg.model_categorical,
        cfg.injury_covariate,
        True,
        150.0,
        (2024, 2025),
        2,
        (5, 10),
    )
    assert {(s.test_year, s.method, s.top_n) for s in scores} == {
        (y, m, n) for y in (2024, 2025) for m in backtest.METHODS for n in (5, 10)
    }
    totals = {s.test_year: s.test_total for s in scores}
    for s in scores:
        assert 0 <= s.captured <= totals[s.test_year] + 1e-9
    rows = backtest.summary(scores, 5)
    assert [r[0] for r in rows] == list(backtest.METHODS)
    assert all(len(r) == len(backtest.SUMMARY_COLUMNS) for r in rows)


def test_backtest_command_writes_outputs(tmp_path):
    assert main(["backtest", str(FULL / "config.toml"), "--out", str(tmp_path)]) == 0
    for name in (
        "backtest.csv",
        "backtest_calibration.csv",
        "backtest_summary.csv",
        "backtest.svg",
    ):
        assert (tmp_path / name).exists()


# ---------------------------------------------------------------- severity


def test_beta_binomial_pmf_sums_to_one_and_tail_is_monotone():
    total = sum(math.exp(severity.bb_logpmf(k, 12, 0.1, 30.0)) for k in range(13))
    assert total == pytest.approx(1.0)
    tails = [severity.bb_upper_tail(k, 12, 0.1, 30.0) for k in range(13)]
    assert tails[0] == 1.0 and all(
        a >= b for a, b in zip(tails, tails[1:], strict=False)
    )


def test_share_model_recovers_shares_and_flags_an_extreme_site():
    rng = random.Random(9)
    attrs, k, n = [], [], []
    for i in range(400):
        x = i % 2
        p = 0.05 if x == 0 else 0.15
        nn = 40
        attrs.append({"x": str(x)})
        n.append(nn)
        k.append(sum(rng.random() < p for _ in range(nn)))
    k[0], n[0] = 30, 40  # one site where most injury crashes were severe
    design = Design.build(attrs, ("x",), ())
    f = severity.fit_share(design, k, n)
    assert f.share(design.rows[2]) == pytest.approx(0.05, abs=0.015)
    assert f.share(design.rows[1]) == pytest.approx(0.15, abs=0.03)
    sites = [Intersection(f"S{i}", 0, 0, "", {}) for i in range(400)]
    ranked = severity.rank_severity(sites, design, k, n, f, 0.05)
    assert ranked[0].site_id == "S0" and ranked[0].unusually_severe
    with pytest.raises(ModelError):
        severity.fit_share(design, [0] * 400, n)


# ---------------------------------------------------------------- before/after


def _panel(effect: float, seed: int = 4):
    rng = random.Random(seed)
    sites = [Intersection(f"S{i}", 0, 0, "", {"x": str(i % 3)}) for i in range(600)]
    rates = [rng.gammavariate(4, 0.5) * (1 + (i % 3)) for i in range(600)]
    treated = {i: 2018 for i in range(0, 600, 6)}
    yearly = {}
    for y in range(2013, 2025):
        trend = 1.0 - 0.02 * (y - 2013)
        yearly[y] = [
            _poisson(
                rng, rates[i] * trend * (effect if i in treated and y > 2018 else 1.0)
            )
            for i in range(600)
        ]
    return sites, yearly, treated


def test_before_after_recovers_a_known_effect_and_none():
    sites, yearly, treated = _panel(0.7)
    eff, rows = before_after.evaluate(sites, yearly, treated, ("x",), (), 3, "test")
    assert eff.sites == len(treated) and len(rows) == len(treated)
    assert eff.theta == pytest.approx(0.7, abs=0.08)
    assert eff.theta_low < eff.theta < eff.theta_high
    sites, yearly, treated = _panel(1.0, seed=5)
    eff, _ = before_after.evaluate(sites, yearly, treated, ("x",), (), 3, "none")
    assert eff.theta_low < 1.0 < eff.theta_high


def test_before_after_placebo_uses_untreated_sites():
    sites, yearly, treated = _panel(0.5)
    eff, rows = before_after.evaluate(
        sites, yearly, treated, ("x",), (), 3, "p", placebo_seed=1
    )
    assert {r[0] for r in rows}.isdisjoint({sites[i].id for i in treated})
    assert eff.theta == pytest.approx(1.0, abs=0.12)


# ---------------------------------------------------------------- San Francisco


def test_sf_prepare_and_intersections(tmp_path):
    crashes = tmp_path / "c.csv"
    crashes.write_text(
        "unique_id,collision_datetime,tb_latitude,tb_longitude,collision_severity,number_killed,number_injured,mviw\n"
        "2,2023-01-02T10:00:00.000,37.77,-122.42,Injury (Severe),0,2,Pedestrian\n"
        "1,2023-01-01T10:00:00.000,37.77,-122.42,Fatal,1,0,Bicycle\n"
        "3,2023-01-03T10:00:00.000,37.77,-122.42,Injury (Complaint of Pain),0,1,Not Stated\n"
    )
    out, ctx = tmp_path / "k.csv", tmp_path / "x.csv"
    assert sf.prepare(crashes, out, ctx) == {"rows_read": 3, "ksi": 2}
    lines = out.read_text().splitlines()
    assert lines[1] == "1,2023-01-01,37.77,-122.42,1,0,cyclist"
    assert lines[2] == "2,2023-01-02,37.77,-122.42,0,1,pedestrian"
    assert len(ctx.read_text().splitlines()) == 4

    def seg(cnn, f, t, a, b, klass="5", layer="STREETS", active=True, oneway="B"):
        return {
            "cnn": cnn,
            "f_node_cnn": f,
            "t_node_cnn": t,
            "classcode": klass,
            "layer": layer,
            "active": active,
            "streetname": f"ST {cnn}",
            "oneway": oneway,
            "line": {"type": "LineString", "coordinates": [a, b]},
        }

    c = [-122.42, 37.77]
    streets = [
        seg("1", "100.0", "101.0", c, [-122.421, 37.77], klass="2"),
        seg("2", "100.0", "102.0", c, [-122.419, 37.77], klass="3", oneway="F"),
        seg("3", "100.0", "103.0", c, [-122.42, 37.771], klass="4"),
        seg("4", "104.0", "105.0", [-122.41, 37.76], [-122.411, 37.76], layer="PAPER"),
    ]
    src = tmp_path / "s.json"
    src.write_text(json.dumps(streets))
    table = tmp_path / "i.csv"
    counts = sf.intersections(src, BBox(-122.52, 37.70, -122.35, 37.84), table)
    assert counts["intersections"] == 1 and counts["dropped_layer_or_inactive"] == 1
    (node,) = list(csv.DictReader(table.open()))
    assert node["intersection_id"] == "sf_100"
    assert (
        node["legs"],
        node["major"],
        node["arterial"],
        node["collector"],
        node["oneway"],
    ) == ("3", "1", "1", "1", "1")


def test_nodes_consolidates_close_nodes():
    end = nodes.End("4", "A", False)
    ends = {"a": [end] * 3, "b": [end] * 3, "c": [end] * 3}
    point = {"a": (40.0, -74.0), "b": (40.00005, -74.0), "c": (40.01, -74.0)}
    clusters, counts = nodes.derive(ends, point, BBox(-75, 39, -73, 41), 15.0)
    assert len(clusters) == 2 and counts["consolidated_clusters"] == 1
    assert nodes.legs(ends, ["a", "b"]) == 4  # 6 ends, one internal segment


# ---------------------------------------------------------------- site


def test_site_builds_pages_and_index(tmp_path):
    results = tmp_path / "run"
    assert main(["run", str(FULL / "config.toml"), "--out", str(results)]) == 0
    assert (
        main(["site", str(results), "--site", str(tmp_path / "site"), "--pages", "10"])
        == 0
    )
    index = (tmp_path / "site" / "index.html").read_text()
    assert (
        "Top 100" in index
        and "map.html" in index
        and "http" not in index.replace("http://www.w3.org", "")
    )
    pages = list((tmp_path / "site" / "i").glob("*.html"))
    assert len(pages) == 10
    assert all("../style.css" in p.read_text() for p in pages)
    assert (
        site.nice("W 42ND ST & AVE OF THE AMERICAS")
        == "W 42nd St & Ave of the Americas"
    )


def test_prepare_nyc_history_dedupes_and_writes_fatal(tmp_path):
    head = (
        "collision_id,crash_date,crash_time,on_street_name,cross_street_name,off_street_name,"
        "latitude,longitude,number_of_persons_killed,number_of_persons_injured"
    )
    a, b = tmp_path / "a.csv", tmp_path / "b.csv"
    a.write_text(head + "\nx,2015-01-01T00:00:00.000,10:00,,,,40.75,-73.99,1,0\n")
    b.write_text(
        head + "\nx,2015-01-01T00:00:00.000,10:00,,,,40.75,-73.99,1,0\n"
        "y,2016-01-01T00:00:00.000,10:00,,,,40.76,-73.99,0,2\n"
    )
    ctx, fat = tmp_path / "ctx.csv", tmp_path / "fat.csv"
    assert (
        main(
            [
                "prepare-nyc-history",
                str(a),
                str(b),
                "--context-out",
                str(ctx),
                "--fatal-out",
                str(fat),
            ]
        )
        == 0
    )
    assert len(ctx.read_text().splitlines()) == 3
    assert (
        fat.read_text().splitlines()[1]
        == "x,2015-01-01,40.7500000,-73.9900000,1,0,unknown"
    )


def test_period_helper():
    assert backtest.year(2020) == Period(date(2020, 1, 1), date(2020, 12, 31))
