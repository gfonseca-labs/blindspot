import csv
import json
import shutil

from conftest import EXAMPLE

from blindspot.cli import main

OUTPUTS = [
    "calibration.csv",
    "calibration.svg",
    "dispersion.csv",
    "evidence.json",
    "exclusions.csv",
    "map.html",
    "map.svg",
    "model.csv",
    "ranking.csv",
    "ranking.geojson",
    "sensitivity.csv",
    "uncertainty.svg",
    "validation.csv",
    "validation.svg",
]


def test_run_writes_outputs_and_is_byte_reproducible(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    assert main(["run", str(EXAMPLE / "config.toml"), "--out", str(a)]) == 0
    assert main(["run", str(EXAMPLE / "config.toml"), "--out", str(b)]) == 0
    assert sorted(p.name for p in a.iterdir()) == OUTPUTS
    for name in OUTPUTS:
        assert (a / name).read_bytes() == (b / name).read_bytes(), name
    evidence = json.loads((a / "evidence.json").read_text())
    assert evidence["credit"].startswith("Synthetic data")
    assert "Synthetic data: invented records" in (a / "map.svg").read_text()
    assert evidence["primary"]["ksi_crashes_assigned"] == 7
    assert str(tmp_path) not in (a / "evidence.json").read_text()
    lines = (a / "ranking.csv").read_text().splitlines()
    assert lines[1].startswith("1,I1,") and len(lines) == 8  # header + 7
    header = lines[0].split(",")
    assert header[-5:] == [
        "p_top_n",
        "rank_p05",
        "rank_p95",
        "other_injury_crashes",
        "calibrated_estimate",
    ]
    assert evidence["rank_uncertainty"]["draws"] == 1000
    sens = (a / "sensitivity.csv").read_text().splitlines()
    assert len(sens) == 6 and sens[1].startswith("primary,")


def _copy_example(tmp_path):
    for name in ("config.toml", "collisions.csv", "intersections.csv"):
        shutil.copy(EXAMPLE / name, tmp_path / name)
    return tmp_path / "config.toml"


def test_missing_column_fails_with_exit_2(tmp_path, capsys):
    cfg = _copy_example(tmp_path)
    (tmp_path / "collisions.csv").write_text("crash_id,crash_date\nA,2023-01-01\n")
    assert main(["run", str(cfg), "--out", str(tmp_path / "out")]) == 2
    assert "missing columns" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


def test_invalid_config_fails_with_exit_2(tmp_path, capsys):
    cfg = _copy_example(tmp_path)
    cfg.write_text(
        cfg.read_text().replace("ambiguity_margin_m = 5", "ambiguity_margin_m = 40")
    )
    assert main(["run", str(cfg), "--out", str(tmp_path / "out")]) == 2
    assert "ambiguity_margin_m" in capsys.readouterr().err


def test_zero_ksi_input_ranks_every_intersection_at_zero(tmp_path):
    cfg = _copy_example(tmp_path)
    (tmp_path / "collisions.csv").write_text(
        "crash_id,crash_date,latitude,longitude,persons_killed,persons_seriously_injured\n"
        "Z1,2023-01-01,40.75,-73.99,0,0\n"
    )
    assert main(["run", str(cfg), "--out", str(tmp_path / "out")]) == 0
    ranking = list(csv.DictReader((tmp_path / "out" / "ranking.csv").open()))
    assert len(ranking) == 7
    assert {(r["ksi_crashes"], r["eb_expected"]) for r in ranking} == {("0", "0")}
    # No model can be fitted to all-zero counts; model.csv and validation.csv
    # have only their headers.
    assert (tmp_path / "out" / "model.csv").read_text().count("\n") == 1
    assert (tmp_path / "out" / "validation.csv").read_text().count("\n") == 1
