import math
import random
from datetime import date

import pytest
from conftest import EXAMPLE, row

from blindspot import config
from blindspot.analysis import analyse, top_ids
from blindspot.config import Period
from blindspot.records import Intersection, read_collision_rows, read_intersections


def example():
    cfg = config.load(EXAMPLE / "config.toml")
    nodes = read_intersections(cfg.intersections, cfg.bbox)
    rows = read_collision_rows(cfg.collisions)
    return cfg, nodes, rows


def run(cfg, nodes, rows, period=None, radius=None):
    return analyse(
        rows,
        nodes,
        period or cfg.period,
        cfg.bbox,
        radius or cfg.radius_m,
        cfg.ambiguity_margin_m,
        cfg.alpha,
    )


def test_synthetic_example_matches_hand_derivation():
    cfg, nodes, rows = example()
    r = run(cfg, nodes, rows)
    table = [
        (
            x.rank,
            x.intersection.id,
            x.ksi_crashes,
            x.fatal_crashes,
            x.persons_killed,
            x.persons_seriously_injured,
            x.years_with_ksi,
        )
        for x in r.ranking
        if x.ksi_crashes
    ]
    # Every intersection is ranked; with no covariates the estimate is monotone
    # in the count, so the three intersections without crashes tie at rank 5.
    assert [(x.rank, x.intersection.id) for x in r.ranking if not x.ksi_crashes] == [
        (5, "I4"),
        (5, "I6"),
        (5, "I7"),
    ]
    # I1: C01, C02 (fatal), C03 (two injured) across 2022-2024; I3: C06, C07 in 2025;
    # I2: C04 (C05 is non-KSI); I5: C17. I2 and I5 tie at rank 3.
    assert table == [
        (1, "I1", 3, 1, 1, 3, 3),
        (2, "I3", 2, 0, 0, 2, 1),
        (3, "I2", 1, 0, 0, 1, 1),
        (3, "I5", 1, 0, 0, 1, 1),
    ]
    assert (
        r.rows_read == 20 and r.duplicate_rows_dropped == 1 and r.non_ksi_in_period == 1
    )
    assert {k: v for k, v in r.excluded.items() if v} == {
        "missing_id": 1,
        "conflicting_duplicate": 2,
        "invalid_date": 1,
        "out_of_period": 1,
        "invalid_severity": 1,
        "missing_coordinates": 2,
        "outside_study_area": 1,
        "no_intersection_within_radius": 1,
        "ambiguous_intersection": 1,
    }
    # Every row is accounted for exactly once.
    accounted = (
        sum(r.excluded.values())
        + r.duplicate_rows_dropped
        + r.non_ksi_in_period
        + r.ksi_assigned
    )
    assert accounted == r.rows_read
    # 7 assigned crashes over 7 intersections gives lambda = 1.
    first = r.ranking[0]
    assert first.expected_uniform == 1.0
    assert math.isclose(first.p_value, 1 - 2.5 / math.e, rel_tol=1e-14)
    assert math.isclose(first.q_value, (1 - 2.5 / math.e) * 7, rel_tol=1e-12)
    assert not any(x.exceeds_uniform_baseline for x in r.ranking)


def test_row_order_does_not_change_result():
    cfg, nodes, rows = example()
    baseline = run(cfg, nodes, rows)
    shuffled = rows[:]
    random.Random(7).shuffle(shuffled)
    again = run(cfg, nodes, shuffled)
    assert again.ranking == baseline.ranking and again.exclusions == baseline.exclusions


def test_radius_sensitivity_changes_assignment():
    cfg, nodes, rows = example()
    # C02 lies 8.4 m from I1; a 6 m radius drops it.
    narrow = run(cfg, nodes, rows, radius=6.0)
    assert (
        narrow.ranking[0].intersection.id == "I1" and narrow.ranking[0].ksi_crashes == 2
    )
    assert ("C02", "no_intersection_within_radius") in narrow.exclusions


def test_period_sensitivity():
    cfg, nodes, rows = example()
    late = run(cfg, nodes, rows, period=Period(date(2024, 1, 1), date(2025, 12, 31)))
    assert [
        (x.intersection.id, x.ksi_crashes) for x in late.ranking if x.ksi_crashes
    ] == [("I3", 2), ("I1", 1)]


def test_zero_result_dataset(bbox, period):
    nodes = [Intersection("A", 40.75, -73.99, "")]
    r = analyse([row(injured="0")], nodes, period, bbox, 30, 5, 0.05)
    assert r.ksi_assigned == 0 and r.model is None
    assert [(x.ksi_crashes, x.eb_expected) for x in r.ranking] == [(0, 0.0)]
    assert not r.ranking[0].exceeds_model_baseline


def test_large_concentration_exceeds_uniform_baseline(bbox, period):
    nodes = [
        Intersection(f"N{i:02d}", 40.745 + i * 0.0005, -73.99, "") for i in range(20)
    ]
    rows = [row(f"H{i}", lat="40.745", lon="-73.99") for i in range(8)]
    rows += [
        row(f"S{i}", lat=f"{40.745 + i * 0.0005:.4f}", lon="-73.99")
        for i in range(1, 9)
    ]
    r = analyse(rows, nodes, period, bbox, 30, 5, 0.05)
    assert r.ranking[0].intersection.id == "N00" and r.ranking[0].ksi_crashes == 8
    assert r.ranking[0].exceeds_uniform_baseline
    assert [x.exceeds_uniform_baseline for x in r.ranking[1:] if x.ksi_crashes] == [
        False
    ] * 8


def test_top_ids_includes_ties_at_cut():
    cfg, nodes, rows = example()
    assert top_ids(run(cfg, nodes, rows), 3) == ["I1", "I3", "I2", "I5"]


def test_dispersion_reported_and_nb_tempers_flags(bbox, period):
    # 20 intersections: one has 8 crashes, eight have 1, the rest 0.
    nodes = [
        Intersection(f"N{i:02d}", 40.745 + i * 0.0005, -73.99, "") for i in range(20)
    ]
    rows = [row(f"H{i}", lat="40.745", lon="-73.99") for i in range(8)]
    rows += [
        row(f"S{i}", lat=f"{40.745 + i * 0.0005:.4f}", lon="-73.99")
        for i in range(1, 9)
    ]
    r = analyse(rows, nodes, period, bbox, 30, 5, 0.05)
    d = r.dispersion
    assert d.mean == 0.8 and d.variance > d.mean
    assert [(k, obs) for k, obs, _, _ in d.table if obs] == [(0, 11), (1, 8), (8, 1)]
    assert d.nb_loglik > d.poisson_loglik
    assert d.intersections_exceeding_nb_baseline <= sum(
        x.exceeds_uniform_baseline for x in r.ranking
    )
    assert sum(x.exceeds_nb_baseline for x in r.ranking) == (
        d.intersections_exceeding_nb_baseline
    )
    assert all(x.p_nb >= x.p_value for x in r.ranking if x.ksi_crashes >= 2)


def test_no_dispersion_without_crashes(bbox, period):
    nodes = [Intersection("A", 40.75, -73.99, "")]
    assert (
        analyse([row(injured="0")], nodes, period, bbox, 30, 5, 0.05).dispersion is None
    )


def test_validation_on_synthetic_example_matches_hand_derivation():
    from blindspot.analysis import validate

    cfg, nodes, rows = example()
    train = Period(date(2022, 1, 1), date(2023, 12, 31))
    test = Period(date(2024, 1, 1), date(2025, 12, 31))
    out = validate(rows, nodes, cfg.bbox, 30, 5, (), (), ((train, test),), (1, 3))
    # Training counts: I1 2 (C01, C02), I2 1 (C04), I5 1 (C17), others 0.
    # Test counts: I1 1 (C03), I3 2 (C06, C07), others 0; 3 in total.
    by_n = {r.top_n: r for r in out}
    assert (by_n[1].train_crashes, by_n[1].test_crashes) == (4, 3)
    # Raw top 1 is I1 (1 test crash); top 3 is I1, I2, I5 (still 1).
    assert by_n[1].raw == 1 and by_n[3].raw == 1
    # Without covariates every prediction is equal: a seven-way tie, n * 3/7.
    assert by_n[1].predicted == pytest.approx(3 / 7)
    assert by_n[3].predicted == pytest.approx(9 / 7)
    # The intercept-only estimate is monotone in the count, so it equals raw.
    assert by_n[1].eb == 1 and by_n[3].eb == 1
    assert by_n[3].random == pytest.approx(9 / 7)


def test_covariates_change_the_ranking(bbox, period):
    # Two intersections with one crash each; the busier type should rank lower
    # because one crash there is less surprising than at a quiet one.
    nodes = [
        Intersection(f"N{i:02d}", 40.745 + i * 0.0005, -73.99, "", {"busy": str(i % 2)})
        for i in range(40)
    ]
    rows = []
    for i in range(40):
        crashes = (3 if i % 2 else 0) + (1 if i in (2, 3) else 0)
        lat = f"{40.745 + i * 0.0005:.4f}"
        rows += [row(f"C{i}-{j}", lat=lat, lon="-73.99") for j in range(crashes)]
    r = analyse(rows, nodes, period, bbox, 30, 5, 0.05, numeric=("busy",))
    est = {x.intersection.id: x for x in r.ranking}
    assert est["N02"].ksi_crashes == 1 and est["N03"].ksi_crashes == 4
    assert est["N02"].eb_excess > 0  # more than quiet intersections usually have
    assert r.model.names == ("intercept", "busy") and r.model.beta[1] > 1


def _spread_example(bbox, period):
    # Busy intersections (odd index) vary from 0 to 6 crashes; quiet ones are
    # mostly 0, except N04 with 12. The variation makes alpha clearly positive,
    # so the estimate weighs each intersection's own count.
    nodes = [
        Intersection(f"N{i:02d}", 40.745 + i * 0.0005, -73.99, "", {"busy": str(i % 2)})
        for i in range(30)
    ]
    busy = [0, 1, 3, 5, 2, 4, 0, 6, 1, 3, 2, 0, 4, 1, 2]
    rows = []
    for i in range(30):
        crashes = (
            busy[i // 2] if i % 2 else (12 if i == 4 else (1 if i in (8, 20) else 0))
        )
        lat = f"{40.745 + i * 0.0005:.4f}"
        rows += [row(f"C{i}-{j}", lat=lat, lon="-73.99") for j in range(crashes)]
    return analyse(rows, nodes, period, bbox, 30, 5, 0.05, numeric=("busy",))


def test_posterior_mean_is_the_empirical_bayes_estimate(bbox, period):
    r = _spread_example(bbox, period)
    size = 1 / r.model.alpha
    for x in r.ranking:
        shape, rate = size + x.ksi_crashes, size / x.predicted + 1
        assert shape / rate == pytest.approx(x.eb_expected, rel=1e-9)


def test_rank_uncertainty_is_reproducible_and_consistent(bbox, period):
    from blindspot.analysis import rank_uncertainty

    r = _spread_example(bbox, period)
    a = rank_uncertainty(r, top_n=5, pool=30, draws=400, seed=3)
    b = rank_uncertainty(r, top_n=5, pool=30, draws=400, seed=3)
    c = rank_uncertainty(r, top_n=5, pool=30, draws=400, seed=4)
    assert a == b and a != c
    # Every draw puts exactly five intersections in the top five.
    assert sum(a.p_top.values()) == pytest.approx(5)
    # N04 has 12 crashes where about 1 is typical: it is almost always on top.
    assert a.p_top["N04"] > 0.95 and a.rank_interval["N04"][0] == 1
    lo, hi = a.rank_interval["N04"]
    assert 1 <= lo <= hi
    # A quiet intersection with no crashes is almost never in the top five.
    assert a.p_top["N00"] < 0.05


def test_rank_uncertainty_pool_and_disabled_cases(bbox, period):
    from blindspot.analysis import rank_uncertainty

    r = _spread_example(bbox, period)
    small = rank_uncertainty(r, top_n=3, pool=10, draws=200, seed=1)
    assert len(small.p_top) == 10 and small.pool == 10
    assert any(hi is None for _, hi in small.rank_interval.values())
    assert rank_uncertainty(r, top_n=3, pool=10, draws=0, seed=1) is None
    empty = analyse(
        [row(injured="0")],
        [Intersection("A", 40.75, -73.99, "")],
        period,
        bbox,
        30,
        5,
        0.05,
    )
    assert rank_uncertainty(empty, top_n=3, pool=10, draws=50, seed=1) is None
