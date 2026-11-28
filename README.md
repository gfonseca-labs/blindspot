# Blindspot

Blindspot ranks intersections by police-reported crashes in which someone was
killed or seriously injured (KSI crashes), and tests whether any
intersection's count is higher than chance and its design would explain.

A list of the intersections with the most severe crashes is easy to make and
easy to misread. Some intersections have more crashes than others by chance,
and intersections differ in traffic, size and design. Blindspot estimates
how many KSI crashes each intersection should be expected to have, ranks by
that estimate, and reports how settled the ranking is.

## What we found

We tested Blindspot the way a city would use it: rank intersections using
only past years, then count the severe crashes those intersections had the
following year. That gives 34 test years across New York City, San Francisco
and Chicago, with the rules fixed in advance ([docs/PROTOCOL.md](docs/PROTOCOL.md)).

- **Much better than the usual rankings.** Blindspot's top 200 intersections
  caught 37–193% more of the next year's KSI or fatal crashes than ranking by
  KSI count, and 35–136% more than the Highway Safety Manual's
  excess-expected-crashes measure.
- **No better than counting injury crashes.** Ranking intersections by their
  number of injury crashes of any severity did as well, and better for NYC
  fatal crashes. Severe crashes recur mostly where crashes in general recur.
- **What Blindspot adds** is everything around the order: expected counts,
  how settled each position is, a test for unusual counts and unusual
  severity, rankings by road user and for street segments, and the tools to
  check all of it. No intersection is unusually severe in any city. Three NYC
  intersections are flagged for unusual counts: two trace to how the city's
  datasets place crashes, and the third rests on four crashes.
- **NYC's 2015 priority list.** In the list's own era it and Blindspot caught
  the same number of fatal crashes. Today Blindspot's ranking catches almost
  twice as many KSI crashes as the list.
- **NYC street projects** completed in 2016–2022 show no large change in
  injury crashes of any severity at the intersections they treated.
- **The top 50 intersections are over-estimated** in every city: they had
  18–30% fewer KSI crashes than estimated. We don't yet know why.

The top-ranked NYC intersection for 2022–2025 is Bruckner Blvd & Hunts Point
Ave in the South Bronx. All results are in [docs/RESULTS.md](docs/RESULTS.md),
and [docs/PAPER.md](docs/PAPER.md) is a short methods note.

![Rolling backtest, San Francisco](docs/images/sf-backtest.svg)

## How the estimate works

A model predicts each intersection's expected KSI crashes from its road
attributes and its other police-reported injury crashes. It is a
negative-binomial regression, which allows intersections that look alike to
differ. Each intersection's estimate then blends that prediction with its own
count, and relies more on the count where similar intersections vary more.
This is empirical Bayes, the method the Highway Safety Manual uses for
network screening. It pulls back counts that are high partly by chance.

A count is called unusual only if it is improbable under the model for that
intersection, after allowing for testing every intersection (false discovery
rate 5%). Two simpler tests, one shared rate for all intersections and one
negative binomial without attributes, are reported alongside for comparison.

The attributes and injury crashes stand in for traffic volume, which is not
measured citywide. Their coefficients are associations, not effects: a bike
lane or truck route marks a busy corridor as much as anything about the lane
or the trucks.

## What it does not tell you

- Whether an intersection is dangerous per vehicle, pedestrian or cyclist.
  Traffic volumes are not in the model.
- Whether any street change would reduce crashes.
- Anything about crashes never reported to police. Severity is as the police
  report recorded it.

**Status:** version 0.5.0, released 28 November 2026. The method has not yet
been reviewed independently; [docs/REVIEW.md](docs/REVIEW.md) explains what
a reviewer should check. The results come from data downloaded on 9–11
November 2026.

## Install

You need Python 3.11 or newer. The analysis uses only the standard library.

```bash
python -m venv .venv
.venv/bin/pip install -e '.[test]'
.venv/bin/python -m pytest -q
```

## Try it on the synthetic example

```bash
.venv/bin/blindspot run examples/synthetic/config.toml --out out/synthetic
```

Expected output:

```text
7 KSI crashes assigned to 4 of 7 intersections; 11 records excluded; 1 non-KSI crashes in period. Outputs in out/synthetic
```

`out/synthetic/ranking.csv` should begin like this (columns shortened with `...`):

```text
rank,intersection_id,label,...,ksi_crashes,fatal_crashes,persons_killed,persons_seriously_injured,years_with_ksi,expected_uniform,p_uniform,q_uniform,exceeds_uniform_baseline,...
1,I1,A St & 1st Ave,...,3,1,1,3,3,1,0.0803014,0.56211,no,...
```

These values are worked out by hand in `tests/test_analysis.py`. With seven
crashes over seven intersections, the uniform expectation is one crash per
intersection, so three crashes at one intersection has probability
P(X ≥ 3) = 1 − 2.5/e ≈ 0.0803. After correcting for seven comparisons that is
not unusual under any of the tests, so nothing is flagged. A dataset this
small shouldn't support a strong claim.

The example has no road attributes, so the estimate has nothing to tell
intersections apart and keeps the order of the raw counts. For an example
that uses every feature, run `examples/synthetic-full/config.toml`.

## Inputs

**Crashes** (CSV, one row per crash):

| column | meaning |
|---|---|
| `crash_id` | unique crash identifier |
| `crash_date` | `YYYY-MM-DD` |
| `latitude`, `longitude` | WGS 84 decimal degrees; blank or `0,0` means not geocoded |
| `persons_killed` | non-negative integer |
| `persons_seriously_injured` | non-negative integer |
| `road_user` | optional: `pedestrian`, `cyclist`, `motorist` or `unknown`, for rankings by road user |

**Intersections** (CSV): `intersection_id`, `latitude`, `longitude`, `label`,
plus any attribute columns the model uses (the `[model]` section of the
configuration).

**Injury crashes** (CSV, optional, `inputs.context`): every crash in which
anyone was killed or injured, with `crash_id`, `crash_date`, `latitude`,
`longitude`, `persons_killed`, `persons_injured`, and optional `pedestrian`,
`cyclist` and `motorist` flags (0 or 1).

**Street segments** (CSV, optional, `inputs.segments`): `segment_id`,
`latitude`, `longitude`, `label`, `geometry` (`lat lon` vertices separated by
`;`), plus attribute columns and a log-length column for the offset.

**Configuration** (TOML): input paths, study period, bounding box, assignment
radius, ambiguity margin, false-discovery level, model attributes, validation
periods, calibration, uncertainty simulation, road-user groups, segments,
sensitivity variants, backtest and severity settings. `config/nyc.toml` has a
comment on every section and is the best template;
`examples/synthetic-full/config.toml` uses every option.

## Outputs

| file | content |
|---|---|
| `ranking.csv` | every intersection, ranked by its estimate, with its count, prediction, tests, chance of being in the top N and rank interval; ties share a rank |
| `exclusions.csv` | every excluded record and the reason |
| `sensitivity.csv` | assignment counts, top-N overlap and flag counts for each radius and period variant |
| `dispersion.csv` | observed number of intersections per count, against Poisson and negative-binomial expectations |
| `model.csv` | model coefficients, standard errors, rate ratios and the dispersion |
| `validation.csv` | for each train/test split and top N, test-period KSI crashes caught by the raw count, the model alone and the estimate, and the estimate's calibration |
| `calibration.csv` | observed ÷ estimated KSI crashes by rank band |
| `map.svg`, `map.html` | KSI intersections and the top N by estimate; the HTML version is interactive (pan, zoom, search, details) and self-contained |
| `ranking.geojson` | every site with a KSI crash and the top 1,000, for GIS tools |
| `validation.svg`, `calibration.svg`, `uncertainty.svg`, `coefficients.svg` | charts |
| `road_users/<group>/`, `segments/` | the same outputs for each road-user group and for street segments, when configured |
| `severity/` | ranking by severity excess, the severity model and a persistence check, when `[severity]` is enabled |
| `evidence.json` | SHA-256 of every input and output, the parameters used and a record count |

`blindspot backtest` writes `backtest.csv`, `backtest_calibration.csv`,
`backtest_summary.csv` and `backtest.svg`.

Outputs are byte-identical across runs on the same inputs and contain no
absolute paths or timestamps.

## Running it on real data

Each city has a download script, preparation commands and a configuration in
`config/`. Data is not stored in this repository. The open-data portals serve
the current version of each dataset, so compare your input hashes with
[docs/RESULTS.md](docs/RESULTS.md) before comparing numbers.

### New York City

```bash
.venv/bin/python scripts/download_nyc.py data/nyc
.venv/bin/blindspot validate-nyc-match data/nyc/sirta.csv data/nyc/nypd.csv
.venv/bin/blindspot prepare-nyc data/nyc/sirta.csv --nypd data/nyc/nypd.csv \
  --out data/nyc/collisions.csv --context-out data/nyc/injury_crashes.csv
.venv/bin/blindspot intersections-nyc data/nyc/cscl.json \
  --bbox -74.2591 40.4774 -73.7004 40.9176 --out data/nyc/intersections.csv \
  --segments-out data/nyc/segments.csv
.venv/bin/blindspot run config/nyc.toml --out out/nyc
```

The download takes a dated snapshot of every NYC source (about 500 MB) and
writes a SHA-256 manifest. The main run needs only three of them, which you
can fetch alone with `download_nyc.py data/nyc sirta cscl nypd`:
- NYC DOT's Serious Injury Response, Tracking & Analysis Program (SIRTA)
  crash records;
- NYPD crash records;
- the NYC Street Centerline.

SIRTA publishes many fatal crashes without coordinates. `prepare-nyc --nypd`
recovers their locations from uniquely matching NYPD records, and
`validate-nyc-match` measures how well that match works. A full NYC run takes
about ten minutes.

Optional checks:
- **Measured traffic volume:**
  `python scripts/volume_study.py config/nyc.toml data/nyc/atvc.json out/volume.json`.
- **Injury crashes counted within wider radii:**
  `python scripts/catchment_check.py config/nyc.toml`.

### San Francisco

```bash
.venv/bin/python scripts/download_sf.py data/sf
.venv/bin/blindspot prepare-sf data/sf/crashes.csv \
  --out data/sf/collisions.csv --context-out data/sf/injury_crashes.csv
.venv/bin/blindspot intersections-sf data/sf/streets.json \
  --bbox -122.52 37.70 -122.35 37.84 --out data/sf/intersections.csv
.venv/bin/blindspot run config/sf.toml --out out/sf
```

### Chicago

```bash
.venv/bin/python scripts/download_chicago.py data/chicago
.venv/bin/blindspot prepare-chicago data/chicago/crashes.csv \
  --out data/chicago/collisions.csv --context-out data/chicago/injury_crashes.csv
.venv/bin/blindspot intersections-chicago data/chicago/centerline.json \
  --bbox -87.95 41.64 -87.52 42.03 --out data/chicago/intersections.csv
.venv/bin/blindspot run config/chicago.toml --out out/chicago
```

### Backtests, studies and the website

```bash
.venv/bin/blindspot backtest config/sf.toml --out out/backtest-sf
.venv/bin/blindspot site out/nyc --site out/site --title "Blindspot: New York City"
```

[docs/REVIEW.md](docs/REVIEW.md) lists every command used for the published
results, including the NYC fatal-crash backtest and the street-project and
priority-list studies. `blindspot site` writes a folder of static web pages;
it does not upload anything.

## Documentation

- [docs/METHODS.md](docs/METHODS.md): every reported quantity, the
  intersection and assignment rules, the model and the tests.
- [docs/DATA.md](docs/DATA.md): each data source, what it contains and its
  known limitations.
- [docs/RESULTS.md](docs/RESULTS.md): all results, with the SHA-256 of every
  input.
- [docs/VALIDATION.md](docs/VALIDATION.md): what the tests establish and what
  they do not.
- [docs/PROTOCOL.md](docs/PROTOCOL.md): the evaluation rules fixed in advance,
  and what changed afterwards.
- [docs/AUDIT.md](docs/AUDIT.md): a check of the flagged and top-ranked NYC
  intersections against the open records.
- [docs/PAPER.md](docs/PAPER.md) and [docs/REVIEW.md](docs/REVIEW.md): a
  methods note and a guide for reviewers.

A few rules worth knowing before reading the results:
- **Assignment:** a crash is counted at the nearest intersection within the
  assignment radius (30 m by default).
- **Exclusions:** crashes near two intersections, or without a location, are
  excluded and counted, not split or guessed.
- **Street segments:** crashes with no intersection nearby are ranked by
  street segment when segments are configured.
- **Sensitivity:** rankings change with the radius and the period, and
  `sensitivity.csv` reports how much.

## License

The code is released under the MIT License. [NOTICE.md](NOTICE.md) lists the
data sources and their terms.
