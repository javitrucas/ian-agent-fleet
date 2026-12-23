"""Shared typed ArtifactSpec contract (Pydantic v2) for native generative UI rendering."""

from __future__ import annotations

from typing import Any, Literal
from urllib.parse import quote

from pydantic import BaseModel, Field

ArtifactType = Literal["chart", "map", "mermaid", "kpi_grid", "html_widget", "code_diff", "analysis"]

TEATRO_CHART_PALETTE: list[str] = [
    "#E89B48",  # Spotlight Amber
    "#DF6C4F",  # Warm Terracotta
    "#E6BA73",  # Burnished Gold
    "#63A389",  # Studio Sage
    "#8B7EB8",  # Slate Violet
    "#788496",  # Warm Stone
]


class ArtifactAction(BaseModel):
    """Interactive action button attached to a generative artifact card."""

    id: str
    label: str
    endpoint: str
    method: str = "POST"
    body: dict[str, Any] = Field(default_factory=dict)


class ArtifactSpec(BaseModel):
    """Typed artifact specification shared between Python backend and React renderers."""

    id: str
    type: ArtifactType
    title: str
    subtitle: str | None = None
    agent: str | None = "graphics"
    payload: dict[str, Any] = Field(default_factory=dict)
    actions: list[ArtifactAction] = Field(default_factory=list)


def build_echarts_option(
    *,
    title: str,
    chart_type: str,
    labels: list[str],
    series: list[dict[str, Any]],
    unit: str = "",
) -> dict[str, Any]:
    """Build a clean ECharts option dictionary aligned with Teatro de Luz Intimo."""
    ct = (chart_type or "bar").strip().lower()
    clean_labels = [str(lb) for lb in (labels or [])]
    unit_suffix = f" {unit}".rstrip() if unit else ""

    if ct == "donut":
        first_vals = (series[0].get("values") if series else []) or []
        pie_data = [
            {
                "name": lbl,
                "value": round(float(first_vals[idx]) if idx < len(first_vals) else 0.0, 2),
                "itemStyle": {"color": TEATRO_CHART_PALETTE[idx % len(TEATRO_CHART_PALETTE)]},
            }
            for idx, lbl in enumerate(clean_labels)
        ]
        return {
            "color": TEATRO_CHART_PALETTE,
            "tooltip": {"trigger": "item", "valueSuffix": unit_suffix},
            "legend": {"bottom": 4, "type": "scroll"},
            "series": [
                {
                    "name": (series[0].get("name") if series else title) or "Distribución",
                    "type": "pie",
                    "radius": ["48%", "74%"],
                    "center": ["50%", "45%"],
                    "avoidLabelOverlap": True,
                    "itemStyle": {"borderRadius": 6, "borderWidth": 2},
                    "label": {"show": False},
                    "emphasis": {"label": {"show": True, "fontSize": 13, "fontWeight": "bold"}},
                    "data": pie_data,
                }
            ],
        }

    is_horizontal = ct == "horizontal_bar"
    is_stacked = ct == "stacked_bar"
    is_area = ct == "area"
    is_line = ct in {"line", "area"}

    echarts_series: list[dict[str, Any]] = []
    for idx, s in enumerate(series or []):
        color = str(s.get("color") or TEATRO_CHART_PALETTE[idx % len(TEATRO_CHART_PALETTE)])
        raw_vals = [round(float(v), 2) for v in (s.get("values") or [])]
        if is_line:
            item: dict[str, Any] = {
                "name": str(s.get("name") or f"Serie {idx + 1}"),
                "type": "line",
                "smooth": 0.35,
                "symbol": "circle",
                "symbolSize": 7,
                "data": raw_vals,
                "lineStyle": {"width": 2.5, "color": color},
                "itemStyle": {"color": color},
            }
            if is_area:
                item["areaStyle"] = {"opacity": 0.18, "color": color}
            echarts_series.append(item)
        else:
            bar_item: dict[str, Any] = {
                "name": str(s.get("name") or f"Serie {idx + 1}"),
                "type": "bar",
                "data": raw_vals,
                "barMaxWidth": 34,
                "itemStyle": {
                    "color": color,
                    "borderRadius": [0, 6, 6, 0] if is_horizontal else [6, 6, 0, 0],
                },
            }
            if is_stacked:
                bar_item["stack"] = "total"
            echarts_series.append(bar_item)

    option: dict[str, Any] = {
        "color": TEATRO_CHART_PALETTE,
        "tooltip": {"trigger": "axis", "axisPointer": {"type": "shadow" if not is_line else "line"}},
        "legend": {"show": len(echarts_series) > 1, "top": 4},
        "grid": {
            "left": "3%",
            "right": "4%",
            "top": 38 if len(echarts_series) > 1 else 18,
            "bottom": 42 if len(clean_labels) >= 8 and not is_horizontal else 18,
            "containLabel": True,
        },
        "series": echarts_series,
    }

    if is_horizontal:
        option["xAxis"] = {"type": "value"}
        option["yAxis"] = {"type": "category", "data": clean_labels, "inverse": True}
    else:
        option["xAxis"] = {"type": "category", "data": clean_labels}
        option["yAxis"] = {"type": "value"}
        if len(clean_labels) >= 8 or is_line:
            option["dataZoom"] = [
                {"type": "inside", "xAxisIndex": 0},
                {"type": "slider", "xAxisIndex": 0, "height": 18, "bottom": 6},
            ]

    if unit:
        option["_unit"] = unit
    return option


def build_map_payload(
    *,
    route_coords: list[list[float]],
    markers: list[dict[str, Any]],
    distance_km: float = 0.0,
    duration_text: str = "",
    mode: str = "driving",
    elevation_profile: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build a clean GeoJSON MapPayload for MapLibre GL rendering."""
    features: list[dict[str, Any]] = []
    if len(route_coords) >= 2:
        features.append(
            {
                "type": "Feature",
                "properties": {"kind": "route", "mode": mode, "distance_km": distance_km, "duration_text": duration_text},
                "geometry": {"type": "LineString", "coordinates": route_coords},
            }
        )

    all_lons: list[float] = [float(c[0]) for c in route_coords if len(c) >= 2]
    all_lats: list[float] = [float(c[1]) for c in route_coords if len(c) >= 2]

    for m in markers:
        lon = float(m["lon"])
        lat = float(m["lat"])
        all_lons.append(lon)
        all_lats.append(lat)
        features.append(
            {
                "type": "Feature",
                "properties": {
                    "kind": str(m.get("role") or "stop"),
                    "name": str(m.get("name") or "Punto"),
                    "detail": str(m.get("detail") or ""),
                },
                "geometry": {"type": "Point", "coordinates": [lon, lat]},
            }
        )

    if all_lons and all_lats:
        bounds = [[min(all_lons), min(all_lats)], [max(all_lons), max(all_lats)]]
        center = [(min(all_lons) + max(all_lons)) / 2.0, (min(all_lats) + max(all_lats)) / 2.0]
    else:
        bounds = [[-3.72, 40.40], [-3.67, 40.43]]
        center = [-3.695, 40.415]

    return {
        "geojson": {"type": "FeatureCollection", "features": features},
        "bounds": bounds,
        "center": center,
        "distance_km": round(float(distance_km or 0.0), 2),
        "duration_text": duration_text,
        "mode": mode,
        "markers": markers,
        "elevation_profile": elevation_profile or [],
    }


# Above this many characters an artifact without native `spec` (a browser screenshot, mostly) leaves the history.
_DEFER_CHARS = 20_000
# Marks where the PNG goes inside `html`, so the same image does not travel twice. Mirrored in web/src/utils/deferredArtifact.ts.
PNG_SLOT = "{{ian:png_b64}}"


def defer_heavy_artifact(art: dict[str, Any], message_id: int) -> dict[str, Any]:
    """History version of a stored artifact: heavy ones go without `html`/`png_b64`, plus the URL to fetch them."""
    if art.get("spec") or not art.get("artifact_id") or len(art.get("html") or "") + len(art.get("png_b64") or "") < _DEFER_CHARS:
        return art
    url = f"/api/chat/artifacts/{message_id}/{quote(str(art['artifact_id']), safe='')}"
    return {**art, "html": "", "png_b64": None, "deferred_url": url}


def slim_artifact(art: dict[str, Any]) -> dict[str, Any]:
    """Full artifact, with the PNG embedded in `html` replaced by `PNG_SLOT`."""
    png, html = art.get("png_b64"), art.get("html")
    return {**art, "html": html.replace(png, PNG_SLOT)} if png and html else art


def public_artifact_dict(art: Any) -> dict[str, Any]:
    """Artifact as sent to the web / stored in chat history.

    Native analysis cards (Natalia) are drawn by the browser from `spec.payload`, so their PNG
    fallbacks (`png_b64`, `payload.telegram_pngs`) are only for Telegram and are dropped here.
    """
    spec = getattr(art, "spec", None)
    png = getattr(art, "png_b64", None)
    if isinstance(spec, dict) and spec.get("type") == "analysis":
        payload = {k: v for k, v in (spec.get("payload") or {}).items() if k != "telegram_pngs"}
        spec = {**spec, "payload": payload}
        png = None
    return {
        "artifact_id": art.artifact_id,
        "title": art.title,
        "kind": art.kind,
        "summary": art.summary,
        "html": art.html,
        "svg": art.svg,
        "png_b64": png,
        "spec": spec,
    }
