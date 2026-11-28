# Where do severe crashes recur? Ranking intersections in three US cities against simple and standard baselines

*Methods note, draft for review. Blindspot 0.5.0, November 2026. Not peer
reviewed.*

## Summary

Cities rank intersections to decide where to spend road-safety money. We
built an open, reproducible ranking of intersections by police-reported
crashes in which someone was killed or seriously injured (KSI), using an
empirical-Bayes negative-binomial model with road attributes and the
intersection's other injury crashes, and evaluated it with a rolling backtest
fixed in advance: New York City as the development city, San Francisco and
Chicago held out, 34 test years in all. Ranked by the model, the top 200
intersections captured 37–193% more of the following year's KSI or fatal
crashes than ranking by KSI count, and 35–136% more than the Highway Safety
Manual's excess-expected-crashes measure. It did **not** capture more than
ranking by the count of injury crashes of any severity, which matched it in
NYC and Chicago, tied it over 19 years in San Francisco and beat it for NYC
fatal crashes. The share of injury crashes that are severe varied little
between intersections once road attributes were known, and no intersection
was unusually severe in any city. The top 50 intersections had 18–30% fewer
KSI crashes than estimated in every city. NYC's 2015 Vision Zero priority list and
the model captured the same number of fatal crashes in 2016–2019; today's
model ranking captures nearly twice the KSI crashes of the 2015 list.
Street-improvement projects completed in NYC in 2016–2022 showed no large
change in injury crashes of any severity at treated intersections.

## 1. Data

| city | KSI definition | years | intersections | injury crashes |
|---|---|---|---|---|
| New York City | NYC DOT SIRTA: fatal or NYS DMV "A" injury; locations completed from NYPD records by a validated date–time–street match | 2022 to mid-2026; fatal crashes (NYPD) from mid-2012 | 47,765 from the NYC Street Centerline | NYPD, all severities |
| Chicago | fatal or incapacitating injury (KABCO A) | 2022 to mid-2026 | 23,749 from the 2014 street centerline | same table |
| San Francisco | "Fatal" or "Injury (Severe)" | 2005 to mid-2026 | 7,023 from the DPW street network | same table |

Intersections are nodes where three or more vehicular street segments meet,
merged within 15 m. A crash is assigned to the nearest intersection within
30 m unless a second is within 5 m more (ambiguous, excluded). Every source
was downloaded from the cities' open-data portals; every input and output is
hashed ([RESULTS.md](RESULTS.md)).

## 2. Model

For intersection i, KSI crashes k_i over the period are modelled as negative
binomial with mean μ_i and dispersion α:

    log μ_i = β · x_i,   Var(k_i) = μ_i + α μ_i²

x_i holds road attributes (legs, lanes, width, speed limit, one-way, truck
route, bike facility, highway, borough in NYC; street class in Chicago and San
Francisco), log(1 + other injury crashes at i), shrunk toward similar
intersections by a first-level negative-binomial model, and log(1 + injury
crashes 30–150 m away). Coefficients are fitted by Fisher scoring and α by
maximum likelihood. The estimate is the posterior mean under the gamma
mixing distribution, (1 − w_i) k_i + w_i μ_i with w_i = 1/(1 + αμ_i) (Hauer;
the Highway Safety Manual's network screening). Uncertainty in the ranking
comes from 1,000 draws of β (normal approximation), log α and each rate
(gamma posterior). An intersection is unusual if P(K ≥ k_i | μ_i, α) is
significant after Benjamini–Hochberg at 5%.

A second model asks where injury crashes are unusually severe: KSI crashes
among n_i injury crashes as beta-binomial with a logistic mean on the
attributes.

The implementation uses only the Python standard library; the two main
regressions agree with statsmodels to 2 × 10⁻⁵ in the coefficients.

## 3. Evaluation design

The protocol ([PROTOCOL.md](PROTOCOL.md)) was written before any San
Francisco result was computed. For each test year, every ranking uses only
the two years before it. Rankings: raw KSI count; raw injury-crash count; the
model alone; the empirical-Bayes estimate; Highway Safety Manual excess
expected crashes (estimate minus prediction); random. A two-part estimate was
added after the first results and is reported separately (PROTOCOL.md,
changes 1–3). Primary metric: test-year KSI crashes at
the top 200, summed over years. A ranking is called better than another only
if it wins in at least two thirds of a city's test years.

## 4. Results

**Backtest (top 200, test-year crashes, summed).**

| backtest | estimate | injury count | KSI count | HSM excess |
|---|---|---|---|---|
| NYC KSI, 2024–2025 | 227 | 220 | 133 | 159 |
| NYC fatal, 2015–2025 | 99 | 113 | 34 | 42 |
| San Francisco KSI, 2007–2025 | 869 | 867 | 493 | 621 |
| Chicago KSI, 2024–2025 | 257 | 259 | 188 | 190 |

The estimate beat the KSI count and HSM excess in 33 and 32 of 34 test years.
It beat the injury-crash count in 15 of 34 (11 of 19 in San Francisco).

**Calibration.** Observed ÷ estimated for ranks 1–50 was 0.70 (NYC), 0.82
(Chicago) and 0.76 (San Francisco), and about 0.9–1.0 for ranks 51–1,000. The
over-estimate at the top appears forwards and backwards in time; a
nonparametric mixing distribution, a cross-year model and credibility
weighting did not remove it.

**Severity.** The beta-binomial precision was 209–272 (between-intersection
standard deviation of the KSI share about 2 percentage points around
7.6–10.5%). No intersection was unusually severe; the top 50 by severity
excess had 0.95–1.37 times the expected KSI crashes in the other period.

**Official list.** NYC's 303 mapped priority intersections had 44 fatal
crashes in 2016–2019, against 42 for the model trained on 2013–2014 fatal
crashes and 49 for the injury-crash count; in 2024–2025 they had 168 KSI
crashes, against 322 for the model trained on 2022–2023.

**Street projects.** Empirical-Bayes before/after (three years each side,
untreated-intersection trend factors): intersection projects +0.0% (95%
interval −5.4% to +5.4%, 472 intersections), corridor projects −1.8% (−3.7%
to +0.2%, 6,149), against placebo runs of +0.1% to +2.6%. Fatal crashes were
too few to evaluate.

## 5. Discussion

The useful information about where severe crashes will recur is, at this
scale and horizon, mostly in where injury crashes of any severity happen. A
city that ranks by KSI count, or by the Highway Safety Manual's excess
measure, would do much better by ranking by injury crashes; a model adds
calibrated numbers, uncertainty, tests and decompositions, but not a better
order. This is consistent with severity being largely a property of the
crash type and setting rather than of the specific intersection.

The persistent over-estimate at the top suggests that the extreme tail of
intersection risk is less persistent than a stationary gamma mixture implies.
The NYC street-project result concerns injury crashes of all severities and
treats corridor intersections uniformly; it does not test effects on KSI
crashes, which many projects target.

**Limitations.** Police-reported crashes only; no exposure measure (measured
traffic volume, where available for 939 NYC intersections, added nothing once
injury crashes were known); three cities and short KSI histories in two;
road-user labels approximate; treatment dates are completion dates; the
two-part model was added after held-out results were seen and is reported as
such; no external review yet ([REVIEW.md](REVIEW.md)).

## 6. Reproducibility

Code: MIT licence, standard library only, 151 tests. Every number here comes
from commands listed in [REVIEW.md](REVIEW.md); inputs are open data with
SHA-256 recorded in [RESULTS.md](RESULTS.md); outputs are byte-identical
across runs.

## References

- AASHTO (2010). *Highway Safety Manual*, Part B: Roadway Safety Management
  (network screening, excess expected average crash frequency with
  empirical-Bayes adjustment).
- Hauer, E. (1997). *Observational Before–After Studies in Road Safety*.
  Pergamon.
- Hauer, E., Harwood, D. W., Council, F. M., Griffith, M. S. (2002).
  Estimating safety by the empirical Bayes method: a tutorial.
  *Transportation Research Record* 1784.
- Benjamini, Y., Hochberg, Y. (1995). Controlling the false discovery rate.
  *Journal of the Royal Statistical Society B* 57.
- Kiefer, J., Wolfowitz, J. (1956). Consistency of the maximum likelihood
  estimator in the presence of infinitely many incidental parameters.
  *Annals of Mathematical Statistics* 27.
