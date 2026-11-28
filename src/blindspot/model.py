"""Negative-binomial regression and empirical-Bayes estimates.

The model predicts each intersection's expected KSI crash count from its
attributes (for NYC: legs, lanes, width, speed limit and so on):

    count_i ~ NegBin(mean mu_i, dispersion alpha),  log(mu_i) = x_i . beta

The variance is mu + alpha * mu^2. Coefficients are fitted by Fisher scoring
for a fixed alpha, and alpha by maximizing the likelihood with coefficients
refitted, alternating until both settle (coordinate ascent on the joint
likelihood).

Empirical Bayes combines the model's prediction with the intersection's own
count, trusting the count more where the model is less certain:

    w_i = 1 / (1 + alpha * mu_i),   eb_i = w_i * mu_i + (1 - w_i) * count_i

This is the estimator used for network screening in the Highway Safety Manual.
The attributes describe road design and act as proxies for traffic exposure;
coefficients are associations, not causal effects.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from .stats import nb_logpmf

ALPHA_BOUNDS = (1e-4, 1e3)


class ModelError(ValueError):
    """The model cannot be fitted to the given data."""


@dataclass(frozen=True)
class Design:
    """Design matrix built from intersection attributes."""

    names: tuple[str, ...]  # column names; the first is "intercept"
    rows: list[list[float]]
    # Known log-exposure per row (for example log segment length), added to
    # x . beta with coefficient 1. Empty means no offset.
    offsets: list[float] = field(default_factory=list)

    def offset(self, i: int) -> float:
        return self.offsets[i] if self.offsets else 0.0

    @classmethod
    def build(
        cls,
        attributes: list[dict[str, str]],
        numeric: tuple[str, ...],
        categorical: tuple[str, ...],
        offset: str = "",
    ) -> Design:
        for name in (*numeric, *categorical, *((offset,) if offset else ())):
            if any(name not in a for a in attributes):
                raise ModelError(f"intersections table has no column {name!r}")
        levels: dict[str, list[str]] = {}
        for name in categorical:
            values = sorted({a[name] for a in attributes})
            levels[name] = values[1:]  # first level is the reference
        names = ["intercept", *numeric]
        for name in categorical:
            names += [f"{name}={v}" for v in levels[name]]
        rows = []
        for a in attributes:
            row = [1.0]
            for name in numeric:
                try:
                    value = float(a[name])
                except ValueError as exc:
                    raise ModelError(
                        f"covariate {name}: not a number: {a[name]!r}"
                    ) from exc
                if not math.isfinite(value):
                    raise ModelError(f"covariate {name}: not finite: {a[name]!r}")
                row.append(value)
            for name in categorical:
                row += [1.0 if a[name] == v else 0.0 for v in levels[name]]
            rows.append(row)
        offsets = []
        if offset:
            for a in attributes:
                try:
                    value = float(a[offset])
                except ValueError as exc:
                    raise ModelError(
                        f"offset {offset}: not a number: {a[offset]!r}"
                    ) from exc
                if not math.isfinite(value):
                    raise ModelError(f"offset {offset}: not finite: {a[offset]!r}")
                offsets.append(value)
        return cls(tuple(names), rows, offsets)


@dataclass(frozen=True)
class Fit:
    names: tuple[str, ...]
    beta: tuple[float, ...]
    std_err: tuple[float, ...]
    alpha: float
    loglik: float
    iterations: int
    # Inverse Fisher information for beta (alpha held fixed).
    covariance: tuple[tuple[float, ...], ...] = ()
    # Standard error of log(alpha) from the curvature of the log-likelihood
    # in log(alpha), coefficients held at their estimates.
    log_alpha_se: float = 0.0

    def mean(self, row: list[float], offset: float = 0.0) -> float:
        return _mean(self.beta, row, offset)

    def draw_beta(self, rng: random.Random) -> tuple[float, ...]:
        """One draw from the normal approximation to the coefficients."""
        lower = _cholesky(self.covariance)
        z = [rng.gauss(0.0, 1.0) for _ in self.beta]
        return tuple(
            b + sum(lower[i][j] * z[j] for j in range(i + 1))
            for i, b in enumerate(self.beta)
        )


def _mean(beta, row, offset: float = 0.0) -> float:
    return math.exp(sum(b * x for b, x in zip(beta, row, strict=True)) + offset)


def _cholesky(a) -> list[list[float]]:
    n = len(a)
    lower = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1):
            s = a[i][j] - sum(lower[i][k] * lower[j][k] for k in range(j))
            if i == j:
                lower[i][i] = math.sqrt(max(s, 0.0))
            else:
                lower[i][j] = s / lower[j][j] if lower[j][j] > 0 else 0.0
    return lower


def _solve(a: list[list[float]], b: list[float]) -> list[float]:
    """Solve a x = b by Gaussian elimination with partial pivoting."""
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(m[r][col]))
        if abs(m[pivot][col]) < 1e-12:
            raise ModelError(
                "design matrix is singular (a covariate is constant or redundant)"
            )
        m[col], m[pivot] = m[pivot], m[col]
        for r in range(col + 1, n):
            f = m[r][col] / m[col][col]
            if f:
                for c in range(col, n + 1):
                    m[r][c] -= f * m[col][c]
    x = [0.0] * n
    for r in range(n - 1, -1, -1):
        x[r] = (m[r][n] - sum(m[r][c] * x[c] for c in range(r + 1, n))) / m[r][r]
    return x


def _loglik(rows, offsets, counts, beta, alpha) -> float:
    size = 1.0 / alpha
    total = 0.0
    for row, off, k in zip(rows, offsets, counts, strict=True):
        total += nb_logpmf(k, _mean(beta, row, off), size)
    return total


def _information(rows, offsets, counts, beta, alpha):
    p = len(beta)
    info = [[0.0] * p for _ in range(p)]
    score = [0.0] * p
    for row, off, k in zip(rows, offsets, counts, strict=True):
        mu = _mean(beta, row, off)
        w = mu / (1.0 + alpha * mu)
        r = (k - mu) / (1.0 + alpha * mu)
        for i in range(p):
            xi = row[i]
            if xi == 0.0:
                continue
            score[i] += xi * r
            wi = w * xi
            info_i = info[i]
            for j in range(i, p):
                info_i[j] += wi * row[j]
    for i in range(p):
        for j in range(i):
            info[i][j] = info[j][i]
    return score, info


def _fit_beta(rows, offsets, counts, beta, alpha, max_iter=50):
    current = _loglik(rows, offsets, counts, beta, alpha)
    for it in range(max_iter):
        score, info = _information(rows, offsets, counts, beta, alpha)
        step = _solve(info, score)
        scale = 1.0
        while True:
            trial = [b + scale * s for b, s in zip(beta, step, strict=True)]
            value = _loglik(rows, offsets, counts, trial, alpha)
            if value >= current - 1e-9 or scale < 1e-6:
                break
            scale /= 2
        gain = value - current
        beta, current = trial, value
        if abs(gain) < 1e-8 * (1 + abs(current)):
            return beta, current, it + 1
    return beta, current, max_iter


def _fit_alpha(rows, offsets, counts, beta):
    """Golden-section search for alpha with the coefficients held fixed."""
    mus = [_mean(beta, row, off) for row, off in zip(rows, offsets, strict=True)]
    pairs = list(zip(counts, mus, strict=True))

    def loglik(log_alpha: float) -> float:
        size = math.exp(-log_alpha)
        return sum(nb_logpmf(k, mu, size) for k, mu in pairs)

    lo, hi = (math.log(b) for b in ALPHA_BOUNDS)
    ratio = (math.sqrt(5) - 1) / 2
    for _ in range(60):
        a = hi - ratio * (hi - lo)
        b = lo + ratio * (hi - lo)
        if loglik(a) < loglik(b):
            lo = a
        else:
            hi = b
    return math.exp((lo + hi) / 2)


def fit(design: Design, counts: list[int], max_rounds: int = 50) -> Fit:
    """Maximum-likelihood negative-binomial regression."""
    if len(counts) != len(design.rows):
        raise ModelError("counts and design rows differ in length")
    total = sum(counts)
    if total == 0:
        raise ModelError("cannot fit a model to all-zero counts")
    rows = design.rows
    offsets = design.offsets or [0.0] * len(rows)
    exposure = sum(math.exp(o) for o in offsets)
    beta = [math.log(total / exposure)] + [0.0] * (len(design.names) - 1)
    alpha = 1.0
    previous = -math.inf
    iterations = 0
    for _ in range(max_rounds):
        beta, _, n = _fit_beta(rows, offsets, counts, beta, alpha)
        iterations += n
        alpha = _fit_alpha(rows, offsets, counts, beta)
        current = _loglik(rows, offsets, counts, beta, alpha)
        if abs(current - previous) < 1e-7 * (1 + abs(current)):
            break
        previous = current
    beta, current, n = _fit_beta(rows, offsets, counts, beta, alpha)
    iterations += n
    _, info = _information(rows, offsets, counts, beta, alpha)
    p = len(beta)
    columns = [
        _solve(info, [1.0 if j == i else 0.0 for j in range(p)]) for i in range(p)
    ]
    covariance = tuple(
        tuple((columns[i][j] + columns[j][i]) / 2 for j in range(p)) for i in range(p)
    )
    std_err = tuple(math.sqrt(max(covariance[i][i], 0.0)) for i in range(p))
    h = 1e-3
    la = math.log(alpha)
    curvature = (
        _loglik(rows, offsets, counts, beta, math.exp(la + h))
        - 2 * current
        + _loglik(rows, offsets, counts, beta, math.exp(la - h))
    ) / (h * h)
    log_alpha_se = math.sqrt(-1.0 / curvature) if curvature < 0 else 0.0
    return Fit(
        design.names,
        tuple(beta),
        std_err,
        alpha,
        current,
        iterations,
        covariance,
        log_alpha_se,
    )


def empirical_bayes(mu: float, count: int, alpha: float) -> float:
    weight = 1.0 / (1.0 + alpha * mu)
    return weight * mu + (1.0 - weight) * count


def capture(scores: list[float], target: list[int], n: int) -> float:
    """Expected sum of `target` over the n highest scores.

    Ties at the cut are averaged rather than broken arbitrarily, so a score
    with many equal values (such as a raw count) is not credited with a lucky
    order.
    """
    if not 0 < n <= len(scores):
        raise ValueError("n must be between 1 and the number of items")
    order = sorted(range(len(scores)), key=lambda i: -scores[i])
    cut = scores[order[n - 1]]
    above = [i for i in order if scores[i] > cut]
    tied = [i for i in order if scores[i] == cut]
    remaining = n - len(above)
    return sum(target[i] for i in above) + remaining * (
        sum(target[i] for i in tied) / len(tied)
    )
