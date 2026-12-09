"""Graphics tool for Natalia (Grafista): interactive HTML/SVG/JS for Web and CairoSVG PNG for Telegram."""

from __future__ import annotations

import base64
import contextvars
import html as html_lib
import json
import logging
import math
import uuid
from typing import Any

from src.core.interfaces import VisualArtifact

logger = logging.getLogger(__name__)

# Holds artifacts generated during a single orchestrator turn
current_artifacts_var: contextvars.ContextVar[list[VisualArtifact] | None] = contextvars.ContextVar(
    "current_artifacts", default=None
)

_TEATRO_PALETTE = [
    "#E89B48",  # Amber spotlight
    "#DF6C4F",  # Terracotta
    "#34D399",  # Emerald
    "#9E63D8",  # Iris violet
    "#38BDF8",  # Slate sky
    "#FBBF24",  # Gold
]


def _wrap_svg_as_interactive_html(title: str, svg: str, summary: str = "") -> str:
    safe_title = html_lib.escape(title or "Visualización")
    safe_summary = html_lib.escape(summary or "")
    return f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<style>
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    padding: 18px;
    background: #100F14;
    color: #ECE6DB;
    font-family: "Plus Jakarta Sans", Inter, system-ui, -apple-system, sans-serif;
  }}
  h2 {{ margin: 0 0 6px 0; font-size: 17px; font-weight: 600; color: #ECE6DB; font-family: Georgia, serif; }}
  p {{ margin: 0 0 14px 0; font-size: 12px; color: #A0978B; line-height: 1.45; }}
  .canvas {{
    background: rgba(255,255,255,0.025);
    border: 1px solid rgba(255,255,255,0.08);
    border-radius: 14px;
    padding: 12px;
    overflow: auto;
  }}
  svg {{ max-width: 100%; height: auto; display: block; margin: 0 auto; }}
</style>
</head>
<body>
  <h2>{safe_title}</h2>
  {f"<p>{safe_summary}</p>" if safe_summary else ""}
  <div class="canvas">{svg}</div>
</body>
</html>"""


def _fallback_svg(title: str, summary: str) -> str:
    safe_title = html_lib.escape((title or "Visualización")[:60])
    safe_summary = html_lib.escape((summary or "Gráfica interactiva disponible en la interfaz web.")[:90])
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="840" height="360" viewBox="0 0 840 360">'
        '<rect width="840" height="360" rx="18" fill="#0B101B" />'
        '<rect x="18" y="18" width="804" height="324" rx="14" fill="#111827" stroke="#334155" stroke-width="1.5" />'
        f'<text x="44" y="72" fill="#F8FAFC" font-family="sans-serif" font-size="24" font-weight="bold">{safe_title}</text>'
        f'<text x="44" y="112" fill="#94A3B8" font-family="sans-serif" font-size="15">{safe_summary}</text>'
        '<circle cx="760" cy="66" r="14" fill="#FB7185" opacity="0.85" />'
        "</svg>"
    )


def render_svg_to_png(svg_markup: str) -> bytes | None:
    """Convert clean SVG markup into PNG bytes using CairoSVG when available."""
    cleaned = (svg_markup or "").strip()
    if "<svg" not in cleaned:
        return None
    try:
        import cairosvg  # type: ignore[import-not-found]

        png = cairosvg.svg2png(bytestring=cleaned.encode("utf-8"), scale=2.0)
        return bytes(png) if png else None
    except Exception as exc:
        logger.warning("CairoSVG no pudo renderizar PNG (normal si falta libcairo en local): %s", exc)
        return None


def _fmt_num(val: float, unit: str = "") -> str:
    if abs(val - round(val)) < 1e-6:
        formatted = f"{int(round(val)):,}".replace(",", ".")
    else:
        formatted = f"{val:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{formatted} {unit}".strip() if unit else formatted


def _normalize_series(
    labels: list[str],
    series: list[dict[str, Any]],
) -> tuple[list[str], list[dict[str, Any]]]:
    clean_labels = [str(lb) for lb in labels]
    clean_series: list[dict[str, Any]] = []
    for idx, s in enumerate(series):
        if not isinstance(s, dict):
            continue
        raw_vals = s.get("values") or []
        vals: list[float] = []
        for v in raw_vals[: len(clean_labels)]:
            try:
                vals.append(float(v))
            except (TypeError, ValueError):
                vals.append(0.0)
        while len(vals) < len(clean_labels):
            vals.append(0.0)
        clean_series.append(
            {
                "name": str(s.get("name") or f"Serie {idx + 1}"),
                "values": vals,
                "color": str(s.get("color") or _TEATRO_PALETTE[idx % len(_TEATRO_PALETTE)]),
            }
        )
    return clean_labels, clean_series


def _build_static_svg(
    *,
    title: str,
    summary: str,
    chart_type: str,
    labels: list[str],
    series: list[dict[str, Any]],
    unit: str,
    columns: list[str],
    rows: list[list[Any]],
) -> str:
    w, h = 720, 420
    esc = html_lib.escape
    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">',
        f'<rect width="{w}" height="{h}" rx="16" fill="#100F14"/>',
        f'<rect x="14" y="14" width="{w - 28}" height="{h - 28}" rx="12" fill="#17151D" stroke="#2B2735" stroke-width="1"/>',
        f'<text x="34" y="46" fill="#ECE6DB" font-size="18" font-family="Georgia, serif" font-weight="600">{esc(title[:64])}</text>',
    ]
    if summary:
        parts.append(
            f'<text x="34" y="68" fill="#A0978B" font-size="11.5" font-family="sans-serif">{esc(summary[:96])}</text>'
        )

    if columns and rows:
        y0 = 96
        col_count = max(1, len(columns))
        col_w = (w - 68) / col_count
        parts.append(f'<rect x="34" y="{y0}" width="{w - 68}" height="28" rx="6" fill="#231F2C"/>')
        for ci, col in enumerate(columns):
            cx = 44 + ci * col_w
            parts.append(
                f'<text x="{cx:.1f}" y="{y0 + 18}" fill="#E89B48" font-size="11" font-weight="700" font-family="sans-serif">{esc(str(col)[:22])}</text>'
            )
        for ri, row in enumerate(rows[:9]):
            ry = y0 + 34 + ri * 30
            if ri % 2 == 1:
                parts.append(f'<rect x="34" y="{ry}" width="{w - 68}" height="28" rx="4" fill="#1C1924"/>')
            for ci in range(min(col_count, len(row))):
                cx = 44 + ci * col_w
                parts.append(
                    f'<text x="{cx:.1f}" y="{ry + 18}" fill="#ECE6DB" font-size="11" font-family="sans-serif">{esc(str(row[ci])[:24])}</text>'
                )
        parts.append("</svg>")
        return "".join(parts)

    if not labels or not series:
        parts.append('<text x="360" y="220" text-anchor="middle" fill="#A0978B" font-size="13">Sin datos</text></svg>')
        return "".join(parts)

    if chart_type == "donut" and len(series) == 1:
        vals = series[0]["values"]
        total = sum(max(0.0, v) for v in vals) or 1.0
        cx, cy, r = 210, 245, 98
        angle = -math.pi / 2
        for i, v in enumerate(vals):
            frac = max(0.0, v) / total
            sweep = frac * 2 * math.pi
            x1, y1 = cx + r * math.cos(angle), cy + r * math.sin(angle)
            x2, y2 = cx + r * math.cos(angle + sweep), cy + r * math.sin(angle + sweep)
            large = 1 if sweep > math.pi else 0
            col = _TEATRO_PALETTE[i % len(_TEATRO_PALETTE)]
            if sweep >= 2 * math.pi - 1e-4:
                parts.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{col}" stroke-width="34"/>')
            elif sweep > 0.01:
                ir = 60
                ix1, iy1 = cx + ir * math.cos(angle + sweep), cy + ir * math.sin(angle + sweep)
                ix2, iy2 = cx + ir * math.cos(angle), cy + ir * math.sin(angle)
                d = (
                    f"M {x1:.1f} {y1:.1f} A {r} {r} 0 {large} 1 {x2:.1f} {y2:.1f} "
                    f"L {ix1:.1f} {iy1:.1f} A {ir} {ir} 0 {large} 0 {ix2:.1f} {iy2:.1f} Z"
                )
                parts.append(f'<path d="{d}" fill="{col}"/>')
            ly = 138 + i * 32
            if ly < 395:
                parts.append(f'<rect x="360" y="{ly}" width="10" height="10" rx="3" fill="{col}"/>')
                parts.append(
                    f'<text x="380" y="{ly + 9}" fill="#ECE6DB" font-size="12" font-family="sans-serif">{esc(labels[i][:24])}</text>'
                )
                parts.append(
                    f'<text x="678" y="{ly + 9}" text-anchor="end" fill="#A0978B" font-size="11.5" font-family="monospace">{esc(_fmt_num(v, unit))} ({frac * 100:.1f}%)</text>'
                )
            angle += sweep
        parts.append(
            f'<text x="{cx}" y="{cy + 5}" text-anchor="middle" fill="#ECE6DB" font-size="15" font-weight="700" font-family="monospace">{esc(_fmt_num(total, unit))}</text>'
        )
        parts.append("</svg>")
        return "".join(parts)

    # Bar / Grouped Bar / Line / Horizontal Bar
    pad_l, pad_r, pad_t, pad_b = 70, 36, 108, 68
    plot_w = w - pad_l - pad_r
    plot_h = h - pad_t - pad_b
    max_val = max([v for s in series for v in s["values"]] + [1.0]) * 1.15
    if max_val <= 0:
        max_val = 1.0

    # Legend
    lx = 34
    for s in series:
        parts.append(f'<rect x="{lx}" y="82" width="10" height="10" rx="2" fill="{s["color"]}"/>')
        parts.append(f'<text x="{lx + 15}" y="91" fill="#ECE6DB" font-size="11" font-family="sans-serif">{esc(s["name"][:24])}</text>')
        lx += min(170, max(90, len(s["name"]) * 7 + 34))

    for g in range(5):
        gy = pad_t + plot_h * (1 - g / 4)
        gval = max_val * (g / 4)
        parts.append(f'<line x1="{pad_l}" y1="{gy:.1f}" x2="{w - pad_r}" y2="{gy:.1f}" stroke="#272330" stroke-width="1"/>')
        parts.append(
            f'<text x="{pad_l - 8}" y="{gy + 4:.1f}" text-anchor="end" fill="#8C8378" font-size="10" font-family="monospace">{esc(_fmt_num(gval, ""))}</text>'
        )

    n_cats = len(labels)
    if chart_type in {"line", "area"}:
        step_x = plot_w / max(1, n_cats - 1) if n_cats > 1 else plot_w
        for si, s in enumerate(series):
            pts = []
            for ci, v in enumerate(s["values"]):
                px = pad_l + (ci * step_x if n_cats > 1 else plot_w / 2)
                py = pad_t + plot_h * (1 - max(0.0, v) / max_val)
                pts.append((px, py, v))
            poly = " ".join(f"{px:.1f},{py:.1f}" for px, py, _ in pts)
            parts.append(f'<polyline fill="none" stroke="{s["color"]}" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" points="{poly}"/>')
            for px, py, v in pts:
                parts.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="4" fill="#100F14" stroke="{s["color"]}" stroke-width="2"/>')
        for ci, lbl in enumerate(labels):
            px = pad_l + (ci * step_x if n_cats > 1 else plot_w / 2)
            parts.append(f'<text x="{px:.1f}" y="{h - 28}" text-anchor="middle" fill="#A0978B" font-size="10.5" font-family="sans-serif">{esc(lbl[:12])}</text>')
    else:
        group_w = plot_w / max(1, n_cats)
        n_ser = max(1, len(series))
        bar_w = min(44.0, max(10.0, (group_w * 0.68) / n_ser))
        for ci, lbl in enumerate(labels):
            gx = pad_l + ci * group_w + group_w / 2
            total_bw = bar_w * n_ser + (n_ser - 1) * 4
            start_x = gx - total_bw / 2
            for si, s in enumerate(series):
                v = max(0.0, s["values"][ci])
                bh = max(2.0, (v / max_val) * plot_h) if v > 0 else 0.0
                bx = start_x + si * (bar_w + 4)
                by = pad_t + plot_h - bh
                col = _TEATRO_PALETTE[ci % len(_TEATRO_PALETTE)] if n_ser == 1 else s["color"]
                parts.append(f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bar_w:.1f}" height="{bh:.1f}" rx="4" fill="{col}"/>')
                if bh > 6 and n_cats <= 8:
                    parts.append(
                        f'<text x="{bx + bar_w / 2:.1f}" y="{by - 6:.1f}" text-anchor="middle" fill="#ECE6DB" font-size="10" font-family="monospace">{esc(_fmt_num(v, unit))}</text>'
                    )
            parts.append(
                f'<text x="{gx:.1f}" y="{h - 28}" text-anchor="middle" fill="#A0978B" font-size="10.5" font-family="sans-serif">{esc(lbl[:12])}</text>'
            )

    parts.append("</svg>")
    return "".join(parts)


def build_teatro_visual(
    *,
    title: str,
    kind: str,
    summary: str,
    chart_type: str,
    labels: list[str],
    series: list[dict[str, Any]],
    unit: str,
    columns: list[str],
    rows: list[list[Any]],
) -> tuple[str, str]:
    """Generate a cohesive Teatro de Luz Íntimo interactive HTML document and clean static SVG."""
    clean_labels, clean_series = _normalize_series(labels, series)
    static_svg = _build_static_svg(
        title=title,
        summary=summary,
        chart_type=chart_type or "bar",
        labels=clean_labels,
        series=clean_series,
        unit=unit,
        columns=columns,
        rows=rows,
    )
    payload = {
        "title": title,
        "kind": kind,
        "summary": summary,
        "chartType": chart_type or ("table" if columns and not clean_series else "bar"),
        "labels": clean_labels,
        "series": clean_series,
        "unit": unit,
        "columns": [str(c) for c in columns],
        "rows": [[str(cell) for cell in r] for r in rows],
        "palette": _TEATRO_PALETTE,
    }
    payload_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    safe_title = html_lib.escape(title)
    safe_summary = html_lib.escape(summary)

    interactive_html = f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<style>
  :root {{
    --bg: #100F14;
    --surface: #17151D;
    --border: rgba(255,255,255,0.08);
    --ink: #ECE6DB;
    --muted: #A0978B;
    --amber: #E89B48;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    padding: 16px;
    background: var(--bg);
    color: var(--ink);
    font-family: "Plus Jakarta Sans", Inter, system-ui, -apple-system, sans-serif;
  }}
  .wrap {{ display: flex; flex-direction: column; gap: 12px; }}
  .head {{ display: flex; flex-wrap: wrap; align-items: flex-start; justify-content: space-between; gap: 10px; }}
  h2 {{ margin: 0; font-family: Georgia, "Times New Roman", serif; font-size: 18px; font-weight: 600; letter-spacing: -0.01em; color: var(--ink); }}
  .sub {{ margin: 4px 0 0; font-size: 12px; color: var(--muted); line-height: 1.4; max-width: 56ch; }}
  .tabs {{ display: inline-flex; gap: 4px; background: rgba(255,255,255,0.03); border: 1px solid var(--border); padding: 3px; border-radius: 999px; }}
  .tab {{ border: 0; background: transparent; color: var(--muted); font-size: 11px; font-weight: 500; padding: 5px 10px; border-radius: 999px; cursor: pointer; transition: background .15s, color .15s; }}
  .tab.active {{ background: rgba(232,155,72,0.18); color: #F5C787; }}
  .legend {{ display: flex; flex-wrap: wrap; gap: 6px; }}
  .pill {{ display: inline-flex; align-items: center; gap: 6px; font-size: 11px; padding: 4px 10px; border-radius: 999px; border: 1px solid var(--border); background: rgba(255,255,255,0.025); color: var(--ink); cursor: pointer; }}
  .pill.off {{ opacity: 0.42; }}
  .dot {{ width: 8px; height: 8px; border-radius: 999px; }}
  .stage {{ position: relative; background: var(--surface); border: 1px solid var(--border); border-radius: 14px; padding: 14px; min-height: 280px; }}
  svg {{ width: 100%; height: auto; display: block; overflow: visible; }}
  .tooltip {{
    position: fixed; pointer-events: none; z-index: 50; opacity: 0;
    background: rgba(16,15,20,0.96); border: 1px solid rgba(232,155,72,0.35);
    border-radius: 10px; padding: 8px 10px; font-size: 11.5px; color: var(--ink);
    box-shadow: 0 12px 28px rgba(0,0,0,0.45); transition: opacity .12s;
  }}
  table {{ width: 100%; border-collapse: collapse; font-size: 12px; }}
  th, td {{ text-align: left; padding: 8px 10px; border-bottom: 1px solid var(--border); }}
  th {{ font-size: 10.5px; text-transform: uppercase; letter-spacing: .08em; color: var(--muted); cursor: pointer; }}
  td.num, th.num {{ text-align: right; font-variant-numeric: tabular-nums; font-family: ui-monospace, SFMono-Regular, monospace; }}
  tr:hover td {{ background: rgba(255,255,255,0.025); }}
</style>
</head>
<body>
<div class="wrap">
  <div class="head">
    <div>
      <h2>{safe_title}</h2>
      {f'<p class="sub">{safe_summary}</p>' if safe_summary else ''}
    </div>
    <div id="tabs" class="tabs" role="tablist"></div>
  </div>
  <div id="legend" class="legend"></div>
  <div id="stage" class="stage"></div>
</div>
<div id="tip" class="tooltip"></div>
<script>
const DATA = {payload_json};
const stage = document.getElementById("stage");
const tabsEl = document.getElementById("tabs");
const legendEl = document.getElementById("legend");
const tip = document.getElementById("tip");
const hiddenSeries = new Set();
let mode = DATA.columns.length && !DATA.series.length ? "table" : (DATA.chartType === "donut" ? "donut" : (DATA.chartType === "line" || DATA.chartType === "area" ? "line" : "bar"));

function fmt(v) {{
  const n = Number(v || 0);
  const str = Math.abs(n - Math.round(n)) < 1e-6 ? Math.round(n).toLocaleString("es-ES") : n.toLocaleString("es-ES", {{ minimumFractionDigits: 2, maximumFractionDigits: 2 }});
  return DATA.unit ? `${{str}} ${{DATA.unit}}` : str;
}}
function showTip(e, html) {{
  tip.innerHTML = html;
  tip.style.opacity = "1";
  tip.style.left = Math.min(window.innerWidth - 190, e.clientX + 12) + "px";
  tip.style.top = Math.max(8, e.clientY - 38) + "px";
}}
function hideTip() {{ tip.style.opacity = "0"; }}

function renderTabs() {{
  const opts = DATA.series.length ? [
    ["bar", "Barras"],
    ["hbar", "Horizontal"],
    ...(DATA.series.length === 1 ? [["donut", "Distribución"]] : [["line", "Tendencia"]]),
    ["table", "Tabla"],
  ] : [["table", "Tabla"]];
  tabsEl.innerHTML = opts.map(([id, label]) =>
    `<button class="tab ${{mode === id ? "active" : ""}}" data-mode="${{id}}">${{label}}</button>`
  ).join("");
  tabsEl.querySelectorAll("button").forEach(b => b.onclick = () => {{ mode = b.dataset.mode; render(); }});
}}

function renderLegend() {{
  if (DATA.series.length <= 1 || mode === "table") {{ legendEl.innerHTML = ""; return; }}
  legendEl.innerHTML = DATA.series.map((s, i) =>
    `<button class="pill ${{hiddenSeries.has(i) ? "off" : ""}}" data-idx="${{i}}"><span class="dot" style="background:${{s.color}}"></span>${{s.name}}</button>`
  ).join("");
  legendEl.querySelectorAll("button").forEach(b => b.onclick = () => {{
    const idx = Number(b.dataset.idx);
    if (hiddenSeries.has(idx)) hiddenSeries.delete(idx); else if (DATA.series.length - hiddenSeries.size > 1) hiddenSeries.add(idx);
    render();
  }});
}}

function renderTable() {{
  if (DATA.columns.length && DATA.rows.length) {{
    const ths = DATA.columns.map(c => `<th>${{c}}</th>`).join("");
    const trs = DATA.rows.map(r => `<tr>${{r.map(c => `<td>${{c}}</td>`).join("")}}</tr>`).join("");
    stage.innerHTML = `<table><thead><tr>${{ths}}</tr></thead><tbody>${{trs}}</tbody></table>`;
    return;
  }}
  const active = DATA.series.map((s, i) => [s, i]).filter(([, i]) => !hiddenSeries.has(i));
  const totals = active.map(([s]) => s.values.reduce((a, b) => a + b, 0) || 1);
  const head = `<th>Categoría</th>` + active.map(([s]) => `<th class="num">${{s.name}}</th>`).join("") + (active.length === 1 ? `<th class="num">%</th>` : "");
  const body = DATA.labels.map((lb, li) => {{
    const cells = active.map(([s]) => `<td class="num">${{fmt(s.values[li])}}</td>`).join("");
    const pct = active.length === 1 ? `<td class="num" style="color:var(--muted)">${{((active[0][0].values[li] / totals[0]) * 100).toFixed(1)}}%</td>` : "";
    return `<tr><td>${{lb}}</td>${{cells}}${{pct}}</tr>`;
  }}).join("");
  stage.innerHTML = `<table><thead><tr>${{head}}</tr></thead><tbody>${{body}}</tbody></table>`;
}}

function render() {{
  renderTabs();
  renderLegend();
  if (mode === "table") {{ renderTable(); return; }}
  const active = DATA.series.map((s, i) => ({{ ...s, idx: i }})).filter(s => !hiddenSeries.has(s.idx));
  const W = 640, H = mode === "hbar" ? Math.max(250, DATA.labels.length * 42 + 40) : 290;
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", `0 0 ${{W}} ${{H}}`);
  stage.innerHTML = "";
  stage.appendChild(svg);

  if (mode === "donut" && active.length) {{
    const s = active[0];
    const total = s.values.reduce((a, b) => a + Math.max(0, b), 0) || 1;
    const cx = 185, cy = 145, r = 92, ir = 56;
    let ang = -Math.PI / 2;
    s.values.forEach((v, i) => {{
      const frac = Math.max(0, v) / total;
      const sweep = frac * Math.PI * 2;
      const col = DATA.palette[i % DATA.palette.length];
      if (sweep > 0.005) {{
        const p = document.createElementNS(ns, "path");
        const x1 = cx + r * Math.cos(ang), y1 = cy + r * Math.sin(ang);
        const x2 = cx + r * Math.cos(ang + sweep), y2 = cy + r * Math.sin(ang + sweep);
        const ix1 = cx + ir * Math.cos(ang + sweep), iy1 = cy + ir * Math.sin(ang + sweep);
        const ix2 = cx + ir * Math.cos(ang), iy2 = cy + ir * Math.sin(ang);
        const lg = sweep > Math.PI ? 1 : 0;
        p.setAttribute("d", `M ${{x1}} ${{y1}} A ${{r}} ${{r}} 0 ${{lg}} 1 ${{x2}} ${{y2}} L ${{ix1}} ${{iy1}} A ${{ir}} ${{ir}} 0 ${{lg}} 0 ${{ix2}} ${{iy2}} Z`);
        p.setAttribute("fill", col);
        p.style.cursor = "pointer";
        p.onmousemove = (e) => showTip(e, `<strong>${{DATA.labels[i]}}</strong><br/>${{fmt(v)}} · ${{(frac * 100).toFixed(1)}}%`);
        p.onmouseleave = hideTip;
        svg.appendChild(p);
      }}
      const ly = 54 + i * 28;
      if (ly < H - 14) {{
        svg.insertAdjacentHTML("beforeend", `<rect x="330" y="${{ly}}" width="10" height="10" rx="3" fill="${{col}}"/><text x="348" y="${{ly + 9}}" fill="#ECE6DB" font-size="12">${{DATA.labels[i]}}</text><text x="622" y="${{ly + 9}}" text-anchor="end" fill="#A0978B" font-size="11.5" font-family="monospace">${{fmt(v)}} (${{(frac*100).toFixed(1)}}%)</text>`);
      }}
      ang += sweep;
    }});
    svg.insertAdjacentHTML("beforeend", `<text x="${{cx}}" y="${{cy + 5}}" text-anchor="middle" fill="#ECE6DB" font-size="14" font-weight="700" font-family="monospace">${{fmt(total)}}</text>`);
    return;
  }}

  const maxV = Math.max(...active.flatMap(s => s.values), 1) * 1.15;
  if (mode === "hbar") {{
    const pL = 132, pR = 88, pT = 16, rowH = 38;
    const pW = W - pL - pR;
    DATA.labels.forEach((lb, ci) => {{
      const yBase = pT + ci * rowH;
      svg.insertAdjacentHTML("beforeend", `<text x="${{pL - 10}}" y="${{yBase + 19}}" text-anchor="end" fill="#A0978B" font-size="11.5">${{lb.slice(0, 18)}}</text>`);
      const bh = Math.max(8, Math.min(20, 22 / active.length));
      active.forEach((s, si) => {{
        const v = Math.max(0, s.values[ci]);
        const bw = Math.max(2, (v / maxV) * pW);
        const col = active.length === 1 ? DATA.palette[ci % DATA.palette.length] : s.color;
        const r = document.createElementNS(ns, "rect");
        r.setAttribute("x", pL); r.setAttribute("y", yBase + 6 + si * (bh + 3));
        r.setAttribute("width", bw); r.setAttribute("height", bh); r.setAttribute("rx", 4); r.setAttribute("fill", col);
        r.onmousemove = (e) => showTip(e, `<strong>${{lb}}</strong> · ${{s.name}}<br/>${{fmt(v)}}`);
        r.onmouseleave = hideTip;
        svg.appendChild(r);
        svg.insertAdjacentHTML("beforeend", `<text x="${{pL + bw + 8}}" y="${{yBase + 6 + si * (bh + 3) + bh - 2}}" fill="#ECE6DB" font-size="11" font-family="monospace">${{fmt(v)}}</text>`);
      }});
    }});
    return;
  }}

  const pL = 62, pR = 24, pT = 18, pB = 42;
  const pW = W - pL - pR, pH = H - pT - pB;
  for (let g = 0; g <= 4; g++) {{
    const gy = pT + pH * (1 - g / 4);
    const gv = maxV * (g / 4);
    svg.insertAdjacentHTML("beforeend", `<line x1="${{pL}}" y1="${{gy}}" x2="${{W - pR}}" y2="${{gy}}" stroke="rgba(255,255,255,0.06)"/><text x="${{pL - 8}}" y="${{gy + 4}}" text-anchor="end" fill="#8C8378" font-size="10" font-family="monospace">${{fmt(gv)}}</text>`);
  }}

  if (mode === "line") {{
    const sx = DATA.labels.length > 1 ? pW / (DATA.labels.length - 1) : pW;
    active.forEach(s => {{
      const pts = s.values.map((v, ci) => [pL + (DATA.labels.length > 1 ? ci * sx : pW / 2), pT + pH * (1 - Math.max(0, v) / maxV), v]);
      const poly = pts.map(([x, y]) => `${{x}},${{y}}`).join(" ");
      svg.insertAdjacentHTML("beforeend", `<polyline fill="none" stroke="${{s.color}}" stroke-width="2.5" stroke-linecap="round" points="${{poly}}"/>`);
      pts.forEach(([x, y, v], ci) => {{
        const c = document.createElementNS(ns, "circle");
        c.setAttribute("cx", x); c.setAttribute("cy", y); c.setAttribute("r", 4.5); c.setAttribute("fill", "#100F14"); c.setAttribute("stroke", s.color); c.setAttribute("stroke-width", 2.2);
        c.style.cursor = "pointer";
        c.onmousemove = (e) => showTip(e, `<strong>${{DATA.labels[ci]}}</strong> · ${{s.name}}<br/>${{fmt(v)}}`);
        c.onmouseleave = hideTip;
        svg.appendChild(c);
      }});
    }});
    DATA.labels.forEach((lb, ci) => {{
      const x = pL + (DATA.labels.length > 1 ? ci * sx : pW / 2);
      svg.insertAdjacentHTML("beforeend", `<text x="${{x}}" y="${{H - 14}}" text-anchor="middle" fill="#A0978B" font-size="10.5">${{lb.slice(0, 12)}}</text>`);
    }});
    return;
  }}

  const gw = pW / Math.max(1, DATA.labels.length);
  const bw = Math.min(42, Math.max(10, (gw * 0.66) / active.length));
  DATA.labels.forEach((lb, ci) => {{
    const gx = pL + ci * gw + gw / 2;
    const totalBw = bw * active.length + (active.length - 1) * 4;
    const sx = gx - totalBw / 2;
    active.forEach((s, si) => {{
      const v = Math.max(0, s.values[ci]);
      const bh = v > 0 ? Math.max(3, (v / maxV) * pH) : 0;
      const bx = sx + si * (bw + 4), by = pT + pH - bh;
      const col = active.length === 1 ? DATA.palette[ci % DATA.palette.length] : s.color;
      const r = document.createElementNS(ns, "rect");
      r.setAttribute("x", bx); r.setAttribute("y", by); r.setAttribute("width", bw); r.setAttribute("height", bh); r.setAttribute("rx", 4); r.setAttribute("fill", col);
      r.style.cursor = "pointer";
      r.onmousemove = (e) => showTip(e, `<strong>${{lb}}</strong><br/>${{s.name}}: ${{fmt(v)}}`);
      r.onmouseleave = hideTip;
      svg.appendChild(r);
      if (DATA.labels.length <= 7 && active.length === 1 && bh > 8) {{
        svg.insertAdjacentHTML("beforeend", `<text x="${{bx + bw/2}}" y="${{by - 6}}" text-anchor="middle" fill="#ECE6DB" font-size="10" font-family="monospace">${{fmt(v)}}</text>`);
      }}
    }});
    svg.insertAdjacentHTML("beforeend", `<text x="${{gx}}" y="${{H - 14}}" text-anchor="middle" fill="#A0978B" font-size="10.5">${{lb.slice(0, 12)}}</text>`);
  }});
}}
render();
</script>
</body>
</html>"""
    return interactive_html, static_svg


class GraphicsService:
    """Creates interactive HTML/SVG charts for the Web App and PNG snapshots for Telegram."""

    def create_visual_artifact(
        self,
        *,
        title: str,
        kind: str = "chart",
        summary: str = "",
        interactive_html: str = "",
        static_svg: str = "",
        chart_type: str = "",
        labels: list[str] | None = None,
        series: list[dict[str, Any]] | None = None,
        unit: str = "",
        columns: list[str] | None = None,
        rows: list[list[Any]] | None = None,
    ) -> dict[str, Any]:
        """Register a rich visual artifact for the current turn and render PNG fallback if SVG is supplied."""
        clean_title = (title or "Visualización").strip()
        clean_kind = (kind or "chart").strip().lower()
        clean_summary = (summary or "").strip()
        svg_code = (static_svg or "").strip()
        html_code = (interactive_html or "").strip()

        if (labels and series) or (columns and rows):
            built_html, built_svg = build_teatro_visual(
                title=clean_title,
                kind=clean_kind,
                summary=clean_summary,
                chart_type=(chart_type or "bar").strip().lower(),
                labels=labels or [],
                series=series or [],
                unit=(unit or "").strip(),
                columns=columns or [],
                rows=rows or [],
            )
            if not html_code:
                html_code = built_html
            if not svg_code or "<svg" not in svg_code:
                svg_code = built_svg

        if not svg_code or "<svg" not in svg_code:
            svg_code = _fallback_svg(clean_title, clean_summary)
        if not html_code:
            html_code = _wrap_svg_as_interactive_html(clean_title, svg_code, clean_summary)

        png_bytes = render_svg_to_png(svg_code)
        png_b64 = base64.b64encode(png_bytes).decode("ascii") if png_bytes else None

        artifact = VisualArtifact(
            artifact_id=f"vis_{uuid.uuid4().hex[:10]}",
            title=clean_title,
            kind=clean_kind,
            summary=clean_summary,
            html=html_code,
            svg=svg_code,
            png_b64=png_b64,
        )

        bucket = current_artifacts_var.get()
        if bucket is not None:
            bucket.append(artifact)

        return {
            "status": "ok",
            "artifact_id": artifact.artifact_id,
            "title": artifact.title,
            "kind": artifact.kind,
            "has_interactive_html": bool(artifact.html),
            "has_png_for_telegram": bool(artifact.png_b64),
        }
