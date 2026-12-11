"""Graphics tool for Natalia (Analista de datos): interactive HTML/SVG/JS for Web and CairoSVG PNG for Telegram."""

from __future__ import annotations

import base64
import contextvars
import html as html_lib
import json
import logging
import math
import uuid
from typing import Any

from src.core.artifacts import ArtifactSpec, build_echarts_option
from src.core.interfaces import VisualArtifact

logger = logging.getLogger(__name__)

# Holds artifacts generated during a single orchestrator turn
current_artifacts_var: contextvars.ContextVar[list[VisualArtifact] | None] = contextvars.ContextVar(
    "current_artifacts", default=None
)

_TEATRO_PALETTE = [
    "#E89B48",  # Spotlight Amber
    "#DF6C4F",  # Warm Terracotta
    "#E6BA73",  # Champagne Gold
    "#63A389",  # Studio Sage
    "#8B7EB8",  # Dusty Lavender
    "#788496",  # Warm Slate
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
  :root {{
    --bg: #14121A;
    --ink: #F6F1E7;
    --muted: #A99F91;
    --box: rgba(255,255,255,0.025);
    --border: rgba(246,241,231,0.09);
  }}
  html[data-theme="light"] {{
    --bg: #FAF7F0;
    --ink: #1C1917;
    --muted: #78716C;
    --box: rgba(28,25,23,0.03);
    --border: rgba(28,25,23,0.10);
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    padding: 16px 18px;
    background: var(--bg);
    color: var(--ink);
    font-family: "Plus Jakarta Sans", Inter, system-ui, -apple-system, sans-serif;
    -webkit-font-smoothing: antialiased;
  }}
  h2 {{ margin: 0 0 4px 0; font-size: 16px; font-weight: 500; color: var(--ink); font-family: "Fraunces", Georgia, serif; }}
  p {{ margin: 0 0 12px 0; font-size: 12px; color: var(--muted); line-height: 1.45; }}
  .canvas {{
    background: var(--box);
    border: 1px solid var(--border);
    border-radius: 14px;
    padding: 12px;
    overflow-x: auto;
  }}
  svg {{ max-width: 100%; height: auto; display: block; margin: 0 auto; }}
</style>
</head>
<body>
  <h2>{safe_title}</h2>
  {f"<p>{safe_summary}</p>" if safe_summary else ""}
  <div class="canvas">{svg}</div>
  <script>
    (function () {{
      const notify = () => {{
        try {{
          window.parent.postMessage({{ type: "ian-visual-height", height: Math.ceil(document.documentElement.scrollHeight) }}, "*");
        }} catch (e) {{}}
      }};
      if (typeof ResizeObserver !== "undefined") {{
        new ResizeObserver(notify).observe(document.body);
      }}
      window.addEventListener("load", notify);
      setTimeout(notify, 60);
    }})();
  </script>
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


def _fmt_axis_tick(val: float) -> str:
    av = abs(val)
    if av >= 1_000_000:
        return f"{val / 1_000_000:.1f}M"
    if av >= 1_000:
        return f"{val / 1_000:.1f}k" if abs(val % 1000) >= 50 else f"{int(round(val / 1000))}k"
    return _fmt_num(val, "")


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

    # Horizontal Ranked Bars (for rankings / single-series category lists)
    if (chart_type == "horizontal_bar" or (chart_type in {"bar", ""} and len(series) == 1 and len(labels) >= 3)) and series:
        s0 = series[0]
        vals = [max(0.0, v) for v in s0["values"]]
        max_val = max(vals + [1.0]) * 1.12
        total_v = sum(vals) or 1.0
        row_h = min(44, max(28, 285 // max(1, len(labels))))
        pad_l, pad_r, y_start = 170, 128, 102
        bar_area_w = w - pad_l - pad_r
        for ci, lbl in enumerate(labels[:8]):
            v = vals[ci]
            ry = y_start + ci * row_h
            bh = 12
            bw = max(4.0, (v / max_val) * bar_area_w)
            col = _TEATRO_PALETTE[ci % len(_TEATRO_PALETTE)]
            parts.append(
                f'<text x="{pad_l - 14}" y="{ry + 10}" text-anchor="end" fill="#ECE6DB" font-size="12" font-family="sans-serif">{esc(lbl[:20])}</text>'
            )
            parts.append(
                f'<rect x="{pad_l}" y="{ry}" width="{bar_area_w}" height="{bh}" rx="6" fill="#231F2C"/>'
            )
            parts.append(
                f'<rect x="{pad_l}" y="{ry}" width="{bw:.1f}" height="{bh}" rx="6" fill="{col}"/>'
            )
            pct = (v / total_v) * 100
            parts.append(
                f'<text x="{w - 34}" y="{ry + 10}" text-anchor="end" fill="#ECE6DB" font-size="11.5" font-family="monospace">{esc(_fmt_num(v, unit))} ({pct:.1f}%)</text>'
            )
        parts.append("</svg>")
        return "".join(parts)

    # KPI Cards Grid (for executive / financial summaries)
    if chart_type == "kpi_grid" and series:
        vals = series[0]["values"]
        cols = min(3, max(1, len(labels)))
        rows_cnt = math.ceil(len(labels) / cols)
        card_w = (w - 68 - (cols - 1) * 14) / cols
        card_h = min(132, max(84, (h - 118 - (rows_cnt - 1) * 14) / max(1, rows_cnt)))
        for idx, lbl in enumerate(labels[:6]):
            r_idx, c_idx = divmod(idx, cols)
            cx = 34 + c_idx * (card_w + 14)
            cy = 96 + r_idx * (card_h + 14)
            col = _TEATRO_PALETTE[idx % len(_TEATRO_PALETTE)]
            val = vals[idx] if idx < len(vals) else 0.0
            parts.append(
                f'<rect x="{cx:.1f}" y="{cy:.1f}" width="{card_w:.1f}" height="{card_h:.1f}" rx="12" fill="#1F1C27" stroke="#2F2A3A" stroke-width="1"/>'
            )
            parts.append(f'<circle cx="{cx + 18:.1f}" cy="{cy + 24:.1f}" r="4.5" fill="{col}"/>')
            parts.append(
                f'<text x="{cx + 30:.1f}" y="{cy + 28:.1f}" fill="#A0978B" font-size="11.5" font-family="sans-serif">{esc(lbl[:24])}</text>'
            )
            parts.append(
                f'<text x="{cx + 18:.1f}" y="{cy + card_h - 24:.1f}" fill="#ECE6DB" font-size="22" font-weight="700" font-family="monospace">{esc(_fmt_num(val, unit))}</text>'
            )
        parts.append("</svg>")
        return "".join(parts)

    # Bar / Grouped Bar / Stacked Bar / Line
    pad_l, pad_r, pad_t, pad_b = 70, 36, 108, 68
    plot_w = w - pad_l - pad_r
    plot_h = h - pad_t - pad_b
    if chart_type == "stacked_bar":
        cat_totals = [sum(max(0.0, s["values"][ci]) for s in series) for ci in range(len(labels))]
        max_val = max(cat_totals + [1.0]) * 1.15
    else:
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
        dash = ' stroke-dasharray="3 4"' if g > 0 else ""
        parts.append(f'<line x1="{pad_l}" y1="{gy:.1f}" x2="{w - pad_r}" y2="{gy:.1f}" stroke="#272330" stroke-width="1"{dash}/>')
        parts.append(
            f'<text x="{pad_l - 8}" y="{gy + 4:.1f}" text-anchor="end" fill="#8C8378" font-size="10" font-family="monospace">{esc(_fmt_axis_tick(gval))}</text>'
        )

    n_cats = len(labels)
    if chart_type in {"line", "area"}:
        step_x = plot_w / max(1, n_cats - 1) if n_cats > 1 else plot_w
        base_y = pad_t + plot_h
        for si, s in enumerate(series):
            pts = []
            for ci, v in enumerate(s["values"]):
                px = pad_l + (ci * step_x if n_cats > 1 else plot_w / 2)
                py = pad_t + plot_h * (1 - max(0.0, v) / max_val)
                pts.append((px, py, v))
            poly = " ".join(f"{px:.1f},{py:.1f}" for px, py, _ in pts)
            if pts and (chart_type == "area" or len(series) == 1):
                area_poly = f"{pts[0][0]:.1f},{base_y:.1f} {poly} {pts[-1][0]:.1f},{base_y:.1f}"
                parts.append(f'<polygon fill="{s["color"]}" fill-opacity="0.16" points="{area_poly}"/>')
            parts.append(f'<polyline fill="none" stroke="{s["color"]}" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" points="{poly}"/>')
            for px, py, v in pts:
                parts.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="4.2" fill="#100F14" stroke="{s["color"]}" stroke-width="2.2"/>')
        for ci, lbl in enumerate(labels):
            px = pad_l + (ci * step_x if n_cats > 1 else plot_w / 2)
            parts.append(f'<text x="{px:.1f}" y="{h - 28}" text-anchor="middle" fill="#A0978B" font-size="10.5" font-family="sans-serif">{esc(lbl[:12])}</text>')
    elif chart_type == "stacked_bar":
        group_w = plot_w / max(1, n_cats)
        bar_w = min(48.0, max(16.0, group_w * 0.54))
        for ci, lbl in enumerate(labels):
            gx = pad_l + ci * group_w + group_w / 2
            bx = gx - bar_w / 2
            acc_h = 0.0
            total_cat = 0.0
            for s in series:
                v = max(0.0, s["values"][ci])
                total_cat += v
                bh = (v / max_val) * plot_h if v > 0 else 0.0
                acc_h += bh
                by = pad_t + plot_h - acc_h
                if bh > 1.0:
                    parts.append(
                        f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bar_w:.1f}" height="{bh:.1f}" rx="3" fill="{s["color"]}"/>'
                    )
            if acc_h > 6 and n_cats <= 8:
                parts.append(
                    f'<text x="{gx:.1f}" y="{pad_t + plot_h - acc_h - 6:.1f}" text-anchor="middle" fill="#ECE6DB" font-size="10" font-family="monospace">{esc(_fmt_num(total_cat, unit))}</text>'
                )
            parts.append(
                f'<text x="{gx:.1f}" y="{h - 28}" text-anchor="middle" fill="#A0978B" font-size="10.5" font-family="sans-serif">{esc(lbl[:12])}</text>'
            )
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
    --bg-dark: #100F14;
    --canvas: #14121A;
    --border: rgba(246,241,231,0.09);
    --grid: rgba(246,241,231,0.06);
    --track: rgba(246,241,231,0.045);
    --ink: #F6F1E7;
    --muted: #A99F91;
    --amber: #E89B48;
    --tab-active-bg: rgba(232,155,72,0.16);
    --tab-active-ink: #F5C787;
    --tip-bg: rgba(16,15,20,0.96);
    --tip-border: rgba(232,155,72,0.34);
  }}
  html[data-theme="light"] {{
    --canvas: #FAF7F0;
    --border: rgba(28,25,23,0.10);
    --grid: rgba(28,25,23,0.08);
    --track: rgba(28,25,23,0.055);
    --ink: #1C1917;
    --muted: #78716C;
    --amber: #C27422;
    --tab-active-bg: rgba(194,116,34,0.14);
    --tab-active-ink: #9A5514;
    --tip-bg: rgba(255,252,247,0.97);
    --tip-border: rgba(194,116,34,0.35);
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    padding: 16px 18px 18px;
    background: var(--canvas);
    color: var(--ink);
    font-family: "Plus Jakarta Sans", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    -webkit-font-smoothing: antialiased;
  }}
  .wrap {{ display: flex; flex-direction: column; gap: 14px; }}
  .head {{ display: flex; flex-wrap: wrap; align-items: flex-start; justify-content: space-between; gap: 10px; }}
  h2 {{ margin: 0; font-family: "Fraunces", Georgia, serif; font-size: 18px; font-weight: 500; letter-spacing: -0.015em; color: var(--ink); }}
  .sub {{ margin: 3px 0 0; font-size: 12px; color: var(--muted); line-height: 1.45; max-width: 54ch; }}
  .hero {{
    display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 14px;
    padding: 10px 0 12px; border-top: 1px solid var(--border); border-bottom: 1px solid var(--border);
  }}
  .hero-stat {{ display: flex; flex-direction: column; gap: 2px; }}
  .hero-label {{ font-size: 10px; text-transform: uppercase; letter-spacing: .12em; color: var(--muted); }}
  .hero-val {{ font-family: "Fraunces", Georgia, serif; font-size: 22px; font-weight: 500; font-variant-numeric: tabular-nums; color: var(--ink); }}
  .hero-val-sm {{ font-size: 13px; font-weight: 600; color: var(--ink); }}
  .hero-meta {{ font-size: 11px; font-family: ui-monospace, SFMono-Regular, monospace; color: var(--amber); font-variant-numeric: tabular-nums; }}
  .tabs {{ display: inline-flex; gap: 2px; background: var(--track); border: 1px solid var(--border); padding: 3px; border-radius: 999px; }}
  .head-tools {{ display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }}
  .copy-btn {{ border: 1px solid var(--border); background: var(--track); color: var(--muted); font-size: 10.5px; font-weight: 500; padding: 5px 10px; border-radius: 999px; cursor: pointer; transition: color .15s, border-color .15s, background .15s; }}
  .copy-btn:hover {{ color: var(--ink); border-color: var(--tip-border); }}
  .copy-btn.done {{ color: var(--tab-active-ink); background: var(--tab-active-bg); border-color: var(--tip-border); }}
  .tab {{ border: 0; background: transparent; color: var(--muted); font-size: 11px; font-weight: 500; padding: 5px 11px; border-radius: 999px; cursor: pointer; transition: background .16s, color .16s; }}
  .tab:hover {{ color: var(--ink); }}
  .tab.active {{ background: var(--tab-active-bg); color: var(--tab-active-ink); }}
  .legend {{ display: flex; flex-wrap: wrap; gap: 6px; }}
  .pill {{ display: inline-flex; align-items: center; gap: 6px; font-size: 11px; padding: 4px 10px; border-radius: 999px; border: 1px solid var(--border); background: var(--track); color: var(--ink); cursor: pointer; transition: opacity .15s; }}
  .pill.off {{ opacity: 0.38; }}
  .dot {{ width: 8px; height: 8px; border-radius: 999px; }}
  .stage {{ position: relative; min-height: 240px; animation: teatroReveal .24s ease-out; }}
  @keyframes teatroReveal {{ from {{ opacity: 0; transform: translateY(4px); }} to {{ opacity: 1; transform: translateY(0); }} }}
  svg {{ width: 100%; height: auto; display: block; overflow: visible; }}
  .datum {{ transition: opacity .16s ease, transform .18s ease; cursor: pointer; outline: none; }}
  .datum:focus-visible {{ filter: drop-shadow(0 0 6px var(--amber)); }}
  .dim .datum:not(.hot) {{ opacity: 0.32; }}
  .tooltip {{
    position: fixed; pointer-events: none; z-index: 50; opacity: 0;
    background: var(--tip-bg); border: 1px solid var(--tip-border);
    border-radius: 10px; padding: 8px 11px; font-size: 11.5px; color: var(--ink); line-height: 1.45;
    box-shadow: 0 14px 32px rgba(0,0,0,0.28); transition: opacity .12s;
  }}
  table {{ width: 100%; border-collapse: collapse; font-size: 12.5px; }}
  th, td {{ text-align: left; padding: 9px 10px; border-bottom: 1px solid var(--border); }}
  th {{ font-size: 10px; text-transform: uppercase; letter-spacing: .1em; color: var(--muted); font-weight: 600; }}
  td.num, th.num {{ text-align: right; font-variant-numeric: tabular-nums; font-family: ui-monospace, SFMono-Regular, monospace; }}
  tr:hover td {{ background: var(--track); }}
  .microbar {{ height: 4px; border-radius: 999px; background: var(--track); overflow: hidden; margin-top: 4px; }}
  .microfill {{ height: 100%; border-radius: 999px; }}
  .kpi-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(175px, 1fr)); gap: 12px; margin-top: 4px; }}
  .kpi-card {{ background: var(--track); border: 1px solid var(--border); border-radius: 14px; padding: 14px 16px; transition: border-color .16s, transform .16s; }}
  .kpi-card:hover {{ border-color: var(--tip-border); transform: translateY(-1px); }}
  .kpi-head {{ display: flex; align-items: center; gap: 7px; font-size: 11px; color: var(--muted); text-transform: uppercase; letter-spacing: .08em; }}
  .kpi-val {{ margin-top: 10px; font-family: "Fraunces", Georgia, serif; font-size: 24px; font-weight: 500; font-variant-numeric: tabular-nums; color: var(--ink); }}
  .kpi-sub {{ margin-top: 4px; font-size: 11px; color: var(--muted); font-family: ui-monospace, SFMono-Regular, monospace; }}
</style>
</head>
<body>
<div class="wrap">
  <div class="head">
    <div>
      <h2>{safe_title}</h2>
      {f'<p class="sub">{safe_summary}</p>' if safe_summary else ''}
    </div>
    <div class="head-tools">
      <div id="tabs" class="tabs" role="tablist"></div>
      <button id="copyCsvBtn" class="copy-btn" type="button" title="Copiar datos en CSV">CSV</button>
    </div>
  </div>
  <div id="hero"></div>
  <div id="legend" class="legend"></div>
  <div id="stage" class="stage"></div>
</div>
<div id="tip" class="tooltip"></div>
<script>
const DATA = {payload_json};
const stage = document.getElementById("stage");
const heroEl = document.getElementById("hero");
const tabsEl = document.getElementById("tabs");
const legendEl = document.getElementById("legend");
const tip = document.getElementById("tip");
const copyCsvBtn = document.getElementById("copyCsvBtn");
const hiddenSeries = new Set();

function buildCsv() {{
  if (DATA.columns.length && DATA.rows.length) {{
    return [DATA.columns.join(","), ...DATA.rows.map(r => r.map(c => `"${{String(c).replace(/"/g, '""')}}"`).join(","))].join("\\n");
  }}
  const hdr = ["Etiqueta", ...DATA.series.map(s => s.name)].join(",");
  const rows = DATA.labels.map((lb, i) => [ `"${{String(lb).replace(/"/g, '""')}}"`, ...DATA.series.map(s => s.values[i] ?? 0) ].join(","));
  return [hdr, ...rows].join("\\n");
}}
if (copyCsvBtn) {{
  copyCsvBtn.onclick = () => {{
    try {{
      navigator.clipboard?.writeText(buildCsv());
      copyCsvBtn.textContent = "Copiado";
      copyCsvBtn.classList.add("done");
      setTimeout(() => {{ copyCsvBtn.textContent = "CSV"; copyCsvBtn.classList.remove("done"); }}, 1400);
    }} catch (e) {{}}
  }};
}}

const preferRanked = DATA.series.length === 1 && DATA.labels.length >= 3 && (DATA.chartType === "bar" || DATA.chartType === "horizontal_bar" || !DATA.chartType);
let mode = DATA.columns.length && !DATA.series.length
  ? "table"
  : (DATA.chartType === "kpi_grid"
      ? "kpi"
      : (DATA.chartType === "stacked_bar"
          ? "stacked"
          : (DATA.chartType === "donut" ? "donut" : (DATA.chartType === "line" || DATA.chartType === "area" ? "line" : (preferRanked ? "hbar" : "bar")))));

function fmt(v) {{
  const n = Number(v || 0);
  const str = Math.abs(n - Math.round(n)) < 1e-6 ? Math.round(n).toLocaleString("es-ES") : n.toLocaleString("es-ES", {{ minimumFractionDigits: 2, maximumFractionDigits: 2 }});
  return DATA.unit ? `${{str}} ${{DATA.unit}}` : str;
}}
function fmtAxis(v) {{
  const n = Number(v || 0);
  const an = Math.abs(n);
  if (an >= 1000000) return `${{(n / 1000000).toFixed(1)}}M`;
  if (an >= 1000) return Math.abs(n % 1000) >= 50 ? `${{(n / 1000).toFixed(1)}}k` : `${{Math.round(n / 1000)}}k`;
  return Math.abs(n - Math.round(n)) < 1e-6 ? Math.round(n).toLocaleString("es-ES") : n.toFixed(1);
}}
function showTip(e, html) {{
  tip.innerHTML = html;
  tip.style.opacity = "1";
  tip.style.left = Math.min(window.innerWidth - 205, e.clientX + 14) + "px";
  tip.style.top = Math.max(8, e.clientY - 42) + "px";
}}
function hideTip() {{ tip.style.opacity = "0"; }}
function cssVar(name, fallback) {{ return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback; }}

function renderHero(active) {{
  if (!active.length || !DATA.labels.length) {{ heroEl.innerHTML = ""; return; }}
  const s0 = active[0];
  const total = s0.values.reduce((a, b) => a + Math.max(0, b), 0);
  let maxIdx = 0;
  s0.values.forEach((v, i) => {{ if (v > s0.values[maxIdx]) maxIdx = i; }});
  const topVal = s0.values[maxIdx] || 0;
  const topPct = total > 0 ? ((topVal / total) * 100).toFixed(1) : "0.0";
  heroEl.innerHTML = `
    <div class="hero">
      <div class="hero-stat">
        <span class="hero-label">${{active.length > 1 ? s0.name : "Total acumulado"}}</span>
        <span class="hero-val">${{fmt(total)}}</span>
      </div>
      <div class="hero-stat">
        <span class="hero-label">Mayor peso</span>
        <span class="hero-val-sm">${{DATA.labels[maxIdx] || "—"}} · <span class="hero-meta">${{fmt(topVal)}} (${{topPct}}%)</span></span>
      </div>
      <div class="hero-stat">
        <span class="hero-label">Elementos</span>
        <span class="hero-val-sm">${{DATA.labels.length}} categorías</span>
      </div>
    </div>`;
}}

function renderTabs() {{
  const opts = DATA.series.length ? [
    ...(DATA.chartType === "kpi_grid" ? [["kpi", "KPIs"]] : []),
    ["hbar", "Ranking"],
    ["bar", "Columnas"],
    ...(DATA.series.length >= 2 ? [["stacked", "Apilado"]] : []),
    ...(DATA.series.length === 1 ? [["donut", "Anillo"]] : [["line", "Tendencia"]]),
    ...(DATA.series.length === 1 ? [["line", "Curva"]] : []),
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
  const head = `<th>Categoría</th>` + active.map(([s]) => `<th class="num">${{s.name}}</th>`).join("") + (active.length === 1 ? `<th class="num">Peso</th>` : "");
  const body = DATA.labels.map((lb, li) => {{
    const pctVal = active.length === 1 ? (active[0][0].values[li] / totals[0]) * 100 : 0;
    const bar = active.length === 1 ? `<div class="microbar"><div class="microfill" style="width:${{Math.min(100, pctVal)}}%;background:${{DATA.palette[li % DATA.palette.length]}}"></div></div>` : "";
    const cells = active.map(([s]) => `<td class="num">${{fmt(s.values[li])}}</td>`).join("");
    const pct = active.length === 1 ? `<td class="num" style="color:var(--muted)">${{pctVal.toFixed(1)}}%</td>` : "";
    return `<tr><td><div>${{lb}}</div>${{bar}}</td>${{cells}}${{pct}}</tr>`;
  }}).join("");
  stage.innerHTML = `<table><thead><tr>${{head}}</tr></thead><tbody>${{body}}</tbody></table>`;
}}

function attachDim(el) {{
  el.addEventListener("mouseenter", () => {{ stage.classList.add("dim"); el.classList.add("hot"); }});
  el.addEventListener("mouseleave", () => {{ stage.classList.remove("dim"); el.classList.remove("hot"); hideTip(); }});
}}

function render() {{
  const active = DATA.series.map((s, i) => ({{ ...s, idx: i }})).filter(s => !hiddenSeries.has(s.idx));
  renderTabs();
  renderHero(active);
  renderLegend();
  if (mode === "table") {{ renderTable(); return; }}
  if (mode === "kpi" && active.length) {{
    const s0 = active[0];
    const total = s0.values.reduce((a, b) => a + Math.max(0, b), 0) || 1;
    stage.innerHTML = `<div class="kpi-grid">${{DATA.labels.map((lb, i) => {{
      const v = s0.values[i] ?? 0;
      const pct = ((Math.max(0, v) / total) * 100).toFixed(1);
      const col = DATA.palette[i % DATA.palette.length];
      return `<div class="kpi-card"><div class="kpi-head"><span class="dot" style="background:${{col}}"></span><span>${{lb}}</span></div><div class="kpi-val">${{fmt(v)}}</div><div class="kpi-sub">${{s0.name}} · ${{pct}}%</div></div>`;
    }}).join("")}}</div>`;
    return;
  }}

  const inkCol = cssVar("--ink", "#F6F1E7");
  const mutedCol = cssVar("--muted", "#A99F91");
  const gridCol = cssVar("--grid", "rgba(255,255,255,0.06)");
  const trackCol = cssVar("--track", "rgba(255,255,255,0.05)");
  const canvasCol = cssVar("--canvas", "#14121A");

  const W = 640;
  const H = mode === "hbar"
    ? Math.max(220, DATA.labels.length * 46 + 18)
    : (mode === "donut" ? Math.max(280, DATA.labels.length * 32 + 56) : 284);
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", `0 0 ${{W}} ${{H}}`);
  stage.innerHTML = "";
  stage.appendChild(svg);

  const defs = document.createElementNS(ns, "defs");
  DATA.palette.forEach((col, i) => {{
    const g = document.createElementNS(ns, "linearGradient");
    g.setAttribute("id", `grad-${{i}}`);
    g.setAttribute("x1", "0"); g.setAttribute("y1", "0"); g.setAttribute("x2", mode === "hbar" ? "1" : "0"); g.setAttribute("y2", mode === "hbar" ? "0" : "1");
    g.innerHTML = `<stop offset="0%" stop-color="${{col}}" stop-opacity="0.96"/><stop offset="100%" stop-color="${{col}}" stop-opacity="0.58"/>`;
    defs.appendChild(g);
  }});
  svg.appendChild(defs);

  if (mode === "donut" && active.length) {{
    const s = active[0];
    const total = s.values.reduce((a, b) => a + Math.max(0, b), 0) || 1;
    const cx = 165, cy = Math.min(150, H / 2), r = 92, ir = 64;
    const ringTrack = document.createElementNS(ns, "circle");
    ringTrack.setAttribute("cx", cx); ringTrack.setAttribute("cy", cy);
    ringTrack.setAttribute("r", (r + ir) / 2); ringTrack.setAttribute("fill", "none");
    ringTrack.setAttribute("stroke", trackCol); ringTrack.setAttribute("stroke-width", r - ir);
    svg.appendChild(ringTrack);
    const centerName = document.createElementNS(ns, "text");
    centerName.setAttribute("x", cx); centerName.setAttribute("y", cy - 8);
    centerName.setAttribute("text-anchor", "middle"); centerName.setAttribute("fill", mutedCol);
    centerName.setAttribute("font-size", "11"); centerName.textContent = "Total";
    const centerVal = document.createElementNS(ns, "text");
    centerVal.setAttribute("x", cx); centerVal.setAttribute("y", cy + 14);
    centerVal.setAttribute("text-anchor", "middle"); centerVal.setAttribute("fill", inkCol);
    centerVal.setAttribute("font-size", "16"); centerVal.setAttribute("font-weight", "600");
    centerVal.setAttribute("font-family", "Georgia, serif"); centerVal.textContent = fmt(total);

    let ang = -Math.PI / 2;
    const gap = 0.028;
    const legTop = Math.max(28, cy - (DATA.labels.length * 30) / 2);
    s.values.forEach((v, i) => {{
      const frac = Math.max(0, v) / total;
      const sweep = Math.max(0, frac * Math.PI * 2 - gap);
      const col = DATA.palette[i % DATA.palette.length];
      if (sweep > 0.008) {{
        const g = document.createElementNS(ns, "g");
        g.setAttribute("class", "datum");
        g.setAttribute("tabindex", "0");
        const p = document.createElementNS(ns, "path");
        const a0 = ang + gap / 2, a1 = a0 + sweep;
        const x1 = cx + r * Math.cos(a0), y1 = cy + r * Math.sin(a0);
        const x2 = cx + r * Math.cos(a1), y2 = cy + r * Math.sin(a1);
        const ix1 = cx + ir * Math.cos(a1), iy1 = cy + ir * Math.sin(a1);
        const ix2 = cx + ir * Math.cos(a0), iy2 = cy + ir * Math.sin(a0);
        const lg = sweep > Math.PI ? 1 : 0;
        p.setAttribute("d", `M ${{x1}} ${{y1}} A ${{r}} ${{r}} 0 ${{lg}} 1 ${{x2}} ${{y2}} L ${{ix1}} ${{iy1}} A ${{ir}} ${{ir}} 0 ${{lg}} 0 ${{ix2}} ${{iy2}} Z`);
        p.setAttribute("fill", `url(#grad-${{i % DATA.palette.length}})`);
        g.appendChild(p);
        g.addEventListener("mousemove", (e) => {{
          centerName.textContent = DATA.labels[i].slice(0, 18);
          centerVal.textContent = `${{(frac * 100).toFixed(1)}}%`;
          showTip(e, `<strong>${{DATA.labels[i]}}</strong><br/>${{fmt(v)}} · ${{(frac * 100).toFixed(1)}}%`);
        }});
        g.addEventListener("mouseleave", () => {{
          centerName.textContent = "Total";
          centerVal.textContent = fmt(total);
        }});
        attachDim(g);
        svg.appendChild(g);
      }}
      const ly = legTop + i * 30;
      if (ly < H - 8) {{
        svg.insertAdjacentHTML("beforeend", `<circle cx="314" cy="${{ly + 5}}" r="4.5" fill="${{col}}"/><text x="328" y="${{ly + 9}}" fill="${{inkCol}}" font-size="12" font-weight="500">${{DATA.labels[i].slice(0, 22)}}</text><text x="630" y="${{ly + 9}}" text-anchor="end" fill="${{mutedCol}}" font-size="11" font-family="ui-monospace, monospace">${{fmt(v)}} · ${{(frac*100).toFixed(1)}}%</text>`);
      }}
      ang += frac * Math.PI * 2;
    }});
    svg.appendChild(centerName);
    svg.appendChild(centerVal);
    return;
  }}

  const maxV = mode === "stacked"
    ? Math.max(...DATA.labels.map((_, ci) => active.reduce((acc, s) => acc + Math.max(0, s.values[ci] || 0), 0)), 1) * 1.12
    : Math.max(...active.flatMap(s => s.values), 1) * 1.12;
  if (mode === "hbar") {{
    const pL = 148, pR = 116, pT = 10, rowH = 44;
    const pW = W - pL - pR;
    const total0 = active.length === 1 ? (active[0].values.reduce((a, b) => a + Math.max(0, b), 0) || 1) : 1;
    DATA.labels.forEach((lb, ci) => {{
      const yBase = pT + ci * rowH;
      const gRow = document.createElementNS(ns, "g");
      gRow.setAttribute("class", "datum");
      gRow.setAttribute("tabindex", "0");
      gRow.insertAdjacentHTML("beforeend", `<text x="${{pL - 12}}" y="${{yBase + 22}}" text-anchor="end" fill="${{inkCol}}" font-size="12" font-weight="500"><tspan fill="${{mutedCol}}" font-size="10" font-family="ui-monospace, monospace">#${{ci + 1}} </tspan>${{lb.slice(0, 17)}}</text>`);
      const bh = Math.max(8, Math.min(18, 22 / active.length));
      active.forEach((s, si) => {{
        const v = Math.max(0, s.values[ci]);
        const by = yBase + 10 + si * (bh + 4);
        const bw = Math.max(4, (v / maxV) * pW);
        const track = document.createElementNS(ns, "rect");
        track.setAttribute("x", pL); track.setAttribute("y", by); track.setAttribute("width", pW); track.setAttribute("height", bh); track.setAttribute("rx", bh / 2); track.setAttribute("fill", trackCol);
        gRow.appendChild(track);
        const r = document.createElementNS(ns, "rect");
        r.setAttribute("x", pL); r.setAttribute("y", by); r.setAttribute("width", bw); r.setAttribute("height", bh); r.setAttribute("rx", bh / 2);
        r.setAttribute("fill", active.length === 1 ? `url(#grad-${{ci % DATA.palette.length}})` : s.color);
        gRow.appendChild(r);
        if (active.length === 1) {{
          const pct = ((v / total0) * 100).toFixed(1);
          gRow.insertAdjacentHTML("beforeend", `<text x="${{W - 4}}" y="${{yBase + 22}}" text-anchor="end" fill="${{inkCol}}" font-size="11" font-family="ui-monospace, monospace">${{fmt(v)}} <tspan fill="${{mutedCol}}">(${{pct}}%)</tspan></text>`);
        }}
      }});
      gRow.addEventListener("mousemove", (e) => {{
        const lines = active.map(s => `${{s.name}}: <strong>${{fmt(s.values[ci])}}</strong>`).join("<br/>");
        showTip(e, `<strong>${{lb}}</strong><br/>${{lines}}`);
      }});
      attachDim(gRow);
      svg.appendChild(gRow);
    }});
    return;
  }}

  const pL = 62, pR = 22, pT = 18, pB = 38;
  const pW = W - pL - pR, pH = H - pT - pB;
  for (let g = 0; g <= 4; g++) {{
    const gy = pT + pH * (1 - g / 4);
    const gv = maxV * (g / 4);
    svg.insertAdjacentHTML("beforeend", `<line x1="${{pL}}" y1="${{gy}}" x2="${{W - pR}}" y2="${{gy}}" stroke="${{gridCol}}" stroke-dasharray="${{g === 0 ? "none" : "3 4"}}"/><text x="${{pL - 10}}" y="${{gy + 4}}" text-anchor="end" fill="${{mutedCol}}" font-size="10" font-family="ui-monospace, monospace">${{fmtAxis(gv)}}</text>`);
  }}

  if (active.length === 1 && active[0].values.length >= 3 && mode !== "stacked") {{
    const avg = active[0].values.reduce((a, b) => a + Math.max(0, b), 0) / active[0].values.length;
    const avgY = pT + pH * (1 - avg / maxV);
    const amberCol = cssVar("--amber", "#E89B48");
    svg.insertAdjacentHTML("beforeend", `<line x1="${{pL}}" y1="${{avgY}}" x2="${{W - pR}}" y2="${{avgY}}" stroke="${{amberCol}}" stroke-opacity="0.45" stroke-dasharray="5 5"/><text x="${{W - pR}}" y="${{avgY - 5}}" text-anchor="end" fill="${{amberCol}}" font-size="9.5" font-family="ui-monospace, monospace">Media ${{fmtAxis(avg)}}</text>`);
  }}

  if (mode === "line") {{
    const sx = DATA.labels.length > 1 ? pW / (DATA.labels.length - 1) : pW;
    const crosshair = document.createElementNS(ns, "line");
    crosshair.setAttribute("y1", pT); crosshair.setAttribute("y2", pT + pH);
    crosshair.setAttribute("stroke", cssVar("--amber", "#E89B48"));
    crosshair.setAttribute("stroke-opacity", "0"); crosshair.setAttribute("stroke-dasharray", "3 3");
    svg.appendChild(crosshair);

    active.forEach((s, si) => {{
      const pts = s.values.map((v, ci) => [pL + (DATA.labels.length > 1 ? ci * sx : pW / 2), pT + pH * (1 - Math.max(0, v) / maxV), v]);
      let d = `M ${{pts[0][0]}} ${{pts[0][1]}}`;
      for (let i = 0; i < pts.length - 1; i++) {{
        const [x0, y0] = pts[i], [x1, y1] = pts[i + 1];
        const cxm = (x0 + x1) / 2;
        d += ` C ${{cxm}} ${{y0}}, ${{cxm}} ${{y1}}, ${{x1}} ${{y1}}`;
      }}
      const areaD = `${{d}} L ${{pts[pts.length - 1][0]}} ${{pT + pH}} L ${{pts[0][0]}} ${{pT + pH}} Z`;
      const ag = document.createElementNS(ns, "linearGradient");
      ag.setAttribute("id", `area-${{si}}`); ag.setAttribute("x1", "0"); ag.setAttribute("y1", "0"); ag.setAttribute("x2", "0"); ag.setAttribute("y2", "1");
      ag.innerHTML = `<stop offset="0%" stop-color="${{s.color}}" stop-opacity="0.30"/><stop offset="100%" stop-color="${{s.color}}" stop-opacity="0.0"/>`;
      defs.appendChild(ag);
      svg.insertAdjacentHTML("beforeend", `<path d="${{areaD}}" fill="url(#area-${{si}})"/><path d="${{d}}" fill="none" stroke="${{s.color}}" stroke-width="2.5" stroke-linecap="round"/>`);
      pts.forEach(([x, y, v], ci) => {{
        const c = document.createElementNS(ns, "circle");
        c.setAttribute("cx", x); c.setAttribute("cy", y); c.setAttribute("r", 4.5); c.setAttribute("fill", canvasCol); c.setAttribute("stroke", s.color); c.setAttribute("stroke-width", 2.4);
        c.setAttribute("class", "datum");
        c.setAttribute("tabindex", "0");
        c.addEventListener("mousemove", (e) => {{
          crosshair.setAttribute("x1", x); crosshair.setAttribute("x2", x); crosshair.setAttribute("stroke-opacity", "0.45");
          showTip(e, `<strong>${{DATA.labels[ci]}}</strong> · ${{s.name}}<br/>${{fmt(v)}}`);
        }});
        c.addEventListener("mouseleave", () => crosshair.setAttribute("stroke-opacity", "0"));
        attachDim(c);
        svg.appendChild(c);
      }});
    }});
    DATA.labels.forEach((lb, ci) => {{
      const x = pL + (DATA.labels.length > 1 ? ci * sx : pW / 2);
      svg.insertAdjacentHTML("beforeend", `<text x="${{x}}" y="${{H - 12}}" text-anchor="middle" fill="${{mutedCol}}" font-size="10.5">${{lb.slice(0, 12)}}</text>`);
    }});
    return;
  }}

  if (mode === "stacked") {{
    const gw = pW / Math.max(1, DATA.labels.length);
    const bw = Math.min(44, Math.max(14, gw * 0.56));
    DATA.labels.forEach((lb, ci) => {{
      const gx = pL + ci * gw + gw / 2;
      const bx = gx - bw / 2;
      let accH = 0;
      let totalCat = 0;
      const g = document.createElementNS(ns, "g");
      g.setAttribute("class", "datum");
      active.forEach((s) => {{
        const v = Math.max(0, s.values[ci] || 0);
        totalCat += v;
        const bh = v > 0 ? Math.max(2, (v / maxV) * pH) : 0;
        accH += bh;
        const by = pT + pH - accH;
        if (bh > 0.5) {{
          const r = document.createElementNS(ns, "rect");
          r.setAttribute("x", bx); r.setAttribute("y", by); r.setAttribute("width", bw); r.setAttribute("height", bh); r.setAttribute("rx", 3);
          r.setAttribute("fill", s.color);
          g.appendChild(r);
        }}
      }});
      if (DATA.labels.length <= 8 && accH > 8) {{
        g.insertAdjacentHTML("beforeend", `<text x="${{gx}}" y="${{pT + pH - accH - 7}}" text-anchor="middle" fill="${{inkCol}}" font-size="10.5" font-family="ui-monospace, monospace">${{fmt(totalCat)}}</text>`);
      }}
      g.addEventListener("mousemove", (e) => {{
        const lines = active.map(s => `${{s.name}}: <strong>${{fmt(s.values[ci] || 0)}}</strong>`).join("<br/>");
        showTip(e, `<strong>${{lb}}</strong> · Total ${{fmt(totalCat)}}<br/>${{lines}}`);
      }});
      attachDim(g);
      svg.appendChild(g);
      svg.insertAdjacentHTML("beforeend", `<text x="${{gx}}" y="${{H - 12}}" text-anchor="middle" fill="${{mutedCol}}" font-size="10.5">${{lb.slice(0, 12)}}</text>`);
    }});
    return;
  }}

  const gw = pW / Math.max(1, DATA.labels.length);
  const bw = Math.min(38, Math.max(10, (gw * 0.62) / active.length));
  DATA.labels.forEach((lb, ci) => {{
    const gx = pL + ci * gw + gw / 2;
    const totalBw = bw * active.length + (active.length - 1) * 5;
    const sx = gx - totalBw / 2;
    active.forEach((s, si) => {{
      const v = Math.max(0, s.values[ci]);
      const bh = v > 0 ? Math.max(4, (v / maxV) * pH) : 0;
      const bx = sx + si * (bw + 5), by = pT + pH - bh;
      const g = document.createElementNS(ns, "g");
      g.setAttribute("class", "datum");
      const rTop = Math.min(6, bw / 2, bh);
      const pathD = `M ${{bx}} ${{pT + pH}} L ${{bx}} ${{by + rTop}} Q ${{bx}} ${{by}} ${{bx + rTop}} ${{by}} L ${{bx + bw - rTop}} ${{by}} Q ${{bx + bw}} ${{by}} ${{bx + bw}} ${{by + rTop}} L ${{bx + bw}} ${{pT + pH}} Z`;
      const p = document.createElementNS(ns, "path");
      p.setAttribute("d", pathD);
      p.setAttribute("fill", active.length === 1 ? `url(#grad-${{ci % DATA.palette.length}})` : s.color);
      g.appendChild(p);
      if (DATA.labels.length <= 7 && active.length === 1 && bh > 10) {{
        g.insertAdjacentHTML("beforeend", `<text x="${{bx + bw/2}}" y="${{by - 7}}" text-anchor="middle" fill="${{inkCol}}" font-size="10.5" font-family="ui-monospace, monospace">${{fmt(v)}}</text>`);
      }}
      g.addEventListener("mousemove", (e) => showTip(e, `<strong>${{lb}}</strong><br/>${{s.name}}: ${{fmt(v)}}`));
      attachDim(g);
      svg.appendChild(g);
    }});
    svg.insertAdjacentHTML("beforeend", `<text x="${{gx}}" y="${{H - 12}}" text-anchor="middle" fill="${{mutedCol}}" font-size="10.5">${{lb.slice(0, 12)}}</text>`);
  }});
}}
render();
(function () {{
  const notifyHeight = () => {{
    try {{
      const h = Math.ceil(document.documentElement.scrollHeight);
      window.parent.postMessage({{ type: "ian-visual-height", height: h }}, "*");
    }} catch (e) {{}}
  }};
  if (typeof ResizeObserver !== "undefined") {{
    new ResizeObserver(notifyHeight).observe(document.body);
  }}
  window.addEventListener("load", notifyHeight);
  setTimeout(notifyHeight, 80);
}})();
</script>
</body>
</html>"""
    return interactive_html, static_svg


def _normalize_kpi_items(
    *,
    kpi_items: list[dict[str, Any]] | None,
    labels: list[str] | None,
    series: list[dict[str, Any]] | None,
    unit: str,
) -> list[dict[str, Any]]:
    if kpi_items:
        return [
            {
                "label": str(item.get("label") or item.get("name") or "KPI"),
                "value": item.get("value", "—"),
                "unit": str(item.get("unit") or unit or ""),
                **({"delta": str(item["delta"])} if item.get("delta") is not None else {}),
            }
            for item in kpi_items
        ]
    values = (series[0].get("values") if series else []) or []
    return [
        {
            "label": str(lbl),
            "value": values[idx] if idx < len(values) else "—",
            "unit": unit,
        }
        for idx, lbl in enumerate(labels or [])
    ]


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
        mermaid_code: str = "",
        map_payload: dict[str, Any] | None = None,
        kpi_items: list[dict[str, Any]] | None = None,
        html_height: int | None = None,
    ) -> dict[str, Any]:
        """Register a rich visual artifact for the current turn and render PNG fallback if SVG is supplied."""
        artifact_id = f"vis_{uuid.uuid4().hex[:10]}"
        clean_title = (title or "Visualización").strip()
        clean_kind = (kind or "chart").strip().lower()
        clean_summary = (summary or "").strip()
        clean_chart_type = (chart_type or "bar").strip().lower()
        clean_unit = (unit or "").strip()
        clean_mermaid = (mermaid_code or "").strip()
        svg_code = (static_svg or "").strip()
        raw_interactive_html = (interactive_html or "").strip()
        html_code = raw_interactive_html

        if (labels and series) or (columns and rows):
            built_html, built_svg = build_teatro_visual(
                title=clean_title,
                kind=clean_kind,
                summary=clean_summary,
                chart_type=clean_chart_type,
                labels=labels or [],
                series=series or [],
                unit=clean_unit,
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

        spec_obj = self._build_spec(
            artifact_id=artifact_id,
            title=clean_title,
            kind=clean_kind,
            summary=clean_summary,
            chart_type=clean_chart_type,
            labels=labels,
            series=series,
            unit=clean_unit,
            columns=columns,
            rows=rows,
            mermaid_code=clean_mermaid,
            map_payload=map_payload,
            kpi_items=kpi_items,
            interactive_html=raw_interactive_html or html_code,
            html_height=html_height,
        )

        png_bytes = render_svg_to_png(svg_code)
        png_b64 = base64.b64encode(png_bytes).decode("ascii") if png_bytes else None

        artifact = VisualArtifact(
            artifact_id=artifact_id,
            title=clean_title,
            kind=clean_kind,
            summary=clean_summary,
            html=html_code,
            svg=svg_code,
            png_b64=png_b64,
            spec=spec_obj.model_dump(),
        )

        bucket = current_artifacts_var.get()
        if bucket is not None:
            bucket.append(artifact)

        return {
            "status": "ok",
            "artifact_id": artifact.artifact_id,
            "title": artifact.title,
            "kind": artifact.kind,
            "spec_type": spec_obj.type,
            "has_interactive_html": bool(artifact.html),
            "has_png_for_telegram": bool(artifact.png_b64),
        }

    def _build_spec(
        self,
        *,
        artifact_id: str,
        title: str,
        kind: str,
        summary: str,
        chart_type: str,
        labels: list[str] | None,
        series: list[dict[str, Any]] | None,
        unit: str,
        columns: list[str] | None,
        rows: list[list[Any]] | None,
        mermaid_code: str,
        map_payload: dict[str, Any] | None,
        kpi_items: list[dict[str, Any]] | None,
        interactive_html: str,
        html_height: int | None,
    ) -> ArtifactSpec:
        if map_payload:
            return ArtifactSpec(
                id=artifact_id,
                type="map",
                title=title,
                subtitle=summary or None,
                payload=map_payload,
            )
        if mermaid_code:
            return ArtifactSpec(
                id=artifact_id,
                type="mermaid",
                title=title,
                subtitle=summary or None,
                payload={"code": mermaid_code},
            )
        if chart_type == "kpi_grid" or kpi_items:
            items = _normalize_kpi_items(kpi_items=kpi_items, labels=labels, series=series, unit=unit)
            return ArtifactSpec(
                id=artifact_id,
                type="kpi_grid",
                title=title,
                subtitle=summary or None,
                payload={"items": items, "unit": unit},
            )
        if labels and series:
            option = build_echarts_option(
                title=title,
                chart_type=chart_type,
                labels=labels,
                series=series,
                unit=unit,
            )
            return ArtifactSpec(
                id=artifact_id,
                type="chart",
                title=title,
                subtitle=summary or None,
                payload={"option": option, "unit": unit, "chart_type": chart_type},
            )
        widget_payload: dict[str, Any] = {"html": interactive_html}
        if html_height:
            widget_payload["height"] = html_height
        if columns and rows:
            widget_payload["columns"] = columns
            widget_payload["rows"] = rows
        return ArtifactSpec(
            id=artifact_id,
            type="html_widget",
            title=title,
            subtitle=summary or None,
            payload=widget_payload,
        )
