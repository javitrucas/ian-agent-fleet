"""End-to-end integration tests for Ian (tool packages) in mock mode."""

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


def test_ian_uses_packages_directly_and_logs_sqlite(tmp_path: Path) -> None:
    container = build_app_container(_make_test_settings(tmp_path))
    session_id = "telegram:123456"

    try:
        # 1. Obsidian note creation
        r1 = container.orchestrator.handle_user_message(session_id, "Crea una nota sobre ideas para casa")
        assert r1.agents_used == ["orchestrator"]
        assert "created" in r1.reply or "updated" in r1.reply

        # 2. Finance summary
        r2 = container.orchestrator.handle_user_message(session_id, "Resume mis gastos del mes")
        assert r2.agents_used == ["orchestrator"]
        assert "total_eur" in r2.reply

        # 3. Calendar delete -> requires confirmation -> confirm via text
        r3 = container.orchestrator.handle_user_message(session_id, "Elimina el primer evento del calendario")
        assert r3.agents_used == ["orchestrator"]
        assert len(r3.pending_confirmations) == 1

        r4 = container.orchestrator.handle_user_message(session_id, "sí")
        assert "Acción confirmada" in r4.reply

        activity = container.db.get_recent_activity(session_id, limit=20)
        tool_names = {t["tool_name"] for t in activity["tool_calls"]}
        # Ian runs the package tools itself: no delegation hop for everyday domains.
        assert not any(n.startswith("delegate_to_") for n in tool_names)
        assert {"create_note", "summarize_expenses", "list_events"} <= tool_names
        assert "summarize_expenses" in tool_names
        assert "delete_event" in tool_names
    finally:
        container.db.close()


def test_orchestrator_prompt_fleet_map_writing_tone_and_hydrogen_dispatch(monkeypatch, tmp_path: Path) -> None:
    container = build_app_container(_make_test_settings(tmp_path))
    try:
        # Ian's prompt lists its packages and its 3-agent team
        prompt_default = container.orchestrator._build_orchestrator_prompt("web:test")
        for name in ("Natalia", "Valencia", "Elias", "`agenda`", "`notas`", "`finanzas`", "`memoria`", "`musica`", "`entreno`"):
            assert name in prompt_default
        for retired in ("Aitor", "Claudia", "Jaime", "Maia", "Sofía", "Matías", "Mr. Che"):
            assert retired not in prompt_default
        # Loaded packages bring their rules
        assert "PAQUETE «agenda»" in container.orchestrator._build_orchestrator_prompt("x", toolkit_ids=["agenda"])
        assert "CERCANO Y HUMANO" in prompt_default

        # Switching writing_tone in runtime settings updates Ian & specialists
        container.db.set_runtime_settings({"writing_tone": "directo"})
        prompt_directo = container.orchestrator._build_orchestrator_prompt("web:test")
        assert "DIRECTO AL GRANO" in prompt_directo

        # Dispatch via Antigravity SDK when Ian uses gemini-4-hydrogen (with live LLM mode enabled)
        from dataclasses import replace

        container.orchestrator.settings = replace(
            container.orchestrator.settings, use_mock_llm=False, gemini_api_key="dummy-key"
        )
        container.orchestrator.orchestrator_model = "gemini-4-hydrogen"
        captured: dict[str, str] = {}

        def _fake_antigravity_sdk(**kwargs):
            captured["model"] = kwargs["model_name"]
            return {
                "reply": "Aquí tienes tu semana organizada con calma.",
                "tools_executed": [],
                "input_tokens": 120,
                "output_tokens": 45,
            }

        monkeypatch.setattr("src.agents.orchestrator.run_agent_via_antigravity_sdk", _fake_antigravity_sdk)
        res = container.orchestrator.handle_user_message("web:test", "¿Qué agentes tenemos listos?")
        assert captured["model"] == "gemini-4-hydrogen"
        assert "organizada con calma" in res.reply

        # If Antigravity SDK hits 429 quota exhausted, Ian must automatically fall back to gemini-3.1-flash-lite
        def _failing_429_sdk(**kwargs):
            raise RuntimeError("Error 429, RESOURCE_EXHAUSTED, Free Tier limit: 20")

        monkeypatch.setattr("src.agents.orchestrator.run_agent_via_antigravity_sdk", _failing_429_sdk)
        from src.core.llm_mock import MockLLMClient

        container.orchestrator.llm_client = MockLLMClient()
        res_fb = container.orchestrator.handle_user_message("web:test", "Resume mis gastos del mes")
        assert "total_eur" in res_fb.reply
    finally:
        container.db.close()
