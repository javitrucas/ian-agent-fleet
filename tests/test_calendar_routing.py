"""Calendar routing rules: reminders → Personal, everything else → Nuestro Calendario; moves; approvals."""

from __future__ import annotations

from pathlib import Path

from src.core.database import Database
from src.factory import build_app_container
from src.tools.calendar_api import (
    PERSONAL_CALENDAR_ID,
    SHARED_CALENDAR_ID,
    CalendarService,
    current_session_var,
)
from tests.test_orchestrator_mock import _make_test_settings


def _cal(tmp_path: Path, db: Database, *, use_mock: bool = True, extra: str = "Nuestra Calendario=cal_b") -> CalendarService:
    return CalendarService(
        use_mock=use_mock,
        db=db,
        data_dir=tmp_path,
        credentials_path=tmp_path / "missing.json",
        token_path=tmp_path / "token.json",
        calendar_id="cal_a",
        extra_calendars=extra,
        timezone_name="Europe/Madrid",
    )


def test_real_account_calendars_are_hardcoded(tmp_path: Path) -> None:
    db = Database(tmp_path / "demo.db")
    try:
        # GOOGLE_CALENDAR_ID pointing at the shared calendar used to make it "Principal" → ignored now.
        cal = CalendarService(
            use_mock=False,
            db=db,
            data_dir=tmp_path,
            credentials_path=tmp_path / "missing.json",
            token_path=tmp_path / "token.json",
            calendar_id=SHARED_CALENDAR_ID,
            extra_calendars=f"Personal={PERSONAL_CALENDAR_ID},Trabajo=work@x.com",
        )
        assert cal.personal_calendar()["id"] == PERSONAL_CALENDAR_ID
        assert cal.shared_calendar()["id"] == SHARED_CALENDAR_ID
        assert cal.shared_calendar()["name"] == "Nuestro Calendario"
        assert [c["id"] for c in cal.calendars] == [SHARED_CALENDAR_ID, PERSONAL_CALENDAR_ID, "work@x.com"]
        assert cal.default_calendar_for("🔔 Imprimir pegatina")["id"] == PERSONAL_CALENDAR_ID
        assert cal.default_calendar_for("Cena con María")["id"] == SHARED_CALENDAR_ID
        assert cal._resolve_target_calendar("mi calendario personal")["id"] == PERSONAL_CALENDAR_ID
        assert cal._resolve_target_calendar("Nuestra Calendario")["id"] == SHARED_CALENDAR_ID
        assert cal._resolve_target_calendar("el de María")["id"] == SHARED_CALENDAR_ID
        assert cal._resolve_target_calendar("")["id"] == SHARED_CALENDAR_ID
        assert cal._resolve_target_calendar("Trabajo")["id"] == "work@x.com"
    finally:
        db.close()


def test_create_event_defaults_and_move_tool(tmp_path: Path) -> None:
    db = Database(tmp_path / "demo.db")
    try:
        cal = _cal(tmp_path, db, extra="Nuestra Calendario=cal_b")
        # mock: "Principal" (cal_a) plays the personal role, "Nuestra Calendario" the shared one
        assert cal.personal_calendar()["id"] == "cal_a"
        assert cal.shared_calendar()["id"] == "cal_b"
        r = cal.create_event(title="🔔 Póster", start_iso="2030-01-02T09:00:00", end_iso="2030-01-02T09:30:00", allow_overlap=True)
        assert r["event"]["calendar_id"] == "cal_a"
        e = cal.create_event(title="Cena", start_iso="2030-01-02T21:00:00", end_iso="2030-01-02T23:00:00", allow_overlap=True)
        assert e["event"]["calendar_id"] == "cal_b"

        res = cal.move_events_to_calendar(target_calendar="Nuestra Calendario", event_ids=[r["event"]["id"], "nope"])
        assert res["status"] == "partial"
        assert res["moved_count"] == 1 and res["errors"][0]["event_id"] == "nope"
        again = cal.move_events_to_calendar(target_calendar="Nuestra Calendario", event_ids=[r["event"]["id"]])
        assert again["status"] == "nothing_to_move" and again["skipped"]

        back = cal.move_events_to_calendar(
            target_calendar="Principal", only_reminders=True, start_iso="2030-01-01T00:00:00", end_iso="2030-01-03T00:00:00"
        )
        assert back["moved_count"] == 1 and back["moved"][0]["title"] == "🔔 Póster"
        assert cal.move_events_to_calendar(target_calendar="Principal")["status"] == "error"
    finally:
        db.close()


def test_calendar_only_move_skips_overlap_check(tmp_path: Path) -> None:
    db = Database(tmp_path / "demo.db")
    try:
        cal = _cal(tmp_path, db)
        long_ev = cal.create_event(
            title="Javi vuelve a España", start_iso="2030-02-01", end_iso="2030-02-20", calendar_name="Principal", allow_overlap=True
        )
        assert long_ev["status"] == "created"
        ev = cal.create_event(
            title="Entreno", start_iso="2030-02-05T10:00:00", end_iso="2030-02-05T11:00:00", allow_overlap=True
        )
        res = cal.update_event(event_id=ev["event"]["id"], target_calendar="Principal", confirmed=True)
        assert res["status"] == "updated"
    finally:
        db.close()


def test_identical_pending_confirmations_are_deduped(tmp_path: Path) -> None:
    db = Database(tmp_path / "demo.db")
    try:
        a = db.create_pending_confirmation(session_id="s", action_type="update_event", payload={"x": 1, "y": 2}, summary_text="a")
        b = db.create_pending_confirmation(session_id="s", action_type="update_event", payload={"y": 2, "x": 1}, summary_text="a")
        c = db.create_pending_confirmation(session_id="s", action_type="update_event", payload={"x": 3}, summary_text="c")
        assert a == b and c != a
        assert [r["id"] for r in db.list_session_pending_confirmations("s")] == [a, c]
    finally:
        db.close()


def test_bare_confirm_resolves_every_pending_action(tmp_path: Path) -> None:
    container = build_app_container(_make_test_settings(tmp_path))
    session_id = "telegram:123456"
    try:
        cal = container.calendar_service
        token = current_session_var.set(session_id)
        try:
            events = cal.list_events(start_iso="2000-01-01T00:00:00", end_iso="2100-01-01T00:00:00")["events"][:3]
            for ev in events:
                assert cal.delete_event(event_id=ev["id"])["status"] == "confirmation_required"
        finally:
            current_session_var.reset(token)
        assert len(container.db.list_session_pending_confirmations(session_id)) == 3

        res = container.orchestrator.handle_user_message(session_id, "confirmo")
        assert res.reply.startswith("✅ 3 de 3")
        assert container.db.list_session_pending_confirmations(session_id) == []
        left = cal.list_events(start_iso="2000-01-01T00:00:00", end_iso="2100-01-01T00:00:00")["events"]
        assert not {e["id"] for e in events} & {e["id"] for e in left}
    finally:
        container.db.close()


def test_needs_delegation_heuristic() -> None:
    from src.agents.orchestrator import _needs_delegation
    from src.core.fast_router import RouteDecision

    multi = RouteDecision("multi_agent", "orchestrator", 0.9, "multi_domain:librarian,trainer")
    control = RouteDecision("multi_agent", "orchestrator", 0.9, "orchestrator_control_or_multi_connector")
    escalated = RouteDecision("direct_chat", "orchestrator", 0.9, "llm_fast_classifier")
    assert _needs_delegation(multi, "crea una nota en recetas con la foto")
    assert _needs_delegation(escalated, "añade esta foto a la nota")
    assert not _needs_delegation(multi, "qué opinas de esto")
    assert not _needs_delegation(control, "crea un schedule")


def test_orchestrator_is_forced_to_delegate_action_requests(monkeypatch, tmp_path: Path) -> None:
    from src.core.fast_router import RouteDecision
    from src.core.interfaces import LLMTurnResult

    container = build_app_container(_make_test_settings(tmp_path))
    try:
        orch = container.orchestrator
        monkeypatch.setattr(
            orch.fast_router,
            "classify",
            lambda *a, **k: RouteDecision("multi_agent", "orchestrator", 0.9, "multi_domain:librarian,trainer"),
        )
        calls: list[int] = []

        def fake_generate(**kwargs):
            calls.append(1)
            return LLMTurnResult(text="¡Hecho! Nota creada." if len(calls) == 1 else "No he podido hacerlo aún.")

        monkeypatch.setattr(orch.llm_client, "generate", fake_generate)
        res = orch.handle_user_message("web:t", "crea una nota de ramen en recetas")
        assert len(calls) == 2  # first "done" answer discarded, model nudged once
        assert res.reply == "No he podido hacerlo aún."
    finally:
        container.db.close()
