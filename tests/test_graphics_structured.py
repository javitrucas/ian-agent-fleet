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
