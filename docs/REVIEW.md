# Review package

Blindspot has not been reviewed by anyone outside the project. This page is
for the first reviewer: a traffic-safety statistician or engineer. It says
what to read, how to reproduce the results, and where outside judgement is
most needed.

## What to read, in order

1. [PAPER.md](PAPER.md): the methods note (about 15 minutes).
2. [PROTOCOL.md](PROTOCOL.md): what was fixed before the held-out results,
   and what changed after.
3. [RESULTS.md](RESULTS.md): every number, with the inputs' SHA-256.
4. [METHODS.md](METHODS.md) and [VALIDATION.md](VALIDATION.md): definitions
   and checks.

## Reproduce

Python 3.11 or newer, no other dependencies. About 1 GB of downloads and 30
minutes of computing for all three cities.

```bash
python -m venv .venv && .venv/bin/pip install -e '.[test]'
.venv/bin/python -m pytest -q
.venv/bin/python scripts/download_nyc.py data/nyc
.venv/bin/python scripts/download_sf.py data/sf
.venv/bin/python scripts/download_chicago.py data/chicago
```

Then the preparation and run commands in the README for each city, plus:

```bash
.venv/bin/blindspot prepare-nyc-history data/nyc/nypd_history.csv data/nyc/nypd.csv \
  --context-out data/nyc/injury_crashes_all.csv --fatal-out data/nyc/fatal_crashes.csv
.venv/bin/blindspot backtest config/nyc.toml --out out/backtest-nyc-ksi
.venv/bin/blindspot backtest config/nyc-fatal.toml --out out/backtest-nyc-fatal
.venv/bin/blindspot backtest config/sf.toml --out out/backtest-sf
.venv/bin/blindspot backtest config/chicago.toml --out out/backtest-chicago
.venv/bin/python scripts/nyc_studies.py config/nyc.toml data/nyc out/nyc-studies
```

The open-data portals serve current data. Compare your input hashes with
RESULTS.md before comparing numbers; a later download will differ.

## Questions where review matters most

1. **Is the backtest fair to each baseline?** In particular, is the
   Highway Safety Manual "excess expected crashes" ranking implemented as a
   practitioner would use it (here: empirical-Bayes estimate minus model
   prediction, same model), and is ranking by all injury crashes the right
   crash-frequency baseline?
2. **Why does the estimate over-predict at the very top?** Ranks 1–50 have
   observed ÷ estimated of 0.70–0.82 in every city and in both time
   directions. Selection on an imperfect model is the working explanation;
   neither the two-level injury terms nor three alternative models removed
   it (METHODS.md). Is there a
   standard remedy we have missed?
3. **Is the before/after evaluation sound?** Treatment years are project
   completion dates; construction periods are unknown. Corridor projects are
   attributed to every intersection within 15 m of the corridor line. The
   placebo runs drift +0.1% to +2.6%. Would you trust the null result on
   injury crashes, and what would you change?
4. **Is the comparison with the 2015 priority list fair?** The list was made
   from 2009–2013 KSI data that are not public; Blindspot's era-matched
   ranking uses 2013–2014 fatal crashes instead, and listed intersections were
   treated after 2015, which may lower their later crashes.
5. **Road-user and severity definitions.** NYC road user comes from the
   matched NYPD record (anyone hurt, any severity); San Francisco's from the
   crash type. Is reporting either as "pedestrian KSI" defensible?
6. **Anything that should not be published as it stands.** Flags, labels,
   claims or wording that a city agency, journalist or advocate could misread.

## How to respond

Open an issue in the repository, or annotate a copy of PAPER.md. Each
answer will be recorded in VALIDATION.md with the reviewer's name if they
agree to be named, and any change it leads to will be listed in the
changelog.
