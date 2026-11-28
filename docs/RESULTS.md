# Results: New York City, Chicago and San Francisco

**Status:** version 0.5.0, released 28 November 2026. These results come from
the data snapshots listed under [Inputs](#inputs) and have not yet been
reviewed independently ([REVIEW.md](REVIEW.md)).

## Question

Which intersections had the most police-reported fatal and serious-injury
crashes from 2022 to 2025, allowing for what intersections like them record,
and is any intersection's count higher than the variation between such
intersections would explain?

A crash counts if at least one person was killed or seriously injured (KSI):
in NYC as classified by NYC DOT from the police report, in Chicago as a fatal
or incapacitating injury on the police report, and in San Francisco as a
"Fatal" or "Injury (Severe)" crash. [DATA.md](DATA.md) describes each source.

## How good is the ranking?

The rules for this evaluation ([PROTOCOL.md](PROTOCOL.md)) were written
before any San Francisco result was computed. NYC is the development city;
San Francisco and Chicago are held out.

### Rolling backtest

Each ranking is built from the two years before a test year and scored by the
KSI (or fatal) crashes its top 200 intersections had in that year, summed over
test years (`blindspot backtest`).

![San Francisco backtest](images/sf-backtest.svg)

| backtest | test years | Blindspot estimate | injury-crash count | two-part | raw KSI count | HSM excess | random |
|---|---|---|---|---|---|---|---|
| NYC, KSI (development) | 2024–2025 | 227 | 220 | 246 | 133 | 159 | 17 |
| NYC, fatal crashes | 2015–2025 (11) | 99 | **113** | 105 | 34 | 42 | 8 |
| San Francisco, KSI (held out) | 2007–2025 (19) | **869** | 867 | 853 | 493 | 621 | 108 |
| Chicago, KSI (held out) | 2024–2025 | 257 | **259** | 250 | 188 | 190 | 18 |

Years in which the Blindspot estimate captured more than each reference:

| backtest | than raw KSI | than HSM excess | than injury-crash count |
|---|---|---|---|
| NYC, KSI | 2 of 2 | 2 of 2 | 1 of 2 |
| NYC, fatal | 10 of 11 | 10 of 11 | 2 of 11 |
| San Francisco | 19 of 19 | 18 of 19 | 11 of 19 |
| Chicago | 2 of 2 | 2 of 2 | 1 of 2 |

**The estimate is far better than ranking by KSI count or by Highway Safety
Manual excess expected crashes, in every city and nearly every year (by 37%
to 193% over raw KSI counts). It is not better than ranking by the count of
injury crashes of any severity:** under the protocol's rule (better in at
least two thirds of years) it beats injury counting in no city, and on NYC
fatal crashes injury counting wins 9 of 11 years. Almost all the predictive
information is in where injury crashes happen.

The two-part estimate (expected injury crashes times expected KSI share) was
added after this pattern appeared (PROTOCOL.md, change 1). It did best on NYC
(246) but did not replicate on the held-out cities (853 against 869 in San
Francisco, 250 against 257 in Chicago) or on NYC fatal crashes. **Deviation
from the protocol:** its NYC result met the adoption rule, but because the
held-out results contradict it, the default stays the empirical-Bayes
estimate. The two-part estimate remains in the backtest for comparison.

### Against NYC DOT's Vision Zero priority intersections

303 of the 304 priority intersections (2015 borough pedestrian safety action
plans) match a Blindspot intersection within 30 m. Crashes at those 303,
against the top 303 by each ranking (`scripts/nyc_studies.py`):

| test | official list | Blindspot | injury-crash count | outcome count |
|---|---|---|---|---|
| fatal crashes 2016–2019 (Blindspot trained on 2013–2014) | 44 | 42 | 49 | 21 |
| injury crashes 2016–2019 (same) | 5,311 | 8,102 | 8,432 | 2,959 |
| KSI crashes 2024–2025 (trained on 2022–2023) | 168 | 322 | 298 | 195 |

Using only data from the list's own era, the list and Blindspot capture about
the same number of fatal crashes, and ranking by injury crashes captures
slightly more. Today, Blindspot's top 303 captures almost twice the KSI
crashes of the 2015 list.

Neither comparison is entirely even. Today's comparison favours Blindspot:
the list is ten years old, and listed intersections were treated after 2015,
which may have lowered their crashes. The earlier comparison
favours the list: it was built from 2009–2013 KSI data that are not public,
while Blindspot's ranking for that era had only fatal crashes to work with.

### Where are injury crashes unusually severe?

`[severity]`: the share of injury crashes that are KSI, modelled on road
attributes (beta-binomial).

| city | KSI share of injury crashes | precision φ | intersections unusually severe | top 50 by severity excess: test KSI ÷ expected |
|---|---|---|---|---|
| NYC | 7.6% | 272 | 0 | 1.06 and 1.05 |
| San Francisco | 9.1% | 214 | 0 | 1.37 and 1.08 |
| Chicago | 10.5% | 209 | 0 | 0.95 and 1.09 |

The share varies little between intersections once attributes are known (a
precision of 200–270 means a between-intersection standard deviation of
about 2 percentage points). No intersection is unusually severe in any city,
and intersections with the highest severity excess in one period have at most
modestly more KSI crashes than expected in the next. **Where severe crashes
happen is mostly where crashes happen.**

### Did NYC street projects reduce crashes?

Empirical-Bayes before/after evaluation of NYC DOT Street Improvement
Projects completed 2016–2022: three years before against three years after,
completion year excluded, injury crashes of any severity (NYPD).

| projects | intersections | observed after | expected without project | change (95% interval) |
|---|---|---|---|---|
| intersection projects | 472 | 2,464 | 2,462.5 | +0.0% (−5.4% to +5.4%) |
| corridor projects | 6,149 | 17,325 | 17,637.5 | −1.8% (−3.7% to +0.2%) |
| all projects | 6,342 | 17,923 | 18,149.6 | −1.3% (−3.2% to +0.7%) |
| placebo, five runs on untreated intersections | about 6,300 each | | | +0.1% to +2.6% |

Fatal crashes were too few to say anything (all projects: +4.0%, 95% interval
−15% to +23%). The placebo runs drift up by about 1–2%, so relative to the
placebo the projects may have reduced injury crashes by about 2–4%. **The
evaluation finds no large reduction in injury crashes of any severity at
treated intersections.** It cannot say anything about KSI crashes, which many
projects target and for which data begin in 2022, and it treats every
intersection within 15 m of a corridor as treated.

## Inputs

All sources were downloaded with `scripts/download_nyc.py` and
`scripts/download_chicago.py`. The APIs serve the current version of each
dataset, so a later download can differ; compare hashes before comparing
results.

| file | retrieved (UTC) | rows | SHA-256 |
|---|---|---|---|
| NYC `sirta.json` (NYC DOT SIRTA, raw) | 2026-11-09 | 13,754 | `d9933c91719b0c3d761043903a7939e33dd388b2f06efd0428dff0e5a872a1c9` |
| NYC `nypd.csv` (NYPD crashes, 2022-01-01 to 2026-06-30, with road-user fields) | 2026-11-11 | 418,989 | `473684f05ec549977a0f7ea5d67b28d222057617a708c050305896f6fff12abd` |
| NYC `cscl.json` (Street Centerline segments) | 2026-11-11 | 122,331 | `52406c2cdbf24d22853e9da94a996f8fdd2499579ef6b6f10f57e14a27b7c5a5` |
| NYC `atvc.json` (traffic counts, 2019 on, per location, direction and day) | 2026-11-11 | 6,357 | `47f863e972132cbcaa734b6e50e1d49d78a91b229526224f041174b2e8341274` |
| NYC `collisions.csv` (`prepare-nyc --nypd`) | | 13,754 | `62971754ffc09624cf21add257f83603863ffd01ab3523a232a4d55b3763bc12` |
| NYC `injury_crashes.csv` (`prepare-nyc --context-out`) | | 175,179 | `ae106f0bf78bf090f1b508a0708b6fc77bd57bacca0cbeb5744e865546d07aa8` |
| NYC `intersections.csv` (`intersections-nyc`) | | 47,765 | `378758279dd89856827276a0d03e5712b80b3ee8485ebcae3b4025e0bb3c014e` |
| NYC `segments.csv` (`intersections-nyc --segments-out`) | | 110,552 | `805b3deafbb274f3e28b5d8f782cfdae1fb40211c976db0882f504e5f942eee2` |
| Chicago `crashes.csv` (2022-01-01 to 2026-06-30) | 2026-11-11 | 495,114 | `edf7a7a334b38c40ec9a7a065e7e74a04da2eef31d85b8ebcc2784d6f4260ad1` |
| Chicago `centerline.json` (2014 edition) | 2026-11-11 | 55,747 | `802626488e1ad7c8ec0d539c2af87f87155701eb9ed3f6f47b3671ab1a0b9195` |
| Chicago `collisions.csv` (`prepare-chicago`) | | 8,137 | `ec5f2a2ce6a375704faed9c4e8f49606bd62fe455f1dcaa189e0873daeee8f35` |
| Chicago `injury_crashes.csv` | | 78,009 | `7ed32f209f4f65adee1645d4c2d310922cdd0c67f78c00f71d280f94fe2136a3` |
| Chicago `intersections.csv` (`intersections-chicago`) | | 23,749 | `5120dc63038cbccd68031ef9cf112c246809bf489357ac08e6cbc4487be553a1` |
| NYC `nypd_history.csv` (NYPD crashes, 2012-07-01 to 2021-12-31) | 2026-11-11 | 1,855,416 | `7caee1ef035b9b48ce9fdbc3fef6ffb67cdbd8b24f8d5edf66a9dfcaa2bf6ec2` |
| NYC `injury_crashes_all.csv` (`prepare-nyc-history`) | | 563,651 | `c46eedf5a969e91e5ce58dc45176506d4b5c63bf84c8260efbdfc347b92807dd` |
| NYC `fatal_crashes.csv` (`prepare-nyc-history`) | | 3,510 | `4ab9d3f689c393f380814d97187beabb9acd8ffb710c0279e465c9e7c8ce6b6e` |
| NYC `priority_intersections.json` (Vision Zero) | 2026-11-11 | 304 | `d7f5873631a7c0bf941de37d945d4c82b0a93ebab162bd6ffdf76500f3122dd3` |
| NYC `sip_intersections.json` (street projects) | 2026-11-11 | 430 | `67a30c7a85c2842be97161c58d56249d45d17cbb3901ecb516ed8b001eaef189` |
| NYC `sip_corridors.json` (street projects) | 2026-11-11 | 1,021 | `c69d3b20861cb24c1e7419d587419b6c5ed381acea354bde2606dbd790cf6812` |
| San Francisco `crashes.csv` (2005 to August 2026) | 2026-11-11 | 66,384 | `242e52d0564c7c79140c214b04464505c0e6f640a15f8dd88425d27e9318ebf9` |
| San Francisco `streets.json` | 2026-11-11 | 17,176 | `c81b6d3749b238f5c1ad7fb536174bc9eff75fc9f1d247e3bdd41d03b4cd9f43` |
| San Francisco `collisions.csv` (`prepare-sf`) | | 5,319 | `66668d5b39c1eb0005776ec5f10c579031b3a1465cd8379df12ffe86ec03d328` |
| San Francisco `injury_crashes.csv` (`prepare-sf`) | | 66,384 | `5ca13dfdbb178f80c0cd99a4a8ba2d227b94bf543c738bea2ad5764a55763b2b` |
| San Francisco `intersections.csv` (`intersections-sf`) | | 7,023 | `d8770dd34a6e8bb47fbb7f21e32ad473fb74578f195e86b8018f930aa2046315` |

Configuration: `config/nyc.toml`, `config/sf.toml` and `config/chicago.toml`
(period 2022–2025, radius 30 m, ambiguity margin 5 m, false-discovery level
0.05, top 20, 1,000 simulations including coefficient and dispersion
uncertainty).

## New York City

Settings: `config/nyc.toml`. Injury crashes are smoothed toward similar
intersections and also counted on neighbouring streets up to 150 m away.

### Record accounting

| outcome | crashes |
|---|---|
| SIRTA rows read | 13,754 |
| blank rows (no ID) | 444 |
| conflicting duplicate ID | 2 |
| outside 2022–2025 | 1,351 |
| no location after the NYPD match | 1,001 |
| ambiguous between two intersections | 602 |
| **assigned to an intersection** | **8,152** |
| no intersection within 30 m: **assigned to a street segment** | **1,835** |
| no intersection within 30 m: ambiguous between two segments | 305 |
| no intersection or segment within 30 m | 62 |

Of the 11,957 KSI crashes in 2022–2025, 9,987 (84%) are now counted at an
intersection or a street segment, against 8,152 (68%) at intersections alone.

### Model of expected crashes

The strongest term is the injury-crash record: each log unit of other injury
crashes at the intersection multiplies expected KSI crashes by 2.56
(standard error of the coefficient 0.015), and each log unit on neighbouring
streets by a further 1.08 (0.015). Dispersion α is 0.18, against 1.08 for a
model without injury crashes.

![Model coefficients, NYC](images/nyc-coefficients.svg)

### Ranking

Ranks 1 to 10 by the estimate; `ranking.csv` has all 47,765.

| rank | intersection | KSI crashes | fatal | predicted | estimate | calibrated | in top 20 | rank range | other injury crashes |
|---|---|---|---|---|---|---|---|---|---|
| 1 | Bruckner Blvd & Hunts Point Ave | 6 | 0 | 5.3 | 5.7 | 4.0 | 81% | 1–58 | 59 |
| 2 | Bushwick Ave, Jamaica Ave, Pennsylvania Ave & Jackie Robinson Pkwy | 7 | 0 | 3.9 | 5.2 | 3.7 | 75% | 1–69 | 64 |
| 3 | E Fordham Rd, W Fordham Rd & Jerome Ave | 6 | 1 | 3.9 | 4.7 | 3.3 | 62% | 1–108 | 37 |
| 4 | Bruckner Blvd, Bruckner Expy exit 48 & Leggett Ave | 3 | 1 | 6.8 | 4.7 | 3.3 | 58% | 1–143 | 82 |
| 5 | Bruckner Blvd & E 138 St | 4 | 0 | 5.4 | 4.7 | 3.3 | 56% | 1–129 | 66 |
| 6 | Avenue of the Americas & W 42 St | 8 | 1 | 2.8 | 4.6 | 3.2 | 53% | 2–100 | 26 |
| 7 | Buffalo Ave & Eastern Pkwy | 4 | 0 | 4.8 | 4.4 | 3.1 | 52% | 1–147 | 90 |
| 8 | E 149 St & Grand Concourse | 5 | 1 | 4.0 | 4.4 | 3.1 | 50% | 2–147 | 53 |
| 9 | 8 Ave & W 42 St | 5 | 0 | 3.6 | 4.2 | 2.9 | 45% | 2–172 | 34 |
| 10 | E 161 St & Melrose Ave | 5 | 1 | 3.6 | 4.2 | 2.9 | 42% | 2–168 | 38 |

Bruckner Blvd & Hunts Point Ave was on the 2015 priority list and had a
street project completed in November 2015; it still ranks first
([AUDIT.md](AUDIT.md)).

### Out-of-sample validation (two-year splits)

Test-period KSI crashes at each ranking's top N (`validation.csv`), for the
default estimate and for two simpler variants: one with no injury-crash term,
and one with a single injury term, without smoothing or the neighbourhood
term.

![Validation, NYC](images/nyc-validation.svg)

| split | top N | raw count | no injury term | single injury term | **default (two-level terms)** |
|---|---|---|---|---|---|
| 2022–23 → 2024–25 | 200 | 138.6 | 167.0 | 226.0 | **229.0** |
| | 1,000 | 433.1 | 564.0 | 712.0 | **710.0** |
| 2024–25 → 2022–23 | 200 | 131.9 | 176.0 | 246.0 | **246.0** |
| | 1,000 | 425.5 | 589.7 | 767.0 | **771.0** |
| 2022–25 → Jan–Jun 2026 | 200 | 30.3 | 31.0 | 48.0 | **48.0** |
| | 1,000 | 110.3 | 135.0 | 142.0 | **142.0** |

### Calibration

Observed ÷ estimated KSI crashes, two-year splits pooled:

![Calibration, NYC](images/nyc-calibration.svg)

| ranks | 1–50 | 51–100 | 101–200 | 201–500 | 501–1,000 |
|---|---|---|---|---|---|
| single injury term | 0.66 | 0.84 | 0.92 | 0.91 | 0.92 |
| **default (two-level terms)** | **0.70** | **1.00** | **0.95** | **0.96** | **0.93** |

With the default estimate, ranks 51 to 1,000 are within 0.93–1.00. The protocol's target for ranks
1–50 (0.9–1.1 without a correction factor) is **not met**: the top 50 had
18–30% fewer KSI crashes than estimated in every city (ratios 0.70 NYC, 0.76
San Francisco, 0.82 Chicago) and in both directions of time,
including predicting 2022 from 2025, so it is not a trend or an effect of
street projects. Neither the two-level injury terms nor three alternative
models (METHODS.md) removed it.
`calibrated_estimate` still applies the measured ratios.

### Ranking uncertainty

Across 1,000 simulations that draw the model's coefficients, its dispersion
and each intersection's rate, 8 intersections are in the top 20 in at least
half of the simulations and none in 90%. The first-ranked intersection's rank
ranges from 1 to 58.

![Ranking uncertainty, NYC](images/nyc-uncertainty.svg)

### Is any count unusual?

Two intersections are flagged: 37 St & Review Ave and Remsen Ave & Seaview
Ave (q 0.03). The audit ([AUDIT.md](AUDIT.md)) shows why. The only injury
crashes the NYPD places within 30 m of each are its four KSI crashes, while
within 100 m it places 33 and 8. The model therefore expects almost nothing
there, and the neighbourhood term did not change that. **We read both flags
as an artefact of how SIRTA and NYPD place crashes, not as findings.** No intersection is unusually severe
(see the severity table above).

### Sensitivity

| variant | KSI crashes assigned | top 20 shared with primary | flagged by model |
|---|---|---|---|
| primary (30 m, 2022–25) | 8,152 | 20 of 20 | 2 |
| radius 15 m | 7,480 | 18 of 20 | 4 |
| radius 50 m | 8,809 | 18 of 20 | 2 |
| 2022–23 only | 4,030 | 14 of 20 | 0 |
| 2024–25 only | 4,122 | 7 of 20 | 0 |

### By road user

| | pedestrian | cyclist | motorist |
|---|---|---|---|
| KSI crashes assigned | 2,786 | 1,203 | 3,351 |
| top 1,000, 2022–23 → 2024–25: estimate / raw count | 259 / 152 | 120 / 46 | 305 / 154 |
| top 1,000, 2024–25 → 2022–23: estimate / raw count | 261 / 143 | 136 / 42 | 294 / 156 |
| in top 20 in ≥ 50% of simulations | 6 | 2 | 7 |
| flagged | 1 | 0 | 0 |

The pedestrian flag is Burns St & Yellowstone Blvd (Queens): 4 KSI crashes in
which a pedestrian was hurt, and only 5 injury crashes of any kind within
100 m. It is the one flag not explained by location. It rests on four crashes.

### Street segments

1,835 KSI crashes with no intersection within 30 m, on 110,552 segments
(`segments/`; unchanged method, no smoothing). Top 1,000: 317 and 259 test
crashes against 142 and 131 by raw count.

### Measured traffic volume

NYC DOT's automated counts (2019 on) give a daily volume for 939
intersections, which had 425 KSI crashes in 2022–2025
(`scripts/volume_study.py`).

| model on those 939 intersections | rate ratio per doubling of daily volume | likelihood-ratio statistic |
|---|---|---|
| road attributes only | 1.10 (coefficient 0.134, s.e. 0.068) | 4.0 |
| road attributes and injury crashes | 1.02 (coefficient 0.033, s.e. 0.062) | 0.3 |

Out of sample, adding volume changed the top 10, 25, 50 and 100 of these
intersections by at most two test crashes either way. Measured volume adds
nothing once injury crashes are in the model; the injury-crash record already
carries the exposure signal. The counted intersections are those DOT chose to
count, not a random sample.

## Chicago (held out)

`config/chicago.toml`, with the settings chosen on NYC; nothing tuned on
Chicago.

| | Chicago |
|---|---|
| KSI crashes assigned to intersections, 2022–2025 | 4,881 at 3,294 of 23,749 |
| dispersion α | 0.18 |
| top 1,000: 2022–23 → 2024–25, estimate / raw count | 750 / 495 |
| top 1,000: 2024–25 → 2022–23, estimate / raw count | 954 / 587 |
| calibration, ranks 1–50 / 51–100 (0.65 / 0.70 with a single injury term) | 0.82 / 0.88 |
| in top 20 in ≥ 50% / ≥ 90% of simulations | 10 / 2 |
| flagged / unusually severe | 0 / 0 |

First: E 79th St, S South Chicago Ave & S Stony Island Ave (11 KSI crashes,
108 other injury crashes, in the top 20 in all but 5 of 1,000 simulations).
The street map is the 2014 edition.

![Chicago validation](images/chicago-validation.svg)

## San Francisco (held out)

`config/sf.toml`; nothing tuned on San Francisco. KSI crashes are "Fatal" or
"Injury (Severe)" in DataSF's injury-crash table (1,087 in 2022–2025).

| | San Francisco |
|---|---|
| KSI crashes assigned to intersections, 2022–2025 | 885 at 675 of 7,023 |
| dispersion α | 0.24 |
| top 200: 2022–23 → 2024–25, estimate / raw count | 121 / 71 |
| top 200: 2024–25 → 2022–23, estimate / raw count | 105 / 65 |
| calibration, ranks 1–50 / 51–100 | 0.76 / 1.19 |
| in top 20 in ≥ 50% / ≥ 90% of simulations | 10 / 1 |
| flagged / unusually severe | 0 / 0 |

| rank | intersection | KSI crashes | estimate | in top 20 | rank range |
|---|---|---|---|---|---|
| 1 | 12th St, Mission St, Otis St & South Van Ness Ave | 9 | 4.7 | 98% | 1–14 |
| 2 | Market St, South Van Ness Ave & Van Ness Ave | 5 | 3.4 | 86% | 1–42 |
| 3 | Divisadero St & Geary Blvd | 6 | 3.4 | 85% | 1–36 |
| 4 | 7th St, Charles J Brenham Pl & Market St | 3 | 3.1 | 74% | 1–62 |
| 5 | 13th St, Duboce Ave, Mission St, Otis St & Hwy 101 ramp | 5 | 2.8 | 68% | 1–70 |

![San Francisco KSI intersections, 2022–2025](images/sf-map.svg)

## Inferences

1. **Where severe crashes recur is mostly where injury crashes happen.**
   Across three cities and 34 backtest years, ranking intersections by the
   count of injury crashes of any severity predicts next year's KSI and fatal
   crashes as well as Blindspot's model, and better for fatal crashes in NYC.
2. **Both are far better than the usual alternatives.** At the top 200,
   Blindspot captures 37–193% more future severe crashes than ranking by KSI
   count, and 35–136% more than ranking by Highway Safety Manual excess
   expected crashes.
3. **Blindspot adds what comes with the order rather than a better order:**
   calibrated expected counts, how settled each position is, a test for
   unusual counts and unusual severity, rankings by road user and for street
   segments, and the tools to evaluate the result.
4. **No intersection is anomalous in any of the three cities**, in frequency
   or in severity, once location artefacts are set aside; one pedestrian flag
   in NYC rests on four crashes.
5. **Today's ranking finds almost twice as many future KSI crashes as NYC's
   2015 priority list**, but in the list's own era the two were equal.
6. **NYC street projects completed 2016–2022 show no large effect on injury
   crashes of any severity** at treated intersections (−1.3%, interval
   −3.2% to +0.7%). This says nothing about KSI crashes.
7. **The top 50 of every ranking is over-estimated**: those intersections
   had 18–30% fewer KSI crashes than estimated. The cause is not established.

## What this does not establish

- That any location is inherently dangerous, or more dangerous per vehicle,
  pedestrian or cyclist. Neither injury crashes nor road attributes measure
  exposure.
- That changing any attribute would change crashes. Coefficients are not
  causal.
- That street projects do or do not reduce KSI crashes.
- That road-user labels identify the seriously injured person (NYC: anyone
  hurt; San Francisco: crash type).
- That results hold beyond these three cities and years, or for Chicago's
  current street network (2014 map).
- Why the top of the ranking is over-estimated.
- Precise locations for the 1,390 NYC crashes located through the NYPD match.

## Maps

![NYC KSI intersections, 2022–2025](images/nyc-map.svg)

Each run also writes `map.html` (interactive) and `ranking.geojson`, and
`blindspot site` builds a website with a page per intersection.
