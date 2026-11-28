"""Intersections from street networks that publish node ids (Chicago, SF).

Each segment end carries a node id. A node with three or more segment ends
is an intersection; intersections within `consolidate_m` of each other are
merged (single linkage), as for NYC. Segments joining two merged nodes are
internal and not counted as legs.
"""

from __future__ import annotations

import csv
import math
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

from .config import BBox
from .geo import LocalPlane


@dataclass(frozen=True)
class End:
    """One segment end at a node."""

    klass: str
    name: str
    oneway: bool


def derive(
    ends: dict[str, list[End]],
    point: dict[str, tuple[float, float]],
    bbox: BBox,
    consolidate_m: float,
) -> tuple[list[tuple[list[str], float, float]], Counter]:
    """Clusters of intersection nodes: (member node ids, lat, lon)."""
    counts: Counter = Counter()
    nodes = sorted(
        (
            n
            for n, e in ends.items()
            if len(e) >= 3 and bbox.contains(point[n][1], point[n][0])
        ),
        key=lambda n: (point[n], n),
    )
    counts["intersection_nodes"] = len(nodes)
    plane = LocalPlane(bbox)
    xy = [plane.xy(*point[n]) for n in nodes]
    parent = list(range(len(nodes)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    grid: dict[tuple[int, int], list[int]] = defaultdict(list)
    for i, (x, y) in enumerate(xy):
        grid[(math.floor(x / consolidate_m), math.floor(y / consolidate_m))].append(i)
    for (cx, cy), members in grid.items():
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for j in grid.get((cx + dx, cy + dy), ()):
                    for i in members:
                        if i < j and math.dist(xy[i], xy[j]) <= consolidate_m:
                            parent[find(j)] = find(i)
    clusters: dict[int, list[int]] = defaultdict(list)
    for i in range(len(nodes)):
        clusters[find(i)].append(i)
    out = []
    for members in clusters.values():
        ids = [nodes[i] for i in members]
        lat = sum(point[n][0] for n in ids) / len(ids)
        lon = sum(point[n][1] for n in ids) / len(ids)
        if len(members) > 1:
            counts["consolidated_clusters"] += 1
        out.append((ids, lat, lon))
    return out, counts


def legs(ends: dict[str, list[End]], ids: list[str]) -> int:
    total = sum(len(ends[n]) for n in ids)
    return min(max(total - 2 * max(0, len(ids) - 1), 3), 6)


def write(path: Path, columns: tuple[str, ...], rows: list[tuple]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(("intersection_id", "latitude", "longitude", "label", *columns))
        writer.writerows(sorted(rows))
