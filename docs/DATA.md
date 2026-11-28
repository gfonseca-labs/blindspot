# Data

## NYC DOT SIRTA

| item | value |
|---|---|
| Publisher | NYC Department of Transportation |
| Dataset | Serious Injury Response, Tracking & Analysis Program (SIRTA) |
| Page | https://data.cityofnewyork.us/d/xeqp-qz8h |
| API | `https://data.cityofnewyork.us/resource/xeqp-qz8h.json` |
| Legal basis | NYC Administrative Code §19-182.3 (Local Law 49 of 2021) |
| Coverage observed | crash dates 2022-01-01 to 2026-06-30 (snapshot of 2026-11-09) |
| Terms | NYC Open Data terms of use; no separate dataset license listed |

Each row is a crash in which NYC DOT determined, from NYPD MV-104AN crash
reports, that at least one person was killed or had a severe ("A") injury. DOT
applies the New York State DMV severity formula to the police report data. This
is the City's own classification and is used without modification. Blindspot
does not reconstruct it from person-level injury fields.

Fields used: `open_data_crash_id`, `crash_date`, `crash_time`, `latitude`,
`longitude`, `total_fatalities`, `total_severe_injuries`, `on_street`,
`cross_street`, `address`.

### Download and normalization

See the README for the full command sequence.

The download keeps the raw API response and writes `manifest.json` with the
retrieval time and SHA-256 of each file. The API serves the current version of
the dataset, and DOT revises it, so a later download can differ. Analysis must
cite the manifest of the snapshot it used. Crash data is not committed to this
repository.

`prepare-nyc` keeps the date part of `crash_date`, copies the counts and keeps
SIRTA coordinates as published. With `--nypd` it adds matched NYPD locations
for rows without coordinates; it never geocodes addresses, imputes or drops
rows. All screening happens in `blindspot run`, where each exclusion is
counted.

### Observations from the 2026-11-09 snapshot

These are data-preparation checks, not study results.

- 13,754 rows. 444 rows are entirely blank (no ID, date, location or counts).
  One ID appears twice with different values.
- 2,886 rows have no coordinates, and location is missing much more often for
  fatal crashes: rows with coordinates hold 214 of 1,102 people killed (19%)
  but 11,608 of 13,463 people seriously injured (86%).
- SIRTA's `open_data_crash_id` is numeric. The NYPD Motor Vehicle Collisions
  crash table (`h9gi-nx95`) currently publishes 32-character hashed
  `collision_id` values, so the two tables cannot be joined by ID. Locations
  are recovered with a date, time and street match instead (see below and
  [METHODS.md](METHODS.md)).

### Recovering locations from NYPD crash records

`blindspot prepare-nyc --nypd data/nyc/nypd.csv` fills coordinates for SIRTA
rows that lack them, using the NYPD crash record that uniquely matches on date,
time and street. The output column `location_source` records `sirta`,
`nypd_match` or `none:<reason>` for every row.

`blindspot validate-nyc-match` applies the same rule to the 10,868 SIRTA rows
that do have coordinates and compares locations. On the 2026-11-09 snapshot:

| check | result |
|---|---|
| unique match found | 10,775 of 10,868 (74 multiple, 13 no street match, 5 no time candidate, 1 NYPD record without coordinates) |
| matched location within 30 m of SIRTA's | 10,775 of 10,775 (median 0 m, 95th percentile 0.4 m) |

The near-zero distances indicate that SIRTA and NYPD carry the same police
report location, so a unique match identifies the same crash record rather
than a nearby one.

The rows the match is used for are a different population: they lack SIRTA
coordinates, and most are fatal. An independent check on that population: of
715 SIRTA fatal crashes located by the match, the matched NYPD record also
reports at least one death in 676 (95%); of 765 severe-injury crashes, all
matched records report a casualty.

After matching, rows with a location hold 961 of 1,102 people killed (87%) and
12,437 of 13,463 people seriously injured (92%). Of the rows still without a
location, 1,017 matched an NYPD record that itself has no coordinates.

### Known limitations of the source (SIRTA)

- Police-reported crashes miss crashes never reported to police. Severity is
  assessed at the scene and from the report, not from hospital outcomes.
- SIRTA covers crashes whose investigation DOT has completed. Recent quarters
  may be incomplete when downloaded.
- Coordinates come from the police report location and can be off by tens of
  metres, or placed at a cross-street centroid.
- Coverage starts in 2022, which limits the study period to about four full
  years.

## NYC Street Centerline (CSCL)

| item | value |
|---|---|
| Publisher | NYC Office of Technology and Innovation |
| Dataset | Centerline (NYC Street Centerline, CSCL) |
| Page | https://data.cityofnewyork.us/d/inkn-q76z |
| API | `https://data.cityofnewyork.us/resource/inkn-q76z.json` |
| Update frequency | weekly, per the dataset page |
| Field definitions | data dictionary attached to the dataset page (`Centerline.pdf`) |

Fields used: `physicalid`, `status`, `rw_type`, `from_level_code`,
`to_level_code`, `full_street_name`, `the_geom` (WGS 84 MultiLineString), and
for the intersection attributes `number_travel_lanes`, `streetwidth` (feet),
`posted_speed` (mph), `trafdir`, `truck_route_type`, `bike_lane` and
`boroughcode`. Code meanings used: `status` 2 = Constructed; `rw_type` 1 Street,
2 Highway, 3 Bridge, 4 Tunnel, 9 Ramp; level 13 = at grade, 1–12 below grade,
14–26 above grade; `trafdir` FT or TF = one-way, TW = two-way; a blank
`truck_route_type` or `bike_lane` means none; `boroughcode` 1 Manhattan,
2 Bronx, 3 Brooklyn, 4 Queens, 5 Staten Island.

Among the 110,559 vehicular segments kept, lanes and width are recorded for
97%, traffic direction for nearly all, and a posted speed for 91%.

Observations from the 2026-11-09 snapshot (122,331 segments; the attribute
fields were added in a download on 2026-11-11 UTC with the same segments and
an identical intersection table): 110,559 kept; 11,734 non-vehicular and 38
not constructed dropped. Segment ends join exactly:
of 4,922 dead-end nodes, 15 lie within 1 m of another node at the same level.
The derivation gives 47,765 intersections; 2,673 merged clusters, of which 36
are wider than 30 m.

## NYPD Motor Vehicle Collisions - Crashes

| item | value |
|---|---|
| Publisher | New York City Police Department |
| Dataset | Motor Vehicle Collisions - Crashes |
| Page | https://data.cityofnewyork.us/d/h9gi-nx95 |
| API | `https://data.cityofnewyork.us/resource/h9gi-nx95.csv` |
| Rows downloaded | crash dates 2022-01-01 to 2026-06-30: 418,989 on 2026-11-09 and again on 2026-11-11 |

Used for three things:

1. **Locations** for SIRTA rows without coordinates (the match above).
2. **Road user** of each matched SIRTA crash, from
   `number_of_{pedestrians,cyclist,motorist}_{killed,injured}`. These count
   people hurt at any severity, so the label says who was hurt in the crash,
   not who was seriously hurt.
3. **Injury crashes** for the model's injury-crash covariate: every crash with
   `number_of_persons_killed` or `number_of_persons_injured` above zero
   (`prepare-nyc --context-out`). 175,179 such crashes from 2022-01-01 to
   2026-06-30, 162,873 with coordinates.

The 2026-11-11 download added the road-user fields. Its first ten columns are
byte-identical to the 2026-11-09 download (same rows, same order), so the
location match is unchanged by it.

## NYC DOT Automated Traffic Volume Counts (optional)

| item | value |
|---|---|
| Publisher | NYC Department of Transportation |
| Dataset | Automated Traffic Volume Counts |
| Page | https://data.cityofnewyork.us/d/7ym2-wayt |
| Rows downloaded | counts from 2019 on, summed per location, direction and day: 6,357 rows on 2026-11-11 |

Fifteen-minute vehicle counts, usually for one or two weeks, at a few hundred
locations chosen by DOT for its own studies. Locations are points in New York
State Plane (EPSG:2263); `blindspot.volume` converts them and attaches each to
the nearest segment within 30 m that shares a street-name word. Used only by
`scripts/volume_study.py`, because coverage is small and not random.

## Chicago

| item | value |
|---|---|
| Crashes | Chicago Data Portal, Traffic Crashes - Crashes, https://data.cityofchicago.org/d/85ca-t3if |
| Rows downloaded | crash dates 2022-01-01 to 2026-06-30: 495,114 on 2026-11-11 |
| Street centerlines | Chicago Data Portal, Transportation (street center lines), https://data.cityofchicago.org/d/9p6u-2jwe |
| Rows downloaded | 55,747 segments on 2026-11-11 |

A crash is KSI if `injuries_fatal` or `injuries_incapacitating` is above zero;
"incapacitating injury" is the A level of the KABCO scale, the level SIRTA
counts as serious. Chicago publishes coordinates for nearly every crash, so no
location matching is needed. The crash table has no road-user breakdown.

The centerline table is the 2014 edition, the newest Chicago publishes as a
queryable table (the current edition is offered only as a map view whose
export returned no features on 2026-11-11). Streets built or removed since
2014 are missing or stale. It has street class (expressway, arterial,
collector, neighbourhood street) and one-way direction but no lanes, width or
speed limit, so the Chicago model is coarser than NYC's.

## NYPD history, 2012–2021

`scripts/download_nyc.py DIR nypd_history` downloads NYPD crashes from
2012-07-01 to 2021-12-31 (1,855,416 rows on 2026-11-11) with the same fields
as `nypd.csv`. `blindspot prepare-nyc-history` combines it with `nypd.csv`
into every injury crash (563,651, 508,660 with coordinates) and every fatal
crash (3,510), keeping each collision id once. Used for the fatal-crash
backtest, the street-project evaluation and the priority-list comparison.

## NYC DOT Vision Zero datasets

| dataset | id | rows on 2026-11-11 |
|---|---|---|
| VZV Priority Intersections (2015 borough pedestrian safety action plans) | tmt9-43em | 304 |
| VZV Street Improvement Projects, intersections (with completion date) | shr7-eqdc | 430 |
| VZV Street Improvement Projects, corridors | if4c-w48d | 1,021 |

`scripts/download_nyc.py DIR priority sip`. Project dates are completion
dates; construction start is not published.

## San Francisco

| item | value |
|---|---|
| Crashes | DataSF, Traffic Crashes Resulting in Injury, https://data.sfgov.org/d/ubvf-ztfx |
| Rows downloaded | every year published, 2005 to August 2026: 66,384 on 2026-11-11 |
| Streets | DataSF, Streets – Active and Retired, https://data.sfgov.org/d/3psu-pn9h |
| Rows downloaded | 17,176 on 2026-11-11 |

Every crash row is an injury crash. KSI: `collision_severity` "Fatal" or
"Injury (Severe)" (5,319 crashes). The table gives people killed and injured
but not the number severely injured, so a severe-injury crash counts one
seriously injured person (crash counts are unaffected). Road user comes from
`mviw` (the crash type), not from who was hurt. Street class codes were
inferred from the street names in each class (1 freeway, 2 major arterial,
3 arterial, 4 collector, 5 residential, 6 ramp); DataSF does not document
them on the dataset page.

## Seattle (not included)

Seattle was planned as a held-out city. Its collision service
(gisdata.seattle.gov SDOT_Collisions) returned "Service ... not started" on
2026-11-11, so it is not included.
