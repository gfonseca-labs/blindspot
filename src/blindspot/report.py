"""Write the ranking, exclusions, sensitivity table, evidence record and map."""

from __future__ import annotations

import csv
import hashlib
import json
import math
from pathlib import Path
from xml.sax.saxutils import escape

from . import __version__
from .analysis import RankUncertainty, Result, ValidationRow, top_ids
from .config import BBox, Config
from .geo import LocalPlane
from .records import Intersection

RANKING_COLUMNS = (
    "rank",
    "intersection_id",
    "label",
    "latitude",
    "longitude",
    "ksi_crashes",
    "fatal_crashes",
    "persons_killed",
    "persons_seriously_injured",
    "years_with_ksi",
    "expected_uniform",
    "p_uniform",
    "q_uniform",
    "exceeds_uniform_baseline",
    "p_nb",
    "q_nb",
    "exceeds_nb_baseline",
    "predicted",
    "eb_expected",
    "eb_excess",
    "p_model",
    "q_model",
    "exceeds_model_baseline",
    "p_top_n",
    "rank_p05",
    "rank_p95",
    "other_injury_crashes",
    "calibrated_estimate",
)
SENSITIVITY_COLUMNS = (
    "variant",
    "period",
    "radius_m",
    "ksi_eligible",
    "ksi_assigned",
    "no_intersection_within_radius",
    "ambiguous_intersection",
    "top_n_size",
    "top_n_shared_with_primary",
    "top_n_jaccard",
    "exceeding_uniform_baseline",
    "exceeding_nb_baseline",
    "exceeding_model_baseline",
)
DISPERSION_COLUMNS = (
    "ksi_crashes",
    "intersections_observed",
    "poisson_expected",
    "negative_binomial_expected",
)
MODEL_COLUMNS = ("term", "coefficient", "std_err", "rate_ratio")
VALIDATION_COLUMNS = (
    "train_period",
    "test_period",
    "top_n",
    "test_ksi_captured_raw",
    "test_ksi_captured_predicted",
    "test_ksi_captured_eb",
    "test_ksi_expected_random",
    "train_ksi_total",
    "test_ksi_total",
    "eb_estimate_scaled_to_test",
    "observed_to_estimate",
)
CALIBRATION_COLUMNS = ("first_rank", "last_rank", "observed_to_estimate")
CLAIM_BOUNDARY = (
    "Counts are police-reported killed-or-seriously-injured crash events assigned to "
    "the nearest intersection under the stated radius. Intersections are ranked by "
    "an empirical-Bayes estimate that combines each intersection's count with the "
    "count a negative-binomial model predicts for intersections with the same road "
    "attributes. The attributes are proxies for traffic exposure and design; the "
    "model's coefficients are associations, not causes. An intersection is called "
    "unusual only if its count exceeds that model's prediction at the stated false "
    "discovery rate. Nothing here is adjusted for measured traffic volume, and "
    "nothing establishes that a location is inherently dangerous or that any change "
    "would reduce crashes."
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def write_csv(path: Path, columns: tuple[str, ...], rows: list[tuple]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(columns)
        writer.writerows(rows)


def _uncertainty_cells(u: RankUncertainty | None, node_id: str) -> tuple[str, str, str]:
    if u is None or node_id not in u.p_top:
        return ("", "", "")
    lo, hi = u.rank_interval[node_id]
    return (
        f"{u.p_top[node_id]:.3f}",
        str(lo),
        str(hi) if hi is not None else f">{u.pool}",
    )


def calibration_for(rank: int, factors: list[tuple[int, int, float]]) -> float | None:
    for first, last, factor in factors:
        if first <= rank <= last:
            return factor
    return None


def write_ranking(
    path: Path,
    result: Result,
    uncertainty: RankUncertainty | None = None,
    factors: list[tuple[int, int, float]] | None = None,
    site: str = "intersection",
) -> None:
    def calibrated(r) -> str:
        factor = calibration_for(r.rank, factors or [])
        return "" if factor is None else f"{r.eb_expected * factor:.6g}"

    columns = tuple(
        f"{site}_id" if c == "intersection_id" else c for c in RANKING_COLUMNS
    )
    write_csv(
        path,
        columns,
        [
            (
                r.rank,
                r.intersection.id,
                r.intersection.label,
                f"{r.intersection.lat:.7f}",
                f"{r.intersection.lon:.7f}",
                r.ksi_crashes,
                r.fatal_crashes,
                r.persons_killed,
                r.persons_seriously_injured,
                r.years_with_ksi,
                f"{r.expected_uniform:.6g}",
                f"{r.p_value:.6g}",
                f"{r.q_value:.6g}",
                "yes" if r.exceeds_uniform_baseline else "no",
                f"{r.p_nb:.6g}",
                f"{r.q_nb:.6g}",
                "yes" if r.exceeds_nb_baseline else "no",
                f"{r.predicted:.6g}",
                f"{r.eb_expected:.6g}",
                f"{r.eb_excess:.6g}",
                f"{r.p_model:.6g}",
                f"{r.q_model:.6g}",
                "yes" if r.exceeds_model_baseline else "no",
                *_uncertainty_cells(uncertainty, r.intersection.id),
                "" if r.other_injury_crashes is None else r.other_injury_crashes,
                calibrated(r),
            )
            for r in result.ranking
        ],
    )


def write_exclusions(path: Path, result: Result) -> None:
    write_csv(path, ("crash_id", "reason"), result.exclusions)


def sensitivity_rows(
    primary: Result, variants: list[tuple[str, Result]], top_n: int
) -> list[tuple]:
    base = set(top_ids(primary, top_n))
    rows = []
    for name, res in [("primary", primary), *variants]:
        top = set(top_ids(res, top_n))
        union = base | top
        rows.append(
            (
                name,
                res.period.label,
                f"{res.radius_m:g}",
                res.ksi_eligible,
                res.ksi_assigned,
                res.excluded["no_intersection_within_radius"],
                res.excluded["ambiguous_intersection"],
                len(top),
                len(base & top),
                f"{len(base & top) / len(union):.4f}" if union else "",
                sum(r.exceeds_uniform_baseline for r in res.ranking),
                res.dispersion.intersections_exceeding_nb_baseline
                if res.dispersion
                else "",
                sum(r.exceeds_model_baseline for r in res.ranking),
            )
        )
    return rows


def write_model(path: Path, result: Result) -> None:
    m = result.model
    rows = []
    if m is not None:
        for name, b, se in zip(m.names, m.beta, m.std_err, strict=True):
            rows.append((name, f"{b:.6g}", f"{se:.6g}", f"{math.exp(b):.6g}"))
        rows.append(("alpha (dispersion)", f"{m.alpha:.6g}", "", ""))
    write_csv(path, MODEL_COLUMNS, rows)


def write_validation(path: Path, rows: list[ValidationRow]) -> None:
    write_csv(
        path,
        VALIDATION_COLUMNS,
        [
            (
                r.train.label,
                r.test.label,
                r.top_n,
                f"{r.raw:.4g}",
                f"{r.predicted:.4g}",
                f"{r.eb:.4g}",
                f"{r.random:.4g}",
                r.train_crashes,
                r.test_crashes,
                f"{r.eb_predicted:.4g}",
                f"{r.eb / r.eb_predicted:.3f}" if r.eb_predicted else "",
            )
            for r in rows
        ],
    )


def write_dispersion(path: Path, result: Result) -> None:
    rows = result.dispersion.table if result.dispersion else ()
    write_csv(
        path,
        DISPERSION_COLUMNS,
        [(k, obs, f"{pois:.4f}", f"{nb:.4f}") for k, obs, pois, nb in rows],
    )


def _dispersion_summary(result: Result) -> dict | None:
    d = result.dispersion
    if d is None:
        return None
    return {
        "mean": d.mean,
        "variance": d.variance,
        "variance_to_mean": d.variance / d.mean,
        "negative_binomial_size": d.nb_size,
        "negative_binomial_size_at_search_bound": d.nb_size_at_bound,
        "loglik_poisson": d.poisson_loglik,
        "loglik_negative_binomial": d.nb_loglik,
        "likelihood_ratio_statistic": 2 * (d.nb_loglik - d.poisson_loglik),
        "intersections_exceeding_nb_baseline": d.intersections_exceeding_nb_baseline,
    }


def _summary(result: Result) -> dict:
    d = result.assignment_distances_m
    return {
        "period": {
            "start": result.period.start.isoformat(),
            "end": result.period.end.isoformat(),
        },
        "radius_m": result.radius_m,
        "ambiguity_margin_m": result.ambiguity_margin_m,
        "alpha": result.alpha,
        "intersections": result.intersection_count,
        "collision_rows_read": result.rows_read,
        "duplicate_rows_dropped": result.duplicate_rows_dropped,
        "non_ksi_crashes_in_period": result.non_ksi_in_period,
        "ksi_crashes_eligible_for_assignment": result.ksi_eligible,
        "ksi_crashes_assigned": result.ksi_assigned,
        "excluded": result.excluded,
        "expected_ksi_per_intersection_uniform": result.ksi_assigned
        / result.intersection_count,
        "intersections_with_ksi": sum(r.ksi_crashes > 0 for r in result.ranking),
        "intersections_exceeding_uniform_baseline": sum(
            r.exceeds_uniform_baseline for r in result.ranking
        ),
        "assignment_distance_m": {
            "median": d[len(d) // 2] if d else None,
            "max": d[-1] if d else None,
        },
        "dispersion": _dispersion_summary(result),
        "model": _model_summary(result),
    }


def _model_summary(result: Result) -> dict | None:
    m = result.model
    if m is None:
        return None
    return {
        "terms": list(m.names),
        "alpha": m.alpha,
        "loglik": m.loglik,
        "intersections_exceeding_model_baseline": sum(
            r.exceeds_model_baseline for r in result.ranking
        ),
    }


def _uncertainty_summary(u: RankUncertainty | None, result: Result) -> dict | None:
    if u is None:
        return None
    first = result.ranking[0].intersection.id
    lo, hi = u.rank_interval[first]
    return {
        "top_n": u.top_n,
        "pool": u.pool,
        "draws": u.draws,
        "seed": u.seed,
        "intersections_p_top_n_at_least_0_5": sum(p >= 0.5 for p in u.p_top.values()),
        "intersections_p_top_n_at_least_0_9": sum(p >= 0.9 for p in u.p_top.values()),
        "rank_1_p_top_n": u.p_top[first],
        "rank_1_rank_interval_5_95": [lo, hi if hi is not None else f">{u.pool}"],
        "includes_coefficient_uncertainty": u.coefficients,
    }


def _validation_summary(rows: list[ValidationRow]) -> list[dict]:
    return [
        {
            "train": r.train.label,
            "test": r.test.label,
            "top_n": r.top_n,
            "raw": round(r.raw, 3),
            "model_alone": round(r.predicted, 3),
            "estimate": round(r.eb, 3),
            "estimate_scaled_prediction": round(r.eb_predicted, 3),
        }
        for r in rows
    ]


def group_summary(
    result: Result,
    checks: list[ValidationRow],
    uncertainty: RankUncertainty | None,
    outputs: list[Path],
    root: Path,
) -> dict:
    """Evidence entry for a secondary ranking (road-user group, segments)."""
    return {
        "ksi_assigned": result.ksi_assigned,
        "sites": result.intersection_count,
        "sites_with_ksi": sum(r.ksi_crashes > 0 for r in result.ranking),
        "excluded": result.excluded,
        "model": _model_summary(result),
        "validation": _validation_summary(checks),
        "rank_uncertainty": _uncertainty_summary(uncertainty, result),
        "outputs": {str(p.relative_to(root)): sha256(p) for p in outputs},
    }


def write_evidence(
    path: Path,
    config: Config,
    result: Result,
    outputs: list[Path],
    uncertainty: RankUncertainty | None = None,
    checks: list[ValidationRow] | None = None,
    factors: list[tuple[int, int, float]] | None = None,
    extra: dict | None = None,
) -> None:
    inputs = {
        "collisions": {
            "file": config.collisions.name,
            "sha256": sha256(config.collisions),
        },
        "intersections": {
            "file": config.intersections.name,
            "sha256": sha256(config.intersections),
        },
    }
    for name in ("context", "segments"):
        source = getattr(config, name)
        if source is not None:
            inputs[name] = {"file": source.name, "sha256": sha256(source)}
    record = {
        "tool": "blindspot",
        "version": __version__,
        "inputs": inputs,
        "study_bbox": [
            config.bbox.min_lon,
            config.bbox.min_lat,
            config.bbox.max_lon,
            config.bbox.max_lat,
        ],
        "units": {
            "ranked_quantity": "empirical-Bayes estimate of KSI crash events in the period (a KSI crash has at least one person killed or seriously injured)",
            "persons_columns": "persons killed and persons seriously injured in those crashes",
        },
        "primary": _summary(result),
        "rank_uncertainty": _uncertainty_summary(uncertainty, result),
        "validation": _validation_summary(checks or []),
        "calibration": [
            {"first_rank": a, "last_rank": b, "observed_to_estimate": round(f, 4)}
            for a, b, f in (factors or [])
        ],
        "secondary": extra or {},
        "outputs": {str(p.relative_to(path.parent)): sha256(p) for p in outputs},
        "claim_boundary": CLAIM_BOUNDARY,
        "credit": config.credit,
    }
    path.write_text(
        json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def write_map(
    path: Path,
    result: Result,
    intersections: list[Intersection],
    bbox: BBox,
    top_n: int,
    credit: str = "",
    width: int = 800,
    title: str = "",
) -> None:
    """SVG map of KSI intersections.

    Every intersection with a KSI crash is a faint dot. The top-N by the
    empirical-Bayes estimate (ties at the cut included) are circles with area
    proportional to that estimate; any count unusual against the model is red.
    Hovering a circle shows its label, rank, estimate and count.
    """
    plane = LocalPlane(bbox)
    x0, y0 = plane.xy(bbox.min_lat, bbox.min_lon)
    x1, y1 = plane.xy(bbox.max_lat, bbox.max_lon)
    pad, header, footer = 30, 78, 24 if credit else 0
    scale = (width - 2 * pad) / (x1 - x0)
    height = math.ceil((y1 - y0) * scale + 2 * pad + header + footer)

    def px(lat: float, lon: float) -> tuple[float, float]:
        x, y = plane.xy(lat, lon)
        return (pad + (x - x0) * scale, header + pad + (y1 - y) * scale)

    def radius(value: float) -> float:
        return 2.0 * math.sqrt(max(value, 0.0))

    top = [r for r in result.ranking if r.rank <= top_n]
    unusual = sum(r.exceeds_model_baseline for r in result.ranking)
    with_ksi = sum(r.ksi_crashes > 0 for r in result.ranking)
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" font-family="sans-serif" font-size="11">',
        f'<rect width="{width}" height="{height}" fill="#ffffff"/>',
        f'<text x="{pad}" y="24" font-size="15" font-weight="bold">'
        f"{escape(title or 'Intersections with fatal and serious-injury (KSI) crashes')}, "
        f"{result.period.label}</text>",
        f'<text x="{pad}" y="42">{with_ksi} intersections with at least one KSI '
        f"crash (grey); top {top_n} by estimated KSI crashes, ties included, in blue "
        f"({len(top)}). Circle area is proportional to the estimate.</text>",
        f'<text x="{pad}" y="58">Unusual for intersections with the same road '
        f"attributes (FDR {result.alpha:g}), in red: {unusual}. Assignment radius "
        f"{result.radius_m:g} m. Not adjusted for measured traffic volume.</text>",
    ]
    highlighted = [
        r for r in result.ranking if r.rank <= top_n or r.exceeds_model_baseline
    ]
    shown = {id(r) for r in highlighted}
    for r in result.ranking:
        if r.ksi_crashes > 0 and id(r) not in shown:
            cx, cy = px(r.intersection.lat, r.intersection.lon)
            parts.append(
                f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="1.1" fill="#9a9a9a" '
                'fill-opacity="0.45"/>'
            )
    for r in sorted(highlighted, key=lambda r: (r.eb_expected, r.intersection.id)):
        cx, cy = px(r.intersection.lat, r.intersection.lon)
        colour = "#b2182b" if r.exceeds_model_baseline else "#1f4e99"
        parts.append(
            f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{radius(r.eb_expected):.2f}" '
            f'fill="{colour}" fill-opacity="0.75" stroke="#ffffff" stroke-width="0.6">'
            f"<title>{escape(r.intersection.label)}: rank {r.rank}, estimate "
            f"{r.eb_expected:.1f}, {r.ksi_crashes} KSI crashes</title></circle>"
        )
    legend_x, legend_y = width - pad - 150, header + pad + 10
    parts.append(f'<text x="{legend_x}" y="{legend_y}">Estimated KSI crashes</text>')
    for i, k in enumerate((1, 4, 9)):
        cy = legend_y + 18 + i * 20
        parts.append(
            f'<circle cx="{legend_x + 10}" cy="{cy}" r="{radius(k):.2f}" '
            'fill="#1f4e99" fill-opacity="0.75"/>'
        )
        parts.append(f'<text x="{legend_x + 24}" y="{cy + 4}">{k}</text>')
    if credit:
        parts.append(
            f'<text x="{pad}" y="{height - 12}" font-size="10" fill="#555555">'
            f"{escape(credit)}</text>"
        )
    parts.append("</svg>")
    path.write_text("\n".join(parts) + "\n", encoding="utf-8")
