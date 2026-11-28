"""NYC studies that need the long NYPD history: street-project before/after
evaluation and the comparison with NYC DOT's Vision Zero priority list.

Usage: python scripts/nyc_studies.py config/nyc.toml DATA_DIR OUT_DIR

DATA_DIR must hold intersections.csv, injury_crashes_all.csv and
fatal_crashes.csv (`blindspot prepare-nyc-history`), collisions.csv (SIRTA),
sip_intersections.json, sip_corridors.json and priority_intersections.json
(`scripts/download_nyc.py DIR sip priority`). Writes CSV tables to OUT_DIR
and prints a summary.
"""

from __future__ import annotations

import csv
import json
import sys
from datetime import date
from pathlib import Path

from blindspot import before_after, config
from blindspot.analysis import injury_attributes, site_counts
from blindspot.config import Period
from blindspot.geo import IntersectionIndex, LocalPlane, SegmentIndex
from blindspot.model import Design, capture, empirical_bayes, fit
from blindspot.records import read_collision_rows, read_context_rows, read_intersections

YEARS = range(2013, 2026)  # full years of NYPD data


def year(y: int) -> Period:
    return Period(date(y, 1, 1), date(y, 12, 31))


def write(path: Path, header, rows) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        w = csv.writer(handle, lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)


def main(cfg_path: Path, data: Path, out: Path) -> None:
    cfg = config.load(cfg_path)
    out.mkdir(parents=True, exist_ok=True)
    sites = read_intersections(data / "intersections.csv", cfg.bbox)
    plane = LocalPlane(cfg.bbox)
    index = IntersectionIndex(sites, plane, cfg.radius_m)
    injury = read_context_rows(data / "injury_crashes_all.csv")
    fatal = read_collision_rows(data / "fatal_crashes.csv")
    ksi = read_collision_rows(data / "collisions.csv")
    position = {s.id: i for i, s in enumerate(sites)}

    def per_year(rows):
        return {
            y: [
                c.get(s.id, 0)
                for c in [
                    site_counts(rows, year(y), cfg.bbox, index, cfg.ambiguity_margin_m)
                ]
                for s in sites
            ]
            for y in YEARS
        }

    injury_by_year = per_year(injury)
    fatal_by_year = per_year(fatal)

    # ---- street projects -> treated intersections (earliest completion year)
    treated = {"intersection": {}, "corridor": {}}
    for item in json.loads((data / "sip_intersections.json").read_text()):
        when = (item.get("end_date") or "")[:4]
        if not when.isdigit():
            continue
        for lon, lat in (item.get("the_geom") or {}).get("coordinates", []):
            for _, sid in index.within(lat, lon)[:1]:
                i = position[sid]
                treated["intersection"][i] = min(
                    int(when), treated["intersection"].get(i, 9999)
                )
    shapes, years_of = {}, {}
    for n, item in enumerate(json.loads((data / "sip_corridors.json").read_text())):
        when = (item.get("end_date") or "")[:4]
        lines = (item.get("the_geom") or {}).get("coordinates", [])
        if not when.isdigit():
            continue
        for m, line in enumerate(lines):
            if len(line) >= 2:
                key = f"{n}:{m}"
                shapes[key] = [(lat, lon) for lon, lat in line]
                years_of[key] = int(when)
    corridors = SegmentIndex(shapes, plane, 15.0)
    for s in sites:
        hits = corridors.within(s.lat, s.lon)
        if hits:
            i = position[s.id]
            treated["corridor"][i] = min(years_of[k] for _, k in hits)
    any_treated = {**treated["corridor"], **treated["intersection"]}
    for i, y in treated["intersection"].items():
        any_treated[i] = min(y, treated["corridor"].get(i, 9999))

    effects, details = [], []
    for kind, chosen in (
        ("intersection projects", treated["intersection"]),
        ("corridor projects", treated["corridor"]),
        ("all projects", any_treated),
    ):
        for outcome, yearly in (
            ("injury crashes", injury_by_year),
            ("fatal crashes", fatal_by_year),
        ):
            # The untreated reference excludes every site treated by any project.
            eff, rows = before_after.evaluate(
                sites,
                yearly,
                chosen,
                cfg.model_numeric,
                cfg.model_categorical,
                3,
                f"{kind}: {outcome}",
                excluded=set(any_treated),
            )
            effects.append(eff)
            if outcome == "injury crashes":
                details += [(kind, *r) for r in rows]
    placebo = []
    for seed in range(1, 6):
        eff, _ = before_after.evaluate(
            sites,
            injury_by_year,
            any_treated,
            cfg.model_numeric,
            cfg.model_categorical,
            3,
            f"placebo {seed}: injury crashes",
            placebo_seed=seed,
        )
        placebo.append(eff)
    write(
        out / "before_after.csv",
        (
            "evaluation",
            "intersections",
            "observed_after",
            "expected_after_without_project",
            "theta",
            "theta_95_low",
            "theta_95_high",
            "percent_change",
        ),
        [
            (
                e.label,
                e.sites,
                f"{e.observed_after:.0f}",
                f"{e.expected_after:.1f}",
                f"{e.theta:.3f}",
                f"{e.theta_low:.3f}",
                f"{e.theta_high:.3f}",
                f"{e.percent_change:.1f}",
            )
            for e in effects + placebo
            if e
        ],
    )
    write(
        out / "before_after_sites.csv",
        (
            "project_kind",
            "intersection_id",
            "label",
            "completed",
            "injury_before_3y",
            "eb_before",
            "injury_after_3y",
            "expected_after",
        ),
        details,
    )

    # ---- Vision Zero priority intersections against Blindspot
    priority = set()
    for item in json.loads((data / "priority_intersections.json").read_text()):
        try:
            lat, lon = float(item["lat"]), float(item["long"])
        except (KeyError, ValueError):
            continue
        for _, sid in index.within(lat, lon)[:1]:
            priority.add(position[sid])
    n_list = len(priority)

    def ranking(rows_outcome, train: Period):
        counts = [
            c.get(s.id, 0)
            for c in [
                site_counts(
                    rows_outcome, train, cfg.bbox, index, cfg.ambiguity_margin_m
                )
            ]
            for s in sites
        ]
        attrs, names, ctx = injury_attributes(
            sites,
            counts,
            injury,
            train,
            cfg.bbox,
            index,
            cfg.ambiguity_margin_m,
            cfg.injury_covariate,
            cfg.model_numeric,
            cfg.model_categorical,
            cfg.injury_smoothing,
            cfg.neighbourhood_m,
            cfg.radius_m,
        )
        d = Design.build(attrs, (*cfg.model_numeric, *names), cfg.model_categorical)
        m = fit(d, counts)
        eb = [
            empirical_bayes(m.mean(r), k, m.alpha)
            for r, k in zip(d.rows, counts, strict=True)
        ]
        injury_counts = [ctx.get(s.id, 0) for s in sites]
        return eb, [float(k) for k in counts], [float(k) for k in injury_counts]

    def official_capture(test):
        return float(sum(test[i] for i in priority))

    bench = []
    # Same information era as the list (made in 2015 from earlier data):
    # train on 2013-2014, outcome fatal crashes, test 2016-2019.
    train = Period(date(2013, 1, 1), date(2014, 12, 31))
    eb, raw, inj = ranking(fatal, train)
    for outcome, yearly in (
        ("fatal crashes", fatal_by_year),
        ("injury crashes", injury_by_year),
    ):
        test = [sum(yearly[y][i] for y in range(2016, 2020)) for i in range(len(sites))]
        bench.append(
            (
                "2016-2019",
                outcome,
                "trained 2013-2014 (fatal outcome)",
                n_list,
                official_capture(test),
                capture(eb, test, n_list),
                capture(inj, test, n_list),
                capture(raw, test, n_list),
                sum(test),
            )
        )
    # Current: KSI (SIRTA), trained 2022-2023, tested 2024-2025.
    train = Period(date(2022, 1, 1), date(2023, 12, 31))
    eb, raw, inj = ranking(ksi, train)
    test_c = site_counts(
        ksi,
        Period(date(2024, 1, 1), date(2025, 12, 31)),
        cfg.bbox,
        index,
        cfg.ambiguity_margin_m,
    )
    test = [test_c.get(s.id, 0) for s in sites]
    bench.append(
        (
            "2024-2025",
            "KSI crashes",
            "trained 2022-2023 (KSI outcome)",
            n_list,
            official_capture(test),
            capture(eb, test, n_list),
            capture(inj, test, n_list),
            capture(raw, test, n_list),
            sum(test),
        )
    )
    write(
        out / "priority_benchmark.csv",
        (
            "test_period",
            "outcome",
            "blindspot_training",
            "list_size",
            "official_list",
            "blindspot_estimate",
            "injury_crash_count",
            "outcome_count",
            "citywide_total",
        ),
        [
            (a, b, c, d, f"{e:.1f}", f"{f:.1f}", f"{g:.1f}", f"{h:.1f}", i)
            for a, b, c, d, e, f, g, h, i in bench
        ],
    )
    print(
        f"treated intersections: {len(treated['intersection'])} by intersection projects, "
        f"{len(treated['corridor'])} by corridors; priority list mapped to {n_list} intersections"
    )
    for e in effects + placebo:
        if e:
            print(
                f"{e.label}: {e.sites} sites, observed {e.observed_after:.0f}, expected {e.expected_after:.1f}, "
                f"change {e.percent_change:+.1f}% (95% {100 * (e.theta_low - 1):+.1f} to {100 * (e.theta_high - 1):+.1f})"
            )
    for row in bench:
        print(row)


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    main(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]))
