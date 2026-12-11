"""Tests for SQLite persistence and Settings configuration validation."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.config import Settings
from src.core.database import Database


def test_database_messages_audit_and_clear(tmp_path: Path) -> None:
    db = Database(tmp_path / "demo.db")
    try:
        session = "telegram:42"
        db.add_message(session, "user", "Hola")
        db.add_message(session, "assistant", "Hola, ¿en qué te ayudo?")
        recent = db.get_recent_messages(session, limit=10)
        assert [m["role"] for m in recent] == ["user", "assistant"]

        db.log_agent_run(
            session_id=session,
            turn_id="t1",
            agent_name="orchestrator",
            model_name="gemini-2.5-flash-lite",
            input_tokens=100,
            output_tokens=25,
            summary="Respuesta de prueba",
        )
        db.log_tool_call(
            session_id=session,
            turn_id="t1",
            agent_name="librarian",
            tool_name="search_notes",
            arguments={"query": "finanzas"},
            result_preview='{"count": 1}',
            status="ok",
        )

        activity = db.get_recent_activity(session, limit=5)
        assert activity["total_input_tokens"] == 100
        assert activity["total_output_tokens"] == 25
        assert len(activity["agent_runs"]) == 1
        assert len(activity["tool_calls"]) == 1

        cleared = db.clear_session_messages(session)
        assert cleared == 2
        assert db.get_recent_messages(session) == []
        # Audit logs persist after /clear
        assert len(db.get_recent_activity(session)["tool_calls"]) == 1
    finally:
        db.close()


def test_settings_validate_for_runtime_errors(tmp_path: Path) -> None:
    base = dict(
        telegram_bot_token="tok",
        telegram_allowed_user_id=100,
        gemini_api_key="",
        gemini_model="gemini-2.5-flash-lite",
        orchestrator_model="gemini-2.5-flash-lite",
        specialist_model="gemini-2.5-flash-lite",
        max_output_tokens=1024,
        max_history_messages=12,
        max_tool_iterations=6,
        thinking_budget=0,
        use_mock_google=True,
        use_mock_llm=False,
        google_credentials_path=tmp_path / "creds.json",
        google_token_path=tmp_path / "tok.json",
        google_calendar_id="primary",
        expenses_sheet_id="",
        expenses_sheet_range="Gastos!A1:F200",
        timezone="Europe/Madrid",
        vault_path=tmp_path / "vault",
        db_path=tmp_path / "demo.db",
        git_user_name="Agente",
        git_user_email="a@b.c",
        log_level="INFO",
    )
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        Settings(**base).validate_for_runtime()

    ok_mock = Settings(**{**base, "use_mock_llm": True})
    ok_mock.validate_for_runtime()


def test_chat_history_keeps_reply_agent(tmp_path) -> None:
    from src.core.database import Database

    db = Database(tmp_path / "t.db")
    db.add_message("web:x", "user", "hola")
    db.add_message("web:x", "assistant", "gráfico listo", agent_id="graphics")
    hist = db.get_chat_history("web:x")
    assert "agent_id" not in hist[0]
    assert hist[1]["agent_id"] == "graphics"
