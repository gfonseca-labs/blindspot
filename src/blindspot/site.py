"""Build a static website from a run's outputs.

`blindspot site OUT_DIR --title ... --site SITE_DIR` writes:

- index.html: what the ranking is, headline numbers from evidence.json, the
  charts, and the top 100 with links;
- i/<id>.html: one page for each of the top `pages` intersections, with its
  numbers, rank range, road-user ranks, severity and a locator map;
- map.html, the charts and ranking.csv / ranking.geojson, copied.

Plain HTML and CSS, no scripts beyond the copied map, no external resources.
Nothing is uploaded: publishing the folder is a separate decision.
"""

from __future__ import annotations

import csv
import json
import shutil
from html import escape
from pathlib import Path

CSS = """
:root{--bg:#fff;--fg:#1d1d1d;--muted:#5f6368;--line:#e3e3e3;--accent:#1f4e99;--panel:#f6f7f9}
@media (prefers-color-scheme:dark){:root{--bg:#121212;--fg:#ececec;--muted:#a3a3a3;--line:#333;--accent:#7aa7ef;--panel:#1c1c1c}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.55 system-ui,sans-serif}
main{max-width:960px;margin:0 auto;padding:24px 16px 64px}h1{font-size:28px;line-height:1.2;margin:8px 0 12px}
h2{font-size:20px;margin:36px 0 10px}a{color:var(--accent)}p,li{max-width:70ch}.muted{color:var(--muted);font-size:14px}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin:20px 0}
.stat{background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:12px 14px}
.stat b{display:block;font-size:24px}.stat span{color:var(--muted);font-size:13px}
table{border-collapse:collapse;width:100%;font-size:14px}th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line)}
th{color:var(--muted);font-weight:600}td.n{text-align:right;font-variant-numeric:tabular-nums}
.scroll{overflow-x:auto}figure{margin:16px 0}figure img{max-width:100%;height:auto;background:#fff;border:1px solid var(--line);border-radius:6px}
nav{font-size:14px;margin-bottom:8px}.note{background:var(--panel);border-left:3px solid var(--accent);padding:10px 14px;margin:16px 0}
"""


def _page(title: str, body: str, root: str = "") -> str:
    return (
        '<!doctype html>\n<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f'<title>{escape(title)}</title><link rel="stylesheet" href="{root}style.css">'
        f"</head><body><main>{body}</main></body></html>\n"
    )


def nice(label: str) -> str:
    """Street-name casing: 'W 42 ST & 12TH AVE' -> 'W 42 St & 12th Ave'."""
    words = []
    for word in label.split(" "):
        if word[:1].isdigit():
            words.append(word.lower())
        elif (
            len(word) <= 2
            and word.isalpha()
            and word.upper() in {"N", "S", "E", "W", "NE", "NW", "SE", "SW"}
        ):
            words.append(word.upper())
        elif words and word.lower() in {"of", "the", "and", "at", "on", "to"}:
            words.append(word.lower())
        else:
            words.append(word[:1].upper() + word[1:].lower())
    return " ".join(words)


def _read(path: Path) -> list[dict[str, str]]:
    return list(csv.DictReader(path.open(encoding="utf-8"))) if path.exists() else []


def _num(text: str, digits: int = 1) -> str:
    try:
        return f"{float(text):.{digits}f}"
    except ValueError:
        return "—"


class _Locator:
    """One shared city map (city.svg) and a marker overlay per page."""

    def __init__(self, points: list[tuple[float, float]]):
        lats = [p[0] for p in points]
        lons = [p[1] for p in points]
        self.a, self.b, self.c, self.d = min(lats), max(lats), min(lons), max(lons)
        self.w = 320
        aspect = (self.b - self.a) / max((self.d - self.c) * 0.76, 1e-9)
        self.h = round(min(max(self.w * aspect, 160), 420))
        self.points = points

    def xy(self, lat: float, lon: float) -> tuple[float, float]:
        x = 10 + (lon - self.c) / (self.d - self.c) * (self.w - 20)
        y = 10 + (self.b - lat) / (self.b - self.a) * (self.h - 20)
        return x, y

    def city_svg(self) -> str:
        dots = "".join(
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="0.8" fill="#9a9a9a"/>'
            for x, y in (self.xy(*p) for p in self.points)
        )
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.w} {self.h}" '
            f'width="{self.w}" height="{self.h}"><rect width="{self.w}" height="{self.h}" '
            f'fill="#ffffff"/>{dots}</svg>\n'
        )

    def marker(self, lat: float, lon: float, root: str) -> str:
        x, y = self.xy(lat, lon)
        return (
            f'<svg viewBox="0 0 {self.w} {self.h}" width="{self.w}" role="img" '
            f'aria-label="Location in the city"><image href="{root}city.svg" width="{self.w}" '
            f'height="{self.h}"/><circle cx="{x:.1f}" cy="{y:.1f}" r="6" fill="#1f4e99" '
            f'stroke="#fff" stroke-width="2"/></svg>'
        )


def build(results: Path, site: Path, title: str, pages: int = 1000) -> int:
    ranking = _read(results / "ranking.csv")
    if not ranking:
        raise FileNotFoundError(f"{results / 'ranking.csv'} not found")
    evidence = json.loads((results / "evidence.json").read_text())
    site.mkdir(parents=True, exist_ok=True)
    (site / "i").mkdir(exist_ok=True)
    (site / "style.css").write_text(CSS, encoding="utf-8")
    for name in (
        "map.html",
        "ranking.csv",
        "ranking.geojson",
        "validation.svg",
        "calibration.svg",
        "uncertainty.svg",
        "coefficients.svg",
    ):
        if (results / name).exists():
            shutil.copyfile(results / name, site / name)

    road = {
        g: {
            r["intersection_id"]: r["rank"]
            for r in _read(results / "road_users" / g / "ranking.csv")
        }
        for g in ("pedestrian", "cyclist", "motorist")
    }
    severity = {
        r["intersection_id"]: r for r in _read(results / "severity" / "ranking.csv")
    }
    points = [
        (float(r["latitude"]), float(r["longitude"]))
        for r in ranking
        if r["ksi_crashes"] != "0"
    ]
    locator = _Locator(points or [(0.0, 0.0), (1.0, 1.0)])
    (site / "city.svg").write_text(locator.city_svg(), encoding="utf-8")
    primary = evidence["primary"]
    period = primary["period"]
    unc = evidence.get("rank_uncertainty") or {}

    def link(r):
        return f'<a href="i/{escape(r["intersection_id"])}.html">{escape(nice(r["label"]))}</a>'

    rows = "".join(
        f"<tr><td class=n>{r['rank']}</td><td>{link(r)}</td><td class=n>{r['ksi_crashes']}</td>"
        f"<td class=n>{_num(r['eb_expected'])}</td><td class=n>{_num(r['calibrated_estimate'])}</td>"
        f"<td class=n>{_num(str(float(r['p_top_n']) * 100), 0) + '%' if r['p_top_n'] else '—'}</td></tr>"
        for r in ranking[:100]
    )
    charts = "".join(
        f'<figure><img src="{n}.svg" alt="{escape(a)}" loading="lazy"></figure>'
        for n, a in (
            ("validation", "Out-of-sample validation chart"),
            ("calibration", "Calibration chart"),
            ("uncertainty", "Rank ranges for the top intersections"),
            ("coefficients", "Model coefficients"),
        )
        if (results / f"{n}.svg").exists()
    )
    body = (
        f"<h1>{escape(title)}</h1>"
        f"<p>Intersections ranked by an estimate of police-reported crashes in which someone was "
        f"killed or seriously injured (KSI), {period['start']} to {period['end']}. The estimate "
        "combines each intersection's own record with what intersections like it record, and is "
        "checked against later years.</p>"
        '<div class="stats">'
        f"<div class=stat><b>{primary['ksi_crashes_assigned']:,}</b><span>KSI crashes at intersections</span></div>"
        f"<div class=stat><b>{primary['intersections_with_ksi']:,}</b><span>intersections with one</span></div>"
        f"<div class=stat><b>{unc.get('intersections_p_top_n_at_least_0_5', '—')}</b><span>in the top {unc.get('top_n', '')} in at least half of simulations</span></div>"
        f"<div class=stat><b>{primary['model']['intersections_exceeding_model_baseline'] if primary.get('model') else '—'}</b><span>flagged as unusual (check the audit before reading anything into a flag)</span></div>"
        "</div>"
        '<p><a href="map.html">Open the interactive map</a> · <a href="ranking.csv">Download the full ranking (CSV)</a> · '
        '<a href="ranking.geojson">GeoJSON</a></p>'
        '<div class="note">This ranking says where severe crashes are likely to recur. It does not say a '
        "location is dangerous per vehicle or person, or that any change would reduce crashes. The top "
        "of the list is a shortlist, not an order.</div>"
        f"<h2>Top 100</h2><div class=scroll><table><tr><th>Rank</th><th>Intersection</th><th>KSI crashes</th>"
        f"<th>Estimate</th><th>Calibrated</th><th>In top {unc.get('top_n', 20)}</th></tr>{rows}</table></div>"
        f"<h2>How well it works</h2>{charts}"
        f"<p class=muted>{escape(evidence.get('credit', ''))} Built with Blindspot {escape(evidence['version'])}.</p>"
    )
    (site / "index.html").write_text(_page(title, body), encoding="utf-8")

    for r in ranking[:pages]:
        sid = r["intersection_id"]
        sev = severity.get(sid)
        road_rows = "".join(
            f"<tr><td>{g}</td><td class=n>{road[g].get(sid, '—')}</td></tr>"
            for g in road
            if road[g]
        )
        detail = (
            f'<nav><a href="../index.html">← {escape(title)}</a></nav>'
            f"<h1>{escape(nice(r['label']))}</h1>"
            f"<p class=muted>Rank {r['rank']} of {len(ranking):,} by estimate · {period['start']} to {period['end']}</p>"
            '<div class="stats">'
            f"<div class=stat><b>{r['ksi_crashes']}</b><span>KSI crashes ({r['fatal_crashes']} fatal)</span></div>"
            f"<div class=stat><b>{_num(r['predicted'])}</b><span>expected for an intersection like it</span></div>"
            f"<div class=stat><b>{_num(r['eb_expected'])}</b><span>estimate</span></div>"
            f"<div class=stat><b>{_num(r['calibrated_estimate'])}</b><span>calibrated estimate</span></div>"
            f"<div class=stat><b>{r['other_injury_crashes'] or '—'}</b><span>other injury crashes</span></div>"
            f"<div class=stat><b>{(r['rank_p05'] + '–' + r['rank_p95']) if r['rank_p05'] else '—'}</b><span>rank range (5th–95th percentile)</span></div>"
            "</div>"
            f"{locator.marker(float(r['latitude']), float(r['longitude']), '../')}"
            + (
                f"<h2>Rank by road user</h2><table><tr><th>Crashes in which this road user was hurt</th><th>Rank</th></tr>{road_rows}</table>"
                if road_rows
                else ""
            )
            + (
                f"<h2>Severity</h2><p>{sev['ksi_crashes']} of {sev['injury_crashes']} injury crashes here were KSI; "
                f"an intersection like it would have about {float(sev['expected_share']) * 100:.1f}%. "
                f"Severity excess {_num(sev['severity_excess'], 2)} crashes"
                + (
                    " (flagged as unusually severe)."
                    if sev["unusually_severe"] == "yes"
                    else "; not unusual."
                )
                + "</p>"
                if sev
                else ""
            )
            + f"<p class=muted>Unusual against intersections with the same attributes: {'yes' if r['exceeds_model_baseline'] == 'yes' else 'no'} "
            f"(q = {_num(r['q_model'], 3)}). {escape(evidence.get('credit', ''))}</p>"
        )
        (site / "i" / f"{sid}.html").write_text(
            _page(f"{nice(r['label'])} · {title}", detail, "../"), encoding="utf-8"
        )
    return min(pages, len(ranking))
