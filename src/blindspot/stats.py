"""Uniform-baseline screen: Poisson upper tails with Benjamini-Hochberg control.

The null hypothesis is deliberately simple: every intersection in the study
has the same expected number of KSI crashes. Rejecting it says a count is
high relative to a citywide average, not that the location is risky per
vehicle or per pedestrian, because traffic exposure is not in the model.
"""

from __future__ import annotations

import math


def poisson_upper_tail(k: int, lam: float) -> float:
    """P(X >= k) for X ~ Poisson(lam), summed directly to keep small tails exact."""
    if k < 0:
        raise ValueError("k must be non-negative")
    if lam < 0:
        raise ValueError("lam must be non-negative")
    if k == 0:
        return 1.0
    if lam == 0:
        return 0.0
    if k <= lam:
        # Tail is large; the complement is the short, well-conditioned sum.
        cdf = sum(
            math.exp(i * math.log(lam) - lam - math.lgamma(i + 1)) for i in range(k)
        )
        return max(0.0, 1.0 - cdf)
    total = 0.0
    i = k
    while True:
        term = math.exp(i * math.log(lam) - lam - math.lgamma(i + 1))
        total += term
        # Past the mode terms fall geometrically by at most lam / (i + 1).
        if term < total * 1e-17:
            break
        i += 1
    return min(1.0, total)


def benjamini_hochberg(p_values: list[float]) -> list[float]:
    """Adjusted q-values in the input order."""
    m = len(p_values)
    order = sorted(range(m), key=lambda i: p_values[i])
    q = [0.0] * m
    running = 1.0
    for rank in range(m, 0, -1):
        i = order[rank - 1]
        running = min(running, p_values[i] * m / rank)
        q[i] = running
    return q


# Overdispersion check. The uniform Poisson screen assumes every intersection
# shares one rate. A negative binomial with the same mean lets rates vary
# across intersections (gamma-distributed); if it fits the observed count
# distribution far better, high counts are largely what that variation alone
# produces, and Poisson flags overstate how unusual they are.

NB_SIZE_BOUNDS = (1e-3, 1e4)  # an upper-bound fit means no overdispersion


def nb_logpmf(k: int, mean: float, size: float) -> float:
    """log P(X = k) for a negative binomial with the given mean and size r."""
    return (
        math.lgamma(k + size)
        - math.lgamma(size)
        - math.lgamma(k + 1)
        + size * math.log(size / (size + mean))
        + k * math.log(mean / (size + mean))
    )


def nb_upper_tail(k: int, mean: float, size: float) -> float:
    """P(X >= k), summed directly in the tail like poisson_upper_tail."""
    if k <= 0:
        return 1.0
    if mean == 0:
        return 0.0
    if k <= mean:
        cdf = sum(math.exp(nb_logpmf(i, mean, size)) for i in range(k))
        return max(0.0, 1.0 - cdf)
    total = 0.0
    i = k
    while True:
        term = math.exp(nb_logpmf(i, mean, size))
        total += term
        if term < total * 1e-17:
            break
        i += 1
    return min(1.0, total)


def fit_nb_size(counts: list[int]) -> float:
    """Maximum-likelihood size r with the mean fixed at the sample mean.

    For the negative binomial the maximum-likelihood mean equals the sample
    mean, so only r is searched (golden section on log r within bounds).
    """
    mean = sum(counts) / len(counts)
    freq: dict[int, int] = {}
    for k in counts:
        freq[k] = freq.get(k, 0) + 1

    def loglik(log_r: float) -> float:
        r = math.exp(log_r)
        return sum(f * nb_logpmf(k, mean, r) for k, f in freq.items())

    lo, hi = (math.log(b) for b in NB_SIZE_BOUNDS)
    ratio = (math.sqrt(5) - 1) / 2
    for _ in range(200):
        a = hi - ratio * (hi - lo)
        b = lo + ratio * (hi - lo)
        if loglik(a) < loglik(b):
            lo = a
        else:
            hi = b
    return math.exp((lo + hi) / 2)


def poisson_loglik(counts: list[int], mean: float) -> float:
    return sum(k * math.log(mean) - mean - math.lgamma(k + 1) for k in counts)
