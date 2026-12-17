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
        assert "total_eur" in res.reply
    finally:
        container.db.close()


def test_thinking_levels_gemini_only_catalog_and_control_tools(monkeypatch, tmp_path: Path) -> None:
    from src.core.agent_catalog import (
        AVAILABLE_ENGINEER_SDK_MODELS,
        AVAILABLE_GEMINI_MODELS,
        resolve_model_alias,
        thinking_level_to_effort,
        thinking_level_to_gemini_budget,
    )

    chat_ids = {m["id"] for m in AVAILABLE_GEMINI_MODELS}
    sdk_ids = {m["id"] for m in AVAILABLE_ENGINEER_SDK_MODELS}
    assert all("claude" not in mid for mid in chat_ids)
    assert all("claude" not in mid for mid in sdk_ids)
    assert "gemini-flash-lite-latest" in chat_ids
    assert "agy-cli/gemini-4-hydrogen-low" in chat_ids
    assert "agy-cli/gemini-4-hydrogen-high" in chat_ids
    assert "agy-cli/gemini-4-hydrogen-high" in sdk_ids

    assert resolve_model_alias("hydrogen-high") == "agy-cli/gemini-4-hydrogen-high"
    assert resolve_model_alias("claude-sonnet-5-5-high") == "agy-cli/gemini-4-hydrogen-high"
    assert thinking_level_to_effort("auto", "agy-cli/gemini-4-hydrogen-high") == "high"
    assert thinking_level_to_effort("xhigh", "agy-cli/gemini-4-hydrogen-low") == "xhigh"
    assert thinking_level_to_effort("none", "agy-cli/gemini-4-hydrogen-high") == "none"
    assert thinking_level_to_gemini_budget("auto", "gemini-4-hydrogen", default_budget=1024) == 1024
    assert thinking_level_to_gemini_budget("high", "gemini-4-hydrogen", default_budget=1024) == 8192
    assert thinking_level_to_gemini_budget("none", "gemini-4-hydrogen", default_budget=1024) == 0

    # Verify explicit effort updates suffixed Gemini model and isolates non-engineer cwd
    captured_calls: list[dict] = []
    monkeypatch.setattr("scripts.agy_host_bridge.resolve_agy_binary", lambda: "C:/fake/agy.exe")

    def _fake_run(cmd, **kwargs):
        captured_calls.append({"cmd": list(cmd), "cwd": kwargs.get("cwd")})
        return SimpleNamespace(returncode=0, stdout=json.dumps({"response": "ok"}), stderr="")

    monkeypatch.setattr("scripts.agy_host_bridge.subprocess.run", _fake_run)
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(bridge_token="tok", default_cwd=str(tmp_path)))
    port = server.server_address[1]
    th = threading.Thread(target=server.serve_forever, daemon=True)
    th.start()
    db = Database(tmp_path / "effort.db")
    try:
        run_agent_via_agy_bridge(
            bridge_url=f"http://127.0.0.1:{port}",
            bridge_token="tok",
            agent_name="finance",
            model_name="agy-cli/gemini-4-hydrogen-low",
            system_instruction="test",
            prompt_text="ping",
            tools=[],
            session_id="web:effort",
            turn_id="t1",
            db=db,
            effort="xhigh",
        )
        assert captured_calls
        m_idx = captured_calls[0]["cmd"].index("--model")
        assert captured_calls[0]["cmd"][m_idx + 1] == "gemini-4-hydrogen-xhigh"
        assert str(captured_calls[0]["cwd"]) != str(tmp_path)  # non-engineer uses isolated empty cwd

        # Engineer also uses isolated_cwd cleanly for ReAct tools and avoids effort="none" with suffix
        run_agent_via_agy_bridge(
            bridge_url=f"http://127.0.0.1:{port}",
            bridge_token="tok",
            agent_name="engineer",
            model_name="agy-cli/gemini-4-hydrogen-high",
            system_instruction="test",
            prompt_text="ping",
            tools=[],
            session_id="web:effort",
            turn_id="t2",
            db=db,
            effort="none",
        )
        assert "--effort" not in captured_calls[1]["cmd"]
        assert str(captured_calls[1]["cwd"]) != str(tmp_path)
    finally:
        server.shutdown()
        server.server_close()
        db.close()

    # Verify orchestrator control tools update model + thinking level in DB using Gemini models
    container = build_app_container(_make_settings(tmp_path))
    try:
        tools = {
            t.name: t
            for t in container.orchestrator._build_delegation_tools(
                session_id="web:ctrl",
                turn_id="t_ctrl",
                collected_agents=[],
                collected_tools=[],
                collected_confirmations=[],
                token_acc={"in": 0, "out": 0},
            )
        }
        assert "set_agent_model" in tools
        assert "get_fleet_models_and_quotas" in tools
        assert "lanzar_subagentes" in tools

        from src.tools.calendar_api import current_session_var

        # set_agent_model está bajo confirmación: la llamada del modelo solo crea la solicitud.
        tok = current_session_var.set("web:ctrl")
        try:
            pending = tools["set_agent_model"].func(
                agent_id="natalia",
                model_id="agy-cli/gemini-4-hydrogen-high",
                thinking_level="high",
            )
        finally:
            current_session_var.reset(tok)
        assert pending["status"] == "confirmation_required"
        before = container.db.get_runtime_settings()
        assert (before.get("agent_models") or {}).get("graphics") != "agy-cli/gemini-4-hydrogen-high"

        out = container.orchestrator.resolve_confirmation(
            session_id="web:ctrl", confirmation_id=pending["confirmation_id"], approve=True
        )
        assert out.reply.startswith("✅"), out.reply

        fleet = tools["get_fleet_models_and_quotas"].func(refresh_usage=False)
        assert fleet["active_agent_models"]["graphics"] == "agy-cli/gemini-4-hydrogen-high"
        assert fleet["agent_thinking_levels"]["graphics"] == "high"
    finally:
        container.db.close()


def test_latency_fixes_role_user_and_background_delegation(tmp_path: Path) -> None:
    from src.core.interfaces import ToolCallRequest
    from src.core.llm_gemini import GoogleGenAIClient

    client = GoogleGenAIClient(api_key="dummy-test-key")
    msg = client.make_tool_results_message(
        [ToolCallRequest(id="c1", name="summarize_expenses", args={})],
        [{"total_eur": 120.0}],
    )
    assert msg.role == "user"

    settings = replace(_make_settings(tmp_path), use_mock_llm=True)
    container = build_app_container(settings)
    try:
        ev = []
        # Test LiveAgentTracker non-blocking background submission
        job_id = container.orchestrator.live_tracker.submit_background(
            session_id="web:bg",
            agent_name="librarian",
            task="Organizar nota en segundo plano",
            runner_fn=lambda jid: {"status": "done", "reply": "Nota guardada y enlazada"},
            on_done=lambda out: ev.append(out),
        )
        import time

        for _ in range(40):
            snap = container.orchestrator.live_tracker.snapshot("web:bg")
            if ev and not snap["running"]:
                break
            time.sleep(0.05)
        assert ev and ev[0]["job_id"] == job_id
        snap = container.orchestrator.live_tracker.snapshot("web:bg")
        assert snap["recent"][0]["status"] == "done"
    finally:
        container.db.close()


def test_orchestrator_does_not_send_turns_to_exhausted_bridge(monkeypatch, tmp_path: Path) -> None:
    from src.core.agy_bridge_client import AgyQuotaGate
    from src.core.interfaces import LLMTurnResult
    from src.core.llm_gemini import GoogleGenAIClient
    from src.core.llm_router import ResilientLLMRouter

    class FakeGemini(GoogleGenAIClient):
        def __init__(self) -> None:
            self.models: list[str] = []

        def generate(self, *, model: str, **kwargs) -> LLMTurnResult:
            self.models.append(model)
            return LLMTurnResult(text="¡Hola! ¿En qué te ayudo?")

    checks = []
    started = threading.Event()
    release = threading.Event()
    workers = []

    def make_worker(**kwargs):
        worker = threading.Thread(**kwargs)
        workers.append(worker)
        return worker

    monkeypatch.setattr("src.core.agy_bridge_client.Thread", make_worker)
    bridge_generations = []

    def exhausted(*args, **kwargs):
        checks.append(True)
        started.set()
        assert release.wait(5), "El turno debe terminar sin esperar a /usage"
        return {"status": "ok", "groups": [{"buckets": [
            {"id": "gemini-weekly", "remaining_pct": 0, "reset_time": "2099-01-01T00:00:00Z"},
        ]}]}

    def unexpected_generation(**kwargs):
        bridge_generations.append(kwargs)
        raise AssertionError("El puente agotado no debe recibir ninguna generación")

    monkeypatch.setattr("src.core.agy_bridge_client.fetch_agy_bridge_usage", exhausted)
    monkeypatch.setattr("src.agents.orchestrator.run_agent_via_agy_bridge", unexpected_generation)

    container = build_app_container(_make_settings(tmp_path))
    try:
        gemini = FakeGemini()
        ian = container.orchestrator
        ian.settings = replace(ian.settings, use_mock_llm=False)
        ian.orchestrator_model = "auto"
        ian.llm_client = ResilientLLMRouter(gemini_client=gemini, agy_quota=AgyQuotaGate("https://bridge.test"))

        for session in ("web:chat-1", "web:chat-2"):
            result = ian.handle_user_message(session, "hola")
            assert "ayudo" in result.reply
            assert started.wait(1)
        release.set()
        workers[0].join(2)
        assert not workers[0].is_alive()
        result = ian.handle_user_message("web:chat-3", "hola")
        assert "ayudo" in result.reply
        assert gemini.models == ["gemini-3.1-flash-lite"] * 3
        assert len(checks) == 1
        assert bridge_generations == []
    finally:
        release.set()
        for worker in workers:
            worker.join(2)
        container.db.close()
