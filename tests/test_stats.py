import math

import pytest

from blindspot.stats import benjamini_hochberg, poisson_upper_tail


def reference_tail(k, lam):
    return 1 - sum(math.exp(-lam) * lam**i / math.factorial(i) for i in range(k))


@pytest.mark.parametrize(
    "k, lam", [(1, 1.0), (2, 1.0), (3, 1.0), (5, 2.5), (10, 9.0), (4, 0.3)]
)
def test_matches_complement_formula(k, lam):
    assert poisson_upper_tail(k, lam) == pytest.approx(
        reference_tail(k, lam), rel=1e-12
    )


def test_exact_small_values():
    assert poisson_upper_tail(0, 0.4) == 1.0
    assert poisson_upper_tail(1, 1.0) == pytest.approx(1 - math.exp(-1), rel=1e-15)
    assert poisson_upper_tail(3, 1.0) == pytest.approx(1 - 2.5 / math.e, rel=1e-14)
    assert poisson_upper_tail(2, 0.0) == 0.0


def test_tiny_tail_keeps_precision():
    # 1 - cdf would round to zero; the direct sum must not.
    p = poisson_upper_tail(25, 0.3)
    leading = math.exp(25 * math.log(0.3) - 0.3 - math.lgamma(26))
    assert leading <= p < leading * 1.02


def test_negative_arguments_rejected():
    with pytest.raises(ValueError):
        poisson_upper_tail(-1, 1.0)
    with pytest.raises(ValueError):
        poisson_upper_tail(1, -1.0)


def test_benjamini_hochberg_known_example():
    p = [0.01, 0.04, 0.03, 0.005]
    assert benjamini_hochberg(p) == pytest.approx([0.02, 0.04, 0.04, 0.02])


def test_benjamini_hochberg_caps_at_one_and_preserves_order():
    q = benjamini_hochberg([0.9, 0.8, 1.0])
    assert q == pytest.approx([1.0, 1.0, 1.0])


def test_nb_pmf_sums_to_one_and_matches_mean():
    from blindspot.stats import nb_logpmf

    probs = [math.exp(nb_logpmf(k, 0.4, 0.5)) for k in range(400)]
    assert sum(probs) == pytest.approx(1.0, abs=1e-12)
    assert sum(k * p for k, p in enumerate(probs)) == pytest.approx(0.4, rel=1e-9)


def test_nb_approaches_poisson_for_large_size():
    from blindspot.stats import nb_upper_tail

    assert nb_upper_tail(3, 1.0, 1e7) == pytest.approx(1 - 2.5 / math.e, rel=1e-5)


def test_nb_tail_direct_sum_matches_complement():
    from blindspot.stats import nb_logpmf, nb_upper_tail

    for k in (1, 2, 5, 9):
        ref = 1 - sum(math.exp(nb_logpmf(i, 0.3, 0.4)) for i in range(k))
        assert nb_upper_tail(k, 0.3, 0.4) == pytest.approx(ref, rel=1e-9)


def test_fit_recovers_size_from_expected_frequencies():
    from blindspot.stats import fit_nb_size, nb_logpmf

    n, mean, size = 200_000, 0.5, 0.8
    counts = []
    for k in range(60):
        counts += [k] * round(n * math.exp(nb_logpmf(k, mean, size)))
    assert fit_nb_size(counts) == pytest.approx(size, rel=0.02)


def test_fit_hits_upper_bound_when_not_overdispersed():
    from blindspot.stats import NB_SIZE_BOUNDS, fit_nb_size

    counts = []
    for k in range(20):
        counts += [k] * round(100_000 * math.exp(-1.0) / math.factorial(k))
    assert fit_nb_size(counts) > NB_SIZE_BOUNDS[1] * 0.5
