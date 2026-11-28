# Changelog

## 0.5.0 (28 November 2026)

First release.

### Analysis

- `blindspot run` screens crash records, recording a reason for every
  exclusion, and assigns each fatal or serious-injury (KSI) crash to the
  nearest intersection within a radius. Crashes near two intersections are
  excluded, not split.
- Intersections are ranked by an empirical-Bayes estimate that combines each
  intersection's KSI count with the count a negative-binomial regression
  predicts for intersections with the same road attributes and injury-crash
  record. The raw count stays in the output as a column.
- Two-level injury terms: each intersection's other injury crashes, smoothed
  toward similar intersections (`injury_smoothing`), plus injury crashes on
  neighbouring streets (`neighbourhood_radius_m`).
- A count is called unusual only if it is improbable under that model
  (Benjamini-Hochberg across all intersections). Uniform Poisson and
  attribute-free negative-binomial tests are reported for comparison.
- Ranking uncertainty: each intersection's share of simulations in the top N
  and its 5th–95th percentile rank, with coefficient and dispersion
  uncertainty (`[uncertainty]`).
- Out-of-sample validation and calibration: `validation.csv`,
  `calibration.csv` and `calibrated_estimate`.
- Rankings by road user (`[road_users]`) and by street segment for crashes
  away from intersections (`[segments]`).
- Severity model (`[severity]`): where injury crashes are unusually severe.
- Radius and period sensitivity, and a dispersion table.

### Evaluation

- `blindspot backtest`: rolling backtest against raw KSI counts, injury-crash
  counts, the model alone, the single-term estimate, Highway Safety Manual
  excess, a two-part estimate and random, under the protocol in
  `docs/PROTOCOL.md`.
- Empirical-Bayes before/after evaluation of NYC street projects, with a
  placebo check, and a comparison with NYC DOT's Vision Zero priority
  intersections (`scripts/nyc_studies.py`).
- Measured-traffic-volume study (`scripts/volume_study.py`) and wider
  injury-crash catchment check (`scripts/catchment_check.py`).

### Data and cities

- New York City: `scripts/download_nyc.py` takes a dated snapshot of NYC DOT
  SIRTA crash records, NYPD crash records, the NYC Street Centerline and
  optional NYC datasets, with a SHA-256 manifest. `prepare-nyc --nypd`
  recovers locations for SIRTA crashes published without coordinates, and
  `validate-nyc-match` measures that match. `intersections-nyc` derives
  intersections and their attributes from the centerline.
- San Francisco and Chicago: download scripts, `prepare-sf`,
  `intersections-sf`, `prepare-chicago` and `intersections-chicago`.
- `prepare-nyc-history` builds the long NYPD injury-crash and fatal-crash
  tables used by the fatal-crash backtest and the NYC studies.

### Outputs

- `ranking.csv`, `exclusions.csv`, `sensitivity.csv`, `dispersion.csv`,
  `model.csv`, an SVG map, an interactive `map.html`, `ranking.geojson`,
  charts, and an evidence record with input and output hashes. Outputs are
  byte-identical across runs.
- `blindspot site`: a static website from a run's outputs.
  `.github/workflows/refresh.yml` rebuilds it monthly from current NYC data
  and keeps it as a workflow artifact; nothing is deployed.
- `scripts/audit_nyc.py`: audit of flagged and top-ranked intersections.
- `docs/PAPER.md` (methods note) and `docs/REVIEW.md` (reviewer guide).

### Packaging

- `tools/build_release.py` builds a reproducible wheel and source archive
  with SHA256SUMS; `tools/check_publication.py` scans tracked files and
  built archives. Both run in CI.
