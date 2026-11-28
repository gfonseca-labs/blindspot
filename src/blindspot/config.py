"""Analysis configuration loaded from TOML."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from datetime import date
from pathlib import Path


class ConfigError(ValueError):
    """The configuration file is missing, malformed or inconsistent."""


@dataclass(frozen=True)
class Period:
    start: date
    end: date  # inclusive

    def contains(self, day: date) -> bool:
        return self.start <= day <= self.end

    @property
    def label(self) -> str:
        return f"{self.start.isoformat()}..{self.end.isoformat()}"


@dataclass(frozen=True)
class BBox:
    min_lon: float
    min_lat: float
    max_lon: float
    max_lat: float

    def contains(self, lon: float, lat: float) -> bool:
        return (
            self.min_lon <= lon <= self.max_lon and self.min_lat <= lat <= self.max_lat
        )


@dataclass(frozen=True)
class Config:
    collisions: Path
    intersections: Path
    period: Period
    bbox: BBox
    radius_m: float
    ambiguity_margin_m: float
    alpha: float
    sensitivity_radii_m: tuple[float, ...]
    sensitivity_periods: tuple[Period, ...]
    top_n: int
    credit: str
    model_numeric: tuple[str, ...] = ()
    model_categorical: tuple[str, ...] = ()
    validation_splits: tuple[tuple[Period, Period], ...] = ()
    validation_top_n: tuple[int, ...] = ()
    uncertainty_draws: int = 1000
    uncertainty_pool: int = 2000
    uncertainty_seed: int = 1
    uncertainty_coefficients: bool = False
    context: Path | None = None  # all injury crashes, for injury_covariate
    injury_covariate: str = ""
    calibration_splits: tuple[tuple[Period, Period], ...] = ()
    road_user_groups: tuple[str, ...] = ()
    segments: Path | None = None
    segment_numeric: tuple[str, ...] = ()
    segment_categorical: tuple[str, ...] = ()
    segment_offset: str = ""
    injury_smoothing: bool = False
    neighbourhood_m: float = 0.0
    backtest_years: tuple[int, ...] = ()
    backtest_train_years: int = 2
    backtest_top_n: tuple[int, ...] = ()
    backtest_primary_n: int = 200
    severity: bool = False


def _date(value: object, key: str) -> date:
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    raise ConfigError(f"{key} must be an ISO date (YYYY-MM-DD), got {value!r}")


def _period(raw: object, key: str) -> Period:
    if not isinstance(raw, dict) or set(raw) != {"start", "end"}:
        raise ConfigError(f"{key} must be a table with exactly 'start' and 'end'")
    period = Period(
        _date(raw["start"], f"{key}.start"), _date(raw["end"], f"{key}.end")
    )
    if period.end < period.start:
        raise ConfigError(f"{key}: end {period.end} is before start {period.start}")
    return period


def _positive(raw: dict, key: str) -> float:
    value = raw.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        raise ConfigError(f"{key} must be a positive number, got {value!r}")
    return float(value)


def load(path: Path) -> Config:
    """Read a config file; input paths are resolved relative to the file."""
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ConfigError(f"config file not found: {path}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path}: invalid TOML: {exc}") from exc

    base = path.parent
    inputs = raw.get("inputs", {})
    analysis = raw.get("analysis", {})
    sensitivity = raw.get("sensitivity", {})
    for name in ("collisions", "intersections"):
        if not isinstance(inputs.get(name), str):
            raise ConfigError(f"inputs.{name} must be a path string")
    for name in ("context", "segments"):
        if name in inputs and not isinstance(inputs[name], str):
            raise ConfigError(f"inputs.{name} must be a path string")

    bbox_raw = analysis.get("bbox")
    if (
        not isinstance(bbox_raw, list)
        or len(bbox_raw) != 4
        or not all(isinstance(v, (int, float)) for v in bbox_raw)
    ):
        raise ConfigError("analysis.bbox must be [min_lon, min_lat, max_lon, max_lat]")
    bbox = BBox(*(float(v) for v in bbox_raw))
    if bbox.min_lon >= bbox.max_lon or bbox.min_lat >= bbox.max_lat:
        raise ConfigError("analysis.bbox minimums must be below maximums")

    radius = _positive(analysis, "radius_m")
    margin = _positive(analysis, "ambiguity_margin_m")
    if margin >= radius:
        raise ConfigError("analysis.ambiguity_margin_m must be smaller than radius_m")
    alpha = _positive(analysis, "alpha")
    if alpha >= 1:
        raise ConfigError("analysis.alpha must be below 1")
    top_n = analysis.get("top_n", 10)
    if isinstance(top_n, bool) or not isinstance(top_n, int) or top_n < 1:
        raise ConfigError("analysis.top_n must be a positive integer")
    credit = raw.get("report", {}).get("credit", "")
    if not isinstance(credit, str):
        raise ConfigError("report.credit must be a string")

    model = raw.get("model", {})
    covariates = {}
    for kind in ("numeric", "categorical"):
        names = model.get(kind, [])
        if not isinstance(names, list) or not all(
            isinstance(n, str) and n for n in names
        ):
            raise ConfigError(f"model.{kind} must be a list of column names")
        covariates[kind] = tuple(names)
    injury_covariate = model.get("injury_covariate", "")
    if not isinstance(injury_covariate, str):
        raise ConfigError("model.injury_covariate must be a column name")
    if injury_covariate and "context" not in inputs:
        raise ConfigError("model.injury_covariate needs inputs.context")
    smoothing = model.get("injury_smoothing", False)
    if not isinstance(smoothing, bool):
        raise ConfigError("model.injury_smoothing must be true or false")
    neighbourhood = model.get("neighbourhood_radius_m", 0)
    if (
        isinstance(neighbourhood, bool)
        or not isinstance(neighbourhood, (int, float))
        or neighbourhood < 0
    ):
        raise ConfigError("model.neighbourhood_radius_m must be a non-negative number")
    if (smoothing or neighbourhood) and not injury_covariate:
        raise ConfigError(
            "injury_smoothing and neighbourhood_radius_m need model.injury_covariate"
        )
    overlap = set(covariates["numeric"]) & set(covariates["categorical"])
    if overlap:
        raise ConfigError(
            f"model covariates listed twice: {', '.join(sorted(overlap))}"
        )

    validation = raw.get("validation", {})
    splits_raw = validation.get("splits", [])
    if not isinstance(splits_raw, list):
        raise ConfigError("validation.splits must be a list of tables")
    splits = []
    for i, split in enumerate(splits_raw):
        if not isinstance(split, dict) or set(split) != {"train", "test"}:
            raise ConfigError(
                f"validation.splits[{i}] must have exactly 'train' and 'test'"
            )
        train = _period(split["train"], f"validation.splits[{i}].train")
        test = _period(split["test"], f"validation.splits[{i}].test")
        if train.start <= test.end and test.start <= train.end:
            raise ConfigError(f"validation.splits[{i}]: train and test periods overlap")
        splits.append((train, test))
    top_ns = validation.get("top_n", [])
    if not isinstance(top_ns, list) or not all(
        isinstance(n, int) and not isinstance(n, bool) and n > 0 for n in top_ns
    ):
        raise ConfigError("validation.top_n must be a list of positive integers")
    if splits and not top_ns:
        raise ConfigError("validation.top_n is required when splits are given")
    calibrate = validation.get("calibrate", [])
    if not isinstance(calibrate, list) or not all(
        isinstance(i, int) and not isinstance(i, bool) and 0 <= i < len(splits)
        for i in calibrate
    ):
        raise ConfigError("validation.calibrate must list indexes into splits")

    uncertainty = raw.get("uncertainty", {})
    settings = {}
    for key, default, minimum in (
        ("draws", 1000, 0),
        ("pool", 2000, 1),
        ("seed", 1, 0),
    ):
        value = uncertainty.get(key, default)
        if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
            raise ConfigError(f"uncertainty.{key} must be an integer >= {minimum}")
        settings[key] = value
    coefficients = uncertainty.get("coefficients", False)
    if not isinstance(coefficients, bool):
        raise ConfigError("uncertainty.coefficients must be true or false")

    groups = raw.get("road_users", {}).get("groups", [])
    allowed = ("pedestrian", "cyclist", "motorist")
    if not isinstance(groups, list) or any(g not in allowed for g in groups):
        raise ConfigError(f"road_users.groups must be a list drawn from {allowed}")

    seg = raw.get("segments", {})
    seg_cov = {}
    for kind in ("numeric", "categorical"):
        names = seg.get(kind, [])
        if not isinstance(names, list) or not all(
            isinstance(n, str) and n for n in names
        ):
            raise ConfigError(f"segments.{kind} must be a list of column names")
        seg_cov[kind] = tuple(names)
    seg_offset = seg.get("offset", "")
    if not isinstance(seg_offset, str):
        raise ConfigError("segments.offset must be a column name")
    if seg and "segments" not in inputs:
        raise ConfigError("a [segments] section needs inputs.segments")

    bt = raw.get("backtest", {})
    bt_years = bt.get("test_years", [])
    if not isinstance(bt_years, list) or not all(
        isinstance(y, int) and not isinstance(y, bool) for y in bt_years
    ):
        raise ConfigError("backtest.test_years must be a list of years")
    bt_train = bt.get("train_years", 2)
    bt_top = bt.get("top_n", [50, 100, 200, 500, 1000])
    bt_primary = bt.get("primary_n", 200)
    for key, value in (("train_years", bt_train), ("primary_n", bt_primary)):
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ConfigError(f"backtest.{key} must be a positive integer")
    if not isinstance(bt_top, list) or not all(
        isinstance(n, int) and not isinstance(n, bool) and n > 0 for n in bt_top
    ):
        raise ConfigError("backtest.top_n must be a list of positive integers")

    severity = raw.get("severity", {}).get("enabled", False)
    if not isinstance(severity, bool):
        raise ConfigError("severity.enabled must be true or false")
    if severity and "context" not in inputs:
        raise ConfigError("severity needs inputs.context (injury crashes)")

    radii = sensitivity.get("radii_m", [])
    if not isinstance(radii, list):
        raise ConfigError("sensitivity.radii_m must be a list")
    radii_checked = tuple(
        _positive({"sensitivity.radii_m": r}, "sensitivity.radii_m") for r in radii
    )
    for r in radii_checked:
        if margin >= r:
            raise ConfigError(f"sensitivity radius {r} must exceed ambiguity margin")
    periods = sensitivity.get("periods", [])
    if not isinstance(periods, list):
        raise ConfigError("sensitivity.periods must be a list of tables")

    return Config(
        collisions=base / inputs["collisions"],
        intersections=base / inputs["intersections"],
        period=_period(analysis.get("period"), "analysis.period"),
        bbox=bbox,
        radius_m=radius,
        ambiguity_margin_m=margin,
        alpha=alpha,
        sensitivity_radii_m=radii_checked,
        sensitivity_periods=tuple(
            _period(p, f"sensitivity.periods[{i}]") for i, p in enumerate(periods)
        ),
        top_n=top_n,
        credit=credit.strip(),
        model_numeric=covariates["numeric"],
        model_categorical=covariates["categorical"],
        validation_splits=tuple(splits),
        validation_top_n=tuple(sorted(set(top_ns))),
        uncertainty_draws=settings["draws"],
        uncertainty_pool=settings["pool"],
        uncertainty_seed=settings["seed"],
        uncertainty_coefficients=coefficients,
        context=base / inputs["context"] if "context" in inputs else None,
        injury_covariate=injury_covariate,
        calibration_splits=tuple(splits[i] for i in sorted(set(calibrate))),
        road_user_groups=tuple(groups),
        segments=base / inputs["segments"] if "segments" in inputs else None,
        segment_numeric=seg_cov["numeric"],
        segment_categorical=seg_cov["categorical"],
        segment_offset=seg_offset,
        injury_smoothing=smoothing,
        neighbourhood_m=float(neighbourhood),
        backtest_years=tuple(sorted(set(bt_years))),
        backtest_train_years=bt_train,
        backtest_top_n=tuple(sorted(set(bt_top))),
        backtest_primary_n=bt_primary,
        severity=severity,
    )
