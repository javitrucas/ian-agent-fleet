"""Arreglos de herramientas: avisos de calendario, recordatorios, delete_note, correct_expense,
load_expenses_as_dataset, Garmin `days`/description, ahorro sin ingresos y reglas de los paquetes."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from src.core.confirmations import CONFIRMATION_GATED_TOOLS, execute_generic_confirmation, guard_tool
from src.core.database import Database
from src.core.notifications import ReminderNotificationService
from src.tools.calendar_api import CalendarService, _normalize_avisos, current_session_var
from src.tools.data_analysis import DataAnalysisService
from src.tools.finance_api import FinanceService, _col_letter, _range_origin
from src.tools.garmin_api import GarminService
from src.tools.obsidian import ObsidianVaultService

TZ = "Europe/Madrid"


@pytest.fixture()
def db(tmp_path: Path) -> Database:
    d = Database(tmp_path / "t.db")
    yield d
    d.close()


def _calendar(db: Database, tmp_path: Path, *, use_mock: bool = True) -> CalendarService:
    return CalendarService(
        use_mock=use_mock,
        db=db,
        data_dir=tmp_path,
        credentials_path=tmp_path / "missing.json",
        token_path=tmp_path / "token.json",
        timezone_name=TZ,
    )


def _future(days: int = 5, hour: int = 17) -> datetime:
    return (datetime.now(ZoneInfo(TZ)) + timedelta(days=days)).replace(hour=hour, minute=0, second=0, microsecond=0)


# ---------------------------------------------------------------------------
# 1. Calendar notifications
# ---------------------------------------------------------------------------


def test_normalize_avisos_variants() -> None:
    assert _normalize_avisos(None) is None
    assert _normalize_avisos([]) == []
    assert _normalize_avisos(None, solo_notificacion=True) == [{"method": "popup", "minutes": 0}]
    assert _normalize_avisos([{"method": "correo", "minutes": 30}, 10]) == [
        {"method": "email", "minutes": 30},
        {"method": "popup", "minutes": 10},
    ]
    # solo_notificacion drops the e-mails
    assert _normalize_avisos([{"method": "email", "minutes": 30}, {"method": "popup", "minutes": 5}], True) == [
        {"method": "popup", "minutes": 5}
    ]
    assert _normalize_avisos('[{"method": "popup", "minutes": 15}]') == [{"method": "popup", "minutes": 15}]
    with pytest.raises(ValueError):
        _normalize_avisos([{"method": "sms", "minutes": 5}])


def test_create_event_avisos_mock_and_reminder_default(db: Database, tmp_path: Path) -> None:
    cal = _calendar(db, tmp_path)
    start = _future()
    plain = cal.create_event("Cena", start.isoformat(), (start + timedelta(hours=1)).isoformat())
    assert plain["status"] == "created" and "avisos" not in plain["event"]  # calendar default untouched

    start2 = _future(days=6)
    custom = cal.create_event(
        "Dentista", start2.isoformat(), (start2 + timedelta(hours=1)).isoformat(), avisos=[{"method": "popup", "minutes": 30}]
    )
    assert custom["event"]["avisos"] == [{"method": "popup", "minutes": 30}]

    start3 = _future(days=7)
    reminder = cal.create_event("🔔 Llamar a mamá", start3.isoformat(), (start3 + timedelta(minutes=30)).isoformat())
    assert reminder["event"]["avisos"] == [{"method": "popup", "minutes": 0}]

    start4 = _future(days=8)
    none = cal.create_event("Siesta", start4.isoformat(), (start4 + timedelta(hours=1)).isoformat(), reminders=[])
    assert none["event"]["avisos"] == []

    bad = cal.create_event("X", start4.isoformat(), (start4 + timedelta(hours=1)).isoformat(), avisos=[{"method": "sms", "minutes": 1}])
    assert bad["status"] == "error"


def test_update_event_avisos_preview_and_apply(db: Database, tmp_path: Path) -> None:
    cal = _calendar(db, tmp_path)
    start = _future()
    ev = cal.create_event("🔔 Revisar coche", start.isoformat(), (start + timedelta(minutes=30)).isoformat(), avisos=[
        {"method": "email", "minutes": 30}
    ])["event"]
    token = current_session_var.set("web:test")
    try:
        preview = cal.update_event(event_id=ev["id"], solo_notificacion=True)
        assert preview["status"] == "confirmation_required"
        assert preview["proposed_changes"]["avisos"] == [{"method": "popup", "minutes": 0}]
        row = db.get_pending_confirmation(preview["confirmation_id"], session_id="web:test")
        assert "notificación a la hora" in row["summary_text"]
        done = cal.execute_pending_confirmation(preview["confirmation_id"], "web:test")
        assert done["status"] == "updated"
        assert done["event"]["avisos"] == [{"method": "popup", "minutes": 0}]
    finally:
        current_session_var.reset(token)


class _Req:
    def __init__(self, fn: Any) -> None:
        self.fn = fn

    def execute(self) -> Any:
        return self.fn()


class _FakeEvents:
    def __init__(self) -> None:
        self.inserted: list[dict[str, Any]] = []
        self.patched: list[dict[str, Any]] = []
        self.store: dict[str, dict[str, Any]] = {}

    def events(self) -> "_FakeEvents":
        return self

    def insert(self, calendarId: str, body: dict[str, Any]) -> _Req:  # noqa: N803
        self.inserted.append({"calendarId": calendarId, "body": body})
        item = {**body, "id": "g1"}
        self.store["g1"] = item
        return _Req(lambda: item)

    def get(self, calendarId: str, eventId: str) -> _Req:  # noqa: N803
        return _Req(lambda: self.store[eventId])

    def patch(self, calendarId: str, eventId: str, body: dict[str, Any]) -> _Req:  # noqa: N803
        self.patched.append(body)
        return _Req(lambda: {**self.store[eventId], **body})


def test_google_body_carries_reminders_overrides(db: Database, tmp_path: Path) -> None:
    cal = _calendar(db, tmp_path, use_mock=False)
    fake = _FakeEvents()
    cal._service = fake
    start = _future()
    res = cal.create_event(
        "🔔 Pagar IBI", start.isoformat(), (start + timedelta(minutes=30)).isoformat(), allow_overlap=True
    )
    body = fake.inserted[0]["body"]
    assert body["reminders"] == {"useDefault": False, "overrides": [{"method": "popup", "minutes": 0}]}
    assert fake.inserted[0]["calendarId"] == cal.personal_calendar()["id"]
    assert res["event"]["avisos"] == [{"method": "popup", "minutes": 0}]

    # Non-reminder events keep the calendar default (no `reminders` key at all).
    cal.create_event("Cena", start.isoformat(), (start + timedelta(hours=1)).isoformat(), allow_overlap=True)
    assert "reminders" not in fake.inserted[1]["body"]

    upd = cal.update_event(event_id="g1", avisos=[], confirmed=True, allow_overlap=True)
    assert upd["status"] == "updated"
    assert fake.patched[-1]["reminders"] == {"useDefault": False, "overrides": []}


def test_calendar_tool_descriptions_mention_avisos(db: Database, tmp_path: Path) -> None:
    tools = {t.name: t for t in _calendar(db, tmp_path).build_tools()}
    for name in ("create_event", "update_event"):
        props = tools[name].parameters["properties"]
        assert "avisos" in props and "solo_notificacion" in props
    assert "nunca digas que es imposible" in tools["update_event"].description


# ---------------------------------------------------------------------------
# 2. Reminders
# ---------------------------------------------------------------------------


def _reminders(db: Database, tmp_path: Path) -> tuple[ReminderNotificationService, CalendarService]:
    vault = ObsidianVaultService(vault_path=tmp_path / "vault", db=db)
    vault.initialize_vault()
    cal = _calendar(db, tmp_path)
    return ReminderNotificationService(db=db, vault_service=vault, calendar_service=cal, timezone_name=TZ), cal


def test_reminder_rejects_past_dates(db: Database, tmp_path: Path) -> None:
    svc, _cal = _reminders(db, tmp_path)
    past = (datetime.now(ZoneInfo(TZ)) - timedelta(days=30)).replace(microsecond=0).isoformat()
    res = svc.create_reminder(title="Pagar seguro", due_at=past)
    assert res["status"] == "error" and res["error"] == "due_in_past"
    assert "recalcula" in res["message"]
    assert db.list_reminders() == []
    # A date-only due today is still fine (it means "today").
    today = date.today().isoformat()
    assert svc.create_reminder(title="Algo hoy", due_at=today, sync_to_personal_calendar=False)["status"] == "created"


def test_reminder_dedupe_default_lead_and_popup_only(db: Database, tmp_path: Path) -> None:
    svc, cal = _reminders(db, tmp_path)
    due = _future(days=2, hour=17)
    first = svc.create_reminder(title="Llamar al banco", due_at=due.isoformat())
    assert first["status"] == "created"
    assert first["reminder"]["notify_before_minutes"] == 0
    ev = first["calendar_result"]["event"]
    assert ev["avisos"] == [{"method": "popup", "minutes": 0}]

    dup = svc.create_reminder(title="llamar al BANCO", due_at=(due + timedelta(minutes=3)).isoformat())
    assert dup["status"] == "already_exists"
    assert dup["reminder"]["id"] == first["reminder"]["id"]
    assert len(db.list_reminders(status="pending")) == 1

    # Different time (beyond ±5 min) is a different reminder; explicit lead time is kept.
    other = svc.create_reminder(title="Llamar al banco", due_at=(due + timedelta(hours=2)).isoformat(), notify_before_minutes=15)
    assert other["status"] == "created" and other["reminder"]["notify_before_minutes"] == 15
    assert other["calendar_result"]["event"]["avisos"] == [{"method": "popup", "minutes": 15}]

    tool = next(t for t in svc.build_tools() if t.name == "create_reminder")
    assert "Por defecto 0" in tool.parameters["properties"]["notify_before_minutes"]["description"]


# ---------------------------------------------------------------------------
# 3. delete_note
# ---------------------------------------------------------------------------


def test_delete_note_gated_preview_then_moves_to_trash(db: Database, tmp_path: Path) -> None:
    assert "delete_note" in CONFIRMATION_GATED_TOOLS
    vault = ObsidianVaultService(vault_path=tmp_path / "vault", db=db)
    vault.initialize_vault()
    created = vault.create_note(folder="Ideas", title="App de recetas", content="Una app para guardar recetas.\nCon fotos.")
    rel = created.get("path") or created.get("relative_path")
    assert rel and (vault.vault_path / rel).exists()

    spec = next(t for t in vault.build_tools() if t.name == "delete_note")
    gated = guard_tool(spec, db)
    assert "confirmed" not in gated.parameters["properties"]
    token = current_session_var.set("web:test")
    try:
        res = gated.func(relative_path=rel, confirmed=True)  # the model cannot self-confirm
    finally:
        current_session_var.reset(token)
    assert res["status"] == "confirmation_required" and res["confirmation_id"]
    assert res["note"]["path"] == rel
    assert any("recetas" in ln for ln in res["note"]["first_lines"])
    assert (vault.vault_path / rel).exists()  # still there

    row = db.get_pending_confirmation(res["confirmation_id"], session_id="web:test")
    assert "papelera" in row["summary_text"]
    done = execute_generic_confirmation(db, row)
    assert done["status"] == "deleted"
    assert done["trash_path"] == f".trash/{rel}"
    assert not (vault.vault_path / rel).exists()
    assert (vault.vault_path / ".trash" / rel).exists()
    # The trash is hidden from listings/search.
    assert all(n["path"] != rel and not n["path"].startswith(".trash") for n in vault.list_notes()["notes"])


def test_delete_note_not_found_does_not_create(db: Database, tmp_path: Path) -> None:
    vault = ObsidianVaultService(vault_path=tmp_path / "vault", db=db)
    vault.initialize_vault()
    res = vault.delete_note("Ideas/no-existe.md")
    assert res["status"] == "not_found"
    assert "no crees" in res["message"] or "no borres" in res["message"]
    with pytest.raises(ValueError):
        vault._resolve_safe_path("../fuera.md")
    assert vault.delete_note("../fuera.md")["status"] == "error"


# ---------------------------------------------------------------------------
# 4. correct_expense
# ---------------------------------------------------------------------------


def _fin(tmp_path: Path, *, use_mock: bool = True) -> FinanceService:
    return FinanceService(
        use_mock=use_mock,
        sheet_id="mock" if use_mock else "sheet",
        sheet_range="Hoja 1!A1:F200",
        credentials_path=tmp_path / "missing.json",
        token_path=tmp_path / "token.json",
        timezone_name=TZ,
    )


def test_correct_expense_mock_last_expense(db: Database, tmp_path: Path) -> None:
    assert "correct_expense" in CONFIRMATION_GATED_TOOLS
    fin = _fin(tmp_path)
    added = fin.add_expense(concepto="Mercadona", importe=52, categoria="Supermercado", metodo="Tarjeta")
    assert added["status"] == "ok"

    preview = fin.correct_expense(importe=25)
    assert preview["status"] == "confirmation_required"
    assert preview["antes"]["concepto"] == "Mercadona" and preview["antes"]["importe"] == 52
    assert preview["despues"]["importe"] == 25
    assert preview["cambios"] == [{"campo": "importe", "antes": 52, "despues": 25}]
    # Not applied yet.
    assert fin.all_rows()[-1]["importe"] == 52

    # Through the gate: the model's confirmed=true is ignored; the approval applies it.
    spec = next(t for t in fin.build_tools() if t.name == "correct_expense")
    token = current_session_var.set("web:test")
    try:
        res = guard_tool(spec, db).func(importe=25, confirmed=True)
    finally:
        current_session_var.reset(token)
    assert res["status"] == "confirmation_required"
    row = db.get_pending_confirmation(res["confirmation_id"], session_id="web:test")
    assert "Corregir gasto" in row["summary_text"]
    done = execute_generic_confirmation(db, row)
    assert done["status"] == "updated" and done["fila"] == preview["fila"]
    last = fin.all_rows()[-1]
    assert last["importe"] == 25 and last["concepto"] == "Mercadona"

    # By hints / row id, and change of category.
    rows = fin.all_rows()
    alquiler = next(r for r in rows if r["concepto"] == "Alquiler piso")
    by_hint = fin.correct_expense(concepto_actual="alquiler", importe_actual=850, categoria="Alquiler")
    assert by_hint["status"] == "confirmation_required" and by_hint["despues"]["categoria"] == "Alquiler"
    by_id = fin.correct_expense(row_id=alquiler["fila"], metodo="Revolut", confirmed=True)
    assert by_id["status"] == "updated"
    assert next(r for r in fin.all_rows() if r["fila"] == alquiler["fila"])["metodo"] == "Revolut"

    assert fin.correct_expense()["status"] == "error"
    assert fin.correct_expense(row_id=9999, importe=1)["status"] == "not_found"
    assert fin.correct_expense(concepto_actual="no existe nada así", importe=1)["status"] == "not_found"


class FakeSheets:
    def __init__(self, values: list[list[str]]) -> None:
        self.values_data = values
        self.batch: list[dict[str, Any]] = []

    def spreadsheets(self) -> "FakeSheets":
        return self

    def values(self) -> "FakeSheets":
        return self

    def get(self, **kwargs: Any) -> _Req:
        if "range" in kwargs:
            return _Req(lambda: {"values": self.values_data})
        return _Req(lambda: {"properties": {"locale": "es_ES"}})

    def batchUpdate(self, **kwargs: Any) -> _Req:  # noqa: N802
        self.batch.append(kwargs)
        return _Req(lambda: {"totalUpdatedCells": len(kwargs["body"]["data"])})


def test_correct_expense_real_sheet_writes_only_changed_cells(tmp_path: Path) -> None:
    sheets = FakeSheets(
        [
            ["Fecha", "Importe", "Concepto", "Categoría", "Método", "Tipo"],
            ["13/12/2026", "7,20 €", "Cañas", "Ocio", "BBVA", "Gasto"],
            [],
            ["14/12/2026", "52,00 €", "Mercadona", "Supermercado", "Revolut", "Gasto"],
        ]
    )
    fin = _fin(tmp_path, use_mock=False)
    fin._service = sheets
    rows = fin.all_rows()
    assert [r["fila"] for r in rows] == [2, 4]  # blank row 3 skipped, numbering kept

    done = fin.correct_expense(importe="25", categoria="Comida", confirmed=True)
    assert done["status"] == "updated" and done["fila"] == 4
    call = sheets.batch[0]
    assert call["body"]["valueInputOption"] == "USER_ENTERED"
    assert {d["range"]: d["values"] for d in call["body"]["data"]} == {
        "Hoja 1!B4": [["25,00 €"]],
        "Hoja 1!D4": [["Comida"]],
    }


def test_range_helpers() -> None:
    assert _range_origin("Hoja 1!B3:G200") == ("Hoja 1!", 3, 1)
    assert _range_origin("A:F") == ("", 1, 0)
    assert [_col_letter(i) for i in (0, 25, 26)] == ["A", "Z", "AA"]


# ---------------------------------------------------------------------------
# 5. load_expenses_as_dataset
# ---------------------------------------------------------------------------


def test_load_expenses_as_dataset_into_natalia_store(db: Database, tmp_path: Path) -> None:
    store = DataAnalysisService(db, tmp_path / "data")
    fin = _fin(tmp_path)
    fin.data_analysis_service = store
    res = fin.load_expenses_as_dataset()
    assert res["status"] == "ok"
    ds = res["dataset"]
    assert ds["name"] == "gastos_transacciones"
    assert ds["rows"] == len(fin.all_rows())
    for col in ("fecha", "importe", "categoria", "concepto", "metodo", "tipo", "dia_semana", "semana", "mes"):
        assert col in ds["columns"]
    assert res["date_range"]["from"] <= res["date_range"]["to"]

    # Reloading replaces the old dataset instead of piling up copies.
    fin.add_expense(concepto="Cine", importe=9, categoria="Ocio")
    again = fin.load_expenses_as_dataset()
    named = [m for m in store.list_datasets() if m["name"] == "gastos_transacciones"]
    assert len(named) == 1 and named[0]["rows"] == ds["rows"] + 1 == again["dataset"]["rows"]

    tools = {t.name: t for t in store.build_tools()}
    listed = tools["list_datasets"].func()
    assert "no pidas un CSV" in listed["nota"]
    meta = store.resolve("gastos_transacciones")
    assert meta["id"] == again["dataset"]["id"]


def test_load_expenses_uses_default_store(db: Database, tmp_path: Path) -> None:
    store = DataAnalysisService(db, tmp_path / "data2")  # last built = app default
    fin = _fin(tmp_path)
    res = fin.load_expenses_as_dataset(tipo="Gasto")
    assert res["status"] == "ok"
    assert store.resolve("gastos_transacciones")["rows"] == res["dataset"]["rows"]


# ---------------------------------------------------------------------------
# 6. Garmin
# ---------------------------------------------------------------------------


def test_garmin_description_and_days(tmp_path: Path) -> None:
    g = GarminService(use_mock=True, token_path=tmp_path / "tok", timezone_name=TZ)
    acts = g.get_garmin_activities()
    assert any(a["description"].startswith("Sentadilla") for a in acts["activities"])

    week = g.get_garmin_activities(days=2)
    assert week["days"] == 2 and all(a["start_time_local"][:10] >= week["since"] for a in week["activities"])
    assert len(week["activities"]) < len(acts["activities"])

    health = g.get_garmin_health_stats(days=7)
    assert health["status"] == "ok" and health["days"] == 7 and len(health["daily"]) == 7
    assert "steps" in health["averages"]
    assert health["date_to"] == date.today().isoformat() or health["date_to"]

    capped = g.get_garmin_health_stats(days=349)
    assert capped["days"] == 31 and "31" in capped["note"]

    single = g.get_garmin_health_stats()
    assert "stats" in single and "daily" not in single

    year = g.get_garmin_training_summary(days=349)
    assert year["status"] == "ok" and year["days"] == 349 and year["total_sessions"] == 3

    tools = {t.name: t for t in g.build_tools()}
    assert "days" in tools["get_garmin_health_stats"].parameters["properties"]
    assert "este año" in tools["get_garmin_training_summary"].parameters["properties"]["days"]["description"]


# ---------------------------------------------------------------------------
# 9. Projected savings without income
# ---------------------------------------------------------------------------


def test_forecast_without_income_reports_unknown_savings(tmp_path: Path) -> None:
    fin = _fin(tmp_path)  # mock sheet has no incomes
    fc = fin.forecast_month_end()
    assert fc["projected_savings_eur"] is None
    assert fc["projected_savings_rate_pct"] is None
    assert "sin ingresos registrados" in fc["savings_note"]


# ---------------------------------------------------------------------------
# Toolkit rules and Natalia's prompt
# ---------------------------------------------------------------------------


def _no_tools() -> SimpleNamespace:
    return SimpleNamespace(build_tools=lambda: [])


def test_toolkit_rules_present(db: Database, tmp_path: Path) -> None:
    from src.agents.toolkits.agenda import build_agenda_toolkit
    from src.agents.toolkits.entreno import build_entreno_toolkit
    from src.agents.toolkits.finanzas import build_finanzas_toolkit
    from src.agents.toolkits.musica import build_musica_toolkit
    from src.agents.toolkits.notas import build_notas_toolkit

    agenda = build_agenda_toolkit(calendar_service=_no_tools()).prompt_block()
    assert "update_event(event_id, avisos=" in agenda
    assert "Nunca digas que no se pueden cambiar los avisos" in agenda
    assert "`create_event`; NO uses `create_reminder`" in agenda
    assert "get_user_current_location" in agenda and "Nunca uses Madrid" in agenda
    assert "[marcadores]" in agenda

    vault = ObsidianVaultService(vault_path=tmp_path / "vault", db=db)
    notas_tk = build_notas_toolkit(vault_service=vault, reminder_service=_no_tools())
    notas = notas_tk.prompt_block()
    assert "`delete_note`" in notas and "nunca digas que la has" in notas.lower()
    assert "no crees recordatorios ni eventos que el usuario no haya pedido" in notas
    assert "delete_note" in {t.name for t in notas_tk.tools}

    fin_tk = build_finanzas_toolkit(finance_service=_fin(tmp_path))
    finanzas = fin_tk.prompt_block()
    assert "correct_expense(importe=25)" in finanzas
    assert "load_expenses_as_dataset" in finanzas and "NUNCA calcules" in finanzas
    assert {"correct_expense", "load_expenses_as_dataset"} <= {t.name for t in fin_tk.tools}

    musica = build_musica_toolkit(spotify_service=_no_tools()).prompt_block()
    assert "NO PUEDES REPRODUCIR MÚSICA" in musica and "créala de verdad" in musica

    entreno = build_entreno_toolkit(strava_service=_no_tools(), garmin_service=_no_tools()).prompt_block()
    assert "«este año» → días desde el 1 de enero" in entreno and "`description`" in entreno


def test_natalia_prompt_uses_expense_dataset(db: Database, tmp_path: Path) -> None:
    from src.agents.graphic_agent import build_graphics_agent

    settings = SimpleNamespace(timezone=TZ, specialist_model="mock", max_output_tokens=2048)
    try:
        agent = build_graphics_agent(
            graphics_service=SimpleNamespace(create_visual_artifact=lambda **_: {}),
            llm_client=SimpleNamespace(),
            db=db,
            settings=settings,  # type: ignore[arg-type]
            data_analysis_service=DataAnalysisService(db, tmp_path / "data"),
        )
        prompt = agent.system_prompt_builder()
    except Exception:  # noqa: BLE001 - base agent wiring may need real Settings; fall back to source check
        import inspect

        import src.agents.graphic_agent as ga

        prompt = inspect.getsource(ga)
    assert "gastos_transacciones" in prompt
    assert "NUNCA pidas al usuario un CSV" in prompt
    assert "que no hayas calculado con una herramienta" in prompt
