"""Phase 2 tests: typed ArtifactSpec contracts, ECharts option builder, MapLibre GeoJSON routes & serialization."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from src.core.artifacts import ArtifactSpec, build_echarts_option, build_map_payload
from src.interfaces.web_api import _serialize_artifacts
from src.tools.graphics import GraphicsService, current_artifacts_var
from src.tools.maps_api import MapsService


def test_build_echarts_option_variants() -> None:
    bar_opt = build_echarts_option(
        title="Gastos por categoría",
        chart_type="horizontal_bar",
        labels=["Alquiler", "Comida", "Ocio"],
        series=[{"name": "Euros", "values": [950.0, 320.5, 140.0]}],
        unit="€",
    )
    assert bar_opt["yAxis"]["type"] == "category"
    assert bar_opt["xAxis"]["type"] == "value"
    assert bar_opt["series"][0]["type"] == "bar"
    assert bar_opt["_unit"] == "€"

    donut_opt = build_echarts_option(
        title="Distribución",
        chart_type="donut",
        labels=["Fijos", "Variables"],
        series=[{"name": "Mes", "values": [70, 30]}],
        unit="%",
    )
    assert donut_opt["series"][0]["type"] == "pie"
    assert len(donut_opt["series"][0]["data"]) == 2

    area_opt = build_echarts_option(
        title="Tendencia",
        chart_type="area",
        labels=[f"D{i}" for i in range(10)],
        series=[{"name": "Carga", "values": list(range(10))}],
    )
    assert area_opt["series"][0]["type"] == "line"
    assert "areaStyle" in area_opt["series"][0]
    assert "dataZoom" in area_opt


def test_graphics_service_emits_typed_specs() -> None:
    svc = GraphicsService()
    bucket: list[Any] = []
    token = current_artifacts_var.set(bucket)
    try:
        res_chart = svc.create_visual_artifact(
            title="Entrenos por mes",
            kind="chart",
            chart_type="bar",
            labels=["Ene", "Feb", "Mar"],
            series=[{"name": "Km", "values": [42, 58, 71]}],
            unit="km",
        )
        assert res_chart["spec_type"] == "chart"
        assert bucket[-1].spec is not None
        spec_chart = ArtifactSpec(**bucket[-1].spec)
        assert spec_chart.type == "chart"
        assert "option" in spec_chart.payload

        res_mmd = svc.create_visual_artifact(
            title="Flujo de despliegue",
            kind="diagram",
            mermaid_code="flowchart LR\n  A[Edit] --> B[Test] --> C[Deploy]",
        )
        assert res_mmd["spec_type"] == "mermaid"
        assert bucket[-1].spec["payload"]["code"].startswith("flowchart LR")

        res_kpi = svc.create_visual_artifact(
            title="KPIs Salud",
            kind="dashboard",
            chart_type="kpi_grid",
            kpi_items=[{"label": "HRV", "value": "68", "unit": "ms", "delta": "+4"}],
        )
        assert res_kpi["spec_type"] == "kpi_grid"
        assert bucket[-1].spec["payload"]["items"][0]["label"] == "HRV"

        res_html = svc.create_visual_artifact(
            title="Calculadora Hipoteca",
            kind="dashboard",
            interactive_html="<div>Simulador</div>",
            html_height=420,
        )
        assert res_html["spec_type"] == "html_widget"
        assert bucket[-1].spec["payload"]["height"] == 420

        serialized = _serialize_artifacts(bucket)
        assert len(serialized) == 4
        assert all(item["spec"] is not None for item in serialized)
    finally:
        current_artifacts_var.reset(token)


def test_maps_service_route_map_geojson_artifact(monkeypatch: Any, tmp_path: Path) -> None:
    svc = MapsService(use_mock=False)

    def fake_fetch(url: str, timeout_sec: float = 10.0) -> Any:
        if "routing.openstreetmap.de" in url or "router.project-osrm.org" in url:
            assert "geometries=geojson" in url
            return {
                "routes": [
                    {
                        "distance": 4200.0,
                        "duration": 960.0,
                        "geometry": {
                            "type": "LineString",
                            "coordinates": [[-3.7038, 40.4168], [-3.695, 40.419], [-3.688, 40.421]],
                        },
                    }
                ]
            }
        raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr("src.tools.maps_api.fetch_json", fake_fetch)

    bucket: list[Any] = []
    token = current_artifacts_var.set(bucket)
    try:
        res = svc.create_route_map(
            title="Ruta Retiro",
            origin="40.4168,-3.7038",
            stops=["40.4190,-3.6950"],
            destination="40.4210,-3.6880",
            mode="foot",
            elevation_profile=[{"km": 0, "ele_m": 650}, {"km": 2.1, "ele_m": 675}, {"km": 4.2, "ele_m": 662}],
        )
        assert res["status"] == "ok"
        assert res["spec_type"] == "map"
        assert res["markers_count"] == 3
        assert len(bucket) == 1
        spec = ArtifactSpec(**bucket[0].spec)
        assert spec.type == "map"
        fc = spec.payload["geojson"]
        assert fc["type"] == "FeatureCollection"
        line_features = [f for f in fc["features"] if f["geometry"]["type"] == "LineString"]
        point_features = [f for f in fc["features"] if f["geometry"]["type"] == "Point"]
        assert len(line_features) == 1
        assert len(line_features[0]["geometry"]["coordinates"]) >= 3
        assert len(point_features) == 3
        assert len(spec.payload["elevation_profile"]) == 3
    finally:
        current_artifacts_var.reset(token)


def test_build_map_payload_bounds_fallback() -> None:
    empty_payload = build_map_payload(route_coords=[], markers=[])
    assert len(empty_payload["bounds"]) == 2
    assert len(empty_payload["center"]) == 2
