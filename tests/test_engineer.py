"""Tests for the read-only Repository Engineer Agent and secret-file blocking."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.config import Settings
from src.factory import build_app_container


def _make_settings(tmp_path: Path, repo_path: Path) -> Settings:
    return Settings(
        telegram_bot_token="test-token",
        telegram_allowed_user_id=123,
        gemini_api_key="",
        gemini_model="gemini-3.1-flash-lite",
        orchestrator_model="gemini-3.1-flash-lite",
        specialist_model="gemini-3.1-flash-lite",
        max_output_tokens=1024,
        max_history_messages=12,
        max_tool_iterations=6,
        thinking_budget=0,
        use_mock_google=True,
        use_mock_llm=True,
        google_credentials_path=tmp_path / "creds.json",
        google_token_path=tmp_path / "tok.json",
        google_calendar_id="primary",
        expenses_sheet_id="mock",
        expenses_sheet_range="Gastos!A1:F200",
        timezone="Europe/Dublin",
        vault_path=tmp_path / "vault_demo",
        db_path=tmp_path / "data" / "demo.db",
        git_user_name="Agente Obsidian",
        git_user_email="agente@local.demo",
        log_level="INFO",
        repo_path=repo_path,
    )


def test_engineer_service_reads_code_and_blocks_secrets(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    (repo / "credentials").mkdir(parents=True)
    (repo / "data").mkdir(parents=True)
    (repo / "src" / "app.py").write_text("def hello():\n    return 'world'\n", encoding="utf-8")
    (repo / ".env").write_text("GEMINI_API_KEY=SUPER_SECRET\n", encoding="utf-8")
    (repo / "credentials" / "service_account.json").write_text('{"private_key": "SECRET"}', encoding="utf-8")

    container = build_app_container(_make_settings(tmp_path, repo))
    try:
        eng = container.engineer_service
        files = eng.list_repo_files()
        assert "src/app.py" in files["files"]
        assert ".env" not in files["files"]
        assert "credentials/service_account.json" not in files["files"]

        search_res = eng.search_code("hello")
        assert search_res["count"] == 1
        assert search_res["matches"][0]["path"] == "src/app.py"

        read_res = eng.read_code_file("src/app.py", start_line=1, end_line=10)
        assert "1: def hello():" in read_res["content"]

        with pytest.raises(ValueError):
            eng.read_code_file(".env")
        with pytest.raises(ValueError):
            eng.read_code_file("credentials/service_account.json")

        recent = eng.get_recent_updates()
        assert recent["recently_modified_files"][0]["path"] == "src/app.py"
    finally:
        container.db.close()


def test_orchestrator_delegates_repo_questions_to_engineer(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "main.py").write_text("print('ok')\n", encoding="utf-8")

    container = build_app_container(_make_settings(tmp_path, repo))
    try:
        res = container.orchestrator.handle_user_message(
            "telegram:123",
            "¿Qué archivos tiene el repositorio y cuáles fueron las últimas actualizaciones?",
        )
        assert "engineer" in res.agents_used
        assert "src/main.py" in res.reply
    finally:
        container.db.close()
