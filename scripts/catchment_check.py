"""Robustness check: count injury crashes within a wider catchment.

Usage: python scripts/catchment_check.py config/nyc.toml

The injury-crash covariate normally counts injury crashes assigned to the
nearest intersection within the radius. Here each intersection instead counts
every injury crash within 50, 75 and 100 m (a crash can count for several
intersections). For each variant it prints the in-sample fit, the number of
intersections flagged as unusual, and the KSI crashes captured by the top N in
each validation split.
"""

import math
import sys
from collections import Counter
from pathlib import Path

from blindspot import config
from blindspot.analysis import site_counts
from blindspot.geo import IntersectionIndex, LocalPlane
from blindspot.model import Design, capture, empirical_bayes, fit
from blindspot.records import (
    read_collision_rows,
    read_context_rows,
    read_intersections,
    screen,
)
from blindspot.stats import benjamini_hochberg, nb_upper_tail

cfg = config.load(Path(sys.argv[1]))
nodes = read_intersections(cfg.intersections, cfg.bbox)
rows = read_collision_rows(cfg.collisions)
ctx = read_context_rows(cfg.context)
plane = LocalPlane(cfg.bbox)
idx = IntersectionIndex(nodes, plane, cfg.radius_m)


def ksi(p):
    t = site_counts(rows, p, cfg.bbox, idx, cfg.ambiguity_margin_m)
    return [t.get(n.id, 0) for n in nodes]


def catch(p, r):
    big = IntersectionIndex(nodes, plane, r)
    s = screen(ctx, p, cfg.bbox)
    t = Counter()
    for c in s.eligible:
        for _, nid in big.within(c.lat, c.lon):
            t[nid] += 1
    return [t.get(n.id, 0) for n in nodes]


def run(train_p, test_p, r):
    tr = ksi(train_p)
    te = ksi(test_p) if test_p else None
    if r == 0:
        t = site_counts(ctx, train_p, cfg.bbox, idx, cfg.ambiguity_margin_m)
        c = [t.get(n.id, 0) for n in nodes]
    else:
        c = catch(train_p, r)
    attrs = [
        {**n.attributes, "inj": str(math.log1p(max(0, ci - k)))}
        for n, ci, k in zip(nodes, c, tr, strict=True)
    ]
    d = Design.build(attrs, cfg.model_numeric + ("inj",), cfg.model_categorical)
    m = fit(d, tr)
    mu = [m.mean(x) for x in d.rows]
    eb = [empirical_bayes(a, k, m.alpha) for a, k in zip(mu, tr, strict=True)]
    if te is None:
        q = benjamini_hochberg(
            [nb_upper_tail(k, a, 1 / m.alpha) for k, a in zip(tr, mu, strict=True)]
        )
        return (
            f"ll={m.loglik:.0f} alpha={m.alpha:.3f} flagged={sum(x <= 0.05 for x in q)}"
        )
    return " ".join(f"{n}:{capture(eb, te, n):.0f}" for n in (50, 100, 200, 500, 1000))


for r in (0, 50, 75, 100):
    print(
        f"catchment {r or 'nearest-30m'}:",
        run(cfg.period, None, r),
        "|",
        run(*cfg.validation_splits[0], r),
        "|",
        run(*cfg.validation_splits[1], r),
        "|",
        run(*cfg.validation_splits[2], r),
        flush=True,
    )
