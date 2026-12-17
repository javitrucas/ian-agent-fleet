"""The model must never be able to approve destructive actions by itself."""

from __future__ import annotations

from pathlib import Path

from src.factory import build_app_container
from src.tools.calendar_api import current_session_var
from tests.test_gmail_and_upgrades import _make_settings


def ian_tools(container, toolkit_ids: list[str] | None = None, **kwargs):
    """Tools exactly as Ian sees them in a turn (package tools go through the same guards)."""
    return container.orchestrator._build_delegation_tools(
        session_id="s",
        turn_id="t",
        collected_agents=[],
        collected_tools=[],
        collected_confirmations=[],
        token_acc={"in": 0, "out": 0},
        toolkit_ids=toolkit_ids,
        **kwargs,
    )


def _tool(container, agent: str, name: str):
    """`agent` is a specialist id (engineer, graphics, browser) or one of Ian's package ids."""
    orch = container.orchestrator
    if agent in orch.specialists:
        return orch.specialists[agent]._tool_map[name]
    return next(t for t in ian_tools(container, [agent]) if t.name == name)


def test_gated_tools_hide_confirmed_from_schema(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))
    for agent, name in [
        ("agenda", "send_email"),
        ("agenda", "delete_event"),
        ("agenda", "update_event"),
        ("engineer", "merge_engineering_task"),
        ("engineer", "start_engineering_task"),
        ("engineer", "discard_engineering_task"),
        ("entreno", "create_activity"),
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
        res = _tool(container, "agenda", "send_email").func(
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
        res = _tool(container, "agenda", "delete_event").func(event_id=target, confirmed=True)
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
        res = _tool(container, "agenda", "send_email").func(to="a@b.com", subject="x", body="y")
    finally:
        current_session_var.reset(tok)
    container.orchestrator.resolve_confirmation(session_id=session, confirmation_id=res["confirmation_id"], approve=False)
    out = container.orchestrator.resolve_confirmation(
        session_id=session, confirmation_id=res["confirmation_id"], approve=True
    )
    assert out.reply.startswith("⚠️")
    assert len(gmail._mock_messages) == sent_before


def test_temporary_subagents_only_get_read_only_tools(tmp_path: Path, monkeypatch) -> None:
    import src.agents.subagents as sub_mod
    from src.core.confirmations import READ_ONLY_TOOLS
    from src.core.interfaces import AgentExecutionResult

    captured: dict = {"tools": []}

    class FakeAgent:
        def __init__(self, **kwargs):
            captured["tools"].extend(t.name for t in kwargs["tools"])

        def run(self, **_kwargs):
            return AgentExecutionResult(reply="ok")

    monkeypatch.setattr(sub_mod, "SpecialistAgent", FakeAgent)
    container = build_app_container(_make_settings(tmp_path))
    tools = ian_tools(container, ["agenda", "notas", "finanzas"], lazy=False)
    launch = next(t for t in tools if t.name == "lanzar_subagentes")
    res = launch.func(tareas=[{"rol": "a", "mision": "y"}, {"rol": "b", "mision": "z"}])
    assert res["status"] == "ok" and len(res["resultados"]) == 2
    assert captured["tools"], "debe recibir herramientas de lectura"
    assert set(captured["tools"]) <= READ_ONLY_TOOLS
    assert "lanzar_subagentes" not in captured["tools"], "los subagentes no crean más subagentes"
    for forbidden in (
        "send_email",
        "merge_engineering_task",
        "start_engineering_task",
        "discard_engineering_task",
        "upsert_note",
        "create_event",
    ):
        assert forbidden not in captured["tools"]


def test_set_agent_model_always_needs_user_approval(tmp_path: Path) -> None:
    """Sin leer contenido externo, cambiar el modelo de la flota seguía ejecutándose solo."""
    container = build_app_container(_make_settings(tmp_path))
    session = "web:test-model"
    orch = container.orchestrator
    spec = next(t for t in ian_tools(container) if t.name == "set_agent_model")
    assert "confirmed" not in spec.parameters.get("properties", {})
    before = orch.orchestrator_model

    tok = current_session_var.set(session)
    try:
        res = spec.func(agent_id="all", model_id="gemini-flash-lite-latest", confirmed=True)
    finally:
        current_session_var.reset(tok)

    assert res["status"] == "confirmation_required"
    assert orch.orchestrator_model == before, "nada cambia hasta que el usuario aprueba"
    row = container.db.get_pending_confirmation(res["confirmation_id"], session_id=session)
    assert row is not None and row["status"] == "pending"
    assert "TODOS los agentes" in row["summary_text"]

    out = orch.resolve_confirmation(session_id=session, confirmation_id=res["confirmation_id"], approve=True)
    assert out.reply.startswith("✅"), out.reply
    assert orch.orchestrator_model != before or before == "gemini-flash-lite-latest"


def test_set_agent_model_invalid_request_is_rejected_before_asking(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))
    spec = next(t for t in ian_tools(container) if t.name == "set_agent_model")
    tok = current_session_var.set("web:test-model-2")
    try:
        unknown = spec.func(agent_id="nadie", model_id="gemini-flash-lite-latest")
        empty = spec.func(agent_id="all")
    finally:
        current_session_var.reset(tok)
    assert unknown["status"] == "error"
    assert empty["status"] == "error"
