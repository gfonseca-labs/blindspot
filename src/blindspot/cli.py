"""Command-line entry point."""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

from . import (
    __version__,
    backtest,
    centerline,
    charts,
    chicago,
    config,
    nyc,
    report,
    severity,
    sf,
    site,
)
from .analysis import (
    analyse,
    calibration_factors,
    rank_uncertainty,
    site_counts,
    validate,
)
from .geo import IntersectionIndex, LocalPlane, SegmentIndex
from .model import Design, ModelError
from .records import (
    InputError,
    for_road_user,
    read_collision_rows,
    read_context_rows,
    read_intersections,
    read_segments,
)


def _analyse_all(
    cfg,
    rows,
    sites,
    context,
    out: Path,
    *,
    index=None,
    numeric=None,
    categorical=None,
    offset="",
    site="intersection",
    title="",
):
    """Primary ranking, validation, calibration, uncertainty, outputs, charts."""
    numeric = cfg.model_numeric if numeric is None else numeric
    categorical = cfg.model_categorical if categorical is None else categorical
    covariate = cfg.injury_covariate if context is not None else ""

    def at(period, radius, idx=index):
        return analyse(
            rows,
            sites,
            period,
            cfg.bbox,
            radius,
            cfg.ambiguity_margin_m,
            cfg.alpha,
            numeric,
            categorical,
            context,
            covariate,
            offset,
            idx,
            cfg.injury_smoothing,
            cfg.neighbourhood_m,
        )

    primary = at(cfg.period, cfg.radius_m)
    variants = []
    if index is None:
        variants += [("radius", at(cfg.period, r)) for r in cfg.sensitivity_radii_m]
    variants += [("period", at(p, cfg.radius_m)) for p in cfg.sensitivity_periods]
    checks = validate(
        rows,
        sites,
        cfg.bbox,
        cfg.radius_m,
        cfg.ambiguity_margin_m,
        numeric,
        categorical,
        cfg.validation_splits,
        cfg.validation_top_n,
        context,
        covariate,
        offset,
        index,
        cfg.injury_smoothing,
        cfg.neighbourhood_m,
    )
    factors = calibration_factors(checks, cfg.calibration_splits)
    spread = rank_uncertainty(
        primary,
        cfg.top_n,
        cfg.uncertainty_pool,
        cfg.uncertainty_draws,
        cfg.uncertainty_seed,
        cfg.uncertainty_coefficients,
    )
    out.mkdir(parents=True, exist_ok=True)
    files = {
        name: out / name
        for name in (
            "ranking.csv",
            "exclusions.csv",
            "sensitivity.csv",
            "dispersion.csv",
            "model.csv",
            "validation.csv",
            "calibration.csv",
            "map.svg",
            "map.html",
            "ranking.geojson",
        )
    }
    report.write_ranking(files["ranking.csv"], primary, spread, factors, site)
    report.write_exclusions(files["exclusions.csv"], primary)
    report.write_csv(
        files["sensitivity.csv"],
        report.SENSITIVITY_COLUMNS,
        report.sensitivity_rows(primary, variants, cfg.top_n),
    )
    report.write_dispersion(files["dispersion.csv"], primary)
    report.write_model(files["model.csv"], primary)
    report.write_validation(files["validation.csv"], checks)
    report.write_csv(
        files["calibration.csv"],
        report.CALIBRATION_COLUMNS,
        [(a, b, f"{f:.4f}") for a, b, f in factors],
    )
    report.write_map(
        files["map.svg"], primary, sites, cfg.bbox, cfg.top_n, cfg.credit, title=title
    )
    charts.write_map_html(
        files["map.html"],
        primary,
        spread,
        cfg.top_n,
        title or "Blindspot: KSI crash ranking",
        cfg.credit,
    )
    charts.write_geojson(files["ranking.geojson"], primary, credit=cfg.credit)
    if checks:
        files["validation.svg"] = out / "validation.svg"
        charts.validation_chart(files["validation.svg"], checks)
        files["calibration.svg"] = out / "calibration.svg"
        charts.calibration_chart(files["calibration.svg"], checks)
    if spread is not None:
        files["uncertainty.svg"] = out / "uncertainty.svg"
        charts.uncertainty_chart(files["uncertainty.svg"], primary, spread, cfg.top_n)
    if primary.model is not None and len(primary.model.names) > 1:
        files["coefficients.svg"] = out / "coefficients.svg"
        charts.coefficient_chart(files["coefficients.svg"], primary, site)
    return primary, checks, factors, spread, list(files.values())


def run(config_path: Path, out: Path) -> int:
    cfg = config.load(config_path)
    intersections = read_intersections(cfg.intersections, cfg.bbox)
    rows = read_collision_rows(cfg.collisions)
    context = read_context_rows(cfg.context) if cfg.context else None

    primary, checks, factors, spread, outputs = _analyse_all(
        cfg,
        rows,
        intersections,
        context,
        out,
        title="Intersections with fatal and serious-injury (KSI) crashes",
    )
    extra = {}
    for group in cfg.road_user_groups:
        sub = out / "road_users" / group
        g_rows = for_road_user(rows, group)
        g_context = for_road_user(context, group, context=True) if context else None
        res, g_checks, g_factors, g_spread, g_out = _analyse_all(
            cfg,
            g_rows,
            intersections,
            g_context,
            sub,
            title=f"Intersections with KSI crashes in which a {group} was hurt",
        )
        extra[f"road_user:{group}"] = report.group_summary(
            res, g_checks, g_spread, g_out, out
        )
        outputs += g_out
    if cfg.severity and context is not None:
        extra["severity"] = run_severity(
            cfg, rows, intersections, context, out / "severity"
        )
        outputs += sorted((out / "severity").iterdir())
    if cfg.segments is not None:
        segments, shapes = read_segments(cfg.segments, cfg.bbox)
        plane = LocalPlane(cfg.bbox)
        nodes = IntersectionIndex(intersections, plane, cfg.radius_m)
        seg_index = SegmentIndex(shapes, plane, cfg.radius_m)
        mid_rows = away_from(rows, nodes)
        mid_context = away_from(context, nodes) if context else None
        res, s_checks, s_factors, s_spread, s_out = _analyse_all(
            cfg,
            mid_rows,
            segments,
            mid_context,
            out / "segments",
            index=seg_index,
            numeric=cfg.segment_numeric,
            categorical=cfg.segment_categorical,
            offset=cfg.segment_offset,
            site="segment",
            title="Street segments with KSI crashes away from intersections",
        )
        extra["segments"] = report.group_summary(res, s_checks, s_spread, s_out, out)
        outputs += s_out
    report.write_evidence(
        out / "evidence.json", cfg, primary, outputs, spread, checks, factors, extra
    )

    excluded = sum(primary.excluded.values())
    with_ksi = sum(r.ksi_crashes > 0 for r in primary.ranking)
    print(
        f"{primary.ksi_assigned} KSI crashes assigned to {with_ksi} of "
        f"{primary.intersection_count} intersections; {excluded} records excluded; "
        f"{primary.non_ksi_in_period} non-KSI crashes in period. Outputs in {out}"
    )
    for name, summary in extra.items():
        if "ksi_assigned" in summary:
            print(f"{name}: {summary['ksi_assigned']} KSI crashes assigned")
        else:
            print(
                f"{name}: {summary['unusually_severe']} intersections unusually severe"
            )
    return 0


def run_backtest(config_path: Path, out: Path) -> int:
    cfg = config.load(config_path)
    if not cfg.backtest_years:
        raise config.ConfigError("config has no [backtest] test_years")
    sites = read_intersections(cfg.intersections, cfg.bbox)
    rows = read_collision_rows(cfg.collisions)
    context = read_context_rows(cfg.context) if cfg.context else None
    index = IntersectionIndex(sites, LocalPlane(cfg.bbox), cfg.radius_m)
    scores, calibration = backtest.run(
        rows,
        sites,
        context,
        cfg.bbox,
        index,
        cfg.radius_m,
        cfg.ambiguity_margin_m,
        cfg.model_numeric,
        cfg.model_categorical,
        cfg.injury_covariate,
        cfg.injury_smoothing,
        cfg.neighbourhood_m,
        cfg.backtest_years,
        cfg.backtest_train_years,
        cfg.backtest_top_n,
    )
    out.mkdir(parents=True, exist_ok=True)
    report.write_csv(
        out / "backtest.csv",
        ("test_year", "method", "top_n", "test_ksi_captured", "test_ksi_total"),
        [
            (s.test_year, s.method, s.top_n, f"{s.captured:.4g}", s.test_total)
            for s in scores
        ],
    )
    report.write_csv(
        out / "backtest_calibration.csv",
        (
            "method",
            "test_year",
            "first_rank",
            "last_rank",
            "observed",
            "estimated_per_year",
        ),
        [
            (
                c.method,
                c.test_year,
                c.first_rank,
                c.last_rank,
                c.observed,
                f"{c.estimated:.4g}",
            )
            for c in calibration
        ],
    )
    rows_out = backtest.summary(scores, cfg.backtest_primary_n)
    report.write_csv(out / "backtest_summary.csv", backtest.SUMMARY_COLUMNS, rows_out)
    charts.backtest_chart(out / "backtest.svg", scores, cfg.backtest_primary_n)
    for r in rows_out:
        print(
            ", ".join(
                f"{c}={v}" for c, v in zip(backtest.SUMMARY_COLUMNS, r, strict=True)
            )
        )
    return 0


def run_severity(cfg, rows, sites, context, out: Path) -> dict:
    """Severity ranking, model and persistence check (blindspot.severity)."""
    index = IntersectionIndex(sites, LocalPlane(cfg.bbox), cfg.radius_m)
    design = Design.build(
        [n.attributes for n in sites], cfg.model_numeric, cfg.model_categorical
    )

    def kn(period):
        k = site_counts(rows, period, cfg.bbox, index, cfg.ambiguity_margin_m)
        c = site_counts(context, period, cfg.bbox, index, cfg.ambiguity_margin_m)
        ksi = [k.get(n.id, 0) for n in sites]
        return ksi, [
            max(0, c.get(n.id, 0) - a) + a for n, a in zip(sites, ksi, strict=True)
        ]

    k, n = kn(cfg.period)
    fit = severity.fit_share(design, k, n)
    ranked = severity.rank_severity(sites, design, k, n, fit, cfg.alpha)
    out.mkdir(parents=True, exist_ok=True)
    report.write_csv(
        out / "ranking.csv",
        (
            "rank",
            "intersection_id",
            "label",
            "latitude",
            "longitude",
            "injury_crashes",
            "ksi_crashes",
            "expected_share",
            "eb_share",
            "severity_excess",
            "p_value",
            "q_value",
            "unusually_severe",
        ),
        [
            (
                r.rank,
                r.site_id,
                r.label,
                f"{r.lat:.7f}",
                f"{r.lon:.7f}",
                r.injury_crashes,
                r.ksi_crashes,
                f"{r.expected_share:.5f}",
                f"{r.eb_share:.5f}",
                f"{r.severity_excess:.4f}",
                f"{r.p_value:.6g}",
                f"{r.q_value:.6g}",
                "yes" if r.unusually_severe else "no",
            )
            for r in ranked
        ],
    )
    report.write_csv(
        out / "model.csv",
        ("term", "coefficient", "std_err", "odds_ratio"),
        [
            (name, f"{g:.6g}", f"{se:.6g}", f"{math.exp(g):.6g}")
            for name, g, se in zip(fit.names, fit.gamma, fit.std_err, strict=True)
        ]
        + [("phi (precision)", f"{fit.phi:.6g}", "", "")],
    )
    persist = []
    for train_p, test_p in cfg.calibration_splits or cfg.validation_splits:
        a, b = kn(train_p)
        c, e = kn(test_p)
        for top, observed, expected, scaled in severity.persistence(
            design, a, b, c, e, cfg.validation_top_n
        ):
            persist.append(
                (
                    train_p.label,
                    test_p.label,
                    top,
                    int(observed),
                    f"{expected:.4g}",
                    f"{scaled:.4g}",
                    f"{observed / scaled:.3f}" if scaled else "",
                )
            )
    report.write_csv(
        out / "persistence.csv",
        (
            "train_period",
            "test_period",
            "top_n",
            "test_ksi",
            "test_ksi_expected",
            "test_ksi_expected_citywide_share",
            "observed_to_expected",
        ),
        persist,
    )
    return {
        "phi": fit.phi,
        "citywide_share": sum(k) / sum(n) if sum(n) else None,
        "unusually_severe": sum(r.unusually_severe for r in ranked),
        "persistence": [
            dict(
                zip(
                    (
                        "train",
                        "test",
                        "top_n",
                        "observed",
                        "expected",
                        "expected_scaled",
                        "ratio",
                    ),
                    p,
                    strict=True,
                )
            )
            for p in persist
        ],
    }


def away_from(rows, index) -> list[dict[str, str]]:
    """Rows with usable coordinates and no intersection within the radius."""
    kept = []
    for row in rows:
        try:
            lat, lon = float(row["latitude"]), float(row["longitude"])
        except ValueError:
            continue
        if not index.within(lat, lon):
            kept.append(row)
    return kept


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="blindspot",
        description=(
            "Rank intersections by police-reported fatal and serious-injury crashes and test whether any count is a statistical outlier."
        ),
    )
    parser.add_argument(
        "--version", action="version", version=f"blindspot {__version__}"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    run_parser = sub.add_parser("run", help="screen, assign, rank and write outputs")
    run_parser.add_argument("config", type=Path, help="analysis TOML file")
    run_parser.add_argument("--out", type=Path, required=True, help="output directory")
    nyc_parser = sub.add_parser(
        "prepare-nyc", help="normalize NYC DOT SIRTA records into a collision table"
    )
    nyc_parser.add_argument("sirta", type=Path, help="SIRTA CSV export (xeqp-qz8h)")
    nyc_parser.add_argument(
        "--nypd",
        type=Path,
        help="NYPD crash rows used to locate SIRTA crashes without coordinates",
    )
    nyc_parser.add_argument("--out", type=Path, required=True, help="output CSV")
    nyc_parser.add_argument(
        "--context-out",
        type=Path,
        help="also write every NYPD injury crash here (needs --nypd)",
    )
    val_parser = sub.add_parser(
        "validate-nyc-match",
        help="test the SIRTA-to-NYPD location match on SIRTA rows that have coordinates",
    )
    val_parser.add_argument("sirta", type=Path, help="SIRTA CSV")
    val_parser.add_argument("nypd", type=Path, help="NYPD crash rows CSV")
    val_parser.add_argument("--threshold-m", type=float, default=30.0)
    cscl_parser = sub.add_parser(
        "intersections-nyc",
        help="derive intersection points from NYC Street Centerline (CSCL) segments",
    )
    cscl_parser.add_argument("cscl", type=Path, help="CSCL segments JSON (inkn-q76z)")
    cscl_parser.add_argument(
        "--bbox",
        type=float,
        nargs=4,
        required=True,
        metavar=("MIN_LON", "MIN_LAT", "MAX_LON", "MAX_LAT"),
    )
    cscl_parser.add_argument(
        "--consolidate-m",
        type=float,
        default=15.0,
        help="merge intersection nodes closer than this (default 15)",
    )
    cscl_parser.add_argument("--out", type=Path, required=True, help="output CSV")
    cscl_parser.add_argument(
        "--segments-out", type=Path, help="also write street segments here"
    )
    chi_prep = sub.add_parser(
        "prepare-chicago", help="normalize Chicago crash records (85ca-t3if)"
    )
    chi_prep.add_argument("crashes", type=Path, help="crashes CSV")
    chi_prep.add_argument("--out", type=Path, required=True, help="KSI collision CSV")
    chi_prep.add_argument("--context-out", type=Path, help="every injury crash")
    chi_int = sub.add_parser(
        "intersections-chicago",
        help="derive intersections from Chicago street centerlines (9p6u-2jwe)",
    )
    chi_int.add_argument("centerline", type=Path, help="centerline JSON")
    chi_int.add_argument(
        "--bbox",
        type=float,
        nargs=4,
        required=True,
        metavar=("MIN_LON", "MIN_LAT", "MAX_LON", "MAX_LAT"),
    )
    chi_int.add_argument("--consolidate-m", type=float, default=15.0)
    chi_int.add_argument("--out", type=Path, required=True, help="output CSV")
    sf_prep = sub.add_parser(
        "prepare-sf", help="normalize San Francisco injury crashes (ubvf-ztfx)"
    )
    sf_prep.add_argument("crashes", type=Path, help="crashes CSV")
    sf_prep.add_argument("--out", type=Path, required=True, help="KSI collision CSV")
    sf_prep.add_argument("--context-out", type=Path, help="every injury crash")
    sf_int = sub.add_parser(
        "intersections-sf",
        help="derive intersections from San Francisco streets (3psu-pn9h)",
    )
    sf_int.add_argument("streets", type=Path, help="streets JSON")
    sf_int.add_argument(
        "--bbox",
        type=float,
        nargs=4,
        required=True,
        metavar=("MIN_LON", "MIN_LAT", "MAX_LON", "MAX_LAT"),
    )
    sf_int.add_argument("--consolidate-m", type=float, default=15.0)
    sf_int.add_argument("--out", type=Path, required=True, help="output CSV")
    bt_parser = sub.add_parser(
        "backtest", help="rolling backtest: train on prior years, score each test year"
    )
    bt_parser.add_argument(
        "config", type=Path, help="analysis TOML file with [backtest]"
    )
    bt_parser.add_argument("--out", type=Path, required=True, help="output directory")
    hist = sub.add_parser(
        "prepare-nyc-history",
        help="combine NYPD downloads into injury-crash and fatal-crash tables",
    )
    hist.add_argument("nypd", type=Path, nargs="+", help="NYPD crash CSVs")
    hist.add_argument("--context-out", type=Path, required=True)
    hist.add_argument("--fatal-out", type=Path, required=True)
    site_parser = sub.add_parser(
        "site", help="build a static website from a run's outputs"
    )
    site_parser.add_argument(
        "results", type=Path, help="output directory of `blindspot run`"
    )
    site_parser.add_argument(
        "--site", type=Path, required=True, help="website directory"
    )
    site_parser.add_argument("--title", default="Blindspot", help="site title")
    site_parser.add_argument(
        "--pages", type=int, default=1000, help="intersection pages"
    )
    args = parser.parse_args(argv)

    try:
        if args.command == "site":
            n = site.build(args.results, args.site, args.title, args.pages)
            print(f"site written to {args.site} ({n} intersection pages)")
            return 0
        if args.command == "prepare-nyc-history":
            counts = nyc.prepare_context(
                list(args.nypd), args.context_out, args.fatal_out
            )
            print(", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
            return 0
        if args.command == "backtest":
            return run_backtest(args.config, args.out)
        if args.command in ("prepare-sf", "intersections-sf"):
            if args.command == "prepare-sf":
                counts = sf.prepare(args.crashes, args.out, args.context_out)
            else:
                counts = sf.intersections(
                    args.streets,
                    config.BBox(*args.bbox),
                    args.out,
                    args.consolidate_m,
                )
            for key in sorted(counts):
                print(f"{key}: {counts[key]}")
            return 0
        if args.command in ("prepare-chicago", "intersections-chicago"):
            if args.command == "prepare-chicago":
                counts = chicago.prepare(args.crashes, args.out, args.context_out)
            else:
                counts = chicago.intersections(
                    args.centerline,
                    config.BBox(*args.bbox),
                    args.out,
                    args.consolidate_m,
                )
            for key in sorted(counts):
                print(f"{key}: {counts[key]}")
            return 0
        if args.command == "intersections-nyc":
            segments, counts = centerline.read_segments(args.cscl)
            derived = centerline.derive(
                segments, config.BBox(*args.bbox), args.consolidate_m
            )
            centerline.write_intersections(args.out, derived)
            counts.update(derived.counts)
            if args.segments_out:
                counts.update(
                    centerline.write_segments(
                        args.segments_out, segments, config.BBox(*args.bbox)
                    )
                )
            for key in sorted(counts):
                print(f"{key}: {counts[key]}")
            return 0
        if args.command == "validate-nyc-match":
            summary = nyc.validate(args.sirta, args.nypd, args.threshold_m)
            print(json.dumps(summary, indent=2))
            return 0
        if args.command == "prepare-nyc":
            counts = nyc.prepare(args.sirta, args.out, args.nypd)
            summary = ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))
            print(f"{sum(counts.values())} rows written: {summary}")
            if args.context_out:
                if args.nypd is None:
                    raise InputError("--context-out needs --nypd")
                ctx = nyc.prepare_context(args.nypd, args.context_out)
                print(", ".join(f"{k} {v}" for k, v in sorted(ctx.items())))
            return 0
        return run(args.config, args.out)
    except (config.ConfigError, InputError, ModelError) as exc:
        print(f"blindspot: error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
