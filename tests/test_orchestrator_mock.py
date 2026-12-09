"""End-to-end integration tests for the Orchestrator + 3 specialists in mock mode."""

from __future__ import annotations

from pathlib import Path

from src.config import Settings
from src.factory import build_app_container


def _make_test_settings(tmp_path: Path) -> Settings:
    return Settings(
        telegram_bot_token="test-token",
        telegram_allowed_user_id=123456,
        gemini_api_key="",
        gemini_model="gemini-2.5-flash-lite",
        orchestrator_model="gemini-2.5-flash-lite",
        specialist_model="gemini-2.5-flash-lite",
        max_output_tokens=1024,
        max_history_messages=12,
        max_tool_iterations=6,
        thinking_budget=0,
        use_mock_google=True,
        use_mock_llm=True,
        google_credentials_path=tmp_path / "credentials" / "service_account.json",
        google_token_path=tmp_path / "data" / "token.json",
        google_calendar_id="primary",
        expenses_sheet_id="mock_sheet",
        expenses_sheet_range="Gastos!A1:F200",
        timezone="Europe/Madrid",
        vault_path=tmp_path / "vault_demo",
        db_path=tmp_path / "data" / "demo.db",
        git_user_name="Agente Obsidian",
        git_user_email="agente@local.demo",
        log_level="INFO",
    )


def test_orchestrator_routes_all_three_specialists_and_logs_sqlite(tmp_path: Path) -> None:
    container = build_app_container(_make_test_settings(tmp_path))
    session_id = "telegram:123456"

    try:
        # 1. Obsidian note creation
        r1 = container.orchestrator.handle_user_message(session_id, "Crea una nota sobre ideas para casa")
        assert "librarian" in r1.agents_used
        assert "created" in r1.reply or "updated" in r1.reply

        # 2. Finance summary
        r2 = container.orchestrator.handle_user_message(session_id, "Resume mis gastos del mes")
        assert "finance" in r2.agents_used
        assert "total_eur" in r2.reply

        # 3. Calendar delete -> requires confirmation -> confirm via text
        r3 = container.orchestrator.handle_user_message(session_id, "Elimina el primer evento del calendario")
        assert "calendar" in r3.agents_used
        assert len(r3.pending_confirmations) == 1

        r4 = container.orchestrator.handle_user_message(session_id, "sí")
        assert "Acción confirmada" in r4.reply

        activity = container.db.get_recent_activity(session_id, limit=20)
        tool_names = {t["tool_name"] for t in activity["tool_calls"]}
        assert "delegate_to_librarian" in tool_names
        assert "delegate_to_finance" in tool_names
        assert "delegate_to_calendar" in tool_names
        assert "summarize_expenses" in tool_names
        assert "delete_event" in tool_names
    finally:
        container.db.close()
