"""Tests for the official Antigravity CLI (`agy`) host bridge & container ReAct tool execution."""

from __future__ import annotations

import json
import threading
from dataclasses import replace
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

from scripts.agy_host_bridge import _parse_agy_output, make_handler
from src.config import Settings
from src.core.agy_bridge_client import (
    check_agy_bridge_health,
    is_agy_cli_model,
    normalize_agy_cli_model,
    run_agent_via_agy_bridge,
)
from src.core.database import Database
from src.core.interfaces import ToolSpec
from src.factory import build_app_container


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        telegram_bot_token="test-token",
        telegram_allowed_user_id=123456,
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
        timezone="Europe/Madrid",
        vault_path=tmp_path / "vault_demo",
        db_path=tmp_path / "data" / "demo.db",
        git_user_name="Agente Obsidian",
        git_user_email="agente@local.demo",
        log_level="INFO",
    )


def test_agy_cli_model_helpers_and_output_parser() -> None:
    assert is_agy_cli_model("agy-cli/default") is True
    assert is_agy_cli_model("agy-cli/gemini-4-carbon-low") is True
    assert is_agy_cli_model("gemini-3.1-flash-lite") is False
    assert normalize_agy_cli_model("agy-cli/default") == ""
    assert normalize_agy_cli_model("agy-cli/gemini-4-hydrogen-low") == "gemini-4-hydrogen-low"

    reply, in_t, out_t = _parse_agy_output(
        json.dumps({"response": "Hola Javi", "usage": {"input_tokens": 25, "output_tokens": 9}})
    )
    assert reply == "Hola Javi"
    assert in_t == 25 and out_t == 9


def test_agy_host_bridge_http_and_react_tool_loop(monkeypatch, tmp_path: Path) -> None:
    # Fake `agy` binary resolution + subprocess execution
    monkeypatch.setattr("scripts.agy_host_bridge.resolve_agy_binary", lambda: "C:/fake/agy.exe")
    step_counter = {"n": 0}

    def _fake_subprocess_run(cmd, **kwargs):
        step_counter["n"] += 1
        assert cmd[0] == "C:/fake/agy.exe"
        assert "-p" in cmd
        assert "--disable-slash-commands" in cmd
        if step_counter["n"] == 1:
            payload = {"response": '```json\n{"tool_call": {"name": "ping_tool", "args": {"city": "Madrid"}}}\n```'}
        else:
            payload = {"response": "Todo listo en Madrid desde tu cuenta Antigravity Pro."}
        return SimpleNamespace(returncode=0, stdout=json.dumps(payload), stderr="")

    monkeypatch.setattr("scripts.agy_host_bridge.subprocess.run", _fake_subprocess_run)

    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(bridge_token="secret-xyz", default_cwd=str(tmp_path)))
    port = server.server_address[1]
    th = threading.Thread(target=server.serve_forever, daemon=True)
    th.start()

    db = Database(tmp_path / "bridge.db")
    try:
        health = check_agy_bridge_health(f"http://127.0.0.1:{port}", token="secret-xyz")
        assert health["reachable"] is True
        assert health["agy_installed"] is True

        seen_calls: list[str] = []
        res = run_agent_via_agy_bridge(
            bridge_url=f"http://127.0.0.1:{port}",
            bridge_token="secret-xyz",
            agent_name="orchestrator",
            model_name="agy-cli/gemini-4-neon",
            system_instruction="Eres Ian.",
            prompt_text="Comprueba ping en Madrid",
            tools=[
                ToolSpec(
                    name="ping_tool",
                    description="Devuelve OK para una ciudad",
                    parameters={"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]},
                    func=lambda city: (seen_calls.append(city) or {"status": "ok", "city": city}),
                )
            ],
            session_id="web:agy",
            turn_id="turn_agy_1",
            db=db,
        )
        assert seen_calls == ["Madrid"]
        assert "Antigravity Pro" in res["reply"]
        assert len(res["tools_executed"]) == 1
    finally:
        server.shutdown()
        server.server_close()
        db.close()


def test_orchestrator_falls_back_when_agy_bridge_is_down(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))
    try:
        container.orchestrator.settings = replace(
            container.orchestrator.settings,
            use_mock_llm=False,
            agy_bridge_url="http://127.0.0.1:1",  # unreachable port
        )
        container.orchestrator.orchestrator_model = "agy-cli/default"
        res = container.orchestrator.handle_user_message("web:agy-fb", "Resume mis gastos del mes")
        assert "finance" in res.agents_used
        assert "total_eur" in res.reply
    finally:
        container.db.close()
