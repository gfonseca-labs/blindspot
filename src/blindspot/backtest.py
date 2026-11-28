"""Rolling backtest: train on the years before each test year, score the next.

For each test year Y, every ranking below is built from years Y - train_years
to Y - 1 only, and scored by the KSI crashes its top N sites had in Y (ties at
the cut averaged; see `model.capture`):

- `raw_ksi`: the KSI count;
- `raw_injury`: the count of injury crashes of any severity (crash-frequency
  screening);
- `model`: the model's prediction alone;
- `eb_single`: the empirical-Bayes estimate with a single, unsmoothed
  injury term;
- `eb`: the empirical-Bayes estimate with the configured injury terms;
- `hsm_excess`: Highway Safety Manual excess expected crashes (estimate minus
  prediction), the configured model;
- `two_part`: expected injury crashes (empirical Bayes on a negative-binomial
  model of injury crashes) times the expected KSI share of an injury crash
  (logistic model on the attributes): frequency and severity modelled
  separately;
- `random`: the expectation for N sites chosen at random.

Calibration rows compare the configured estimate, scaled to one year, with
the test year's KSI crashes, by rank band.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from .analysis import injury_attributes, site_counts
from .config import BBox, Period
from .model import Design, capture, empirical_bayes
from .model import fit as fit_model

METHODS = (
    "raw_ksi",
    "raw_injury",
    "model",
    "eb_single",
    "eb",
    "hsm_excess",
    "two_part",
    "random",
)
BANDS = ((1, 50), (51, 100), (101, 200), (201, 500), (501, 1000))


@dataclass(frozen=True)
class Score:
    test_year: int
    method: str
    top_n: int
    captured: float
    test_total: int


@dataclass(frozen=True)
class Calibration:
    method: str
    test_year: int
    first_rank: int
    last_rank: int
    observed: int
    estimated: float


def year(y: int) -> Period:
    return Period(date(y, 1, 1), date(y, 12, 31))


def _eb(
    sites,
    train,
    context_rows,
    period,
    bbox,
    index,
    margin,
    numeric,
    categorical,
    covariate,
    smoothing,
    neighbourhood_m,
    radius_m,
):
    attributes, names = [n.attributes for n in sites], ()
    if covariate:
        attributes, names, _ = injury_attributes(
            sites,
            train,
            context_rows,
            period,
            bbox,
            index,
            margin,
            covariate,
            numeric,
            categorical,
            smoothing,
            neighbourhood_m,
            radius_m,
        )
    design = Design.build(attributes, (*numeric, *names), categorical)
    m = fit_model(design, train)
    mu = [m.mean(r) for r in design.rows]
    eb = [empirical_bayes(a, k, m.alpha) for a, k in zip(mu, train, strict=True)]
    return mu, eb


def two_part(sites, ksi, injury, numeric, categorical) -> list[float]:
    """Expected KSI crashes = EB injury-crash frequency x expected KSI share."""
    from .severity import fit_share

    design = Design.build([n.attributes for n in sites], numeric, categorical)
    freq = fit_model(design, injury)
    eb_injury = [
        empirical_bayes(freq.mean(r), k, freq.alpha)
        for r, k in zip(design.rows, injury, strict=True)
    ]
    n = [max(i, k) for i, k in zip(injury, ksi, strict=True)]
    share = fit_share(design, ksi, n)
    return [e * share.share(r) for e, r in zip(eb_injury, design.rows, strict=True)]


def run(
    rows: list[dict[str, str]],
    sites,
    context_rows: list[dict[str, str]] | None,
    bbox: BBox,
    index,
    radius_m: float,
    ambiguity_margin_m: float,
    numeric: tuple[str, ...],
    categorical: tuple[str, ...],
    covariate: str,
    smoothing: bool,
    neighbourhood_m: float,
    test_years: tuple[int, ...],
    train_years: int,
    top_ns: tuple[int, ...],
) -> tuple[list[Score], list[Calibration]]:
    def counts(data, period):
        tally = site_counts(data, period, bbox, index, ambiguity_margin_m)
        return [tally.get(n.id, 0) for n in sites]

    scores, calibration = [], []
    usable = [n for n in top_ns if n <= len(sites)]
    for y in test_years:
        train_period = Period(date(y - train_years, 1, 1), date(y - 1, 12, 31))
        train, test = counts(rows, train_period), counts(rows, year(y))
        if not any(train):
            continue
        injury = counts(context_rows, train_period) if context_rows else train
        common = (
            sites,
            train,
            context_rows or [],
            train_period,
            bbox,
            index,
            ambiguity_margin_m,
            numeric,
            categorical,
        )
        mu, eb = _eb(
            *common,
            covariate if context_rows else "",
            smoothing,
            neighbourhood_m,
            radius_m,
        )
        _, eb_single = _eb(
            *common, covariate if context_rows else "", False, 0.0, radius_m
        )
        rankings = {
            "raw_ksi": [float(k) for k in train],
            "raw_injury": [float(k) for k in injury],
            "model": mu,
            "eb_single": eb_single,
            "eb": eb,
            "hsm_excess": [e - m for e, m in zip(eb, mu, strict=True)],
            "two_part": two_part(sites, train, injury, numeric, categorical)
            if context_rows
            else eb,
        }
        mean_test = sum(test) / len(test)
        for n in usable:
            for method in METHODS:
                value = (
                    n * mean_test
                    if method == "random"
                    else capture(rankings[method], test, n)
                )
                scores.append(Score(y, method, n, value, sum(test)))
        for method in ("eb", "two_part"):
            values = rankings[method]
            order = sorted(range(len(values)), key=lambda i: -values[i])
            for first, last in BANDS:
                if last > len(order):
                    break
                chosen = order[first - 1 : last]
                calibration.append(
                    Calibration(
                        method,
                        y,
                        first,
                        last,
                        sum(test[i] for i in chosen),
                        sum(values[i] for i in chosen) / train_years,
                    )
                )
    return scores, calibration


COMPARED = ("raw_ksi", "raw_injury", "eb_single", "hsm_excess")
SUMMARY_COLUMNS = (
    "method",
    "top_n",
    "test_years",
    "total_captured",
    *(f"years_beating_{m}" for m in COMPARED),
)


def summary(scores: list[Score], primary_n: int) -> list[tuple]:
    """Per method: total captured at `primary_n` over all test years, and in
    how many test years it captured more than each reference ranking."""
    years = sorted({s.test_year for s in scores})
    at = {(s.test_year, s.method): s.captured for s in scores if s.top_n == primary_n}
    rows = []
    for method in METHODS:
        if not any((y, method) in at for y in years):
            continue
        rows.append(
            (
                method,
                primary_n,
                len(years),
                f"{sum(at.get((y, method), 0.0) for y in years):.1f}",
                *(
                    sum(at.get((y, method), 0.0) > at.get((y, o), 0.0) for y in years)
                    for o in COMPARED
                ),
            )
        )
    return rows
