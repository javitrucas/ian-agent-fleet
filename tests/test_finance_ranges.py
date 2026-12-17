"""Filtros de rango/texto en finanzas y reintegros como línea propia (modo mock, sin red)."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.tools.finance_api import FinanceService


def _service(tmp_path: Path, rows: list[dict]) -> FinanceService:
    svc = FinanceService(
        use_mock=True,
        sheet_id="demo_sheet",
        sheet_range="Gastos!A1:F200",
        credentials_path=tmp_path / "missing.json",
        token_path=tmp_path / "token.json",
    )
    # Datos propios (meses de 2001) en lugar de los de ejemplo del mock.
    svc._fetch_all_rows = lambda rows=rows: [dict(r, fila=i + 2) for i, r in enumerate(rows)]  # type: ignore[method-assign]
    return svc


def _row(fecha: str, concepto: str, importe: float, tipo: str = "Gasto", categoria: str = "Ocio", notas: str = "") -> dict:
    return {"fecha": fecha, "concepto": concepto, "importe": importe, "tipo": tipo, "categoria": categoria, "metodo": "Tarjeta", "notas": notas}


@pytest.fixture()
def svc(tmp_path: Path) -> FinanceService:
    return _service(
        tmp_path,
        [
            _row("2001-03-02", "Cerveza Estrella", 3.0),
            _row("2001-03-09", "Caña en el bar", 2.5),
            _row("2001-03-10", "Cena con birra", 20.0),
            _row("2001-03-20", "Alquiler", 500.0, categoria="Vivienda"),
            _row("2001-02-05", "BIRRA artesana", 4.0),
            _row("2001-02-20", "Mercadona", 60.0, categoria="Supermercado"),
            _row("2001-03-12", "Nómina", 1000.0, tipo="Ingreso", categoria="Nómina"),
        ],
    )


def test_date_range_is_inclusive_and_returns_total(svc: FinanceService) -> None:
    res = svc.read_expense_rows(desde="2001-03-01", hasta="2001-03-09")
    assert [r["concepto"] for r in res["rows"]] == ["Cerveza Estrella", "Caña en el bar"]
    assert res["total_matching_eur"] == 5.5


def test_text_filter_ignores_case_and_accents_and_accepts_alternatives(svc: FinanceService) -> None:
    res = svc.read_expense_rows(texto="cerveza|birra|caña")
    assert res["total_matching_rows"] == 4
    assert res["total_matching_eur"] == 29.5
    assert svc.read_expense_rows(texto="CANA")["total_matching_rows"] == 1  # «caña» sin tilde ni eñe


def test_total_covers_all_matches_even_when_rows_are_limited(svc: FinanceService) -> None:
    res = svc.read_expense_rows(texto="cerveza|birra|caña", limit=1)
    assert res["count"] == 1 and res["total_matching_eur"] == 29.5


def test_text_filter_reports_matches_hidden_by_tipo(svc: FinanceService) -> None:
    res = svc.read_expense_rows(texto="nómina")
    assert res["total_matching_rows"] == 0
    assert res["coincidencias_en_otros_tipos"] == {"Ingreso": 1}


def test_invalid_range_is_an_error_not_a_silent_empty_result(svc: FinanceService) -> None:
    assert svc.read_expense_rows(desde="9 de marzo")["status"] == "error"
    assert svc.summarize_expenses(desde="2001-03-10", hasta="2001-03-01")["status"] == "error"


def test_summarize_with_range_and_text(svc: FinanceService) -> None:
    res = svc.summarize_expenses(desde="2001-03-01", hasta="2001-03-31", texto="cerveza|birra|caña")
    assert res["total_gastos_eur"] == 25.5
    assert res["range_filter"] == {"desde": "2001-03-01", "hasta": "2001-03-31"}


def test_compare_periods_same_cutoff_day_in_both_months(svc: FinanceService) -> None:
    res = svc.compare_periods("2001-03", "2001-02", hasta_dia=9)
    assert res["hasta_dia"] == 9
    assert res["period_a_summary"]["consumption_eur"] == 5.5  # 2 y 9 de marzo; el 10 y el 20 quedan fuera
    assert res["baseline_summary"]["consumption_eur"] == 4.0  # solo el 5 de febrero; el 20 queda fuera
    assert svc.compare_periods("2001-03", "2001-02", hasta_dia=40)["status"] == "error"


def test_reintegro_is_separate_from_income_and_nets_the_spend(tmp_path: Path) -> None:
    """La fixture del banco: compras 0,10 + 0,20 + 19,70 = 20 € brutos y un reintegro de 5 € → neto 15 €."""
    svc = _service(
        tmp_path,
        [
            _row("2001-04-01", "Compra A", 0.10),
            _row("2001-04-02", "Compra B", 0.20),
            _row("2001-04-03", "Compra C", 19.70),
            _row("2001-04-04", "Reintegro compra C", 5.0, tipo="Ingreso", categoria="Devoluciones"),
        ],
    )
    res = svc.summarize_expenses(month="2001-04")
    assert res["total_gastos_eur"] == 20.0  # bruto
    assert res["total_reintegros_eur"] == 5.0
    assert res["gasto_neto_eur"] == 15.0
    assert res["total_ingresos_eur"] == 0.0, "una devolución no es un ingreso"
    assert res["ahorro_total_eur"] == -15.0
    assert res["balance_neto_eur"] == -15.0

    rows = svc.read_expense_rows(month="2001-04", tipo="todos", texto="reintegro")
    assert rows["total_matching_eur"] == 5.0


def test_normal_income_is_not_treated_as_reintegro(svc: FinanceService) -> None:
    res = svc.summarize_expenses(month="2001-03")
    assert res["total_reintegros_eur"] == 0.0
    assert res["total_ingresos_eur"] == 1000.0
