"""Tests for Calendar overlap/confirmation guards and readonly Finance mock mode."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from src.core.database import Database
from src.tools.calendar_api import CalendarService, _build_google_time, _parse_calendars, current_session_var
from src.tools.finance_api import SHEETS_READONLY_SCOPES, FinanceService, _normalize_date, _parse_amount


def test_calendar_overlap_detection_and_creation(tmp_path: Path) -> None:
    db = Database(tmp_path / "demo.db")
    cal = CalendarService(
        use_mock=True,
        db=db,
        data_dir=tmp_path,
        credentials_path=tmp_path / "missing.json",
        token_path=tmp_path / "token.json",
        timezone_name="Europe/Madrid",
    )

    tz = ZoneInfo("Europe/Madrid")
    today = datetime.now(tz).replace(minute=0, second=0, microsecond=0)
    # Seeded evt_demo_001 is today 10:00 -> 10:30
    conflict = cal.create_event(
        title="Reunión solapada",
        start_iso=today.replace(hour=10, minute=15).isoformat(),
        end_iso=today.replace(hour=11, minute=0).isoformat(),
    )
    assert conflict["status"] == "conflict_detected"
    assert len(conflict["conflicts"]) >= 1

    # Free slot 5 days from now
    free_day = today + timedelta(days=5)
    created = cal.create_event(
        title="Revisión arquitectura",
        start_iso=free_day.replace(hour=16, minute=0).isoformat(),
        end_iso=free_day.replace(hour=17, minute=0).isoformat(),
        location="Casa",
    )
    assert created["status"] == "created"
    assert created["event"]["title"] == "Revisión arquitectura"
    db.close()


def test_calendar_delete_and_update_require_explicit_confirmation(tmp_path: Path) -> None:
    db = Database(tmp_path / "demo.db")
    cal = CalendarService(
        use_mock=True,
        db=db,
        data_dir=tmp_path,
        credentials_path=tmp_path / "missing.json",
        token_path=tmp_path / "token.json",
        timezone_name="Europe/Madrid",
    )

    token = current_session_var.set("telegram:999")
    try:
        # Attempt delete without confirmation -> must NOT delete
        res = cal.delete_event("evt_demo_002", confirmed=False)
        assert res["status"] == "confirmation_required"
        conf_id = res["confirmation_id"]

        # Event still exists
        listed = cal.list_events()
        assert any(ev["id"] == "evt_demo_002" for ev in listed["events"])

        # Confirm explicitly
        executed = cal.execute_pending_confirmation(conf_id, session_id="telegram:999")
        assert executed["status"] == "deleted"

        listed_after = cal.list_events()
        assert all(ev["id"] != "evt_demo_002" for ev in listed_after["events"])
    finally:
        current_session_var.reset(token)
        db.close()


def test_finance_readonly_scope_and_mock_summary(tmp_path: Path) -> None:
    assert SHEETS_READONLY_SCOPES == ("https://www.googleapis.com/auth/spreadsheets.readonly",)

    fin = FinanceService(
        use_mock=True,
        sheet_id="demo_sheet",
        sheet_range="Gastos!A1:F200",
        credentials_path=tmp_path / "missing.json",
        token_path=tmp_path / "token.json",
    )
    meta = fin.get_sheet_metadata()
    assert meta["access"] == "readonly"
    assert meta["mode"] == "mock"

    rows = fin.read_expense_rows(category="Supermercado")
    assert rows["count"] >= 2

    summary = fin.summarize_expenses(group_by="category")
    assert summary["total_eur"] > 0
    assert summary["access"] == "readonly"
    assert len(summary["breakdown"]) > 0


def test_finance_parses_real_spanish_sheet_format() -> None:
    assert _normalize_date("9/9/26, 20:39") == "2026-09-09"
    assert _normalize_date("14/09/2026") == "2026-09-14"
    assert _parse_amount("1.650,00 €") == 1650.00
    assert _parse_amount("4,99 €") == 4.99


def test_parse_extra_calendars() -> None:
    cals = _parse_calendars("javitrucas@gmail.com", "Nuestra Calendario=abc@group.calendar.google.com")
    assert cals == [
        {"name": "Principal", "id": "javitrucas@gmail.com"},
        {"name": "Nuestra Calendario", "id": "abc@group.calendar.google.com"},
    ]


def test_allow_overlap_and_allday_time_builder(tmp_path: Path) -> None:
    assert _build_google_time("2026-12-20", "Europe/Madrid", is_patch=True) == {
        "date": "2026-12-20",
        "dateTime": None,
    }
    assert _build_google_time("2026-12-19T20:00:00", "Europe/Madrid", is_patch=False) == {
        "dateTime": "2026-12-19T20:00:00+01:00",
        "timeZone": "Europe/Madrid",
    }

    db = Database(tmp_path / "demo.db")
    try:
        cal = CalendarService(
            use_mock=True,
            db=db,
            data_dir=tmp_path,
            credentials_path=tmp_path / "missing.json",
            token_path=tmp_path / "token.json",
            timezone_name="Europe/Madrid",
        )
        tz = ZoneInfo("Europe/Madrid")
        today = datetime.now(tz).replace(minute=0, second=0, microsecond=0)
        # Overlaps evt_demo_001 (10:00-10:30), but allow_overlap=True succeeds
        res = cal.create_event(
            title="Evento forzado",
            start_iso=today.replace(hour=10, minute=0).isoformat(),
            end_iso=today.replace(hour=10, minute=30).isoformat(),
            allow_overlap=True,
        )
        assert res["status"] == "created"
    finally:
        db.close()


def test_list_events_filter_and_move_across_calendars(tmp_path: Path) -> None:
    db = Database(tmp_path / "demo.db")
    try:
        cal = CalendarService(
            use_mock=True,
            db=db,
            data_dir=tmp_path,
            credentials_path=tmp_path / "missing.json",
            token_path=tmp_path / "token.json",
            calendar_id="cal_a",
            extra_calendars="Nuestra Calendario=cal_b",
            timezone_name="Europe/Dublin",
        )
        listed_a = cal.list_events(calendar_id="cal_a")
        assert listed_a["count"] == 4
        assert cal.list_events(calendar_id="cal_b")["count"] == 0

        moved = cal.update_event(
            event_id="evt_demo_001",
            target_calendar="Nuestra Calendario",
            confirmed=True,
            allow_overlap=True,
        )
        assert moved["status"] == "updated"
        assert moved["event"]["calendar_id"] == "cal_b"
        assert cal.list_events(calendar_id="cal_b")["count"] == 1
    finally:
        db.close()


def test_finance_separates_investment_from_current_expenses(monkeypatch, tmp_path: Path) -> None:
    fin = FinanceService(
        use_mock=True,
        sheet_id="mock",
        sheet_range="Gastos!A1:F200",
        credentials_path=tmp_path / "missing.json",
        token_path=tmp_path / "token.json",
    )
    monkeypatch.setattr(
        fin,
        "_fetch_all_rows",
        lambda: [
            {"fecha": "2026-11-01", "categoria": "Ingreso", "concepto": "Nómina", "importe": 2500.0, "metodo": "Banco", "tipo": "Ingreso", "notas": ""},
            {"fecha": "2026-11-02", "categoria": "Alquiler", "concepto": "Piso", "importe": 1500.0, "metodo": "Banco", "tipo": "Gasto", "notas": ""},
            {"fecha": "2026-11-05", "categoria": "Inversión", "concepto": "ETF", "importe": 500.0, "metodo": "Banco", "tipo": "Gasto", "notas": ""},
        ],
    )
    summary = fin.summarize_expenses(month="2026-11")
    assert summary["total_ingresos_eur"] == 2500.0
    assert summary["total_gastos_corrientes_eur"] == 1500.0
    assert summary["total_inversion_eur"] == 500.0
    assert summary["ahorro_total_eur"] == 1000.0
    assert summary["tasa_ahorro_pct"] == 40.0
    assert summary["balance_neto_eur"] == 500.0


def test_finance_compare_anomalies_recurring_and_forecast(monkeypatch, tmp_path: Path) -> None:
    from datetime import date

    fin = FinanceService(
        use_mock=True,
        sheet_id="mock",
        sheet_range="Hoja 1!A1:F200",
        credentials_path=tmp_path / "missing.json",
        token_path=tmp_path / "token.json",
    )
    cur_ym = date.today().strftime("%Y-%m")
    monkeypatch.setattr(
        fin,
        "_fetch_all_rows",
        lambda: [
            # Prior month 1
            {"fecha": "2026-10-01", "categoria": "Ingreso", "concepto": "Nómina", "importe": 2500.0, "metodo": "Banco", "tipo": "Ingreso", "notas": ""},
            {"fecha": "2026-10-02", "categoria": "Alquiler", "concepto": "Piso", "importe": 850.0, "metodo": "Banco", "tipo": "Gasto", "notas": ""},
            {"fecha": "2026-10-05", "categoria": "Suscripciones", "concepto": "Spotify", "importe": 10.99, "metodo": "Tarjeta", "tipo": "Gasto", "notas": ""},
            {"fecha": "2026-10-12", "categoria": "Ocio", "concepto": "Cañas", "importe": 30.0, "metodo": "Tarjeta", "tipo": "Gasto", "notas": ""},
            # Prior month 2
            {"fecha": "2026-11-01", "categoria": "Ingreso", "concepto": "Nómina", "importe": 2500.0, "metodo": "Banco", "tipo": "Ingreso", "notas": ""},
            {"fecha": "2026-11-02", "categoria": "Alquiler", "concepto": "Piso", "importe": 850.0, "metodo": "Banco", "tipo": "Gasto", "notas": ""},
            {"fecha": "2026-11-05", "categoria": "Suscripciones", "concepto": "Spotify", "importe": 10.99, "metodo": "Tarjeta", "tipo": "Gasto", "notas": ""},
            {"fecha": "2026-11-15", "categoria": "Ocio", "concepto": "Cena", "importe": 40.0, "metodo": "Tarjeta", "tipo": "Gasto", "notas": ""},
            # Current month with spike in Ocio + recurring Spotify & Piso
            {"fecha": f"{cur_ym}-01", "categoria": "Ingreso", "concepto": "Nómina", "importe": 2600.0, "metodo": "Banco", "tipo": "Ingreso", "notas": ""},
            {"fecha": f"{cur_ym}-02", "categoria": "Alquiler", "concepto": "Piso", "importe": 850.0, "metodo": "Banco", "tipo": "Gasto", "notas": ""},
            {"fecha": f"{cur_ym}-05", "categoria": "Suscripciones", "concepto": "Spotify", "importe": 10.99, "metodo": "Tarjeta", "tipo": "Gasto", "notas": ""},
            {"fecha": f"{cur_ym}-06", "categoria": "Ocio", "concepto": "Concierto y cena", "importe": 190.0, "metodo": "Tarjeta", "tipo": "Gasto", "notas": ""},
        ],
    )

    cmp_res = fin.compare_periods(period_a=cur_ym, period_b="2026-11")
    assert cmp_res["period_a"] == cur_ym
    assert cmp_res["baseline_label"] == "2026-11"
    ocio_row = next(c for c in cmp_res["by_category"] if c["category"] == "Ocio")
    assert ocio_row["diff_eur"] == 150.0

    anom = fin.detect_anomalies_and_recurring(month=cur_ym)
    assert any(s["category"] == "Ocio" for s in anom["category_spikes"])
    assert any(t["concepto"] == "Concierto y cena" for t in anom["transaction_outliers"])
    assert any(r["concepto"] == "Spotify" and r["months_seen"] == 3 for r in anom["recurring_payments"])

    fc = fin.forecast_month_end(month=cur_ym)
    assert fc["is_current_month"] is True
    assert fc["current_fixed_eur"] == 850.0
    assert fc["projected_consumption_eur"] >= fc["current_consumption_eur"]
    assert fc["projected_savings_eur"] == round(2600.0 - fc["projected_consumption_eur"], 2)


def test_calendar_find_free_slots_and_quick_reschedule(tmp_path: Path) -> None:
    db = Database(tmp_path / "demo.db")
    cal = CalendarService(
        use_mock=True,
        db=db,
        data_dir=tmp_path,
        credentials_path=tmp_path / "missing.json",
        token_path=tmp_path / "token.json",
        timezone_name="Europe/Madrid",
    )

    tz = ZoneInfo("Europe/Madrid")
    target_day = (datetime.now(tz) + timedelta(days=4)).date()
    day_str = target_day.isoformat()

    # Add an all-day banner and a 12:00-13:00 meeting on target_day
    cal.create_event(title="Viaje de todo el día", start_iso=day_str, end_iso=day_str)
    cal.create_event(
        title="Comida equipo",
        start_iso=f"{day_str}T12:00:00",
        end_iso=f"{day_str}T13:00:00",
        allow_overlap=True,
    )

    # Ignoring all-day should expose morning & afternoon free blocks around 12:00-13:00
    free = cal.find_free_slots(
        date_from=day_str,
        date_to=day_str,
        duration_minutes=60,
        start_hour=9,
        end_hour=18,
        ignore_allday=True,
    )
    assert free["status"] == "ok"
    assert any("09:00 - 12:00" == s["label"] for s in free["slots"])
    assert any("13:00 - 18:00" == s["label"] for s in free["slots"])

    # Quick reschedule by title fragment must ask confirmation first and preserve 1h duration
    token = current_session_var.set("web:claudia-test")
    try:
        req = cal.quick_reschedule(
            event_query="Comida equipo",
            new_start_iso=f"{day_str}T15:00:00",
            confirmed=False,
            allow_overlap=True,
        )
        assert req["status"] == "confirmation_required"
        assert "16:00:00" in req["proposed_changes"]["end_iso"]

        done = cal.execute_pending_confirmation(req["confirmation_id"], session_id="web:claudia-test", allow_overlap=True)
        assert done["status"] == "updated"
        assert done["event"]["start"].startswith(f"{day_str}T15:00:00")
        assert done["event"]["end"].startswith(f"{day_str}T16:00:00")
    finally:
        current_session_var.reset(token)
        db.close()
