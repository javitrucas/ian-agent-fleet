"""The model must never be able to approve destructive actions by itself."""

from __future__ import annotations

from pathlib import Path

from src.factory import build_app_container
from src.tools.calendar_api import current_session_var
from tests.test_gmail_and_upgrades import _make_settings


def _tool(container, agent: str, name: str):
    return container.orchestrator.specialists[agent]._tool_map[name]


def test_gated_tools_hide_confirmed_from_schema(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))
    for agent, name in [
        ("calendar", "send_email"),
        ("calendar", "delete_event"),
        ("calendar", "update_event"),
        ("engineer", "merge_engineering_task"),
        ("engineer", "start_engineering_task"),
        ("engineer", "discard_engineering_task"),
        ("trainer", "create_activity"),
    ]:
        spec = _tool(container, agent, name)
        assert "confirmed" not in spec.parameters.get("properties", {}), (agent, name)


def test_model_cannot_self_confirm_email_and_user_approval_sends_full_body(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))
    gmail = container.gmail_service
    sent_before = len(gmail._mock_messages)
    long_body = "Hola,\n" + ("texto largo " * 80) + "\nFIN"
    session = "web:test-gate"

    tok = current_session_var.set(session)
    try:
        res = _tool(container, "calendar", "send_email").func(
            to="alguien@example.com", subject="Prueba", body=long_body, confirmed=True
        )
    finally:
        current_session_var.reset(tok)

    assert res["status"] == "confirmation_required"
    assert len(gmail._mock_messages) == sent_before, "el correo no debe enviarse sin aprobación del usuario"
    row = container.db.get_pending_confirmation(res["confirmation_id"], session_id=session)
    assert row is not None and row["status"] == "pending"
    assert row["payload"]["body"] == long_body.strip()

    out = container.orchestrator.resolve_confirmation(
        session_id=session, confirmation_id=res["confirmation_id"], approve=True
    )
    assert out.reply.startswith("✅"), out.reply
    assert len(gmail._mock_messages) == sent_before + 1
    assert gmail._mock_messages[0]["body"] == long_body.strip()

    # A second approval (double click) must not send it again.
    again = container.orchestrator.resolve_confirmation(
        session_id=session, confirmation_id=res["confirmation_id"], approve=True
    )
    assert again.reply.startswith("⚠️")
    assert len(gmail._mock_messages) == sent_before + 1


def test_model_cannot_self_confirm_calendar_delete(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))
    session = "web:test-cal"
    events = container.calendar_service.list_events()["events"]
    target = events[0]["id"]

    tok = current_session_var.set(session)
    try:
        res = _tool(container, "calendar", "delete_event").func(event_id=target, confirmed=True)
    finally:
        current_session_var.reset(tok)

    assert res["status"] == "confirmation_required"
    assert any(e["id"] == target for e in container.calendar_service.list_events()["events"])
    out = container.orchestrator.resolve_confirmation(
        session_id=session, confirmation_id=res["confirmation_id"], approve=True
    )
    assert out.reply.startswith("✅"), out.reply
    assert not any(e["id"] == target for e in container.calendar_service.list_events()["events"])


def test_cancelled_generic_confirmation_never_runs(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))
    gmail = container.gmail_service
    sent_before = len(gmail._mock_messages)
    session = "web:test-cancel"
    tok = current_session_var.set(session)
    try:
        res = _tool(container, "calendar", "send_email").func(to="a@b.com", subject="x", body="y")
    finally:
        current_session_var.reset(tok)
    container.orchestrator.resolve_confirmation(session_id=session, confirmation_id=res["confirmation_id"], approve=False)
    out = container.orchestrator.resolve_confirmation(
        session_id=session, confirmation_id=res["confirmation_id"], approve=True
    )
    assert out.reply.startswith("⚠️")
    assert len(gmail._mock_messages) == sent_before


def test_temporary_subagents_only_get_read_only_tools(tmp_path: Path, monkeypatch) -> None:
    import src.agents.orchestrator as orch_mod
    from src.core.confirmations import READ_ONLY_TOOLS

    captured: dict = {}

    def fake_run_temporary_subagent(**kwargs):
        captured["tools"] = [t.name for t in kwargs["tools"]]
        return {"status": "error", "message": "stop"}

    monkeypatch.setattr(orch_mod, "run_temporary_subagent", fake_run_temporary_subagent)
    container = build_app_container(_make_settings(tmp_path))
    orch = container.orchestrator
    tools = orch._build_delegation_tools(
        session_id="s",
        turn_id="t",
        collected_agents=[],
        collected_tools=[],
        collected_confirmations=[],
        token_acc={"in": 0, "out": 0},
    )
    spawn = next(t for t in tools if t.name == "spawn_temporary_subagent")
    spawn.func(role_name="x", mission="y", tool_domains=["calendar", "repo", "notes", "finance"])
    assert captured["tools"], "debe recibir herramientas de lectura"
    assert set(captured["tools"]) <= READ_ONLY_TOOLS
    for forbidden in (
        "send_email",
        "merge_engineering_task",
        "start_engineering_task",
        "discard_engineering_task",
        "upsert_note",
        "create_event",
    ):
        assert forbidden not in captured["tools"]
