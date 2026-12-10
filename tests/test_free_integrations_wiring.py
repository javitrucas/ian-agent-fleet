"""Integration tests verifying wiring of Weather, WebSearch, and Maps tools across agents."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from src.config import Settings
from src.core.agent_catalog import AGENT_CATALOG
from src.factory import build_app_container


def _make_settings(tmp_path: Path, *, use_mock_llm: bool = True) -> Settings:
    return Settings(
        telegram_bot_token="test-token",
        telegram_allowed_user_id=123456,
        gemini_api_key="dummy-key" if not use_mock_llm else "",
        gemini_model="gemini-3.1-flash-lite",
        orchestrator_model="gemini-3.1-flash-lite",
        specialist_model="gemini-3.1-flash-lite",
        max_output_tokens=512,
        max_history_messages=8,
        max_tool_iterations=8,
        thinking_budget=0,
        use_mock_google=True,
        use_mock_llm=use_mock_llm,
        google_credentials_path=tmp_path / "creds.json",
        google_token_path=tmp_path / "google_token.json",
        google_calendar_id="primary",
        expenses_sheet_id="",
        expenses_sheet_range="Gastos!A1:F200",
        timezone="Europe/Madrid",
        vault_path=tmp_path / "vault",
        db_path=tmp_path / "test.db",
        git_user_name="Test Bot",
        git_user_email="test@local.demo",
        log_level="INFO",
        repo_path=tmp_path,
        use_mock_spotify=True,
        use_mock_strava=True,
        spotify_token_path=tmp_path / "spotify_token.json",
        strava_token_path=tmp_path / "strava_token.json",
    )


def test_container_wires_free_tools_to_expected_agents(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path, use_mock_llm=True))
    try:
        assert container.weather_service is not None
        assert container.web_search_service is not None
        assert container.maps_service is not None
        # When use_mock_llm=True, free services run in offline mock mode
        assert container.weather_service.use_mock is True
        assert container.web_search_service.use_mock is True
        assert container.maps_service.use_mock is True

        # Claudia (calendar) -> Calendar + Weather + Maps
        cal_tools = {t.name for t in container.orchestrator.calendar_agent.tools}
        assert {"list_events", "get_weather_forecast", "check_outdoor_conditions", "geocode_place", "search_places", "calculate_route"} <= cal_tools

        # Matías (trainer) -> Strava + Weather
        trainer_tools = {t.name for t in container.orchestrator.trainer_agent.tools}
        assert {"list_activities", "get_weather_forecast", "check_outdoor_conditions"} <= trainer_tools

        # Aitor (librarian) -> Obsidian + WebSearch
        lib_tools = {t.name for t in container.orchestrator.librarian.tools}
        assert {"upsert_note", "web_search", "web_search_news", "read_web_page"} <= lib_tools

        # Valencia (engineer) -> Engineer + WebSearch
        eng_tools = {t.name for t in container.orchestrator.engineer_agent.tools}
        assert {"get_repo_overview", "web_search", "web_search_news", "read_web_page"} <= eng_tools

        # Ian (orchestrator) -> Delegation + WebSearch
        orch_tools = {
            t.name
            for t in container.orchestrator._build_delegation_tools(
                session_id="web:test",
                turn_id="t1",
                collected_agents=[],
                collected_tools=[],
                collected_confirmations=[],
                token_acc={"in": 0, "out": 0},
            )
        }
        assert {"delegate_to_calendar", "web_search", "web_search_news", "read_web_page"} <= orch_tools

        # Prompts and catalog reflect new integrations
        prompt = container.orchestrator._build_orchestrator_prompt("web:test")
        assert "Open-Meteo" in prompt
        assert "OSRM" in prompt
        assert "ddgs" in prompt
        assert any("Open-Meteo" in s for s in AGENT_CATALOG["calendar"].skills)
        assert any("Open-Meteo" in s for s in AGENT_CATALOG["trainer"].skills)
    finally:
        container.db.close()


def test_real_mode_enabled_by_default_when_use_mock_llm_is_false(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path, use_mock_llm=False))
    try:
        assert container.weather_service is not None and container.weather_service.use_mock is False
        assert container.web_search_service is not None and container.web_search_service.use_mock is False
        assert container.maps_service is not None and container.maps_service.use_mock is False
    finally:
        container.db.close()


def test_spawn_temporary_subagent_accepts_web_domain(monkeypatch: Any, tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path, use_mock_llm=True))
    captured: dict[str, Any] = {}

    def _fake_run_temp(**kwargs: Any) -> dict[str, Any]:
        captured["tool_names"] = [t.name for t in kwargs["tools"]]
        return {
            "status": "ok",
            "subagent_id": "sub_1",
            "role_name": kwargs["role_name"],
            "model": kwargs["model_name"],
            "tools_used": [],
            "tools_executed_records": [],
            "reply": "OK",
            "input_tokens": 10,
            "output_tokens": 5,
        }

    monkeypatch.setattr("src.agents.orchestrator.run_temporary_subagent", _fake_run_temp)
    try:
        tools = {
            t.name: t
            for t in container.orchestrator._build_delegation_tools(
                session_id="web:test",
                turn_id="t2",
                collected_agents=[],
                collected_tools=[],
                collected_confirmations=[],
                token_acc={"in": 0, "out": 0},
            )
        }
        res = tools["spawn_temporary_subagent"].func(
            role_name="Investigador Web",
            mission="Buscar info",
            tool_domains=["web"],
        )
        assert res["status"] == "ok"
        assert set(captured["tool_names"]) == {"web_search", "web_search_news", "read_web_page"}
    finally:
        container.db.close()
