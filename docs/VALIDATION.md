# Validation

Each claim below names the evidence that supports it. Passing tests show that
the code does what the method describes on constructed inputs. They do not
show that any real dataset is complete or correctly geocoded.

| claim | evidence |
|---|---|
| Synthetic example produces the hand-derived ranking, counts and p/q values | `tests/test_analysis.py::test_synthetic_example_matches_hand_derivation` |
| Every input row is accounted for exactly once | same test, accounting assertion |
| Each exclusion reason triggers on its own case | `tests/test_records.py::test_exclusion_reasons` |
| Identical duplicates kept once; conflicting duplicates excluded | `tests/test_records.py` |
| Grid index agrees with an independent brute-force great-circle assignment on 2,000 random crashes | `tests/test_geo.py::test_index_matches_brute_force_oracle` |
| Radius is inclusive; equidistant candidates are ambiguous | `tests/test_geo.py` |
| Poisson tail matches the complement formula and stays accurate for tiny tails | `tests/test_stats.py` |
| Benjamini-Hochberg matches a worked example | `tests/test_stats.py` |
| Negative binomial: pmf sums to 1 with the right mean, tends to Poisson for large r, tail sums agree, fit recovers a known r and hits its bound for Poisson data | `tests/test_stats.py` |
| Dispersion table and negative-binomial flags reported; never more flags than the uniform screen in the overdispersed example | `tests/test_analysis.py` |
| Ties share a rank; a strong concentration is flagged and background counts are not | `tests/test_analysis.py` |
| Input row order does not change results | `tests/test_analysis.py::test_row_order_does_not_change_result` |
| Radius and period changes alter assignments as expected | `tests/test_analysis.py` |
| Zero KSI crashes produce an empty ranking, not an error | `tests/test_analysis.py`, `tests/test_cli.py` |
| Two runs produce byte-identical outputs with no absolute paths | `tests/test_cli.py` |
| Bad configuration or missing columns exit with status 2 and a message | `tests/test_cli.py`, `tests/test_config.py` |
| Centerline rules: four-way and T junctions found; bends, dead ends and overpasses are not; highway merges excluded and ramp terminals kept; excluded types do not add degree | `tests/test_centerline.py` |
| Divided-road nodes merge to their centroid; chained clusters are counted | `tests/test_centerline.py` |
| Negative-binomial regression without attributes reproduces the separately written single negative-binomial estimator | `tests/test_model.py` |
| Regression recovers known coefficients from 20,000 simulated intersections (within 4 standard errors) and the score is zero at the solution | `tests/test_model.py` |
| Singular designs, missing or non-numeric attributes and all-zero counts give clear errors | `tests/test_model.py` |
| Empirical-Bayes weights and tie-averaged top-N scoring match hand calculations | `tests/test_model.py` |
| Validation on the synthetic example matches a hand derivation | `tests/test_analysis.py` |
| Rank simulation: the gamma posterior's mean equals the empirical-Bayes estimate; results reproduce for a seed; shares in the top N sum to N; a dominant intersection is near-certain and a quiet one near-impossible; pool and disabled cases | `tests/test_analysis.py` |
| Intersection attributes (legs, lanes, width, speed, one-way, truck, bike, highway, borough) and their defaults | `tests/test_centerline.py` |
| Street normalization; each match status (matched, no time candidate, no street match, multiple, shared, no coordinates); only unique matches fill locations | `tests/test_nyc.py` |

## Data-preparation checks on real data (2026-11-09 snapshot)

These describe the input, not the result. Details are in [DATA.md](DATA.md).

| check | result |
|---|---|
| SIRTA-to-NYPD match against SIRTA's own coordinates | 10,775 unique matches, all within 30 m (median 0 m) |
| Matched NYPD record also fatal, for fatal crashes located by the match | 676 of 715 (95%) |
| CSCL segment ends join exactly | 15 of 4,922 dead ends within 1 m of another node |

## Model checks on real data

| check | result |
|---|---|
| Regression on the 2022–23 NYC counts against an independent statistics package (statsmodels 0.14, development check, not part of the test suite) | log-likelihood −12,457.048 against −12,457.050; dispersion 1.0021 against 1.0028; coefficients within 0.008; standard errors within 1.4% |
| Out-of-sample ranking (fitted on one two-year period, scored on the other) | see [RESULTS.md](RESULTS.md): the estimate captures more test-period KSI crashes than the raw count from the top 200 down, in both directions |
| Forward test, fitted on 2022–2025, scored on January–June 2026 | estimate ahead of raw count at top 100, 500 and 1,000 (19–26%); within one crash at 50 and 200 |
| Rank simulation pool, 2,000 against 5,000 intersections | top-20 shares within 0.05; headline counts unchanged |
| Regressions against statsmodels 0.15 (development check): NYC intersections with the injury-crash covariate, and NYC street segments with the length offset | coefficients within 0.00002; log-likelihoods equal to 0.01; dispersion 0.19439 against 0.19439 and 0.87887 against 0.87876; standard errors within 0.003 (statsmodels also accounts for estimating the dispersion, Blindspot holds it fixed) |
| Injury-crash covariate, out of sample (NYC, single injury term without smoothing) | top 1,000 captured 712 and 767 of the other period's KSI crashes, against 564 and 590 without it and 433 and 426 by raw count |
| Same method on a second city (Chicago, 2022–2025, single injury term without smoothing) | estimate ahead of raw count at every top N from 200 to 1,000 in both directions (for example 742 against 495 and 958 against 587 at 1,000) |
| Measured traffic volume (939 NYC intersections with a DOT count) | adds nothing once road attributes and injury crashes are in the model; see RESULTS.md |
| Outlier flags under a wider injury-crash catchment (50, 75, 100 m) | the 2 intersections flagged with the 30 m covariate are not flagged; see RESULTS.md |

## Checks on the backtest, severity and street-project analyses

| check | result |
|---|---|
| Current NYC model (injury crashes smoothed, neighbourhood term) against statsmodels 0.15 | coefficients within 0.000001; dispersion 0.18097 both; log-likelihood −17,989.03 both |
| Rolling backtest, protocol fixed before held-out results ([PROTOCOL.md](PROTOCOL.md)) | 34 test years in three cities; estimate beats raw KSI counts in 33 and HSM excess in 32; beats injury-crash counting in 15 |
| Before/after method on simulated data with a known 30% reduction (tests) | recovered (θ within 0.08 of 0.7); no effect simulated → interval contains 1 |
| Before/after placebo on NYC never-treated intersections, five seeds | +0.1% to +2.6% |
| Severity model on simulated shares (tests) | shares recovered; a planted extreme intersection is flagged |
| Audit of flagged and top-20 NYC intersections against open records ([AUDIT.md](AUDIT.md)) | both all-KSI flags are location artefacts; one pedestrian flag unexplained, four crashes |
| Chicago intersections after moving to the shared node module | byte-identical to the earlier derivation |

## Not yet established

- Whether crashes located by the match are as well placed as geocoded ones;
  the distance check can only use rows that SIRTA already geocoded.
- Whether the 15 m consolidation distance merges the right nodes beyond the
  36 wide clusters reviewed (see METHODS.md); narrower clusters were not
  inspected individually.
- Independent review of the method and results ([REVIEW.md](REVIEW.md)).
- Whether the results hold for cities beyond New York, San Francisco and
  Chicago.
- Why the top of the ranking is over-estimated (calibration ratio 0.70 for
  ranks 1–50 in NYC, 0.76 in San Francisco and 0.82 in Chicago). Calibrated
  estimates correct for it empirically; the cause is not established.
- Whether road-user labels from NYPD (anyone hurt, any severity) match the
  person SIRTA counted as seriously injured.
- Whether a different set of attributes would predict better; the attribute
  set was chosen once and not tuned.
- Whether the radius and margin suit NYC geometry (divided roads, complex
  junctions, closely spaced nodes).
- A full reproduction on another machine. The monthly workflow reruns NYC
  on current data, which tests the code path but not the published numbers.
