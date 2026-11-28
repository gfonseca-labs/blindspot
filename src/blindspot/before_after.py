"""Empirical-Bayes before/after evaluation of street projects (Hauer 1997).

Treated intersections are compared with what they would have recorded without
treatment. For each treated intersection i completed in year Y:

- before: the `window` full years before Y; after: the `window` years after Y.
  Year Y itself is left out (construction).
- A negative-binomial model on attributes, fitted to all never-treated
  intersections' counts over every year, gives each intersection's expected
  count mu_i; citywide year factors f_y, from the never-treated intersections,
  spread it over years: mu_iy = mu_i f_y. So the comparison absorbs
  citywide trends such as 2020.
- EB_before = w mu_b + (1 - w) K_b with w = 1 / (1 + alpha mu_b); this
  corrects for regression to the mean (projects go where crashes were high).
- Expected after without treatment: pi_i = EB_before (mu_a / mu_b), with
  variance (mu_a / mu_b)^2 (1 - w) EB_before.

Summed over treated intersections (lambda observed after, pi expected), the
index of effectiveness is theta = (lambda / pi) / (1 + Var(pi) / pi^2), with
Var(theta) = theta^2 (1/lambda + Var(pi)/pi^2) / (1 + Var(pi)/pi^2)^2. theta
below 1 means fewer crashes than expected; 100 (theta - 1) is the percent
change.

The placebo check applies the same method to never-treated intersections
with randomly assigned "completion" years: theta should be near 1.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

from .model import Design, fit


@dataclass(frozen=True)
class Effect:
    label: str
    sites: int
    observed_after: float
    expected_after: float
    theta: float
    theta_low: float
    theta_high: float

    @property
    def percent_change(self) -> float:
        return 100 * (self.theta - 1)


def _effect(label, items) -> Effect | None:
    """items: (observed_after, expected_after, var_expected) per site."""
    if not items:
        return None
    lam = sum(o for o, _, _ in items)
    pi = sum(e for _, e, _ in items)
    var = sum(v for _, _, v in items)
    if pi <= 0 or lam <= 0:
        return Effect(
            label, len(items), lam, pi, float("nan"), float("nan"), float("nan")
        )
    r = var / (pi * pi)
    theta = (lam / pi) / (1 + r)
    sd = math.sqrt(theta * theta * (1 / lam + r) / (1 + r) ** 2)
    return Effect(
        label, len(items), lam, pi, theta, theta - 1.96 * sd, theta + 1.96 * sd
    )


def evaluate(
    sites,
    yearly: dict[int, list[int]],
    treated: dict[int, int],
    numeric: tuple[str, ...],
    categorical: tuple[str, ...],
    window: int = 3,
    label: str = "",
    placebo_seed: int | None = None,
    excluded: set[int] | None = None,
) -> tuple[Effect | None, list[tuple]]:
    """`yearly`: year -> count per site; `treated`: site index -> completion year.

    With `placebo_seed`, the treated set is replaced by never-treated sites
    with random completion years drawn from the treated years, one per
    treated site. `excluded` (default: the treated sites) are left out of the
    untreated reference group, so sites treated by other projects do not
    count as untreated.
    """
    years = sorted(yearly)
    skip = set(treated) | (excluded or set())
    never = [i for i in range(len(sites)) if i not in skip]
    design = Design.build([sites[i].attributes for i in never], numeric, categorical)
    totals = [sum(yearly[y][i] for y in years) for i in never]
    model = fit(design, totals)
    full = Design.build([s.attributes for s in sites], numeric, categorical)
    mu_total = [model.mean(r) for r in full.rows]
    ref_total = sum(totals)
    factor = {y: sum(yearly[y][i] for i in never) / ref_total for y in years}

    chosen = treated
    if placebo_seed is not None:
        rng = random.Random(placebo_seed)
        years_pool = sorted(treated.values())
        chosen = {i: rng.choice(years_pool) for i in rng.sample(never, len(treated))}

    items, rows = [], []
    for i, y in sorted(chosen.items()):
        before = [b for b in range(y - window, y) if b in factor]
        after = [a for a in range(y + 1, y + 1 + window) if a in factor]
        if len(before) < window or len(after) < window:
            continue
        k_b = sum(yearly[b][i] for b in before)
        k_a = sum(yearly[a][i] for a in after)
        mu_b = mu_total[i] * sum(factor[b] for b in before)
        mu_a = mu_total[i] * sum(factor[a] for a in after)
        w = 1 / (1 + model.alpha * mu_b)
        eb_b = w * mu_b + (1 - w) * k_b
        ratio = mu_a / mu_b
        expected = eb_b * ratio
        var = ratio * ratio * (1 - w) * eb_b
        items.append((k_a, expected, var))
        rows.append(
            (sites[i].id, sites[i].label, y, k_b, f"{eb_b:.4g}", k_a, f"{expected:.4g}")
        )
    return _effect(label, items), rows
