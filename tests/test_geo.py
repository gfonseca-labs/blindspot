import math
import random
from datetime import date

from blindspot.geo import IntersectionIndex, LocalPlane, assign
from blindspot.records import Intersection, KsiCrash


def haversine(lat1, lon1, lat2, lon2):
    r = 6_371_008.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def oracle(crash, nodes, radius, margin):
    """Independent brute-force reference using great-circle distance."""
    near = sorted(
        (haversine(crash.lat, crash.lon, n.lat, n.lon), n.id)
        for n in nodes
        if haversine(crash.lat, crash.lon, n.lat, n.lon) <= radius
    )
    if not near:
        return None, "no_intersection_within_radius"
    if len(near) > 1 and near[1][0] - near[0][0] < margin:
        return None, "ambiguous_intersection"
    return near[0][1], None


def crash(i, lat, lon):
    return KsiCrash(f"C{i}", date(2023, 1, 1), lat, lon, 0, 1)


def test_index_matches_brute_force_oracle(bbox):
    rng = random.Random(20261109)
    nodes = [
        Intersection(
            f"N{i:03d}", rng.uniform(40.745, 40.755), rng.uniform(-73.995, -73.985), ""
        )
        for i in range(150)
    ]
    crashes = [
        crash(i, rng.uniform(40.745, 40.755), rng.uniform(-73.995, -73.985))
        for i in range(2000)
    ]
    index = IntersectionIndex(sorted(nodes, key=lambda n: n.id), LocalPlane(bbox), 30)
    got = assign(crashes, index, 5)
    mismatches = []
    for a in got:
        expected = oracle(a.crash, nodes, 30, 5)
        if (a.intersection_id, a.reason) != expected:
            # Planar and great-circle distances differ by millimetres; only a
            # crash that sits on a threshold to that precision may disagree.
            d = sorted(haversine(a.crash.lat, a.crash.lon, n.lat, n.lon) for n in nodes)
            near_edge = abs(d[0] - 30) < 0.01 or (len(d) > 1 and abs(d[1] - 30) < 0.01)
            near_margin = len(d) > 1 and abs((d[1] - d[0]) - 5) < 0.01
            if not (near_edge or near_margin):
                mismatches.append(a.crash.id)
    assert mismatches == []
    assert {a.reason for a in got} == {
        None,
        "no_intersection_within_radius",
        "ambiguous_intersection",
    }


def test_projection_error_is_negligible_at_city_scale(bbox):
    plane = LocalPlane(bbox)
    for (lat1, lon1), (lat2, lon2) in [
        ((40.70, -74.02), (40.701, -74.019)),
        ((40.88, -73.75), (40.8803, -73.7502)),
    ]:
        x1, y1 = plane.xy(lat1, lon1)
        x2, y2 = plane.xy(lat2, lon2)
        assert (
            abs(math.hypot(x2 - x1, y2 - y1) - haversine(lat1, lon1, lat2, lon2)) < 0.5
        )


def _single(bbox, offset_m, radius=30.0):
    node = Intersection("A", 40.75, -73.99, "")
    lat = 40.75 + offset_m / (math.pi / 180 * 6_371_008.8)
    index = IntersectionIndex([node], LocalPlane(bbox), radius)
    return assign([crash(0, lat, -73.99)], index, 5)[0]


def test_radius_is_inclusive_and_strict_beyond(bbox):
    assert _single(bbox, 29.999).intersection_id == "A"
    assert _single(bbox, 30.001).reason == "no_intersection_within_radius"


def test_equidistant_intersections_are_ambiguous(bbox):
    nodes = [
        Intersection("A", 40.75, -73.9901, ""),
        Intersection("B", 40.75, -73.9899, ""),
    ]
    index = IntersectionIndex(nodes, LocalPlane(bbox), 30)
    result = assign([crash(0, 40.75, -73.99)], index, 5)[0]
    assert result.intersection_id is None and result.reason == "ambiguous_intersection"


def test_clear_nearest_wins_over_farther_candidate(bbox):
    # A at ~4 m, B at ~21 m: both within radius, separation exceeds margin.
    nodes = [
        Intersection("A", 40.75, -73.99005, ""),
        Intersection("B", 40.75, -73.98975, ""),
    ]
    index = IntersectionIndex(nodes, LocalPlane(bbox), 30)
    assert assign([crash(0, 40.75, -73.99)], index, 5)[0].intersection_id == "A"
