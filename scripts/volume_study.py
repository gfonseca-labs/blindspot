"""Does measured traffic volume add anything, where it is measured?

Usage: python scripts/volume_study.py config/nyc.toml data/nyc/atvc.json OUT.json

On the intersections that have an NYC DOT automated traffic count on an
approach (see blindspot.volume), fit the configured model with and without
log(daily volume) and compare: likelihood (in-sample) and, for each two-year
validation split, KSI crashes captured by the top N of the subset in the
other period. Prints a Markdown table and writes the numbers as JSON.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

from blindspot import config
from blindspot.analysis import site_counts, with_injury_covariate
from blindspot.geo import IntersectionIndex, LocalPlane, SegmentIndex
from blindspot.model import Design, capture, empirical_bayes, fit
from blindspot.records import (
    read_collision_rows,
    read_context_rows,
    read_intersections,
    read_segments,
)
from blindspot.volume import attach, daily_volumes

TOP = (10, 25, 50, 100)


def main(cfg_path: Path, atvc: Path, out: Path) -> None:
    cfg = config.load(cfg_path)
    nodes = read_intersections(cfg.intersections, cfg.bbox)
    rows = read_collision_rows(cfg.collisions)
    context = read_context_rows(cfg.context) if cfg.context else None
    segments, shapes = read_segments(cfg.segments, cfg.bbox)
    plane = LocalPlane(cfg.bbox)
    node_index = IntersectionIndex(nodes, plane, cfg.radius_m)
    seg_index = SegmentIndex(shapes, plane, cfg.radius_m)
    counts = daily_volumes(atvc)
    volume = attach(counts, segments, shapes, seg_index, node_index)
    subset = [n for n in nodes if volume.get(n.id, 0) > 0]
    print(
        f"{len(counts)} count locations; {len(subset)} intersections with a measured "
        f"daily volume (of {len(nodes)})"
    )

    def counts_for(period, idx=node_index, data=rows):
        tally = site_counts(data, period, cfg.bbox, idx, cfg.ambiguity_margin_m)
        return [tally.get(n.id, 0) for n in subset]

    def design(period, ksi, with_volume):
        numeric = cfg.model_numeric
        attrs = [n.attributes for n in subset]
        if cfg.injury_covariate and context is not None:
            ctx = site_counts(
                context, period, cfg.bbox, node_index, cfg.ambiguity_margin_m
            )
            attrs = with_injury_covariate(subset, cfg.injury_covariate, ctx, ksi)
            numeric = (*numeric, cfg.injury_covariate)
        if with_volume:
            attrs = [
                {**a, "log_daily_volume": f"{math.log(volume[n.id]):.6f}"}
                for a, n in zip(attrs, subset, strict=True)
            ]
            numeric = (*numeric, "log_daily_volume")
        # Boroughs with few counted sites make the categorical unstable.
        return Design.build(attrs, numeric, ())

    results = {"intersections_with_volume": len(subset), "count_locations": len(counts)}
    full = counts_for(cfg.period)
    results["ksi_crashes_on_subset"] = sum(full)
    fits = {}
    for with_volume in (False, True):
        m = fit(design(cfg.period, full, with_volume), full)
        fits[with_volume] = m
    m = fits[True]
    i = m.names.index("log_daily_volume")
    results["in_sample"] = {
        "loglik_without_volume": fits[False].loglik,
        "loglik_with_volume": fits[True].loglik,
        "likelihood_ratio": 2 * (fits[True].loglik - fits[False].loglik),
        "volume_coefficient": m.beta[i],
        "volume_std_err": m.std_err[i],
        "rate_ratio_per_doubling": 2 ** m.beta[i],
        "alpha_without": fits[False].alpha,
        "alpha_with": fits[True].alpha,
    }
    splits = []
    for train_p, test_p in cfg.calibration_splits or cfg.validation_splits[:2]:
        train, test = counts_for(train_p), counts_for(test_p)
        entry = {"train": train_p.label, "test": test_p.label, "test_ksi": sum(test)}
        entry["raw"] = {
            n: capture([float(k) for k in train], test, n)
            for n in TOP
            if n <= len(subset)
        }
        for with_volume in (False, True):
            d = design(train_p, train, with_volume)
            model = fit(d, train)
            mu = [model.mean(r) for r in d.rows]
            eb = [
                empirical_bayes(x, k, model.alpha)
                for x, k in zip(mu, train, strict=True)
            ]
            entry["with_volume" if with_volume else "without_volume"] = {
                n: capture(eb, test, n) for n in TOP if n <= len(subset)
            }
        splits.append(entry)
    results["validation"] = splits
    out.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")

    r = results["in_sample"]
    print(
        f"\nKSI crashes on these intersections, {cfg.period.label}: "
        f"{results['ksi_crashes_on_subset']}"
    )
    print(
        f"Volume rate ratio per doubling: {r['rate_ratio_per_doubling']:.2f} "
        f"(coefficient {r['volume_coefficient']:.3f}, s.e. {r['volume_std_err']:.3f}); "
        f"likelihood-ratio statistic {r['likelihood_ratio']:.1f}"
    )
    print("\n| split | top N | raw count | estimate without volume | with volume |")
    print("|---|---|---|---|---|")
    for s in splits:
        for n in s["without_volume"]:
            print(
                f"| {s['train']} → {s['test']} | {n} | {s['raw'][n]:.1f} | "
                f"{s['without_volume'][n]:.1f} | {s['with_volume'][n]:.1f} |"
            )


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    main(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]))
