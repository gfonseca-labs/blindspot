"""Collision-to-intersection assignment.

Coordinates are projected to a local equirectangular plane centred on the
study area. Over a city-sized area (tens of kilometres) the distance error is
far below the metre-scale geocoding error of police crash locations, and the
projection needs no external library.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass

from .config import BBox
from .records import Intersection, KsiCrash

EARTH_RADIUS_M = 6_371_008.8


class LocalPlane:
    def __init__(self, bbox: BBox):
        self.lat0 = (bbox.min_lat + bbox.max_lat) / 2
        self.lon0 = (bbox.min_lon + bbox.max_lon) / 2
        self._k = math.pi / 180 * EARTH_RADIUS_M
        self._cos = math.cos(math.radians(self.lat0))

    def xy(self, lat: float, lon: float) -> tuple[float, float]:
        return ((lon - self.lon0) * self._k * self._cos, (lat - self.lat0) * self._k)


@dataclass(frozen=True)
class Assignment:
    crash: KsiCrash
    intersection_id: str | None
    distance_m: float | None
    reason: str | None  # exclusion reason when intersection_id is None


class IntersectionIndex:
    """Uniform grid of intersections with cell size equal to the search radius."""

    def __init__(
        self, intersections: list[Intersection], plane: LocalPlane, radius_m: float
    ):
        self.plane = plane
        self.radius = radius_m
        self.cells: dict[tuple[int, int], list[tuple[str, float, float]]] = defaultdict(
            list
        )
        for node in intersections:
            x, y = plane.xy(node.lat, node.lon)
            self.cells[self._cell(x, y)].append((node.id, x, y))

    def _cell(self, x: float, y: float) -> tuple[int, int]:
        return (math.floor(x / self.radius), math.floor(y / self.radius))

    def within(self, lat: float, lon: float) -> list[tuple[float, str]]:
        """(distance_m, id) for every intersection within the radius, nearest first."""
        x, y = self.plane.xy(lat, lon)
        cx, cy = self._cell(x, y)
        found = []
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for node_id, nx, ny in self.cells.get((cx + dx, cy + dy), ()):
                    d = math.hypot(nx - x, ny - y)
                    if d <= self.radius:
                        found.append((d, node_id))
        return sorted(found)


def assign(
    crashes: list[KsiCrash], index: IntersectionIndex, ambiguity_margin_m: float
) -> list[Assignment]:
    """Assign each crash to its nearest intersection within the radius.

    A crash is ambiguous, and left unassigned, when the second-nearest
    intersection is also within the radius and less than the margin farther
    away than the nearest. Splitting such crashes would hide the ambiguity.
    """
    result = []
    for crash in crashes:
        candidates = index.within(crash.lat, crash.lon)
        if not candidates:
            result.append(
                Assignment(crash, None, None, "no_intersection_within_radius")
            )
        elif (
            len(candidates) > 1
            and candidates[1][0] - candidates[0][0] < ambiguity_margin_m
        ):
            result.append(
                Assignment(crash, None, candidates[0][0], "ambiguous_intersection")
            )
        else:
            distance, node_id = candidates[0]
            result.append(Assignment(crash, node_id, distance, None))
    return result


def _point_segment(px, py, ax, ay, bx, by) -> float:
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    t = (
        0.0
        if length2 == 0
        else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / length2))
    )
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


class SegmentIndex:
    """Street segments (polylines) for nearest-segment assignment."""

    def __init__(
        self,
        shapes: dict[str, list[tuple[float, float]]],
        plane: LocalPlane,
        radius_m: float,
    ):
        self.plane = plane
        self.radius = radius_m
        self.lines: dict[str, list[tuple[float, float]]] = {}
        self.cells: dict[tuple[int, int], set[str]] = defaultdict(set)
        for seg_id, points in shapes.items():
            xy = [plane.xy(lat, lon) for lat, lon in points]
            self.lines[seg_id] = xy
            xs, ys = [p[0] for p in xy], [p[1] for p in xy]
            for cx in range(
                math.floor(min(xs) / radius_m) - 1, math.floor(max(xs) / radius_m) + 2
            ):
                for cy in range(
                    math.floor(min(ys) / radius_m) - 1,
                    math.floor(max(ys) / radius_m) + 2,
                ):
                    self.cells[(cx, cy)].add(seg_id)

    def within(self, lat: float, lon: float) -> list[tuple[float, str]]:
        """(distance_m, id) for every segment within the radius, nearest first."""
        x, y = self.plane.xy(lat, lon)
        cell = (math.floor(x / self.radius), math.floor(y / self.radius))
        found = []
        for seg_id in self.cells.get(cell, ()):
            pts = self.lines[seg_id]
            d = min(
                _point_segment(x, y, *pts[i], *pts[i + 1]) for i in range(len(pts) - 1)
            )
            if d <= self.radius:
                found.append((d, seg_id))
        return sorted(found)
