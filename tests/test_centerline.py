import json
import math

import pytest

from blindspot.centerline import derive, read_segments
from blindspot.cli import main
from blindspot.config import BBox
from blindspot.records import InputError

BBOX = BBox(-74.0, 40.74, -73.98, 40.76)
M_LAT = 1 / (math.pi / 180 * 6_371_008.8)  # degrees latitude per metre
ORIGIN = (-73.99, 40.75)


def at(dx_m=0.0, dy_m=0.0):
    return (
        round(ORIGIN[0] + dx_m * M_LAT / math.cos(math.radians(40.75)), 7),
        round(ORIGIN[1] + dy_m * M_LAT, 7),
    )


def seg(pid, a, b, rw=1, name="A ST", status="2", lv=("13", "13")):
    return {
        "physicalid": pid,
        "rw_type": str(rw),
        "status": status,
        "full_street_name": name,
        "from_level_code": lv[0],
        "to_level_code": lv[1],
        "the_geom": {"type": "MultiLineString", "coordinates": [[list(a), list(b)]]},
    }


def run(tmp_path, rows, consolidate=15.0):
    path = tmp_path / "cscl.json"
    path.write_text(json.dumps(rows))
    segments, counts = read_segments(path)
    derived = derive(segments, BBOX, consolidate)
    return derived, counts + derived.counts


def plus(cx=0.0, cy=0.0, n=0):
    c = at(cx, cy)
    return [
        seg(n + 1, at(cx - 80, cy), c, name="A ST"),
        seg(n + 2, c, at(cx + 80, cy), name="A ST"),
        seg(n + 3, at(cx, cy - 80), c, name="1 AVE"),
        seg(n + 4, c, at(cx, cy + 80), name="1 AVE"),
    ]


def test_four_way_and_t_junctions(tmp_path):
    rows = plus() + [
        seg(10, at(300, -80), at(300, 0), name="2 AVE"),
        seg(11, at(220, 0), at(300, 0)),
        seg(12, at(300, 0), at(380, 0)),
    ]
    d, _ = run(tmp_path, rows)
    labels = sorted(r[3] for r in d.intersections)
    assert labels == ["1 AVE & A ST", "2 AVE & A ST"]


def test_bend_and_dead_end_are_not_intersections(tmp_path):
    rows = [seg(1, at(-80), at(0), name="A ST"), seg(2, at(0), at(80), name="B ST")]
    d, _ = run(tmp_path, rows)
    assert d.intersections == []


def test_overpass_levels_do_not_join(tmp_path):
    c = at()
    rows = [
        seg(1, at(-80), c),
        seg(2, c, at(80)),
        seg(3, at(0, -80), c, rw=2, name="HWY", lv=("17", "17")),
        seg(4, c, at(0, 80), rw=2, name="HWY", lv=("17", "17")),
    ]
    d, counts = run(tmp_path, rows)
    assert d.intersections == []
    assert counts["segments_kept"] == 4


def test_highway_merge_excluded_but_ramp_terminal_kept(tmp_path):
    merge = at(0, 0)
    terminal = at(0, 500)
    rows = [
        seg(1, at(-80, 0), merge, rw=2, name="HWY"),
        seg(2, merge, at(80, 0), rw=2, name="HWY"),
        seg(3, merge, at(0, 420), rw=9, name="EXIT"),
        seg(4, at(0, 420), terminal, rw=9, name="EXIT"),
        seg(5, at(-80, 500), terminal, name="B ST"),
        seg(6, terminal, at(80, 500), name="B ST"),
    ]
    d, counts = run(tmp_path, rows)
    assert [r[3] for r in d.intersections] == ["B ST & EXIT"]
    assert counts["nodes_without_street"] == 1


def test_excluded_types_and_status_do_not_add_degree(tmp_path):
    c = at()
    rows = [
        seg(1, at(-80), c),
        seg(2, c, at(80)),
        seg(3, c, at(0, 80), rw=6, name="PATH"),
        seg(4, c, at(0, -80), rw=13, name="U TURN"),
        seg(5, c, at(0, 60), status="3", name="PAPER ST"),
    ]
    d, counts = run(tmp_path, rows)
    assert d.intersections == []
    assert (
        counts["dropped_non_vehicular"] == 2 and counts["dropped_not_constructed"] == 1
    )


def test_divided_road_nodes_consolidate_to_centroid(tmp_path):
    # Cross street 1 AVE meets two carriageways of BLVD 12 m apart.
    north, south = at(0, 6), at(0, -6)
    rows = [
        seg(1, at(-80, 6), north, name="BLVD"),
        seg(2, north, at(80, 6), name="BLVD"),
        seg(3, at(-80, -6), south, name="BLVD"),
        seg(4, south, at(80, -6), name="BLVD"),
        seg(5, at(0, 80), north, name="1 AVE"),
        seg(6, north, south, name="1 AVE"),
        seg(7, south, at(0, -80), name="1 AVE"),
    ]
    d, counts = run(tmp_path, rows)
    assert len(d.intersections) == 1
    _, lat, lon, label, _ = d.intersections[0]
    assert label == "1 AVE & BLVD"
    assert lat == pytest.approx(ORIGIN[1], abs=1e-7) and lon == pytest.approx(
        ORIGIN[0], abs=1e-7
    )
    assert counts["consolidated_clusters"] == 1 and counts["nodes_merged"] == 2
    # With a 5 m distance they stay separate.
    d5, _ = run(tmp_path, rows, consolidate=5.0)
    assert len(d5.intersections) == 2


def test_chained_clusters_are_counted(tmp_path):
    rows = plus(0, 0, 0) + plus(12, 0, 10) + plus(24, 0, 20) + plus(36, 0, 30)
    d, counts = run(tmp_path, rows)
    assert len(d.intersections) == 1
    assert counts["clusters_wider_than_2x"] == 1


def test_output_is_independent_of_input_order(tmp_path):
    rows = plus() + plus(300, 0, 10) + plus(0, 300, 20)
    a, _ = run(tmp_path, rows)
    b, _ = run(tmp_path, list(reversed(rows)))
    assert a.intersections == b.intersections and len(a.intersections) == 3


def test_invalid_input(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{")
    with pytest.raises(InputError, match="not valid JSON"):
        read_segments(bad)
    bad.write_text("{}")
    with pytest.raises(InputError, match="JSON list"):
        read_segments(bad)


def test_cli_writes_readable_intersections(tmp_path, capsys):
    (tmp_path / "c.json").write_text(json.dumps(plus()))
    out = tmp_path / "i.csv"
    args = [
        "intersections-nyc",
        str(tmp_path / "c.json"),
        "--out",
        str(out),
        "--bbox",
        "-74.0",
        "40.74",
        "-73.98",
        "40.76",
    ]
    assert main(args) == 0
    assert "intersections: 1" in capsys.readouterr().out
    from blindspot.records import read_intersections

    nodes = read_intersections(out, BBOX)
    assert len(nodes) == 1 and nodes[0].label == "1 AVE & A ST"


def test_intersection_attributes(tmp_path):
    c = at()
    rows = [
        seg(1, at(-80), c, name="A ST"),
        seg(2, c, at(80), name="A ST"),
        seg(3, at(0, -80), c, name="1 AVE"),
        seg(4, c, at(0, 80), name="1 AVE"),
    ]
    rows[0].update(
        number_travel_lanes="2",
        streetwidth="34",
        posted_speed="25",
        trafdir="TW",
        boroughcode="1",
    )
    rows[1].update(
        number_travel_lanes="2",
        streetwidth="34",
        posted_speed="25",
        trafdir="TW",
        boroughcode="1",
    )
    rows[2].update(
        number_travel_lanes="3",
        streetwidth="60",
        posted_speed="30",
        trafdir="FT",
        truck_route_type="2",
        boroughcode="1",
    )
    rows[3].update(
        number_travel_lanes="3",
        streetwidth="60",
        trafdir="FT",
        bike_lane="2",
        boroughcode="3",
    )
    d, _ = run(tmp_path, rows)
    attrs = d.intersections[0][4]
    assert attrs == {
        "legs": "4",
        "max_lanes": "3",
        "sum_lanes": "10",
        "log_width": f"{math.log(60):.6f}",
        "max_speed": "30",
        "oneway": "2",
        "truck_route": "1",
        "bike_lane": "1",
        "highway": "0",
        "borough": "Manhattan",
    }


def test_attribute_defaults_and_divided_road_legs(tmp_path):
    # Cross street meets both carriageways; the connector between them is
    # inside the intersection and is not a leg.
    north, south = at(0, 6), at(0, -6)
    rows = [
        seg(1, at(-80, 6), north, name="BLVD"),
        seg(2, north, at(80, 6), name="BLVD"),
        seg(3, at(-80, -6), south, name="BLVD"),
        seg(4, south, at(80, -6), name="BLVD"),
        seg(5, at(0, 80), north, name="1 AVE"),
        seg(6, north, south, name="1 AVE"),
        seg(7, south, at(0, -80), name="1 AVE"),
    ]
    d, _ = run(tmp_path, rows)
    attrs = d.intersections[0][4]
    assert attrs["legs"] == "6"
    assert (attrs["max_lanes"], attrs["sum_lanes"], attrs["max_speed"]) == (
        "2",
        "0",
        "25",
    )
    assert attrs["log_width"] == f"{math.log(30):.6f}" and attrs["borough"] == "Unknown"
