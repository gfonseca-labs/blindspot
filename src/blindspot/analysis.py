"""Screen, assign, count and rank: one deterministic analysis run."""

from __future__ import annotations

import math
import random
from collections import Counter
from dataclasses import dataclass

from .config import BBox, Period
from .geo import IntersectionIndex, LocalPlane, assign
from .model import Design, Fit, _mean, capture, empirical_bayes
from .model import fit as fit_model
from .records import EXCLUSION_REASONS, Intersection, screen
from .stats import (
    NB_SIZE_BOUNDS,
    benjamini_hochberg,
    fit_nb_size,
    nb_logpmf,
    nb_upper_tail,
    poisson_loglik,
    poisson_upper_tail,
)


@dataclass(frozen=True)
class RankedIntersection:
    rank: int
    intersection: Intersection
    ksi_crashes: int
    fatal_crashes: int
    persons_killed: int
    persons_seriously_injured: int
    years_with_ksi: int
    expected_uniform: float
    p_value: float
    q_value: float
    exceeds_uniform_baseline: bool
    p_nb: float
    q_nb: float
    exceeds_nb_baseline: bool
    predicted: float  # model's expected KSI crashes for an intersection like this
    eb_expected: float  # empirical-Bayes estimate; the ranked quantity
    eb_excess: float  # eb_expected - predicted
    p_model: float
    q_model: float
    exceeds_model_baseline: bool
    other_injury_crashes: int | None = None  # context crashes, KSI removed


@dataclass(frozen=True)
class Dispersion:
    """Fit of the per-intersection count distribution, zeros included."""

    mean: float
    variance: float
    nb_size: float
    nb_size_at_bound: bool
    poisson_loglik: float
    nb_loglik: float
    # (k, intersections observed, Poisson expected, negative binomial expected)
    table: tuple[tuple[int, int, float, float], ...]
    intersections_exceeding_nb_baseline: int


def dispersion(
    counts: list[int], alpha: float
) -> tuple[Dispersion | None, list[float], list[float]]:
    """Fit summary plus negative-binomial p- and q-values per count, in order."""
    n = len(counts)
    mean = sum(counts) / n
    if mean == 0 or n < 2:
        return None, [1.0] * n, [1.0] * n
    variance = sum((k - mean) ** 2 for k in counts) / (n - 1)
    size = fit_nb_size(counts)
    p_nb = [nb_upper_tail(k, mean, size) for k in counts]
    q = benjamini_hochberg(p_nb)
    observed: dict[int, int] = {}
    for k in counts:
        observed[k] = observed.get(k, 0) + 1
    table = tuple(
        (
            k,
            observed.get(k, 0),
            n * math.exp(k * math.log(mean) - mean - math.lgamma(k + 1)),
            n * math.exp(nb_logpmf(k, mean, size)),
        )
        for k in range(max(counts) + 1)
    )
    summary = Dispersion(
        mean=mean,
        variance=variance,
        nb_size=size,
        nb_size_at_bound=size > NB_SIZE_BOUNDS[1] * 0.99,
        poisson_loglik=poisson_loglik(counts, mean),
        nb_loglik=sum(nb_logpmf(k, mean, size) for k in counts),
        table=table,
        intersections_exceeding_nb_baseline=sum(x <= alpha for x in q),
    )
    return summary, p_nb, q


@dataclass
class Result:
    period: Period
    radius_m: float
    ambiguity_margin_m: float
    alpha: float
    intersection_count: int
    rows_read: int
    duplicate_rows_dropped: int
    non_ksi_in_period: int
    excluded: dict[str, int]
    ksi_eligible: int
    ksi_assigned: int
    ranking: list[RankedIntersection]  # every intersection, by empirical-Bayes estimate
    assignment_distances_m: list[float]
    exclusions: list[tuple[str, str]]  # (crash_id, reason), sorted
    dispersion: Dispersion | None
    model: Fit | None
    design: Design | None = None
    site_rows: dict[str, int] | None = None  # site id -> design row index


def site_counts(
    rows: list[dict[str, str]],
    period: Period,
    bbox: BBox,
    index,
    ambiguity_margin_m: float,
) -> Counter:
    """Crashes per site for rows in the period (any listed casualty)."""
    screening = screen(rows, period, bbox)
    return Counter(
        a.intersection_id
        for a in assign(screening.eligible, index, ambiguity_margin_m)
        if a.intersection_id is not None
    )


def with_injury_covariate(
    sites: list[Intersection],
    name: str,
    context: Counter,
    ksi: list[int],
) -> list[dict[str, str]]:
    """Site attributes plus log(1 + other injury crashes).

    Context crashes are police-reported crashes with any injury; the KSI
    crashes counted at the same site are subtracted (floored at zero) so the
    covariate does not contain the outcome it predicts.
    """
    return [
        {**n.attributes, name: f"{math.log1p(max(0, context.get(n.id, 0) - k)):.9f}"}
        for n, k in zip(sites, ksi, strict=True)
    ]


def injury_attributes(
    sites: list[Intersection],
    ksi: list[int],
    context_rows: list[dict[str, str]],
    period: Period,
    bbox: BBox,
    index,
    ambiguity_margin_m: float,
    name: str,
    numeric: tuple[str, ...] = (),
    categorical: tuple[str, ...] = (),
    smoothing: bool = False,
    neighbourhood_m: float = 0.0,
    radius_m: float = 0.0,
) -> tuple[list[dict[str, str]], tuple[str, ...], Counter]:
    """Site attributes plus the injury-crash terms for one period.

    Always: `name` = log(1 + other injury crashes at the site), or, with
    `smoothing`, the log of their empirical-Bayes estimate from a
    negative-binomial model on the site attributes (a second level of
    shrinkage, so a site's injury record is pulled toward what similar sites
    record). With `neighbourhood_m` above `radius_m`, also
    `name`_neighbourhood = log(1 + injury crashes between `radius_m` and
    `neighbourhood_m` of the site), so neighbouring streets inform the
    estimate. Returns the attributes, the added column names and the raw
    context counts.
    """
    context = site_counts(context_rows, period, bbox, index, ambiguity_margin_m)
    other = [max(0, context.get(n.id, 0) - k) for n, k in zip(sites, ksi, strict=True)]
    if smoothing and any(other):
        base = Design.build([n.attributes for n in sites], numeric, categorical)
        m = fit_model(base, other)
        values = [
            math.log(max(empirical_bayes(m.mean(r), k, m.alpha), 1e-9))
            for r, k in zip(base.rows, other, strict=True)
        ]
    else:
        values = [math.log1p(k) for k in other]
    attrs = [
        {**n.attributes, name: f"{v:.9f}"} for n, v in zip(sites, values, strict=True)
    ]
    names: tuple[str, ...] = (name,)
    if neighbourhood_m > radius_m > 0:
        wide = IntersectionIndex(sites, LocalPlane(bbox), neighbourhood_m)
        ring: Counter = Counter()
        for crash in screen(context_rows, period, bbox).eligible:
            for d, site_id in wide.within(crash.lat, crash.lon):
                if d > radius_m:
                    ring[site_id] += 1
        column = f"{name}_neighbourhood"
        for a, n in zip(attrs, sites, strict=True):
            a[column] = f"{math.log1p(ring.get(n.id, 0)):.9f}"
        names = (*names, column)
    return attrs, names, context


def analyse(
    rows: list[dict[str, str]],
    intersections: list[Intersection],
    period: Period,
    bbox: BBox,
    radius_m: float,
    ambiguity_margin_m: float,
    alpha: float,
    numeric: tuple[str, ...] = (),
    categorical: tuple[str, ...] = (),
    context_rows: list[dict[str, str]] | None = None,
    injury_covariate: str = "",
    offset: str = "",
    index=None,
    injury_smoothing: bool = False,
    neighbourhood_m: float = 0.0,
) -> Result:
    """Rank sites (intersections by default) for one period and radius.

    `index` replaces the default nearest-point index, for sites such as street
    segments; it must offer `within(lat, lon)`. With `injury_covariate`, the
    model gains a covariate of that name computed from `context_rows` for the
    same period.
    """
    screening = screen(rows, period, bbox)
    if index is None:
        index = IntersectionIndex(intersections, LocalPlane(bbox), radius_m)
    assignments = assign(screening.eligible, index, ambiguity_margin_m)

    excluded = Counter(screening.excluded)
    exclusions = [
        (crash_id, reason)
        for reason, ids in screening.excluded_ids.items()
        for crash_id in ids
    ]
    by_node: dict[str, list] = {}
    for a in assignments:
        if a.intersection_id is None:
            excluded[a.reason] += 1
            exclusions.append((a.crash.id, a.reason))
        else:
            by_node.setdefault(a.intersection_id, []).append(a.crash)

    assigned = sum(len(v) for v in by_node.values())
    m = len(intersections)
    lam = assigned / m
    counts = [len(by_node.get(n.id, ())) for n in intersections]
    p_values = [poisson_upper_tail(k, lam) for k in counts]
    q_values = benjamini_hochberg(p_values)
    fit, p_nb, q_nb = dispersion(counts, alpha)

    context = None
    attributes = [n.attributes for n in intersections]
    if injury_covariate:
        if context_rows is None:
            raise ValueError("injury_covariate needs context rows")
        attributes, added, context = injury_attributes(
            intersections,
            counts,
            context_rows,
            period,
            bbox,
            index,
            ambiguity_margin_m,
            injury_covariate,
            numeric,
            categorical,
            injury_smoothing and offset == "",
            neighbourhood_m if offset == "" else 0.0,
            radius_m,
        )
        numeric = (*numeric, *added)
    design = Design.build(attributes, numeric, categorical, offset)
    model = fit_model(design, counts) if assigned else None
    if model is not None:
        size = 1.0 / model.alpha
        predicted = [
            model.mean(row, design.offset(i)) for i, row in enumerate(design.rows)
        ]
        eb = [
            empirical_bayes(mu, k, model.alpha)
            for mu, k in zip(predicted, counts, strict=True)
        ]
        p_model = [
            nb_upper_tail(k, mu, size) for k, mu in zip(counts, predicted, strict=True)
        ]
    else:
        predicted = eb = [0.0] * m
        p_model = [1.0] * m
    q_model = benjamini_hochberg(p_model)

    rows_out = []
    for i, node in enumerate(intersections):
        crashes = by_node.get(node.id, [])
        rows_out.append(
            (
                node,
                counts[i],
                sum(1 for c in crashes if c.killed > 0),
                sum(c.killed for c in crashes),
                sum(c.seriously_injured for c in crashes),
                len({c.day.year for c in crashes}),
                p_values[i],
                q_values[i],
                p_nb[i],
                q_nb[i],
                predicted[i],
                eb[i],
                p_model[i],
                q_model[i],
                None
                if context is None
                else max(0, context.get(node.id, 0) - counts[i]),
            )
        )
    # Rank every intersection on its empirical-Bayes estimate. Equal estimates
    # share a rank (1, 2, 2, 4) and are listed by intersection id, so the order
    # is stable but carries no meaning within a tie.
    rows_out.sort(key=lambda r: (-r[11], r[0].id))
    ranking = []
    for position, row in enumerate(rows_out):
        node, k, fatal, killed, injured, years, p, q, pn, qn, mu, est, pm, qm, ctx = row
        tied = ranking and abs(ranking[-1].eb_expected - est) <= 1e-12 * max(1.0, est)
        rank = ranking[-1].rank if tied else position + 1
        ranking.append(
            RankedIntersection(
                rank,
                node,
                k,
                fatal,
                killed,
                injured,
                years,
                lam,
                p,
                q,
                q <= alpha,
                pn,
                qn,
                qn <= alpha,
                mu,
                est,
                est - mu,
                pm,
                qm,
                qm <= alpha,
                ctx,
            )
        )

    distances = sorted(
        a.distance_m for a in assignments if a.intersection_id is not None
    )
    return Result(
        period=period,
        radius_m=radius_m,
        ambiguity_margin_m=ambiguity_margin_m,
        alpha=alpha,
        intersection_count=m,
        rows_read=screening.rows_read,
        duplicate_rows_dropped=screening.duplicate_rows_dropped,
        non_ksi_in_period=screening.non_ksi_in_period,
        excluded={reason: excluded.get(reason, 0) for reason in EXCLUSION_REASONS},
        ksi_eligible=len(screening.eligible),
        ksi_assigned=assigned,
        ranking=ranking,
        assignment_distances_m=distances,
        exclusions=sorted(exclusions),
        dispersion=fit,
        model=model,
        design=design,
        site_rows={n.id: i for i, n in enumerate(intersections)},
    )


def top_ids(result: Result, n: int) -> list[str]:
    """Intersections ranked within the top n, including everyone tied at the cut."""
    return [r.intersection.id for r in result.ranking if r.rank <= n]


@dataclass(frozen=True)
class ValidationRow:
    train: Period
    test: Period
    top_n: int
    raw: float
    predicted: float
    eb: float
    random: float
    train_crashes: int
    test_crashes: int
    # Calibration of the estimate's top n: its estimates summed and scaled to
    # the test period's length, against the KSI crashes it had (= eb).
    eb_predicted: float = 0.0


def validate(
    rows: list[dict[str, str]],
    intersections: list[Intersection],
    bbox: BBox,
    radius_m: float,
    ambiguity_margin_m: float,
    numeric: tuple[str, ...],
    categorical: tuple[str, ...],
    splits: tuple[tuple[Period, Period], ...],
    top_ns: tuple[int, ...],
    context_rows: list[dict[str, str]] | None = None,
    injury_covariate: str = "",
    offset: str = "",
    index=None,
    injury_smoothing: bool = False,
    neighbourhood_m: float = 0.0,
) -> list[ValidationRow]:
    """Fit on a training period; score each ranking on a later or earlier period.

    For the top n intersections by each score, report the KSI crashes they had
    in the test period: raw training count, model prediction alone, and the
    empirical-Bayes estimate, against the expectation for n random
    intersections. Ties in a score are averaged at the cut. A split whose
    training period has no KSI crashes produces no rows.
    """
    if index is None:
        index = IntersectionIndex(intersections, LocalPlane(bbox), radius_m)

    def counts_for(period: Period) -> list[int]:
        tally = site_counts(rows, period, bbox, index, ambiguity_margin_m)
        return [tally.get(n.id, 0) for n in intersections]

    out = []
    for train_period, test_period in splits:
        train, test = counts_for(train_period), counts_for(test_period)
        if not any(train):
            continue  # nothing to learn from; the split yields no rows
        attributes = [n.attributes for n in intersections]
        covariates = numeric
        if injury_covariate:
            attributes, added, _ = injury_attributes(
                intersections,
                train,
                context_rows or [],
                train_period,
                bbox,
                index,
                ambiguity_margin_m,
                injury_covariate,
                numeric,
                categorical,
                injury_smoothing and offset == "",
                neighbourhood_m if offset == "" else 0.0,
                radius_m,
            )
            covariates = (*numeric, *added)
        design = Design.build(attributes, covariates, categorical, offset)
        model = fit_model(design, train)
        mu = [model.mean(r, design.offset(i)) for i, r in enumerate(design.rows)]
        eb = [
            empirical_bayes(m, k, model.alpha) for m, k in zip(mu, train, strict=True)
        ]
        mean_test = sum(test) / len(test)
        scale = _days(test_period) / _days(train_period)
        scaled = [e * scale for e in eb]
        for n in top_ns:
            if n > len(intersections):
                continue
            out.append(
                ValidationRow(
                    train_period,
                    test_period,
                    n,
                    capture([float(k) for k in train], test, n),
                    capture(mu, test, n),
                    capture(eb, test, n),
                    n * mean_test,
                    sum(train),
                    sum(test),
                    capture(eb, scaled, n),
                )
            )
    return out


def _days(period: Period) -> int:
    return (period.end - period.start).days + 1


def calibration_factors(
    rows: list[ValidationRow], splits: tuple[tuple[Period, Period], ...]
) -> list[tuple[int, int, float]]:
    """Observed / predicted for rank bands, pooled over the given splits.

    Bands run between consecutive top-n cut-offs: (0, n1], (n1, n2], ...
    Returns (first rank, last rank, factor) for bands with a prediction.
    """
    chosen = [r for r in rows if (r.train, r.test) in set(splits)]
    cuts = sorted({r.top_n for r in chosen})
    observed = {n: sum(r.eb for r in chosen if r.top_n == n) for n in cuts}
    predicted = {n: sum(r.eb_predicted for r in chosen if r.top_n == n) for n in cuts}
    out = []
    previous = 0
    for n in cuts:
        obs = observed[n] - observed.get(previous, 0.0)
        pred = predicted[n] - predicted.get(previous, 0.0)
        if pred > 0:
            out.append((previous + 1, n, obs / pred))
        previous = n
    return out


@dataclass(frozen=True)
class RankUncertainty:
    """How settled the ranking is, from posterior draws of each rate.

    For the negative-binomial model, an intersection's rate given its count
    has a gamma posterior with shape r + count and rate r / predicted + 1
    (r = 1 / alpha); its mean is the empirical-Bayes estimate. Each draw
    samples every pooled intersection's rate and ranks them. Unless
    `coefficients` is set, the model's coefficients and dispersion are treated
    as known, so the spread is a lower bound.
    """

    top_n: int
    pool: int
    draws: int
    seed: int
    p_top: dict[str, float]  # intersection id -> share of draws in the top N
    rank_interval: dict[str, tuple[int, int | None]]  # 5th, 95th percentile rank
    coefficients: bool = False  # coefficient uncertainty included


def rank_uncertainty(
    result: Result,
    top_n: int,
    pool: int,
    draws: int,
    seed: int,
    coefficients: bool = False,
) -> RankUncertainty | None:
    """Simulate ranks for the `pool` highest-ranked intersections.

    Intersections outside the pool are not simulated; a rank beyond the pool
    is reported as None ("worse than pool"). Results are reproducible for a
    given seed. With `coefficients`, each draw first samples the model's
    coefficients and its dispersion alpha (log scale) from their normal
    approximations and recomputes every prediction, so the spread also
    reflects uncertainty in the model.
    """
    if result.model is None or draws == 0:
        return None
    size = 1.0 / result.model.alpha
    pooled = result.ranking[: min(pool, len(result.ranking))]
    params = [
        (r.intersection.id, size + r.ksi_crashes, size / r.predicted + 1.0)
        for r in pooled
    ]
    n = len(params)
    rng = random.Random(seed)
    in_top = Counter()
    ranks: dict[str, list[int]] = {pid: [] for pid, _, _ in params}
    design = result.design
    use_coefficients = coefficients and design is not None and result.site_rows
    if use_coefficients:
        rows = [
            (
                design.rows[result.site_rows[r.intersection.id]],
                design.offset(result.site_rows[r.intersection.id]),
                r.ksi_crashes,
            )
            for r in pooled
        ]
    for _ in range(draws):
        if use_coefficients:
            beta = result.model.draw_beta(rng)
            # Dispersion drawn on the log scale from its normal approximation.
            draw_size = 1.0 / (
                result.model.alpha * math.exp(rng.gauss(0.0, result.model.log_alpha_se))
            )
            params = [
                (pid, draw_size + k, draw_size / _mean(beta, row, off) + 1.0)
                for (pid, _, _), (row, off, k) in zip(params, rows, strict=True)
            ]
        sample = sorted(
            ((rng.gammavariate(shape, 1.0 / rate), pid) for pid, shape, rate in params),
            reverse=True,
        )
        for position, (_, pid) in enumerate(sample, start=1):
            ranks[pid].append(position)
            if position <= top_n:
                in_top[pid] += 1
    interval = {}
    for pid, values in ranks.items():
        values.sort()
        lo = values[int(0.05 * (draws - 1))]
        hi = values[int(0.95 * (draws - 1))]
        # The last pooled position stands for "at or beyond the pool".
        interval[pid] = (lo, hi if hi < n or n == len(result.ranking) else None)
    return RankUncertainty(
        top_n=top_n,
        pool=n,
        draws=draws,
        seed=seed,
        p_top={pid: in_top[pid] / draws for pid, _, _ in params},
        rank_interval=interval,
        coefficients=bool(use_coefficients),
    )
