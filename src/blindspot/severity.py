"""Where are injury crashes unusually severe?

Crash frequency says where crashes happen; severity says how bad they are when
they do. For each site, n = police-reported injury crashes (KSI included) and
k = KSI crashes among them. The share of injury crashes that are KSI is
modelled as beta-binomial:

    k ~ BetaBinomial(n, mean p, precision phi),   logit p = gamma . attributes

gamma is fitted by binomial maximum likelihood (Fisher scoring) and phi by
maximum likelihood with gamma held fixed. Each site's share is then estimated
by empirical Bayes, shrinking its observed share toward p:

    share_eb = (k + phi p) / (n + phi)

and ranked by its severity excess, n (share_eb - p): KSI crashes above what
its injury crashes would produce at the expected share. A site is "unusually
severe" if P(K >= k | n, p, phi) is small after Benjamini-Hochberg across all
sites with an injury crash.

For NYC, KSI crashes (SIRTA) and injury crashes (NYPD) come from different
datasets, so n is NYPD injury crashes with the site's KSI crashes removed,
plus its KSI crashes: k <= n by construction.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .model import ALPHA_BOUNDS, Design, ModelError, _solve
from .stats import benjamini_hochberg


@dataclass(frozen=True)
class ShareFit:
    names: tuple[str, ...]
    gamma: tuple[float, ...]
    std_err: tuple[float, ...]
    phi: float
    loglik: float

    def share(self, row: list[float]) -> float:
        z = sum(g * x for g, x in zip(self.gamma, row, strict=True))
        return 1.0 / (1.0 + math.exp(-z))


def _lbeta(a: float, b: float) -> float:
    return math.lgamma(a) + math.lgamma(b) - math.lgamma(a + b)


def bb_logpmf(k: int, n: int, p: float, phi: float) -> float:
    a, b = p * phi, (1 - p) * phi
    return (
        math.lgamma(n + 1)
        - math.lgamma(k + 1)
        - math.lgamma(n - k + 1)
        + _lbeta(k + a, n - k + b)
        - _lbeta(a, b)
    )


def bb_upper_tail(k: int, n: int, p: float, phi: float) -> float:
    if k <= 0:
        return 1.0
    total = sum(math.exp(bb_logpmf(j, n, p, phi)) for j in range(k, n + 1))
    return min(1.0, total)


def fit_share(design: Design, k: list[int], n: list[int]) -> ShareFit:
    """Binomial GLM for the share, then beta-binomial precision."""
    rows = [(r, kk, nn) for r, kk, nn in zip(design.rows, k, n, strict=True) if nn > 0]
    if not rows or sum(kk for _, kk, _ in rows) == 0:
        raise ModelError("no KSI crashes among injury crashes to model a share")
    p_dim = len(design.names)
    total_k = sum(kk for _, kk, _ in rows)
    total_n = sum(nn for _, _, nn in rows)
    gamma = [math.log(total_k / (total_n - total_k))] + [0.0] * (p_dim - 1)
    for _ in range(100):
        info = [[0.0] * p_dim for _ in range(p_dim)]
        score = [0.0] * p_dim
        for row, kk, nn in rows:
            z = sum(g * x for g, x in zip(gamma, row, strict=True))
            p = 1.0 / (1.0 + math.exp(-z))
            w = nn * p * (1 - p)
            for i in range(p_dim):
                if row[i] == 0.0:
                    continue
                score[i] += row[i] * (kk - nn * p)
                for j in range(p_dim):
                    info[i][j] += w * row[i] * row[j]
        step = _solve(info, score)
        gamma = [g + s for g, s in zip(gamma, step, strict=True)]
        if max(abs(s) for s in step) < 1e-9:
            break
    std_err = tuple(
        math.sqrt(
            max(_solve(info, [1.0 if j == i else 0.0 for j in range(p_dim)])[i], 0.0)
        )
        for i in range(p_dim)
    )

    def share(row):
        z = sum(g * x for g, x in zip(gamma, row, strict=True))
        return 1.0 / (1.0 + math.exp(-z))

    shares = [(share(row), kk, nn) for row, kk, nn in rows]

    def loglik(log_phi: float) -> float:
        phi = math.exp(log_phi)
        return sum(bb_logpmf(kk, nn, p, phi) for p, kk, nn in shares)

    lo, hi = math.log(1 / ALPHA_BOUNDS[1]), math.log(1 / ALPHA_BOUNDS[0])
    ratio = (math.sqrt(5) - 1) / 2
    for _ in range(60):
        a = hi - ratio * (hi - lo)
        b = lo + ratio * (hi - lo)
        if loglik(a) < loglik(b):
            lo = a
        else:
            hi = b
    phi = math.exp((lo + hi) / 2)
    return ShareFit(design.names, tuple(gamma), std_err, phi, loglik(math.log(phi)))


@dataclass(frozen=True)
class SevereSite:
    rank: int
    site_id: str
    label: str
    lat: float
    lon: float
    injury_crashes: int
    ksi_crashes: int
    expected_share: float
    eb_share: float
    severity_excess: float
    p_value: float
    q_value: float
    unusually_severe: bool


def rank_severity(
    sites, design: Design, k: list[int], n: list[int], fit: ShareFit, alpha: float
) -> list[SevereSite]:
    entries = []
    for site, row, kk, nn in zip(sites, design.rows, k, n, strict=True):
        if nn == 0:
            continue
        p = fit.share(row)
        eb = (kk + fit.phi * p) / (nn + fit.phi)
        entries.append(
            (site, nn, kk, p, eb, nn * (eb - p), bb_upper_tail(kk, nn, p, fit.phi))
        )
    q = benjamini_hochberg([e[6] for e in entries])
    ordered = sorted(zip(entries, q, strict=True), key=lambda x: (-x[0][5], x[0][0].id))
    out = []
    for position, ((site, nn, kk, p, eb, excess, pv), qv) in enumerate(ordered, 1):
        out.append(
            SevereSite(
                position,
                site.id,
                site.label,
                site.lat,
                site.lon,
                nn,
                kk,
                p,
                eb,
                excess,
                pv,
                qv,
                qv <= alpha,
            )
        )
    return out


def persistence(
    design: Design,
    k_train: list[int],
    n_train: list[int],
    k_test: list[int],
    n_test: list[int],
    top_ns: tuple[int, ...],
) -> list[tuple[int, float, float, float]]:
    """Does a high severity excess in one period predict one in the next?

    Fits the share model on the training period, ranks sites by severity
    excess, and for each N reports, over the top N sites: test KSI crashes,
    test KSI expected from their test injury crashes at the model share, and
    the same expectation scaled to the citywide test share (so a change in
    the citywide share between periods does not count as persistence).
    """
    fit = fit_share(design, k_train, n_train)
    scored = []
    for i, (row, kk, nn) in enumerate(zip(design.rows, k_train, n_train, strict=True)):
        if nn == 0:
            continue
        p = fit.share(row)
        eb = (kk + fit.phi * p) / (nn + fit.phi)
        scored.append((-(nn * (eb - p)), i, p))
    scored.sort()
    expected_all = sum(
        fit.share(row) * nt for row, nt in zip(design.rows, n_test, strict=True)
    )
    scale = sum(k_test) / expected_all if expected_all else 1.0
    out = []
    for n_top in top_ns:
        chosen = scored[:n_top]
        observed = sum(k_test[i] for _, i, _ in chosen)
        expected = sum(p * n_test[i] for _, i, p in chosen)
        out.append((n_top, float(observed), expected, expected * scale))
    return out
