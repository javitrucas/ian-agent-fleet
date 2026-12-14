"""Apple Pay → expenses sheet: parsing, ingestion, inference, daily check, approval and sheet append."""

from __future__ import annotations

import dataclasses
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from src.core import confirmations
from src.core.database import Database
from src.core.expenses_autofill import (
    ACTION_TYPE,
    ExpenseAutofillService,
    parse_check_time,
    parse_payment_datetime,
)
from src.core.fast_router import FastPathRouter
from src.tools.expense_inference import ExpenseInference, clean_merchant, describe_row, parse_amount_text
from src.tools.finance_api import FinanceService, _append_range

HISTORY = [
    {"fecha": "2026-12-14", "concepto": "alquiler diciembre", "categoria": "Alquiler", "importe": 825.0, "tipo": "Gasto", "metodo": "Revolut"},
    {"fecha": "2026-12-14", "concepto": "gym pero con descuento", "categoria": "Deporte", "importe": 27.97, "tipo": "Gasto", "metodo": "Revolut"},
    {"fecha": "2026-12-13", "concepto": "Ocio", "categoria": "Ocio", "importe": 7.2, "tipo": "Gasto", "metodo": "BBVA"},
    {"fecha": "2026-12-12", "concepto": "regalo?? minifiguras shrek", "categoria": "Regalos", "importe": 11.98, "tipo": "Gasto", "metodo": "BBVA"},
    {"fecha": "2026-12-10", "concepto": "Tesco compra semana", "categoria": "Comida", "importe": 40.1, "tipo": "Gasto", "metodo": "Revolut"},
    {"fecha": "2026-12-03", "concepto": "Tesco", "categoria": "Comida", "importe": 22.0, "tipo": "Gasto", "metodo": "Revolut"},
    {"fecha": "2026-12-02", "concepto": "Tesco gasolina", "categoria": "Transporte", "importe": 50.0, "tipo": "Gasto", "metodo": "Revolut"},
    {"fecha": "2026-12-01", "concepto": "Nómina", "categoria": "Sueldo", "importe": 2500.0, "tipo": "Ingreso", "metodo": "BBVA"},
]


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("12,50 €", 12.5),
        ("€12.50", 12.5),
        ("12.5", 12.5),
        (12.5, 12.5),
        ("1.234,56 €", 1234.56),
        ("€1,234.56", 1234.56),
        ("1,234", 1234.0),
        ("EUR 3", 3.0),
        ("-4,99 €", 4.99),
        ("12,5 €", 12.5),
        ("", None),
        ("gratis", None),
        ("0,00 €", None),
        (None, None),
    ],
)
def test_parse_amount_text(raw: Any, expected: float | None) -> None:
    assert parse_amount_text(raw) == expected


def test_parse_payment_datetime_and_check_time() -> None:
    from zoneinfo import ZoneInfo

    tz = ZoneInfo("Europe/Dublin")
    assert parse_payment_datetime("2026-12-14T13:45:00+01:00", tz).astimezone(timezone.utc).hour == 12
    assert parse_payment_datetime("14 Dec 2026 at 13:45", tz) == datetime(2026, 12, 14, 13, 45, tzinfo=tz)
    assert parse_payment_datetime("14 dic 2026, 13:45", tz) == datetime(2026, 12, 14, 13, 45, tzinfo=tz)
    assert parse_payment_datetime("14/12/2026, 13:45", tz) == datetime(2026, 12, 14, 13, 45, tzinfo=tz)
    assert parse_payment_datetime("", tz) is None
    assert parse_payment_datetime("ayer por la tarde", tz) is None
    assert parse_check_time("21:30").hour == 21 and parse_check_time("9.05").minute == 5
    assert parse_check_time("off") is None and parse_check_time("25:00") is None


def test_clean_merchant_and_describe_row() -> None:
    assert clean_merchant("SQ *CAFE NERO 1234 CORK") == "Cafe Nero Cork"
    assert clean_merchant("  Tesco   Stores ") == "Tesco Stores"
    row = {"fecha": "2026-12-14", "concepto": "Tesco", "categoria": "Comida", "importe": 12.5, "metodo": "Revolut"}
    assert describe_row(row) == "14/12/2026 · Tesco · Comida · 12,50 € · Revolut"


# ---------------------------------------------------------------------------
# Inference
# ---------------------------------------------------------------------------


def test_category_from_history_wins_then_keywords_then_fallback() -> None:
    inf = ExpenseInference(HISTORY)
    # Most frequent category among past "tesco" rows (Comida x2 vs Transporte x1).
    assert inf.infer_category("TESCO") == "Comida"
    # No history for Lidl: keyword map → grocery-like category that EXISTS in the sheet.
    assert inf.infer_category("Lidl Cork") == "Comida"
    assert inf.infer_category("Starbucks") == "Comida"  # cafés → Comida (no "Restaurantes" in the sheet)
    assert inf.infer_category("Omniplex Cinema") == "Ocio"
    assert inf.infer_category("Ferretería Paco") == "Otros"
    assert "Sueldo" not in inf.categories  # income categories are never proposed for an expense


def test_category_keywords_prefer_existing_supermarket_and_llm_fallback() -> None:
    history = HISTORY + [{"fecha": "2026-11-01", "concepto": "Compra", "categoria": "Supermercado", "importe": 9.0, "tipo": "Gasto", "metodo": "BBVA"}]
    assert ExpenseInference(history).infer_category("Mercadona") == "Supermercado"

    class FakeLLM:
        def __init__(self, answer: str) -> None:
            self.answer = answer
            self.calls = 0

        def make_user_message(self, text: str) -> dict[str, str]:
            return {"role": "user", "content": text}

        def generate(self, **_: Any) -> Any:
            self.calls += 1
            return SimpleNamespace(text=self.answer)

    good = FakeLLM('{"categoria": "regalos"}')
    assert ExpenseInference(HISTORY, llm_client=good).infer_category("Smyths Toys") == "Regalos"
    invented = FakeLLM('{"categoria": "Juguetería"}')  # not in the sheet → ignored
    assert ExpenseInference(HISTORY, llm_client=invented).infer_category("Smyths Toys") == "Otros"


def test_method_inference_maps_cards_to_existing_values() -> None:
    inf = ExpenseInference(HISTORY)
    assert inf.infer_method("Revolut Visa") == "Revolut"
    assert inf.infer_method("BBVA Visa") == "BBVA"
    assert inf.infer_method("bbva") == "BBVA"
    assert inf.infer_method("AIB Debit") == "AIB Debit"
    assert inf.infer_method("") in {"Revolut", "BBVA"}


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------


class FakeFinance:
    def __init__(self, rows: list[dict[str, Any]] | None = None, *, fail: str = "") -> None:
        self.rows = list(rows or [])
        self.appended: list[list[dict[str, Any]]] = []
        self.fail = fail
        self.reads = 0

    def all_rows(self) -> list[dict[str, Any]]:
        self.reads += 1
        if self.fail == "read":
            raise RuntimeError("503 unavailable")
        return list(self.rows)

    def inference(self) -> ExpenseInference:
        return ExpenseInference(HISTORY + self.rows)

    def append_expense_rows(self, rows: list[dict[str, Any]]) -> dict[str, Any]:
        if self.fail == "write":
            return {"status": "error", "message": "Compártela como Editor con ian@proj.iam.gserviceaccount.com"}
        self.appended.append([dict(r) for r in rows])
        return {"status": "ok", "appended": len(rows)}


class Clock:
    def __init__(self, dt: datetime) -> None:
        self.dt = dt

    def __call__(self) -> datetime:
        return self.dt


TZ = "Europe/Dublin"  # UTC+0 in December: local time == UTC


@pytest.fixture()
def db(tmp_path: Path) -> Database:
    database = Database(tmp_path / "t.db")
    yield database
    database.close()


def _svc(db: Database, finance: FakeFinance, at: datetime) -> tuple[ExpenseAutofillService, Clock]:
    clock = Clock(at)
    return ExpenseAutofillService(db, finance, timezone_name=TZ, check_time="21:30", now_fn=clock), clock


def _utc(h: int, m: int = 0, day: int = 14) -> datetime:
    return datetime(2026, 12, day, h, m, tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
# Ingestion
# ---------------------------------------------------------------------------


def test_ingest_parses_and_dedups_within_three_minutes(db: Database) -> None:
    svc, clock = _svc(db, FakeFinance(), _utc(13, 45))
    first = svc.ingest_payment({"merchant": "TESCO STORES 3245", "amount": "12,50 €", "card": "Revolut Visa"})
    assert first["ok"] and not first["duplicate"]
    assert "Tesco" in first["message"] and "12,50 €" in first["message"]

    clock.dt += timedelta(minutes=2)
    dup = svc.ingest_payment({"merchant": "Tesco Stores", "amount": "€12.50", "card": "Revolut"})
    assert dup["duplicate"] and dup["payment_id"] == first["payment_id"]

    other = svc.ingest_payment({"merchant": "Tesco Stores", "amount": "3", "card": "Revolut"})
    assert not other["duplicate"]

    clock.dt += timedelta(minutes=4)
    later = svc.ingest_payment({"merchant": "Tesco Stores", "amount": "12.5", "card": "Revolut"})
    assert not later["duplicate"]

    rows = svc.list_payments(local_date="2026-12-14")
    assert [r["amount"] for r in rows] == [12.5, 3.0, 12.5]
    assert rows[0]["status"] == "pending" and rows[0]["merchant"] == "Tesco Stores"
    assert rows[0]["local_time"] == "13:45"

    bad = svc.ingest_payment({"merchant": "Tesco", "amount": "gratis"})
    assert bad["ok"] is False


def test_ingest_uses_payment_date_in_local_timezone(db: Database) -> None:
    svc, _ = _svc(db, FakeFinance(), _utc(0, 30, day=15))
    res = svc.ingest_payment({"merchant": "Bar", "amount": 4, "date": "2026-12-14T23:50:00+00:00"})
    assert svc.get_payment(res["payment_id"])["local_date"] == "2026-12-14"


def test_shortcut_endpoint_requires_token_and_stores_payment(tmp_path: Path) -> None:
    from src.factory import build_app_container
    from src.interfaces.web_api import create_web_app
    from tests.test_gmail_and_upgrades import _make_settings

    settings = dataclasses.replace(_make_settings(tmp_path), web_auth_token="tok")
    container = build_app_container(settings)
    client = TestClient(create_web_app(container))
    body = {"merchant": "Lidl", "amount": "8,40 €", "card": "BBVA Visa", "name": "Lidl"}
    assert client.post("/api/shortcuts/payment", json=body).status_code == 401
    ok = client.post("/api/shortcuts/payment", json=body, headers={"Authorization": "Bearer tok"})
    assert ok.status_code == 200 and ok.json()["ok"] is True and "Lidl" in ok.json()["message"]
    bad = client.post("/api/shortcuts/payment", json={"merchant": "x"}, headers={"Authorization": "Bearer tok"})
    assert bad.status_code == 400
    assert len(container.expenses_autofill.list_payments()) == 1


# ---------------------------------------------------------------------------
# Daily check
# ---------------------------------------------------------------------------


def _notifications(db: Database) -> list[dict[str, Any]]:
    return db.list_notifications(50)["notifications"]


def test_daily_check_proposes_unlogged_payments_once(db: Database) -> None:
    sheet_today = [{"fecha": "2026-12-14", "concepto": "gym", "categoria": "Deporte", "importe": 27.97, "tipo": "Gasto", "metodo": "Revolut"}]
    finance = FakeFinance(sheet_today)
    svc, clock = _svc(db, finance, _utc(12))
    svc.ingest_payment({"merchant": "Gym", "amount": "27,97", "card": "Revolut"})  # already typed by hand
    clock.dt += timedelta(minutes=5)
    svc.ingest_payment({"merchant": "TESCO", "amount": "12,50 €", "card": "Revolut Visa"})
    clock.dt += timedelta(minutes=5)
    svc.ingest_payment({"merchant": "Starbucks", "amount": "€4.80", "card": "BBVA Visa"})
    clock.dt += timedelta(minutes=5)
    svc.ingest_payment({"merchant": "Lidl", "amount": "7.20", "card": "Revolut"})

    clock.dt = _utc(21, 29)
    assert svc.run_due() is None  # not yet
    clock.dt = _utc(21, 31)
    res = svc.run_due()
    assert res["outcome"] == "proposed" and res["unlogged"] == 3 and res["already_logged"] == 1
    assert res["total_eur"] == 24.5

    conf = db.get_pending_confirmation(res["confirmation_id"])
    assert conf["action_type"] == ACTION_TYPE and conf["session_id"] == "web:local"
    lines = conf["summary_text"].splitlines()
    assert "3 gastos" in lines[0] and "24,50 €" in lines[0]
    assert "• 14/12/2026 · Tesco · Comida · 12,50 € · Revolut" in lines
    assert "• 14/12/2026 · Starbucks · Comida · 4,80 € · BBVA" in lines
    assert "• 14/12/2026 · Lidl · Comida · 7,20 € · Revolut" in lines

    notes = _notifications(db)
    assert len(notes) == 1
    assert notes[0]["body"] == "💸 Tienes 3 pagos sin apuntar hoy (24,50 €). Toca para revisarlos y los apunto yo."
    statuses = {p["merchant"]: p["status"] for p in svc.list_payments(local_date="2026-12-14")}
    assert statuses == {"Gym": "logged", "Tesco": "pending", "Starbucks": "pending", "Lidl": "pending"}

    # Idempotent: later ticks the same day (even after a restart) do nothing.
    clock.dt = _utc(22, 15)
    assert svc.run_due() is None
    svc2 = ExpenseAutofillService(db, finance, timezone_name=TZ, check_time="21:30", now_fn=clock)
    assert svc2.run_due() is None
    assert len(_notifications(db)) == 1 and len(db.list_pending_confirmations()) == 1


def test_daily_check_nudges_when_nothing_logged(db: Database) -> None:
    svc, _ = _svc(db, FakeFinance([]), _utc(21, 45))
    res = svc.run_due()
    assert res["outcome"] == "nudged"
    notes = _notifications(db)
    assert notes[0]["body"] == "Hoy no has apuntado ningún gasto. ¿Gastaste algo? Cuéntamelo en el chat y lo apunto."
    assert svc.run_due() is None and len(_notifications(db)) == 1


def test_daily_check_silent_when_everything_logged_by_hand(db: Database) -> None:
    sheet_today = [{"fecha": "2026-12-14", "concepto": "Tesco", "categoria": "Comida", "importe": 12.49, "tipo": "Gasto", "metodo": "Revolut"}]
    svc, clock = _svc(db, FakeFinance(sheet_today), _utc(13))
    svc.ingest_payment({"merchant": "Tesco", "amount": "12,50", "card": "Revolut"})  # ±0.01 matches
    clock.dt = _utc(21, 30)
    res = svc.run_due()
    assert res["outcome"] == "nothing"
    assert _notifications(db) == [] and db.list_pending_confirmations() == []
    assert svc.list_payments()[0]["status"] == "logged"


def test_daily_check_rows_but_no_payments_is_silent(db: Database) -> None:
    sheet_today = [{"fecha": "2026-12-14", "concepto": "Cena", "categoria": "Ocio", "importe": 30.0, "tipo": "Gasto", "metodo": "BBVA"}]
    svc, _ = _svc(db, FakeFinance(sheet_today), _utc(23))
    assert svc.run_due()["outcome"] == "nothing"
    assert _notifications(db) == []


def test_daily_check_retries_later_when_sheets_fails_and_respects_off(db: Database) -> None:
    finance = FakeFinance(fail="read")
    svc, clock = _svc(db, finance, _utc(21, 40))
    assert svc.run_due()["status"] == "error"
    assert svc.run_due() is None and finance.reads == 1  # backoff, not every tick
    finance.fail = ""
    clock.dt += timedelta(minutes=16)
    assert svc.run_due()["outcome"] == "nudged"

    db.set_runtime_settings({"expenses_check_time": "off"})
    clock.dt = _utc(22, day=15)
    assert svc.run_due() is None


def test_check_time_follows_user_timezone(db: Database) -> None:
    # 21:00 UTC = 22:00 in Madrid (past 21:30) but 21:00 in Dublin (not yet).
    madrid = ExpenseAutofillService(db, FakeFinance([]), timezone_name="Europe/Madrid", now_fn=Clock(_utc(21)))
    assert madrid.run_due()["outcome"] == "nudged"


# ---------------------------------------------------------------------------
# Approval / cancel
# ---------------------------------------------------------------------------


def _propose(db: Database, finance: FakeFinance) -> tuple[ExpenseAutofillService, dict[str, Any]]:
    svc, clock = _svc(db, finance, _utc(13))
    svc.ingest_payment({"merchant": "Tesco", "amount": "12,50 €", "card": "Revolut"})
    clock.dt += timedelta(minutes=10)
    svc.ingest_payment({"merchant": "Starbucks", "amount": "4,80", "card": "BBVA Visa"})
    clock.dt = _utc(21, 30)
    res = svc.run_due()
    return svc, db.get_pending_confirmation(res["confirmation_id"])


def test_executor_registered_at_import_appends_rows_and_marks_logged(db: Database) -> None:
    assert ACTION_TYPE in confirmations._EXECUTORS
    finance = FakeFinance()
    svc, row = _propose(db, finance)
    out = confirmations.execute_generic_confirmation(db, row)
    assert out["status"] == "ok" and out["appended"] == 2
    assert "Apuntados 2 gastos" in out["reply"] and "17,30 €" in out["reply"]
    written = finance.appended[0]
    assert [(r["concepto"], r["categoria"], r["importe"], r["metodo"], r["tipo"], r["fecha"]) for r in written] == [
        ("Tesco", "Comida", 12.5, "Revolut", "Gasto", "2026-12-14"),
        ("Starbucks", "Comida", 4.8, "BBVA", "Gasto", "2026-12-14"),
    ]
    assert {p["status"] for p in svc.list_payments()} == {"logged"}
    assert db.get_pending_confirmation(row["id"])["status"] == "confirmed"


def test_executor_reports_write_errors_and_keeps_payments_pending(db: Database) -> None:
    svc, row = _propose(db, FakeFinance(fail="write"))
    out = confirmations.execute_generic_confirmation(db, row)
    assert out["status"] == "error" and "Editor" in out["message"]
    assert {p["status"] for p in svc.list_payments()} == {"pending"}


def test_orchestrator_cancel_marks_payments_ignored(db: Database) -> None:
    from src.agents.orchestrator import OrchestratorService

    svc, row = _propose(db, FakeFinance())
    calendar = SimpleNamespace(
        cancel_pending_confirmation=lambda cid, session_id: (
            db.resolve_pending_confirmation(cid, "cancelled") or {"status": "cancelled", "summary_text": "x"}
        )
    )
    fake = SimpleNamespace(db=db, settings=SimpleNamespace(confirmation_ttl_hours=24), calendar_service=calendar)
    res = OrchestratorService.resolve_confirmation(fake, session_id="web:local", confirmation_id=row["id"], approve=False)
    assert res.reply.startswith("❌")
    assert {p["status"] for p in svc.list_payments()} == {"ignored"}


def test_orchestrator_approval_uses_human_reply(db: Database) -> None:
    from src.agents.orchestrator import OrchestratorService

    _svc_, row = _propose(db, FakeFinance())
    fake = SimpleNamespace(db=db, settings=SimpleNamespace(confirmation_ttl_hours=24), calendar_service=None)
    res = OrchestratorService.resolve_confirmation(fake, session_id="web:local", confirmation_id=row["id"], approve=True)
    assert res.reply.startswith("✅ Apuntados 2 gastos") and "```json" not in res.reply


# ---------------------------------------------------------------------------
# Sheet append (fake Google Sheets service)
# ---------------------------------------------------------------------------


class _Req:
    def __init__(self, fn: Any) -> None:
        self.fn = fn

    def execute(self) -> Any:
        return self.fn()


class FakeSheets:
    def __init__(self, values: list[list[str]], *, locale: str = "es_ES", deny: bool = False) -> None:
        self.values_data = values
        self.locale = locale
        self.deny = deny
        self.appends: list[dict[str, Any]] = []

    # spreadsheets()
    def spreadsheets(self) -> "FakeSheets":
        return self

    def values(self) -> "FakeSheets":
        return self

    def get(self, **kwargs: Any) -> _Req:
        if "range" in kwargs:
            return _Req(lambda: {"values": self.values_data})
        return _Req(lambda: {"properties": {"locale": self.locale}})

    def append(self, **kwargs: Any) -> _Req:
        def run() -> dict[str, Any]:
            if self.deny:
                from googleapiclient.errors import HttpError

                raise HttpError(SimpleNamespace(status=403, reason="Forbidden"), b'{"error": {"message": "The caller does not have permission"}}')
            self.appends.append(kwargs)
            return {"updates": {"updatedRange": "'Hoja 1'!A9:F9"}}

        return _Req(run)


def _finance(tmp_path: Path, sheets: FakeSheets, *, creds: dict[str, Any] | None = None) -> FinanceService:
    cred_path = tmp_path / "sa.json"
    if creds is not None:
        cred_path.write_text(json.dumps(creds), encoding="utf-8")
    fin = FinanceService(
        use_mock=False,
        sheet_id="sheet",
        sheet_range="Hoja 1!A1:F200",
        credentials_path=cred_path,
        token_path=tmp_path / "token.json",
        timezone_name="Europe/Dublin",
    )
    fin._service = sheets
    return fin


ROW = {"fecha": "2026-12-14", "concepto": "Tesco", "categoria": "Comida", "importe": 12.5, "tipo": "Gasto", "metodo": "Revolut"}


def test_append_follows_header_order_and_spanish_formats(tmp_path: Path) -> None:
    sheets = FakeSheets(
        [
            ["Fecha", "Importe", "Concepto", "Categoría", "Método", "Tipo", "Notas"],
            ["13/12/2026", "7,20 €", "Ocio", "Ocio", "BBVA", "Gasto", ""],
            ["14/12/2026", "825,00 €", "alquiler diciembre", "Alquiler", "Revolut", "Gasto", ""],
        ]
    )
    res = _finance(tmp_path, sheets).append_expense_rows([ROW])
    assert res["status"] == "ok" and res["appended"] == 1
    call = sheets.appends[0]
    assert call["valueInputOption"] == "USER_ENTERED" and call["range"] == "Hoja 1!A:F"
    assert call["body"]["values"] == [["14/12/2026", "12,50 €", "Tesco", "Comida", "Revolut", "Gasto", ""]]


def test_append_mimics_iso_dates_dot_decimals_and_time_suffix(tmp_path: Path) -> None:
    iso = FakeSheets(
        [
            ["fecha", "concepto", "categoria", "importe", "tipo", "metodo"],
            ["2026-12-13", "Ocio", "Ocio", "7.2", "Gasto", "BBVA"],
            ["2026-12-14", "gym", "Deporte", "27.97", "Gasto", "Revolut"],
        ]
    )
    _finance(tmp_path, iso).append_expense_rows([ROW, {**ROW, "importe": 4}])
    assert iso.appends[0]["body"]["values"] == [
        ["2026-12-14", "Tesco", "Comida", "12.5", "Gasto", "Revolut"],
        ["2026-12-14", "Tesco", "Comida", "4", "Gasto", "Revolut"],
    ]

    form_style = FakeSheets(
        [
            ["fecha", "concepto", "categoria", "importe", "tipo", "metodo"],
            ["9/9/26, 20:39", "Ocio", "Ocio", "1.650,00 €", "Gasto", "BBVA"],
        ]
    )
    _finance(tmp_path, form_style).append_expense_rows([{**ROW, "fecha": "2026-12-04", "hora": "13:05"}])
    assert form_style.appends[0]["body"]["values"][0][:4] == ["4/12/26, 13:05", "Tesco", "Comida", "12,50 €"]

    # No decimals in the sheet yet → decimal separator from the spreadsheet locale.
    ints = FakeSheets([["fecha", "concepto", "categoria", "importe", "tipo", "metodo"], ["2026-12-01", "x", "Ocio", "825", "Gasto", "BBVA"]])
    _finance(tmp_path, ints).append_expense_rows([ROW])
    assert ints.appends[0]["body"]["values"][0][3] == "12,50"


def test_append_permission_denied_names_service_account(tmp_path: Path) -> None:
    sheets = FakeSheets([["fecha", "concepto", "categoria", "importe", "tipo", "metodo"]], deny=True)
    fin = _finance(tmp_path, sheets, creds={"type": "service_account", "client_email": "ian@proj.iam.gserviceaccount.com"})
    res = fin.append_expense_rows([ROW])
    assert res["status"] == "error" and res["error"] == "permission_denied"
    assert "Editor" in res["message"] and "ian@proj.iam.gserviceaccount.com" in res["message"]


def test_append_validates_rows(tmp_path: Path) -> None:
    fin = _finance(tmp_path, FakeSheets([["fecha"]]))
    assert fin.append_expense_rows([{**ROW, "importe": "nada"}])["status"] == "error"
    assert fin.append_expense_rows([])["status"] == "error"
    assert _append_range("Gastos") == "Gastos"


def test_write_scope_only_for_appends(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from src.tools import finance_api

    scopes_seen: list[tuple[str, ...]] = []
    monkeypatch.setattr(finance_api, "load_google_credentials", lambda _c, _t, scopes: scopes_seen.append(tuple(scopes)))
    monkeypatch.setattr(finance_api, "build", lambda *a, **k: object())
    fin = FinanceService(use_mock=False, sheet_id="s", sheet_range="A1:F", credentials_path=tmp_path / "x", token_path=tmp_path / "y")
    fin._get_api_service()
    fin._get_api_service(write=True)
    assert scopes_seen == [finance_api.SHEETS_READONLY_SCOPES, finance_api.SHEETS_WRITE_SCOPES]


# ---------------------------------------------------------------------------
# Chat tool
# ---------------------------------------------------------------------------


def test_add_expense_tool_infers_and_returns_written_row(tmp_path: Path) -> None:
    fin = FinanceService(
        use_mock=True, sheet_id="m", sheet_range="Gastos!A1:F200",
        credentials_path=tmp_path / "x", token_path=tmp_path / "y", timezone_name="Europe/Dublin",
    )
    tool = next(t for t in fin.build_tools() if t.name == "add_expense")
    res = tool.func(concepto="súper Mercadona", importe="12 €", metodo="revolut")
    assert res["status"] == "ok"
    row = res["row"]
    assert row["categoria"] == "Supermercado" and row["importe"] == 12.0 and row["metodo"] == "Revolut"
    assert row["tipo"] == "Gasto" and len(row["fecha"]) == 10
    assert "12,00 €" in res["message"]
    assert any(r["concepto"] == row["concepto"] and r["importe"] == 12.0 for r in fin.all_rows())

    assert tool.func(concepto="x", importe="mucho")["status"] == "error"
    assert fin.add_expense(concepto="Cena", importe=30, fecha="ayer", categoria="ocio")["row"]["categoria"] == "Ocio"


def test_add_expense_not_confirmation_gated_but_taint_gated() -> None:
    assert "add_expense" not in confirmations.CONFIRMATION_GATED_TOOLS
    assert "add_expense" in confirmations.TAINT_GATED_TOOLS
    assert "add_expense" not in confirmations.READ_ONLY_TOOLS


def test_expense_entry_routes_to_finance() -> None:
    router = FastPathRouter()
    decision = router.classify_deterministic("apunta 12 € del súper con Revolut")
    assert (decision.route_kind, decision.target_agent) == ("single_agent", "finance")
    assert router.classify_deterministic("apunta en mis notas la receta").target_agent != "finance"
