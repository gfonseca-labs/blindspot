# Evaluation protocol

Written on 11 November 2026, before any San Francisco result was computed and
before any of the methods it evaluates (the two-level injury terms and the
other methods listed below) was tried. Changes made afterwards are listed at
the end with their reasons.

## Roles of the cities

- **New York City is the development city.** New methods may be designed,
  compared and tuned on NYC data.
- **San Francisco and Chicago are held out.** No setting is tuned on them. A
  method change is run on them once, with the settings chosen on NYC, and the
  result is reported whatever it is. (Chicago results for the estimate with a
  single injury term had been seen; none of the methods evaluated here
  existed then.)

## Fixed settings for held-out cities

- Assignment radius 30 m, ambiguity margin 5 m, false-discovery level 0.05,
  top 20, intersection consolidation 15 m: the NYC values.
- Model terms: the attributes each city's street network provides, plus the
  injury-crash covariate. No term is added or removed after seeing results.
- Rank simulations: 1,000 draws, pool 2,000, seed 1.

## Primary evaluation: rolling backtest

For every year Y with KSI data for Y and the two years before it:

- **train** on years Y−2 and Y−1, **test** on year Y.
- Score each ranking by the KSI crashes its top N intersections had in the
  test year, N in {50, 100, 200, 500, 1000} (capped at a tenth of the
  intersections for small cities), ties at the cut averaged.

Years: NYC KSI 2024–2025 (SIRTA starts in 2022); NYC fatal crashes (NYPD,
outcome "anyone killed") 2015–2025; Chicago KSI 2024–2025 with the 2022–2026
file (a longer Chicago history is optional); San Francisco KSI 2007–2025.

Rankings compared, all from the training years only:

1. raw KSI count;
2. raw injury-crash count (crash-frequency screening);
3. the model's prediction alone;
4. the empirical-Bayes estimate with a single, unsmoothed injury term;
5. Highway Safety Manual excess expected crashes (estimate minus prediction);
6. each new method;
7. random (expectation).

For NYC, the official lists are also scored: the Vision Zero priority
intersections (304, from the 2015 borough pedestrian safety action plans),
against the same number of intersections ranked by each method, using only
data available before the list was made where the data allow (NYPD 2012–2014,
outcome fatal crashes, tested 2016–2019) and on 2024–2025 KSI crashes.

**Primary metric:** test-year KSI crashes captured at the top 200, summed over
all backtest years of a city. Others are reported but secondary.

## Calibration

For each backtest year and rank band (1–50, 51–100, 101–200, 201–500,
501–1,000): observed test-year KSI crashes divided by the estimate scaled to
one year. **Target for a calibrated method:** pooled ratio between 0.9 and
1.1 for ranks 1–50 and 51–100, without an empirical correction factor.

## Decision rules, fixed in advance

- A new method replaces the single-term estimate as the default only if, on
  NYC, its primary metric is at least as high as the single-term estimate's
  and its ranks 1–50 calibration is closer to 1. It is then reported on the held-out cities
  without change.
- A method is described as "better than X" for a city only if its primary
  metric beats X's in at least two thirds of that city's backtest years.
- A flag (unusual count) is reported as a finding only if it survives the
  location audit (see the flag audit) and the 50 m catchment check.

## What is not pre-registered

- The severity model and the before/after evaluation are new analyses with no
  earlier result to beat. They were not pre-registered: their results were
  computed before their write-up in METHODS.md. Each was run once, with the
  method as first written, and is reported as computed.
- Seattle was planned as a held-out city; its collision service was not
  running on 2026-11-11 and it is not included.

## Changes after the protocol was written

1. **Two-part estimate added (11 November 2026).** After the NYC, San
   Francisco and Chicago backtests showed the empirical-Bayes estimate only
   tying a plain injury-crash count, and the severity model showed the KSI
   share of injury crashes varies little between intersections, a two-part
   ranking was added: expected injury crashes (empirical Bayes) times the
   expected KSI share (logistic model on attributes). The idea was therefore
   prompted partly by held-out results. Nothing was tuned on San Francisco or
   Chicago: the method has no settings beyond the NYC model terms, it was
   judged on NYC first by the decision rule above, and it is reported on the
   held-out cities once, whatever the result.
2. **Calibration reported for both estimates** in the backtest, so the
   decision rule can be applied to the two-part estimate.
3. **Deviation from the decision rule (11 November 2026).** The two-part
   estimate met the NYC adoption rule (246 against 227 KSI crashes at the top
   200; ranks 1–50 calibration 0.69 against 0.68) but captured fewer crashes
   than the empirical-Bayes estimate on both held-out cities (San Francisco
   853 against 869, Chicago 250 against 257). On NYC fatal crashes it
   captured more (105 against 99), though both lost to injury counting (113).
   Because the held-out evidence contradicts the NYC result, the default
   stays the empirical-Bayes estimate. This departs from the rule as written.
