import math
import random

import pytest

from blindspot.model import (
    Design,
    ModelError,
    _information,
    capture,
    empirical_bayes,
    fit,
)
from blindspot.stats import fit_nb_size


def poisson(rng, lam):
    # Knuth's method; fine for the small means used here.
    limit, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= limit:
            return k
        k += 1


def simulate(n, beta, alpha, seed):
    rng = random.Random(seed)
    rows, counts = [], []
    for _ in range(n):
        x1 = rng.choice([3.0, 4.0, 5.0])
        x2 = rng.random()
        mu = math.exp(beta[0] + beta[1] * x1 + beta[2] * x2)
        lam = mu * rng.gammavariate(1 / alpha, alpha)  # gamma-Poisson = NegBin
        rows.append([1.0, x1, x2])
        counts.append(poisson(rng, lam))
    return Design(("intercept", "x1", "x2"), rows), counts


def test_intercept_only_matches_independent_estimator():
    rng = random.Random(3)
    counts = [poisson(rng, 0.4 * rng.gammavariate(2.0, 0.5)) for _ in range(3000)]
    design = Design(("intercept",), [[1.0] for _ in counts])
    m = fit(design, counts)
    assert math.exp(m.beta[0]) == pytest.approx(sum(counts) / len(counts), rel=1e-6)
    assert 1 / m.alpha == pytest.approx(fit_nb_size(counts), rel=1e-3)


def test_recovers_known_coefficients():
    beta, alpha = (-3.0, 0.5, 0.8), 0.7
    design, counts = simulate(20000, beta, alpha, seed=11)
    m = fit(design, counts)
    for got, want, se in zip(m.beta, beta, m.std_err, strict=True):
        assert abs(got - want) < 4 * se
    assert m.alpha == pytest.approx(alpha, rel=0.25)


def test_score_is_zero_at_the_solution():
    design, counts = simulate(3000, (-2.0, 0.3, 0.5), 0.5, seed=5)
    m = fit(design, counts)
    score, _ = _information(
        design.rows, [0.0] * len(counts), counts, list(m.beta), m.alpha
    )
    assert max(abs(s) for s in score) < 1e-3


def test_design_builds_reference_coded_categories():
    attrs = [
        {"legs": "3", "borough": "Queens"},
        {"legs": "4", "borough": "Bronx"},
        {"legs": "5", "borough": "Brooklyn"},
    ]
    d = Design.build(attrs, ("legs",), ("borough",))
    assert d.names == ("intercept", "legs", "borough=Brooklyn", "borough=Queens")
    assert d.rows == [[1, 3, 0, 1], [1, 4, 0, 0], [1, 5, 1, 0]]


@pytest.mark.parametrize(
    "attrs, numeric, message",
    [
        ([{"legs": "3"}], ("width",), "no column 'width'"),
        ([{"legs": "x"}], ("legs",), "not a number"),
        ([{"legs": "inf"}], ("legs",), "not finite"),
    ],
)
def test_design_rejects_bad_covariates(attrs, numeric, message):
    with pytest.raises(ModelError, match=message):
        Design.build(attrs, numeric, ())


def test_fit_rejects_singular_design_and_zero_counts():
    rows = [[1.0, 2.0], [1.0, 2.0], [1.0, 2.0]]
    with pytest.raises(ModelError, match="singular"):
        fit(Design(("intercept", "x"), rows), [0, 1, 3])
    with pytest.raises(ModelError, match="all-zero"):
        fit(Design(("intercept",), [[1.0]] * 3), [0, 0, 0])


def test_empirical_bayes_weights():
    # w = 1 / (1 + 0.5 * 2) = 0.5, so the estimate is halfway between 2 and 5.
    assert empirical_bayes(2.0, 5, 0.5) == pytest.approx(3.5)
    # A near-Poisson model (alpha -> 0) trusts the prediction, not the count.
    assert empirical_bayes(2.0, 5, 1e-9) == pytest.approx(2.0)


def test_capture_averages_ties_at_the_cut():
    scores = [3.0, 2.0, 2.0, 2.0, 1.0]
    target = [1, 4, 0, 2, 7]
    assert capture(scores, target, 1) == 1
    assert capture(scores, target, 2) == pytest.approx(1 + (4 + 0 + 2) / 3)
    assert capture(scores, target, 5) == 14
    with pytest.raises(ValueError):
        capture(scores, target, 6)
