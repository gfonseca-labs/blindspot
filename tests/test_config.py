import pytest
from conftest import EXAMPLE

from blindspot.config import ConfigError, load

BASE = (EXAMPLE / "config.toml").read_text()


@pytest.mark.parametrize(
    "old, new, message",
    [
        ('end = "2025-12-31"', 'end = "2021-01-01"', "before start"),
        ("radius_m = 30", "radius_m = 0", "radius_m"),
        ("radius_m = 30", "radius_m = true", "radius_m"),
        ("alpha = 0.05", "alpha = 1.5", "alpha"),
        (
            "bbox = [-74.0, 40.74, -73.98, 40.76]",
            "bbox = [-73.98, 40.74, -74.0, 40.76]",
            "bbox",
        ),
        ("radii_m = [10, 50]", "radii_m = [4]", "exceed ambiguity margin"),
        ('collisions = "collisions.csv"', "collisions = 3", "inputs.collisions"),
        ('start = "2022-01-01", end', 'start = "2022-01-32", end', "ISO date"),
        ('credit = "Synthetic', 'credit = 3 # "Synthetic', "report.credit"),
        ("[report]", '[model]\nnumeric = "legs"\n[report]', "model.numeric"),
        (
            "[report]",
            '[model]\nnumeric = ["a"]\ncategorical = ["a"]\n[report]',
            "listed twice",
        ),
        (
            'test = { start = "2024-01-01"',
            'test = { start = "2023-06-01"',
            "overlap",
        ),
        ("top_n = [1, 3]\n", "", "top_n is required"),
        ("[report]", "[uncertainty]\ndraws = -1\n[report]", "uncertainty.draws"),
        ("[report]", "[uncertainty]\npool = 0\n[report]", "uncertainty.pool"),
        ("[report]", '[uncertainty]\nseed = "x"\n[report]', "uncertainty.seed"),
    ],
)
def test_invalid_configs_are_rejected(tmp_path, old, new, message):
    assert old in BASE
    path = tmp_path / "config.toml"
    path.write_text(BASE.replace(old, new, 1))
    with pytest.raises(ConfigError, match=message):
        load(path)


def test_missing_and_malformed_files(tmp_path):
    with pytest.raises(ConfigError, match="not found"):
        load(tmp_path / "none.toml")
    bad = tmp_path / "bad.toml"
    bad.write_text("[inputs\n")
    with pytest.raises(ConfigError, match="invalid TOML"):
        load(bad)


def test_paths_resolve_relative_to_config():
    cfg = load(EXAMPLE / "config.toml")
    assert cfg.collisions == EXAMPLE / "collisions.csv"
    assert cfg.sensitivity_radii_m == (10.0, 50.0) and len(cfg.sensitivity_periods) == 2
