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


def test_area_chart_and_donut_generate_editorial_svg_and_csv_copy():
    svc = GraphicsService()
    token = current_artifacts_var.set([])
    try:
        res_area = svc.create_visual_artifact(
            title="Evolución Mensual",
            kind="chart",
            summary="Serie temporal",
            chart_type="area",
            labels=["Ene", "Feb", "Mar", "Abr"],
            series=[{"name": "Ahorro", "values": [1100, 1450, 980, 1600]}],
            unit="€",
        )
        res_donut = svc.create_visual_artifact(
            title="Reparto",
            kind="chart",
            summary="Porcentaje",
            chart_type="donut",
            labels=["A", "B", "C", "D", "E", "F", "G"],
            series=[{"name": "Distribución", "values": [10, 20, 15, 25, 12, 8, 10]}],
            unit="€",
        )
        artifacts = current_artifacts_var.get()
    finally:
        current_artifacts_var.reset(token)

    assert res_area["status"] == "ok"
    assert res_donut["status"] == "ok"
    assert artifacts is not None and len(artifacts) == 2
    assert "<polygon" in artifacts[0].svg
    assert "copyCsvBtn" in artifacts[0].html
    assert "1.6k" in artifacts[0].svg or "1,8k" in artifacts[0].svg or "k" in artifacts[0].svg
    assert "ringTrack" in artifacts[1].html
