"""Charts (SVG), an interactive map (one self-contained HTML file) and GeoJSON.

Everything is written with the standard library; the HTML map loads nothing
from the network. Colours: blue for the estimate, grey for references,
orange for raw counts, red only for counts unusual under the model.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from xml.sax.saxutils import escape

from .analysis import RankUncertainty, Result, ValidationRow

BLUE, ORANGE, GREY, DARK, RED, GREEN = (
    "#1f4e99",
    "#d9822b",
    "#9a9a9a",
    "#333333",
    "#b2182b",
    "#2e7d4f",
)
FONT = 'font-family="sans-serif" font-size="11"'


def _svg(width: int, height: int, body: list[str], title: str, note: str) -> str:
    return "\n".join(
        [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" '
            f'height="{height}" viewBox="0 0 {width} {height}" {FONT}>',
            f'<rect width="{width}" height="{height}" fill="#ffffff"/>',
            f'<text x="20" y="24" font-size="15" font-weight="bold">{escape(title)}</text>',
            f'<text x="20" y="42" fill="#555555">{escape(note)}</text>',
            *body,
            "</svg>\n",
        ]
    )


def _nice_max(value: float) -> float:
    if value <= 0:
        return 1.0
    exp = 10 ** math.floor(math.log10(value))
    for step in (1, 2, 2.5, 5, 10):
        if step * exp >= value:
            return step * exp
    return 10 * exp


def validation_chart(path: Path, rows: list[ValidationRow]) -> None:
    """Small multiples: test-period KSI crashes captured by each ranking's top N."""
    splits = list(dict.fromkeys((r.train, r.test) for r in rows))
    panel_w, panel_h, top = 300, 220, 80
    width = 20 + panel_w * max(len(splits), 1) + 20
    height = top + panel_h + 70
    body = []
    series = (
        ("estimate", BLUE, lambda r: r.eb),
        ("raw count", ORANGE, lambda r: r.raw),
        ("model alone", GREY, lambda r: r.predicted),
        ("random", "#cccccc", lambda r: r.random),
    )
    for i, (train, test) in enumerate(splits):
        sub = sorted(
            (r for r in rows if (r.train, r.test) == (train, test)),
            key=lambda r: r.top_n,
        )
        x0 = 20 + i * panel_w + 40
        plot_w, plot_h = panel_w - 70, panel_h - 40
        y0 = top + 20
        ymax = _nice_max(max(max(f(r) for _, _, f in series) for r in sub))
        n = len(sub)

        def px(j: int, plot_w=plot_w, x0=x0, n=n) -> float:
            return x0 + (plot_w * j / (n - 1) if n > 1 else plot_w / 2)

        def py(v: float, ymax=ymax, y0=y0, plot_h=plot_h) -> float:
            return y0 + plot_h - plot_h * v / ymax

        body.append(
            f'<text x="{x0}" y="{top}" font-weight="bold">Fitted {train.start.year}'
            f"–{train.end.year}, tested {escape(test.label.replace('..', ' to '))}</text>"
        )
        for t in range(5):
            v = ymax * t / 4
            body.append(
                f'<line x1="{x0}" x2="{x0 + plot_w}" y1="{py(v):.1f}" y2="{py(v):.1f}" '
                'stroke="#eeeeee"/>'
                f'<text x="{x0 - 6}" y="{py(v) + 4:.1f}" text-anchor="end" fill="#555555">{v:g}</text>'
            )
        for j, r in enumerate(sub):
            body.append(
                f'<text x="{px(j):.1f}" y="{y0 + plot_h + 16}" text-anchor="middle" '
                f'fill="#555555">{r.top_n:,}</text>'
            )
        body.append(
            f'<text x="{x0 + plot_w / 2}" y="{y0 + plot_h + 32}" text-anchor="middle" '
            'fill="#555555">top N intersections</text>'
        )
        for name, colour, f in series:
            pts = " ".join(f"{px(j):.1f},{py(f(r)):.1f}" for j, r in enumerate(sub))
            dash = ' stroke-dasharray="4 3"' if name == "random" else ""
            body.append(
                f'<polyline points="{pts}" fill="none" stroke="{colour}" '
                f'stroke-width="{2.4 if name == "estimate" else 1.6}"{dash}/>'
            )
            for j, r in enumerate(sub):
                body.append(
                    f'<circle cx="{px(j):.1f}" cy="{py(f(r)):.1f}" r="2.6" fill="{colour}">'
                    f"<title>{name}, top {r.top_n}: {f(r):.1f}</title></circle>"
                )
    lx = 20
    for name, colour, _ in series:
        body.append(
            f'<rect x="{lx}" y="{height - 26}" width="12" height="4" fill="{colour}"/>'
            f'<text x="{lx + 16}" y="{height - 20}">{name}</text>'
        )
        lx += 110
    path.write_text(
        _svg(
            width,
            height,
            body,
            "Out-of-sample check: KSI crashes in the test period at each ranking's top N",
            "Higher is better. Each ranking uses only the training period; ties at the cut are averaged.",
        ),
        encoding="utf-8",
    )


def calibration_chart(path: Path, rows: list[ValidationRow]) -> None:
    """Observed test crashes against the estimate (scaled), by rank band."""
    splits = list(dict.fromkeys((r.train, r.test) for r in rows))
    bands = []
    for train, test in splits:
        sub = sorted(
            (r for r in rows if (r.train, r.test) == (train, test)),
            key=lambda r: r.top_n,
        )
        prev_obs = prev_pred = 0.0
        prev_n = 0
        for r in sub:
            pred, obs = r.eb_predicted - prev_pred, r.eb - prev_obs
            if pred > 0:
                bands.append(((train, test), f"{prev_n + 1}–{r.top_n}", obs / pred))
            prev_obs, prev_pred, prev_n = r.eb, r.eb_predicted, r.top_n
    labels = list(dict.fromkeys(b[1] for b in bands))
    width, top, plot_h = 720, 70, 240
    height = top + plot_h + 90
    x0, plot_w = 60, width - 90
    ymax = max(1.5, _nice_max(max((b[2] for b in bands), default=1.0)))
    colours = [BLUE, ORANGE, GREEN, GREY]

    def py(v: float) -> float:
        return top + plot_h - plot_h * v / ymax

    body = []
    for t in range(int(ymax / 0.25) + 1):
        v = t * 0.25
        if v > ymax:
            break
        body.append(
            f'<line x1="{x0}" x2="{x0 + plot_w}" y1="{py(v):.1f}" y2="{py(v):.1f}" stroke="#eeeeee"/>'
            f'<text x="{x0 - 6}" y="{py(v) + 4:.1f}" text-anchor="end" fill="#555555">{v:.2f}</text>'
        )
    group_w = plot_w / max(len(labels), 1)
    bar_w = group_w * 0.8 / max(len(splits), 1)
    for b_i, label in enumerate(labels):
        gx = x0 + b_i * group_w + group_w * 0.1
        body.append(
            f'<text x="{gx + group_w * 0.4:.1f}" y="{top + plot_h + 16}" text-anchor="middle" '
            f'fill="#555555">ranks {label}</text>'
        )
        for s_i, split in enumerate(splits):
            match = [b for b in bands if b[0] == split and b[1] == label]
            if not match:
                continue
            v = match[0][2]
            x = gx + s_i * bar_w
            body.append(
                f'<rect x="{x:.1f}" y="{py(v):.1f}" width="{bar_w - 2:.1f}" '
                f'height="{py(0) - py(v):.1f}" fill="{colours[s_i % 4]}">'
                f"<title>{split[0].label} → {split[1].label}, ranks {label}: {v:.2f}</title></rect>"
            )
    body.append(
        f'<line x1="{x0}" x2="{x0 + plot_w}" y1="{py(1):.1f}" y2="{py(1):.1f}" '
        f'stroke="{DARK}" stroke-dasharray="5 3"/>'
        f'<text x="{x0 + plot_w}" y="{py(1) - 4:.1f}" text-anchor="end">1.0 = perfectly calibrated</text>'
    )
    lx = 20
    for s_i, (train, test) in enumerate(splits):
        text = f"fitted {train.label.replace('..', ' to ')}, tested {test.label.replace('..', ' to ')}"
        body.append(
            f'<rect x="{lx}" y="{height - 50 + 18 * (s_i // 2)}" width="12" height="10" fill="{colours[s_i % 4]}"/>'
            f'<text x="{lx + 16}" y="{height - 41 + 18 * (s_i // 2)}">{escape(text)}</text>'
        )
        lx = 20 if s_i % 2 else 370
    path.write_text(
        _svg(
            width,
            height,
            body,
            "Calibration: KSI crashes observed ÷ crashes estimated, by rank",
            "Below 1.0 means the estimate was too high for those intersections. Estimates are scaled to the test period's length.",
        ),
        encoding="utf-8",
    )


def uncertainty_chart(
    path: Path, result: Result, uncertainty: RankUncertainty | None, top_n: int
) -> None:
    """Rank ranges (5th–95th percentile) for the top-N intersections."""
    if uncertainty is None:
        return
    shown = [r for r in result.ranking if r.rank <= top_n][: max(top_n, 1) + 5]
    row_h, top, label_w = 22, 70, 340
    width = 880
    height = top + row_h * len(shown) + 60
    x0, plot_w = label_w + 20, width - label_w - 90
    hi_rank = max(uncertainty.pool, 2)

    def px(rank: float) -> float:
        return x0 + plot_w * math.log(rank) / math.log(hi_rank)

    body = []
    for tick in (1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000):
        if tick > hi_rank:
            break
        body.append(
            f'<line x1="{px(tick):.1f}" x2="{px(tick):.1f}" y1="{top - 6}" '
            f'y2="{top + row_h * len(shown)}" stroke="#eeeeee"/>'
            f'<text x="{px(tick):.1f}" y="{top - 10}" text-anchor="middle" fill="#555555">{tick}</text>'
        )
    body.append(
        f'<line x1="{px(top_n + 0.5):.1f}" x2="{px(top_n + 0.5):.1f}" y1="{top - 6}" '
        f'y2="{top + row_h * len(shown)}" stroke="{DARK}" stroke-dasharray="4 3"/>'
    )
    for i, r in enumerate(shown):
        y = top + i * row_h + row_h / 2
        pid = r.intersection.id
        lo, hi = uncertainty.rank_interval.get(pid, (None, None))
        p = uncertainty.p_top.get(pid, 0.0)
        label = r.intersection.label
        if len(label) > 44:
            label = label[:43] + "…"
        body.append(
            f'<text x="{label_w}" y="{y + 4:.1f}" text-anchor="end">{r.rank}. {escape(label)}</text>'
        )
        if lo is not None:
            right = px(hi if hi is not None else hi_rank)
            body.append(
                f'<line x1="{px(lo):.1f}" x2="{right:.1f}" y1="{y:.1f}" y2="{y:.1f}" '
                f'stroke="{BLUE}" stroke-width="5" stroke-opacity="0.35" stroke-linecap="round"/>'
            )
        body.append(
            f'<circle cx="{px(r.rank):.1f}" cy="{y:.1f}" r="3.5" fill="{BLUE}"/>'
            f'<text x="{width - 20}" y="{y + 4:.1f}" text-anchor="end">{p:.0%}</text>'
        )
    body.append(
        f'<text x="{width - 20}" y="{top - 24}" text-anchor="end" font-weight="bold">in top {top_n}</text>'
        f'<text x="{x0 + plot_w / 2}" y="{height - 20}" text-anchor="middle" fill="#555555">'
        f"simulated rank (log scale); bar = 5th–95th percentile, dot = rank by estimate</text>"
    )
    extra = (
        " including uncertainty in the model's coefficients"
        if uncertainty.coefficients
        else ""
    )
    path.write_text(
        _svg(
            width,
            height,
            body,
            f"How settled is the top {top_n}?",
            f"{uncertainty.draws:,} simulations{extra}. Dashed line: the top-{top_n} cut.",
        ),
        encoding="utf-8",
    )


LABELS = {
    "legs": "each additional leg",
    "max_lanes": "each lane on the widest approach",
    "sum_lanes": "each travel lane in total",
    "log_width": "widest approach, per log unit of width",
    "max_speed": "each mph of the highest speed limit",
    "oneway": "each one-way approach",
    "truck_route": "truck route on an approach",
    "bike_lane": "bike facility on an approach",
    "highway": "highway, bridge, tunnel or ramp",
    "log_other_injury_crashes": "per log unit of other injury crashes",
}


def coefficient_chart(
    path: Path, result: Result, title_unit: str = "intersection"
) -> None:
    """Rate ratios with 95% intervals, log scale."""
    m = result.model
    if m is None:
        return
    terms = [
        (name, b, se)
        for name, b, se in zip(m.names, m.beta, m.std_err, strict=True)
        if name != "intercept"
    ]
    if not terms:
        return
    row_h, top, label_w, width = 22, 70, 300, 820
    height = top + row_h * len(terms) + 50
    x0, plot_w = label_w + 20, width - label_w - 60
    # Clamp to 1/1000..1000 so a degenerate interval cannot break the scale.
    terms = [(n, max(min(b, 6.9), -6.9), min(se, 3.5)) for n, b, se in terms]
    lo = min(math.exp(max(b - 1.96 * se, -6.9)) for _, b, se in terms)
    hi = max(math.exp(min(b + 1.96 * se, 6.9)) for _, b, se in terms)
    lo, hi = min(lo, 0.5), max(hi, 2.0)

    def px(v: float) -> float:
        return x0 + plot_w * (math.log(v) - math.log(lo)) / (
            math.log(hi) - math.log(lo)
        )

    body = []
    for tick in (0.1, 0.2, 0.5, 1, 2, 5, 10):
        if lo <= tick <= hi:
            body.append(
                f'<line x1="{px(tick):.1f}" x2="{px(tick):.1f}" y1="{top - 6}" '
                f'y2="{top + row_h * len(terms)}" stroke="{DARK if tick == 1 else "#eeeeee"}"/>'
                f'<text x="{px(tick):.1f}" y="{top - 10}" text-anchor="middle" fill="#555555">{tick:g}×</text>'
            )
    for i, (name, b, se) in enumerate(terms):
        y = top + i * row_h + row_h / 2
        label = LABELS.get(name, name.replace("=", ": "))
        body.append(
            f'<text x="{label_w}" y="{y + 4:.1f}" text-anchor="end">{escape(label)}</text>'
            f'<line x1="{px(math.exp(max(b - 1.96 * se, -6.9))):.1f}" x2="{px(math.exp(min(b + 1.96 * se, 6.9))):.1f}" '
            f'y1="{y:.1f}" y2="{y:.1f}" stroke="{BLUE}" stroke-width="2"/>'
            f'<circle cx="{px(math.exp(b)):.1f}" cy="{y:.1f}" r="3.5" fill="{BLUE}">'
            f"<title>{escape(label)}: rate ratio {math.exp(b):.2f}</title></circle>"
        )
    path.write_text(
        _svg(
            width,
            height,
            body,
            f"What the model associates with more KSI crashes per {title_unit}",
            "Rate ratio with 95% interval, log scale. Associations, not effects of changing the street.",
        ),
        encoding="utf-8",
    )


def _features(result: Result, limit: int) -> list[dict]:
    out = []
    for r in result.ranking:
        if r.rank > limit and r.ksi_crashes == 0:
            continue
        out.append(
            {
                "type": "Feature",
                "geometry": {
                    "type": "Point",
                    "coordinates": [
                        round(r.intersection.lon, 7),
                        round(r.intersection.lat, 7),
                    ],
                },
                "properties": {
                    "id": r.intersection.id,
                    "label": r.intersection.label,
                    "rank": r.rank,
                    "ksi_crashes": r.ksi_crashes,
                    "fatal_crashes": r.fatal_crashes,
                    "predicted": round(r.predicted, 4),
                    "estimate": round(r.eb_expected, 4),
                    "unusual": r.exceeds_model_baseline,
                    "other_injury_crashes": r.other_injury_crashes,
                },
            }
        )
    return out


def write_geojson(
    path: Path, result: Result, limit: int = 1000, credit: str = ""
) -> None:
    """Every site with a KSI crash plus the top `limit` by estimate."""
    data = {
        "type": "FeatureCollection",
        "metadata": {"period": result.period.label, "credit": credit},
        "features": _features(result, limit),
    }
    path.write_text(json.dumps(data, separators=(",", ":")) + "\n", encoding="utf-8")


def write_map_html(
    path: Path,
    result: Result,
    uncertainty: RankUncertainty | None,
    top_n: int,
    title: str,
    credit: str = "",
    limit: int = 1000,
) -> None:
    """A self-contained interactive map: pan, zoom, search, hover, top-N filter."""
    points = []
    for f in _features(result, limit):
        p = f["properties"]
        pid = p["id"]
        points.append(
            [
                f["geometry"]["coordinates"][0],
                f["geometry"]["coordinates"][1],
                p["rank"],
                p["label"],
                p["ksi_crashes"],
                p["fatal_crashes"],
                p["predicted"],
                p["estimate"],
                1 if p["unusual"] else 0,
                round(uncertainty.p_top[pid], 3)
                if uncertainty and pid in uncertainty.p_top
                else None,
                p["other_injury_crashes"],
            ]
        )
    payload = json.dumps(
        {"points": points, "topN": top_n, "period": result.period.label},
        separators=(",", ":"),
    )
    html = (
        MAP_TEMPLATE.replace("__TITLE__", escape(title))
        .replace("__CREDIT__", escape(credit))
        .replace("__DATA__", payload.replace("</", "<\\/"))
    )
    path.write_text(html, encoding="utf-8")


MAP_TEMPLATE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
:root{--bg:#ffffff;--fg:#1d1d1d;--muted:#666;--line:#e3e3e3;--dot:#9a9a9a;--est:#1f4e99;--hot:#b2182b;--panel:#f7f7f7}
@media (prefers-color-scheme:dark){:root{--bg:#141414;--fg:#ececec;--muted:#a0a0a0;--line:#333;--dot:#6c6c6c;--est:#6f9be0;--hot:#ff6b6b;--panel:#1e1e1e}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.4 system-ui,sans-serif}
header{padding:12px 16px;border-bottom:1px solid var(--line)}h1{font-size:17px;margin:0 0 4px}
.sub{color:var(--muted);font-size:12px}.wrap{display:flex;flex-wrap:wrap;height:calc(100vh - 110px);min-height:420px}
#map{flex:1 1 480px;position:relative;min-height:360px;overflow:hidden;touch-action:none;cursor:grab}
svg{width:100%;height:100%;display:block}aside{flex:0 1 340px;padding:12px 16px;background:var(--panel);overflow:auto;max-width:100%}
input,select{font:inherit;padding:4px 6px;border:1px solid var(--line);background:var(--bg);color:var(--fg);border-radius:4px;width:100%}
label{display:block;margin:8px 0 2px;color:var(--muted);font-size:12px}ol{padding-left:22px;margin:8px 0}li{margin:2px 0;cursor:pointer}
li:hover{text-decoration:underline}#tip{position:absolute;pointer-events:none;background:var(--bg);border:1px solid var(--line);padding:6px 8px;border-radius:4px;font-size:12px;display:none;max-width:260px}
#detail{border-top:1px solid var(--line);margin-top:10px;padding-top:8px;font-size:13px}footer{padding:6px 16px;color:var(--muted);font-size:11px;border-top:1px solid var(--line)}
.zoom{position:absolute;right:10px;top:10px;display:flex;flex-direction:column;gap:4px}.zoom button{width:30px;height:30px;font-size:16px;background:var(--bg);color:var(--fg);border:1px solid var(--line);border-radius:4px;cursor:pointer}
</style></head><body>
<header><h1>__TITLE__</h1><div class="sub" id="sub"></div></header>
<div class="wrap"><div id="map"><svg id="svg"></svg><div class="zoom"><button id="zin" aria-label="Zoom in">+</button><button id="zout" aria-label="Zoom out">−</button><button id="zreset" aria-label="Reset view">⟲</button></div><div id="tip"></div></div>
<aside><label for="q">Find a street</label><input id="q" placeholder="e.g. Flatbush" autocomplete="off">
<label for="n">Highlight the top</label><select id="n"><option>10</option><option>20</option><option>50</option><option>100</option><option>500</option></select>
<ol id="list"></ol><div id="detail">Hover or tap a circle for details. Grey dots: every site with a KSI crash.</div></aside></div>
<footer>__CREDIT__ Estimates are empirical-Bayes; “in top N” is the share of simulations in which the site ranks in the top N. Not adjusted for measured traffic volume.</footer>
<script>
const D=__DATA__;const svg=document.getElementById('svg'),tip=document.getElementById('tip'),map=document.getElementById('map');
const P=D.points;const lat0=P.reduce((a,p)=>a+p[1],0)/P.length,k=Math.cos(lat0*Math.PI/180);
const X=p=>p[0]*k,Y=p=>-p[1];let minx=Infinity,maxx=-Infinity,miny=Infinity,maxy=-Infinity;
for(const p of P){minx=Math.min(minx,X(p));maxx=Math.max(maxx,X(p));miny=Math.min(miny,Y(p));maxy=Math.max(maxy,Y(p));}
let view={x:minx,y:miny,w:maxx-minx,h:maxy-miny};const home={...view};let topN=+document.getElementById('n').value;
const sel=document.getElementById('n');if(![...sel.options].some(o=>+o.value===D.topN)){const o=document.createElement('option');o.textContent=String(D.topN);sel.insertBefore(o,[...sel.options].find(x=>+x.value>D.topN)||null);}sel.value=String(D.topN);topN=D.topN;
document.getElementById('sub').textContent=`${P.filter(p=>p[4]>0).length.toLocaleString()} sites with a KSI crash, ${D.period.replace('..',' to ')}. Blue circles: top ${topN} by estimate (area ∝ estimate); red: unusual under the model.`;
const NS='http://www.w3.org/2000/svg';const g=document.createElementNS(NS,'g');svg.appendChild(g);
function fmt(v,d=1){return v==null?'—':Number(v).toFixed(d)}
function info(p){return `<b>${p[3]||'(unnamed)'}</b><br>Rank ${p[2]} · estimate ${fmt(p[7])}<br>${p[4]} KSI crashes (${p[5]} fatal) · model predicts ${fmt(p[6])}`+(p[9]!=null?`<br>In top ${D.topN} in ${Math.round(p[9]*100)}% of simulations`:'')+(p[10]!=null?`<br>${p[10]} other injury crashes`:'')}
function draw(){const s=view.w/Math.max(map.clientWidth,1);g.innerHTML='';svg.setAttribute('viewBox',`${view.x} ${view.y} ${view.w} ${view.h}`);
const q=document.getElementById('q').value.trim().toLowerCase();
for(const p of P){if(p[2]<=topN||p[8])continue;if(p[4]===0)continue;const c=document.createElementNS(NS,'circle');c.setAttribute('cx',X(p));c.setAttribute('cy',Y(p));c.setAttribute('r',1.4*s);c.setAttribute('fill','var(--dot)');c.setAttribute('fill-opacity',q&&!(p[3]||'').toLowerCase().includes(q)?0.12:0.5);g.appendChild(c);}
const hi=P.filter(p=>p[2]<=topN||p[8]).sort((a,b)=>a[7]-b[7]);
for(const p of hi){const c=document.createElementNS(NS,'circle');c.setAttribute('cx',X(p));c.setAttribute('cy',Y(p));c.setAttribute('r',Math.max(2.2*Math.sqrt(p[7]),2)*s*1.4);c.setAttribute('fill',p[8]?'var(--hot)':'var(--est)');c.setAttribute('fill-opacity',q&&!(p[3]||'').toLowerCase().includes(q)?0.15:0.75);c.setAttribute('stroke','var(--bg)');c.setAttribute('stroke-width',0.8*s);
c.addEventListener('mouseenter',e=>{tip.innerHTML=info(p);tip.style.display='block'});c.addEventListener('mousemove',e=>{const r=map.getBoundingClientRect();tip.style.left=Math.min(e.clientX-r.left+12,r.width-270)+'px';tip.style.top=(e.clientY-r.top+12)+'px'});
c.addEventListener('mouseleave',()=>tip.style.display='none');c.addEventListener('click',()=>{document.getElementById('detail').innerHTML=info(p)});g.appendChild(c);}
const list=document.getElementById('list');list.innerHTML='';for(const p of P.filter(p=>p[2]<=topN).sort((a,b)=>a[2]-b[2]).slice(0,100)){if(q&&!(p[3]||'').toLowerCase().includes(q))continue;const li=document.createElement('li');li.value=p[2];li.textContent=`${p[3]||'(unnamed)'} — ${fmt(p[7])}`;li.onclick=()=>{const w=home.w/30;view={x:X(p)-w/2,y:Y(p)-w*map.clientHeight/map.clientWidth/2,w:w,h:w*map.clientHeight/map.clientWidth};document.getElementById('detail').innerHTML=info(p);draw()};list.appendChild(li);}}
function fit(){const a=map.clientWidth/Math.max(map.clientHeight,1);let w=home.w*1.04,h=home.h*1.04;if(w/h<a)w=h*a;else h=w/a;view={x:home.x+home.w/2-w/2,y:home.y+home.h/2-h/2,w,h};draw()}
function zoom(f,cx,cy){const r=map.getBoundingClientRect();cx=cx??r.width/2;cy=cy??r.height/2;const mx=view.x+view.w*cx/r.width,my=view.y+view.h*cy/r.height;view.w*=f;view.h*=f;view.x=mx-view.w*cx/r.width;view.y=my-view.h*cy/r.height;draw()}
map.addEventListener('wheel',e=>{e.preventDefault();const r=map.getBoundingClientRect();zoom(e.deltaY>0?1.25:0.8,e.clientX-r.left,e.clientY-r.top)},{passive:false});
let drag=null;map.addEventListener('pointerdown',e=>{if(e.target.closest('button'))return;drag={x:e.clientX,y:e.clientY,v:{...view}};map.setPointerCapture(e.pointerId)});
map.addEventListener('pointermove',e=>{if(!drag)return;const r=map.getBoundingClientRect();view.x=drag.v.x-(e.clientX-drag.x)*view.w/r.width;view.y=drag.v.y-(e.clientY-drag.y)*view.h/r.height;draw()});
map.addEventListener('pointerup',()=>drag=null);document.getElementById('zin').onclick=()=>zoom(0.67);document.getElementById('zout').onclick=()=>zoom(1.5);document.getElementById('zreset').onclick=fit;
document.getElementById('n').onchange=e=>{topN=+e.target.value;draw()};document.getElementById('q').oninput=draw;window.addEventListener('resize',fit);fit();
</script></body></html>
"""


def backtest_chart(path: Path, scores, primary_n: int) -> None:
    """Test-year KSI crashes captured at the primary top N, by year and method."""
    from .backtest import METHODS

    years = sorted({s.test_year for s in scores})
    at = {(s.test_year, s.method): s.captured for s in scores if s.top_n == primary_n}
    if not years or not at:
        return
    colours = {
        "eb": BLUE,
        "eb_single": "#6f9be0",
        "hsm_excess": GREEN,
        "model": GREY,
        "raw_injury": "#8c6bb1",
        "raw_ksi": ORANGE,
        "two_part": RED,
        "random": "#cccccc",
    }
    width, top, plot_h, x0 = 820, 70, 260, 60
    plot_w = width - x0 - 160
    height = top + plot_h + 60
    ymax = _nice_max(max(at.values()))

    def px(i: int) -> float:
        return x0 + (plot_w * i / (len(years) - 1) if len(years) > 1 else plot_w / 2)

    def py(v: float) -> float:
        return top + plot_h - plot_h * v / ymax

    body = []
    for t in range(5):
        v = ymax * t / 4
        body.append(
            f'<line x1="{x0}" x2="{x0 + plot_w}" y1="{py(v):.1f}" y2="{py(v):.1f}" stroke="#eeeeee"/>'
            f'<text x="{x0 - 6}" y="{py(v) + 4:.1f}" text-anchor="end" fill="#555555">{v:g}</text>'
        )
    step = max(1, len(years) // 10)
    for i, y in enumerate(years):
        if i % step == 0 or i == len(years) - 1:
            body.append(
                f'<text x="{px(i):.1f}" y="{top + plot_h + 16}" text-anchor="middle" fill="#555555">{y}</text>'
            )
    for j, method in enumerate(METHODS):
        pts = [(i, at[(y, method)]) for i, y in enumerate(years) if (y, method) in at]
        if not pts:
            continue
        colour = colours[method]
        dash = ' stroke-dasharray="4 3"' if method == "random" else ""
        body.append(
            f'<polyline points="{" ".join(f"{px(i):.1f},{py(v):.1f}" for i, v in pts)}" '
            f'fill="none" stroke="{colour}" stroke-width="{2.4 if method == "eb" else 1.5}"{dash}/>'
        )
        body.append(
            f'<rect x="{x0 + plot_w + 20}" y="{top + j * 18}" width="12" height="4" fill="{colour}"/>'
            f'<text x="{x0 + plot_w + 36}" y="{top + j * 18 + 6}">{escape(method)}</text>'
        )
    path.write_text(
        _svg(
            width,
            height,
            body,
            f"Rolling backtest: KSI crashes in each test year at the top {primary_n}",
            "Each ranking uses only the years before the test year. Higher is better.",
        ),
        encoding="utf-8",
    )
