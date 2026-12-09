"""Tests for Telegram user allowlist enforcement."""

from __future__ import annotations

from types import SimpleNamespace
from pathlib import Path

from src.config import Settings
from src.factory import build_app_container
from src.interfaces.telegram_bot import TelegramBotAdapter


def test_telegram_adapter_allows_only_configured_user_id(tmp_path: Path) -> None:
    settings = Settings(
        telegram_bot_token="test-token",
        telegram_allowed_user_id=777888,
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
    container = build_app_container(settings)
    try:
        adapter = TelegramBotAdapter(
            settings=settings,
            orchestrator=container.orchestrator,
            db=container.db,
        )
        allowed_update = SimpleNamespace(effective_user=SimpleNamespace(id=777888))
        intruder_update = SimpleNamespace(effective_user=SimpleNamespace(id=111222))
        missing_user_update = SimpleNamespace(effective_user=None)

        assert adapter._is_authorized(allowed_update) is True
        assert adapter._is_authorized(intruder_update) is False
        assert adapter._is_authorized(missing_user_update) is False
    finally:
        container.db.close()
