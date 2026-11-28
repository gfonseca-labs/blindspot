# Methods

## Quantities

| name | definition |
|---|---|
| KSI crash | a crash event with `persons_killed ≥ 1` or `persons_seriously_injured ≥ 1` |
| non-KSI crash | a valid in-period crash with both counts zero; counted, never ranked |
| `ksi_crashes` | KSI crash events assigned to the intersection in the period |
| `fatal_crashes` | assigned KSI crashes with at least one person killed |
| `persons_killed`, `persons_seriously_injured` | people, summed over assigned crashes |
| `years_with_ksi` | distinct calendar years among assigned crashes |
| `predicted` | KSI crashes the model expects for an intersection with these attributes |
| `eb_expected` | empirical-Bayes estimate combining `predicted` and `ksi_crashes`. **This is the ranked quantity.** |
| `eb_excess` | `eb_expected − predicted`: how far the estimate sits above (or below) comparable intersections |
| `p_model`, `q_model` | P(X ≥ k) under the model's negative binomial for this intersection; Benjamini-Hochberg adjusted over all intersections |
| `exceeds_model_baseline` | `q_model ≤ alpha`. **This is the only flag used to call a count unusual.** |
| `p_top_n` | share of posterior draws in which the intersection ranks in the top N (see Ranking uncertainty) |
| `rank_p05`, `rank_p95` | 5th and 95th percentile of its rank across those draws; `>P` means beyond the simulated pool of P intersections |
| `expected_uniform`, `p_uniform`, `q_uniform`, `exceeds_uniform_baseline` | the same test against one shared Poisson rate; for comparison |
| `p_nb`, `q_nb`, `exceeds_nb_baseline` | the same test against one negative binomial without attributes; for comparison |

Crash events and people are different units. A crash that injured three people
counts once in `ksi_crashes` and three times in `persons_seriously_injured`.
Counts, predictions and estimates are all in crash events, so one
multi-casualty crash cannot outweigh three separate crashes.

## Record screening

Each collision row receives the first applicable outcome, in this order:

1. `missing_id`: blank `crash_id`.
2. Duplicate IDs: identical rows are kept once; rows sharing an ID but
   differing in any field are all excluded as `conflicting_duplicate`.
3. `invalid_date`: not a real `YYYY-MM-DD` date.
4. `out_of_period`: outside the inclusive study period.
5. `invalid_severity`: either count blank, negative or not an integer.
6. Non-KSI: both counts zero. Counted and set aside; location is not checked.
7. `missing_coordinates`: blank, or `0,0`.
8. `invalid_coordinates`: non-numeric or outside valid latitude/longitude.
9. `outside_study_area`: outside the configured bounding box.

Every input row ends up in exactly one of: excluded (with a reason), dropped
duplicate, non-KSI, or assigned. A test checks this accounting.

Intersection rows are not screened leniently. An empty or duplicate ID,
invalid coordinates or a point outside the bounding box stops the run.

## Recovering NYC crash locations

SIRTA rows without coordinates are matched to NYPD crash records:

1. Candidates are NYPD crashes with the same date and the same HH:MM time.
2. Street names from both sides (on street, cross street and the street part of
   an address) are normalized: upper case, punctuation and ordinal suffixes
   removed, common words abbreviated (STREET → ST, EAST → E, and so on).
3. A candidate passes if the two sets of names share at least one street.
4. A match is used only when exactly one candidate passes, no other SIRTA row
   claims the same NYPD record, and the record has coordinates. Every other
   case stays without a location, with its reason recorded.

The validation is described in [DATA.md](DATA.md).

## NYC intersections

`blindspot intersections-nyc` derives intersection points from NYC Street
Centerline (CSCL) segments, which carry no node IDs:

1. Keep constructed segments (`status` 2) of vehicular types: Street, Highway,
   Bridge, Tunnel and Ramp. Paths, boardwalks, step streets, driveways,
   alleys, non-physical segments, U-turn connectors and ferry routes are
   dropped. U-turn connectors would otherwise create false junctions in the
   medians of divided roads.
2. A node is a segment end identified by its coordinate (rounded to 1e-7
   degrees) and the segment's grade level at that end. Streets that cross on
   different levels therefore never share a node.
3. A node is an intersection when at least three segment ends meet there and at
   least one segment is a Street. Two ends are a bend or a change of name;
   nodes touching only highways, ramps, bridges or tunnels are merges.
4. Intersection nodes within 15 m of each other are merged by single linkage
   and placed at their centroid, so a cross street meeting both carriageways of
   a divided road is one intersection. Clusters wider than twice that distance
   are kept and counted, because single linkage can chain neighbours.

The label lists the street names of all segments at the merged nodes.

On the 2026-11-09 snapshot, 36 merged clusters are wider than 30 m. 35 are a
cross street meeting a boulevard with separate service roads (Queens,
Linden and Woodhaven Boulevards account for 25) or a complex junction such as
Union Turnpike and Woodhaven Boulevard; each is physically one intersection.
One (61 St, 63 St and Queens Boulevard) appears to join two adjacent cross
streets.

Each intersection also gets attributes describing its approaches, taken from
the centerline segments that meet there. They are the model's covariates:

| attribute | definition |
|---|---|
| `legs` | segment ends meeting the intersection, not counting connectors wholly inside it; 3 to 6 |
| `max_lanes`, `sum_lanes` | widest and total travel lanes of the approaches (capped at 6 and 20) |
| `log_width` | natural log of the widest approach in feet, clipped to 10–120 |
| `max_speed` | highest posted speed limit in mph; 25 (the city default) when none is recorded |
| `oneway` | number of one-way approach segments |
| `truck_route`, `bike_lane`, `highway` | 1 if any approach is a designated truck route, has a bike facility, or is a highway, bridge, tunnel or ramp |
| `borough` | the most common borough among the approaches |

## Assignment

Coordinates are projected onto a local equirectangular plane centred on the
bounding box. Over a city-sized area its distance error is well under 0.5 m at
the distances used here, which is far below the geocoding error of police crash
locations. A test compares it with great-circle distance.

For each KSI crash:

- No intersection within `radius_m`: excluded as
  `no_intersection_within_radius`. Mid-block crashes are expected here.
- Two or more within the radius, and the second-nearest is less than
  `ambiguity_margin_m` farther than the nearest: excluded as
  `ambiguous_intersection`. Splitting or guessing would hide the ambiguity.
- Otherwise: assigned to the nearest.

The radius is inclusive. Results depend on both parameters, so the radius is a
sensitivity dimension.

## Model of expected crashes

A raw count compares every intersection with every other. A six-lane truck
route and a quiet residential corner should not share a baseline. Blindspot
therefore fits a negative-binomial regression to the per-intersection counts
for the study period, zeros included:

    ksi_crashes ~ NegBin(mean μ, dispersion α),   log μ = β · attributes

The variance is μ + αμ², so intersections that look alike can still differ in
their underlying rate. Coefficients are fitted by Fisher scoring and α by
maximizing the likelihood, alternating until both settle. Standard errors come
from the inverse Fisher information. The implementation uses only the Python
standard library and was checked against an independent statistics package on
the NYC data (see [VALIDATION.md](VALIDATION.md)). `model.csv` lists each
coefficient, its standard error and its rate ratio (e to the coefficient).

Attributes are configured in the `[model]` section: `numeric` columns are used
as they are; `categorical` columns become indicator variables with the
alphabetically first value as the reference. Without a `[model]` section the
model has an intercept only, which is the single negative binomial of the
overdispersion check below.

**Injury-crash covariate.** With `injury_covariate` in `[model]` and
`inputs.context` pointing to every police-reported crash with anyone injured,
the model gains one more term: log(1 + other injury crashes at the
intersection in the fitting period). Injury crashes are assigned with the same
radius and margin as KSI crashes. The KSI crashes counted at the intersection
are subtracted (floored at zero), so the covariate does not contain the
outcome it predicts; in validation it is computed from the training period
only. Injury crashes are about 20 times as frequent as KSI crashes, so they
locate where severe crashes recur far more precisely than the rare KSI counts
alone, and they absorb much of what traffic volume would explain (see the
volume study in [RESULTS.md](RESULTS.md)).

The covariate depends on where each dataset puts a crash. Where SIRTA places
KSI crashes at an intersection and NYPD geocodes the other injury crashes a
little way off, the covariate is near zero and the model expects almost no
KSI crashes there. The outlier test is therefore also run, as a robustness
check, with injury crashes counted within 50 m (`scripts/catchment_check.py`).

**Exposure offset.** For street segments, `offset` names a column of log
length in km that enters the linear predictor with coefficient 1, so the model
describes KSI crashes per km.

**What the coefficients mean.** They are associations between road design and
recorded KSI crashes. They are not effects of design. The attributes stand in
for traffic exposure, which is not measured: a bike lane or truck route marks
a busy corridor as much as anything about the lane or the trucks.

## Empirical-Bayes estimate

Each intersection's estimate combines what the model expects for intersections
like it with what was recorded there:

    w = 1 / (1 + α μ),   eb_expected = w μ + (1 − w) ksi_crashes

Where the model is confident (small α μ) the estimate stays close to the
prediction; where intersections of this kind vary a lot, the recorded count
carries more weight. This is the estimator used for network screening in the
Highway Safety Manual. It reduces regression to the mean: an intersection with
a high count partly because of chance is pulled back toward what similar
intersections experience.

`eb_excess` is the estimate minus the prediction. A positive value means the
intersection's record sits above that of comparable intersections; it is not a
test result.

## Is a count unusual?

A count is flagged when it is improbable under the model's own negative
binomial for that intersection: `p_model = P(X ≥ ksi_crashes)` with mean μ and
dispersion α, adjusted with Benjamini-Hochberg across all intersections, and
flagged when `q_model ≤ alpha`. A flag would mean: more KSI crashes than
intersections with the same attributes plausibly produce, even allowing for
their variation.

Two simpler tests are reported for comparison only:

- **Uniform Poisson.** Every intersection shares one rate. It ignores the
  variation between intersections and flags far too many counts when counts
  are overdispersed.
- **Negative binomial without attributes** (the overdispersion check). One
  mean, with rates allowed to vary. `dispersion.csv` lists observed
  intersections per count against the Poisson and negative-binomial
  expectations, and `evidence.json` reports both fits.

Because the model is fitted to the same counts it tests, including the highest
ones, the test is conservative.

## Out-of-sample validation

The `[validation]` section names pairs of non-overlapping periods. For each
pair, Blindspot assigns crashes in both periods with the primary radius, fits
the model on the training period only, and scores three rankings by the KSI
crashes their top N intersections had in the test period:

- the raw training count;
- the model's prediction alone;
- the empirical-Bayes estimate.

The expectation for N randomly chosen intersections is reported alongside. When
a score has ties at the cut (raw counts have many), the tied intersections'
test counts are averaged, so no ranking is credited with a lucky order. A pair
whose training period has no KSI crashes produces no rows. Results are written
to `validation.csv`.

This is the check that the estimate does what it claims: if it did not rank
future KSI crashes better than the raw count, there would be no reason to
prefer it.

The NYC configuration uses three splits: each two-year half against the other,
and all of 2022–2025 against January–June 2026. The last is the only test
forward in time; its test period is short, and its records may still be
incomplete when downloaded.

## Calibration

Validation also compares the estimate's numbers with what happened. For each
split and top N, the estimates of the top-N intersections are summed, scaled
by the ratio of test to training days, and compared with the KSI crashes they
had in the test period (`eb_estimate_scaled_to_test` and
`observed_to_estimate` in `validation.csv`).

Splits listed in `calibrate` (NYC: the two two-year splits) give pooled
observed-to-estimated ratios for rank bands between consecutive top-N
cut-offs (`calibration.csv`). `ranking.csv` reports `calibrated_estimate`, the
estimate multiplied by its band's ratio, for intersections within the largest
cut-off. Use `eb_expected` to order intersections and `calibrated_estimate`
for how many KSI crashes to expect. The ratios are measured, not modelled: a
ratio below 1 at the top means the top intersections' estimates were too high
in the other period, which is what selecting the highest estimates does when
the model is imperfect.

## Ranking uncertainty

A single ranked list hides how close the estimates are. Given its count, an
intersection's underlying rate under the model has a gamma distribution with
shape r + `ksi_crashes` and rate r / `predicted` + 1, where r = 1/α; its mean
is `eb_expected`. Blindspot draws a rate for each of the highest-ranked
intersections from these distributions, ranks them, and repeats. From the
draws it reports, for each intersection, how often it lands in the top N
(`p_top_n`) and the 5th–95th percentile of its rank. `evidence.json`
summarizes how many intersections reach 50% and 90%.

Settings are in the `[uncertainty]` section: the number of draws (default
1,000), the pool of highest-ranked intersections that are simulated (default
2,000), and the random seed (default 1), so results are reproducible.
Intersections outside the pool are not simulated. A rank beyond the pool is
reported as `>pool`.

With `coefficients = true`, each draw first samples the coefficients from
their normal approximation (mean β, covariance the inverse Fisher information)
and recomputes every prediction before drawing the rates, so the spread
includes uncertainty in the model. Each draw also samples the dispersion α
(see below).

## Rankings by road user (NYC)

SIRTA does not say who was hurt. The NYPD record matched to a SIRTA crash
(same date, minute and street; see [DATA.md](DATA.md)) counts people killed
and injured by road user, at any severity. Each matched KSI crash is labelled
by the first of pedestrian, cyclist or motorist with anyone hurt; unmatched
crashes are `unknown` and left out of the road-user rankings. The label means
"a KSI crash in which a pedestrian was hurt", not that the seriously injured
person was the pedestrian.

For each group in `[road_users]`, Blindspot repeats the whole analysis on that
group's KSI crashes, with the injury-crash covariate counting only injury
crashes in which that road user was hurt. Outputs are in `road_users/<group>/`.

## Street segments

KSI crashes with no intersection within the radius are not discarded when
`inputs.segments` is given. Each is assigned to the nearest street segment
within the same radius (distance to the segment's line, same ambiguity
margin), and segments are ranked the same way, with the attributes in
`[segments]` and segment length as the exposure offset. Crashes within the
radius of an intersection are never counted on a segment. Outputs are in
`segments/`. Segment estimates are per segment, not per km; long segments
rank higher for their length, as they should for "where do KSI crashes
recur", but not for "where is the street most dangerous".

## Two-level injury terms

With `injury_smoothing = true`, the injury-crash covariate is not the raw
count but its empirical-Bayes estimate from a negative-binomial model of
injury crashes on the same attributes: a second level of shrinkage, so an
intersection's injury record is pulled toward what similar intersections
record. With `neighbourhood_radius_m`, a second term counts injury crashes
between the assignment radius and that distance (NYC: 30 to 150 m), so
neighbouring streets inform each estimate. Both apply to intersections only,
not street segments. They were chosen on NYC, the development city, by the
rule in [PROTOCOL.md](PROTOCOL.md): at least as many test-period KSI crashes at the
top 200, and ranks 1–50 calibration closer to 1.

Alternatives tried on NYC and not adopted, each because it captured fewer
test-period KSI crashes at the top 200: a nonparametric prior for the rate
ratio (Kiefer-Wolfowitz maximum likelihood on a grid), a cross-year model
(each year's KSI crashes predicted from the other year's injury crashes), and
credibility weighting that separates persistent from year-to-year variation.

## Dispersion uncertainty

The fit reports the standard error of log α from the curvature of the
log-likelihood in log α (coefficients held at their estimates). With
`coefficients = true`, each rank simulation also draws log α from its normal
approximation, so the rank ranges include uncertainty in the dispersion as
well as in the coefficients.

## Rolling backtest

`blindspot backtest` trains on the `train_years` years before each test year
and scores the next year, for every year in `[backtest] test_years`. It
compares eight rankings built from the training years only:

- raw KSI count;
- raw injury-crash count (crash-frequency screening);
- the model alone;
- the estimate with a single, unsmoothed injury term (`eb_single`);
- the configured estimate;
- Highway Safety Manual excess expected crashes (estimate minus prediction);
- a two-part estimate: expected injury crashes (empirical Bayes) times the
  expected KSI share from the severity model;
- random.

Outputs: `backtest.csv` (test-year KSI crashes captured at each top N),
`backtest_calibration.csv` and `backtest_summary.csv` (total at the primary N
and the years each method beat each reference). The protocol and decision rules are in
[PROTOCOL.md](PROTOCOL.md).

## Severity model

`[severity] enabled = true` asks a different question: where are injury
crashes unusually severe? For each intersection, n is its injury crashes (KSI
included) and k its KSI crashes. The KSI share is modelled as beta-binomial
with a logistic regression on the attributes (`severity/model.csv`): binomial
maximum likelihood for the coefficients, then the beta-binomial precision φ by
maximum likelihood. Each intersection's share is shrunk toward its expected
share, (k + φp)/(n + φ), and intersections are ranked by severity excess,
n × (shrunk share − expected share): KSI crashes above what their injury
crashes would produce. An intersection is unusually severe if the
beta-binomial upper tail is small after Benjamini-Hochberg.
`severity/persistence.csv` checks whether a high severity excess in one period
predicts more KSI crashes than expected, given injury crashes, in the other.

## Street-project evaluation (NYC)

`scripts/nyc_studies.py` evaluates NYC DOT Street Improvement Projects with
the empirical-Bayes before/after method (Hauer 1997; `blindspot.before_after`).
An intersection is treated by an intersection project within 30 m or a
corridor project within 15 m, in the year the project was completed (the
earliest, if several). Before: the three full years before; after: the three
years after; the completion year itself is left out. A negative-binomial model
fitted to never-treated intersections, with yearly factors from the same
intersections, gives the expected count; empirical Bayes corrects for
regression to the mean; the index of effectiveness θ compares observed after
with expected after, with a 95% interval. The outcome is NYPD injury crashes
(all severities) and fatal crashes, 2013–2025: KSI data begin in 2022, too
late for three years before and after. A placebo check applies the same
method to never-treated intersections with randomly assigned completion years.

## Comparison with the official priority list (NYC)

The same script maps NYC DOT's 2015 Vision Zero priority intersections to
Blindspot intersections (within 30 m) and compares the crashes they had with
those at the same number of intersections ranked by Blindspot: in the list's
own information era (Blindspot trained on 2013–2014 with fatal crashes as the
outcome, tested on 2016–2019) and today (trained on 2022–2023 KSI, tested on
2024–2025).

## Ranking and ties

Every intersection in the study is ranked by `eb_expected`, including those
with no recorded KSI crash. Equal estimates share a rank and the next rank
skips (1, 2, 2, 4). Within a tie, rows are listed by `intersection_id`; that
order carries no meaning.

## Sensitivity

For each configured radius (primary period) and each configured period
(primary radius), `sensitivity.csv` reports eligible and assigned KSI crashes,
both assignment-exclusion counts, the top-N set by the estimate (ties at the
cut included), how many of those are shared with the primary run, their
Jaccard overlap, and the number of intersections flagged by each of the three
tests. The model is refitted for every variant.

## Alternatives not used

- **Raw counts as the ranking.** Kept as a column. Out of sample they rank
  future KSI crashes worse than the estimate beyond the very top, and they are
  the most exposed to regression to the mean.
- **Rates per vehicle or per pedestrian.** These need traffic counts for every
  approach of every intersection. NYC has no such citywide table; the model's
  attributes are a proxy.
- **Spatial scan statistics or kernel density hotspots.** These find areas, not
  intersections, and add bandwidth choices that are harder to check by hand.
- **Splitting ambiguous crashes between candidates.** Fractional counts hide
  the uncertainty that the exclusion count makes visible.
