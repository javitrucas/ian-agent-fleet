from src.tools.graphics import GraphicsService, current_artifacts_var


def test_structured_chart_generates_teatro_html_and_svg():
    svc = GraphicsService()
    token = current_artifacts_var.set([])
    try:
        res = svc.create_visual_artifact(
            title="Gastos de Diciembre 2026",
            kind="chart",
            summary="Comparativa por categoría",
            chart_type="bar",
            labels=["Supermercado", "Regalos", "Ocio"],
            series=[{"name": "Importe", "values": [45.37, 30.94, 28.39]}],
            unit="€",
        )
        artifacts = current_artifacts_var.get()
    finally:
        current_artifacts_var.reset(token)

    assert res["status"] == "ok"
    assert artifacts is not None and len(artifacts) == 1
    art = artifacts[0]
    assert "#100F14" in art.html
    assert "Supermercado" in art.html
    assert "<svg" in art.svg
    assert "Supermercado" in art.svg


def test_structured_table_generates_html_and_svg():
    svc = GraphicsService()
    token = current_artifacts_var.set([])
    try:
        res = svc.create_visual_artifact(
            title="Tabla Comparativa",
            kind="table",
            summary="Desglose",
            columns=["Categoría", "Importe"],
            rows=[["Supermercado", "45,37 €"], ["Ocio", "28,39 €"]],
        )
        artifacts = current_artifacts_var.get()
    finally:
        current_artifacts_var.reset(token)

    assert res["status"] == "ok"
    assert artifacts is not None and len(artifacts) == 1
    assert "Supermercado" in artifacts[0].html
    assert "45,37 €" in artifacts[0].svg


def test_stacked_bar_and_kpi_grid_generate_clean_html_and_svg():
    svc = GraphicsService()
    token = current_artifacts_var.set([])
    try:
        res_stacked = svc.create_visual_artifact(
            title="Fijos vs Variables",
            kind="chart",
            summary="Composición mensual",
            chart_type="stacked_bar",
            labels=["Oct", "Nov", "Dic"],
            series=[
                {"name": "Fijos", "values": [700, 710, 720]},
                {"name": "Variables", "values": [320, 410, 290]},
            ],
            unit="€",
        )
        res_kpi = svc.create_visual_artifact(
            title="Resumen Ejecutivo",
            kind="dashboard",
            summary="Métricas clave",
            chart_type="kpi_grid",
            labels=["Ingresos", "Gastos", "Ahorro"],
            series=[{"name": "Diciembre", "values": [2400, 1010, 1390]}],
            unit="€",
        )
        artifacts = current_artifacts_var.get()
    finally:
        current_artifacts_var.reset(token)

    assert res_stacked["status"] == "ok"
    assert res_kpi["status"] == "ok"
    assert artifacts is not None and len(artifacts) == 2
    assert "stacked_bar" in artifacts[0].html
    assert "Fijos" in artifacts[0].svg
    assert "kpi-grid" in artifacts[1].html
    assert "Ingresos" in artifacts[1].svg
    assert "2.400 €" in artifacts[1].svg
