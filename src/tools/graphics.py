"""Graphics tool for Natalia (Grafista): interactive HTML/SVG/JS for Web and CairoSVG PNG for Telegram."""

from __future__ import annotations

import base64
import contextvars
import html as html_lib
import logging
import uuid
from typing import Any

from src.core.interfaces import VisualArtifact

logger = logging.getLogger(__name__)

# Holds artifacts generated during a single orchestrator turn
current_artifacts_var: contextvars.ContextVar[list[VisualArtifact] | None] = contextvars.ContextVar(
    "current_artifacts", default=None
)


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
    background: #0b101b;
    color: #e2e8f0;
    font-family: "Space Grotesk", "Inter", system-ui, sans-serif;
  }}
  h2 {{ margin: 0 0 6px 0; font-size: 16px; font-weight: 600; color: #f8fafc; }}
  p {{ margin: 0 0 14px 0; font-size: 12px; color: #94a3b8; }}
  .canvas {{
    background: rgba(255,255,255,0.03);
    border: 1px solid rgba(255,255,255,0.09);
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
    ) -> dict[str, Any]:
        """Register a rich visual artifact for the current turn and render PNG fallback if SVG is supplied."""
        clean_title = (title or "Visualización").strip()
        clean_kind = (kind or "chart").strip().lower()
        clean_summary = (summary or "").strip()
        svg_code = (static_svg or "").strip()
        html_code = (interactive_html or "").strip()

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
