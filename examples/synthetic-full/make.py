"""Regenerate this invented example: python examples/synthetic-full/make.py

A 6 x 6 street grid (about 100 m blocks) with invented attributes, KSI
crashes, injury crashes and road users, drawn from a fixed seed. Not real
crashes or places. It exercises every feature of a run: the injury-crash
covariate, calibration, coefficient uncertainty, road-user rankings and
street segments.
"""

import csv
import math
import random
from pathlib import Path

HERE = Path(__file__).parent
rng = random.Random(7)
LAT0, LON0, STEP = 40.70, -74.00, 0.0009
nodes, segments = [], []
for i in range(6):
    for j in range(6):
        arterial = int(i == 2 or j == 3)
        legs = 4 - (i in (0, 5)) - (j in (0, 5))
        nodes.append(
            (
                f"N{i}{j}",
                LAT0 + i * STEP,
                LON0 + j * STEP * 1.3,
                f"Row {i} & Col {j}",
                max(legs, 3),
                arterial,
            )
        )
for i in range(6):
    for j in range(6):
        for di, dj in ((0, 1), (1, 0)):
            if i + di < 6 and j + dj < 6:
                a = (LAT0 + i * STEP, LON0 + j * STEP * 1.3)
                b = (LAT0 + (i + di) * STEP, LON0 + (j + dj) * STEP * 1.3)
                art = int((di == 0 and i == 2) or (dj == 0 and j == 3))
                segments.append((f"S{i}{j}{'h' if dj else 'v'}", a, b, art))


def poisson(lam):
    k, p, target = 0, 1.0, math.exp(-lam)
    while True:
        p *= rng.random()
        if p <= target:
            return k
        k += 1


ksi, context = [], []
n = 0
for _node_id, lat, lon, _, legs, art in nodes:
    rate = math.exp(-1.2 + 0.3 * (legs - 3) + 1.0 * art + rng.gauss(0, 0.5))
    for year in (2022, 2023, 2024, 2025):
        for _ in range(poisson(rate / 2)):
            n += 1
            day = f"{year}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}"
            user = rng.choice(["pedestrian", "cyclist", "motorist", "motorist"])
            dlat, dlon = rng.uniform(-8e-5, 8e-5), rng.uniform(-8e-5, 8e-5)
            ksi.append(
                (
                    f"K{n:04d}",
                    day,
                    f"{lat + dlat:.7f}",
                    f"{lon + dlon:.7f}",
                    int(rng.random() < 0.1),
                    1,
                    user,
                )
            )
        for _ in range(poisson(rate * 6)):
            n += 1
            day = f"{year}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}"
            flags = [int(rng.random() < p) for p in (0.3, 0.15, 0.7)]
            context.append(
                (
                    f"X{n:05d}",
                    day,
                    f"{lat:.7f}",
                    f"{lon:.7f}",
                    0,
                    1 + poisson(0.3),
                    *flags,
                )
            )
for _seg_id, a, b, art in segments:
    for year in (2022, 2023, 2024, 2025):
        for _ in range(poisson(0.25 + 0.6 * art)):
            n += 1
            t = rng.uniform(0.35, 0.65)
            lat, lon = a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])
            day = f"{year}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}"
            ksi.append(
                (
                    f"K{n:04d}",
                    day,
                    f"{lat:.7f}",
                    f"{lon:.7f}",
                    0,
                    1,
                    rng.choice(["pedestrian", "motorist"]),
                )
            )
            context.append(
                (f"X{n:05d}", day, f"{lat:.7f}", f"{lon:.7f}", 0, 1, 1, 0, 1)
            )
        for _ in range(poisson(2 + 3 * art)):
            n += 1
            t = rng.uniform(0.35, 0.65)
            lat, lon = a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])
            day = f"{year}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}"
            context.append(
                (f"X{n:05d}", day, f"{lat:.7f}", f"{lon:.7f}", 0, 1, 0, 0, 1)
            )


def write(name, header, rows):
    with (HERE / name).open("w", newline="", encoding="utf-8") as h:
        w = csv.writer(h, lineterminator="\n")
        w.writerow(header)
        w.writerows(sorted(rows))


write(
    "collisions.csv",
    (
        "crash_id",
        "crash_date",
        "latitude",
        "longitude",
        "persons_killed",
        "persons_seriously_injured",
        "road_user",
    ),
    ksi,
)
write(
    "injury_crashes.csv",
    (
        "crash_id",
        "crash_date",
        "latitude",
        "longitude",
        "persons_killed",
        "persons_injured",
        "pedestrian",
        "cyclist",
        "motorist",
    ),
    context,
)
write(
    "intersections.csv",
    ("intersection_id", "latitude", "longitude", "label", "legs", "arterial"),
    [(i, f"{a:.7f}", f"{o:.7f}", lab, legs, art) for i, a, o, lab, legs, art in nodes],
)
plane_k = 111_195.0
write(
    "segments.csv",
    (
        "segment_id",
        "latitude",
        "longitude",
        "label",
        "geometry",
        "log_length_km",
        "arterial",
    ),
    [
        (
            s,
            f"{(a[0] + b[0]) / 2:.7f}",
            f"{(a[1] + b[1]) / 2:.7f}",
            f"Segment {s}",
            f"{a[0]:.7f} {a[1]:.7f};{b[0]:.7f} {b[1]:.7f}",
            f"{math.log(math.hypot((a[0] - b[0]) * plane_k, (a[1] - b[1]) * plane_k * math.cos(math.radians(a[0]))) / 1000):.6f}",
            art,
        )
        for s, a, b, art in segments
    ],
)
