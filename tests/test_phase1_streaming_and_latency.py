"""Tests for Phase 1: SSE streaming, Fast-Path Router, Parallel Fan-Out, Lazy Tool Binding, Context Snapshot & Waterfall Traces."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from src.config import Settings
from src.core.context_snapshot import ContextSnapshotService
from src.core.fast_router import FastPathRouter
from src.core.interfaces import LLMTurnResult, ToolCallRequest, ToolSpec
from src.core.parallel import run_parallel_sync
from src.core.tracing import TurnTracer
from src.factory import build_app_container
from src.interfaces.web_api import create_web_app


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
        max_tool_iterations=8,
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


def test_fast_path_router_classifies_direct_single_and_multi() -> None:
    router = FastPathRouter()

    d1 = router.classify("Hola Ian, buenos días!")
    assert d1.route_kind == "direct_chat"
    assert d1.target_agent == "orchestrator"

    d2 = router.classify("¿Cuánto llevo gastado este mes en comida?")
    assert d2.route_kind == "single_agent"
    assert d2.target_agent == "finance"

    d3 = router.classify("¿Qué eventos tengo en el calendario mañana?")
    assert d3.route_kind == "single_agent"
    assert d3.target_agent == "calendar"

    d4 = router.classify("Hazme una gráfica de mis gastos del mes")
    assert d4.route_kind == "multi_agent"
    assert d4.target_agent == "orchestrator"

    d5 = router.classify("Cambia el modelo de Claudia a auto")
    assert d5.route_kind == "multi_agent"
    assert d5.target_agent == "orchestrator"


def test_parallel_fan_out_runs_concurrently_and_isolates_errors() -> None:
    def _slow(val: int) -> int:
        time.sleep(0.4)
        return val * 2

    def _boom() -> int:
        raise ValueError("boom")

    t0 = time.perf_counter()
    results = run_parallel_sync([lambda: _slow(1), lambda: _slow(2), _boom, lambda: _slow(3)])
    elapsed = time.perf_counter() - t0

    # Sequential would take >= 1.2 s; a generous bound keeps slow CI runners from flaking.
    assert elapsed < 0.9
    assert results[0] == 2
    assert results[1] == 4
    assert isinstance(results[2], ValueError)
    assert results[3] == 6


def test_lazy_tool_binding_caps_orchestrator_declarations(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))
    try:
        tools_ordinary = container.orchestrator._build_delegation_tools(
            session_id="web:test",
            turn_id="t1",
            collected_agents=[],
            collected_tools=[],
            collected_confirmations=[],
            token_acc={"in": 0, "out": 0},
            lazy=True,
            query_text="Resume mis gastos y crea una gráfica comparativa",
            toolkit_ids=["finanzas"],
        )
        # Only the preloaded package + the team + cargar_herramientas: small enough for flash-lite.
        assert len(tools_ordinary) <= 15
        names = {t.name for t in tools_ordinary}
        assert "summarize_expenses" in names and "cargar_herramientas" in names
        assert "delegate_to_graphics" in names
        assert "list_events" not in names
        assert "web_search" not in names
        assert "set_agent_model" not in names

        tools_full = container.orchestrator._build_delegation_tools(
            session_id="web:test",
            turn_id="t2",
            collected_agents=[],
            collected_tools=[],
            collected_confirmations=[],
            token_acc={"in": 0, "out": 0},
            lazy=False,
        )
        assert {t.name for t in tools_full} - names  # the full set adds fleet controls the lazy set omits
        assert "set_agent_model" in {t.name for t in tools_full}
    finally:
        container.db.close()


def test_context_snapshot_compact_and_disk_cached(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))
    try:
        snap_svc = container.context_snapshot
        assert snap_svc is not None
        snap = snap_svc.refresh(force=True)
        block = snap["prompt_block"]
        assert "Clima" in block
        assert "Finanzas" in block
        assert len(block) <= 760
        assert (tmp_path / "data" / "context_snapshot.json").exists()

        # Reloading from disk cache recovers the prompt block immediately
        reloaded = ContextSnapshotService(cache_path=tmp_path / "data" / "context_snapshot.json")
        assert reloaded.get_prompt_block()
    finally:
        container.db.close()


def test_direct_chat_single_llm_call_and_streaming_sse_and_waterfall(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))
    call_counter = {"count": 0}
    orig_generate = container.orchestrator.llm_client.generate

    def _counting_generate(**kwargs: Any) -> LLMTurnResult:
        call_counter["count"] += 1
        return orig_generate(**kwargs)

    container.orchestrator.llm_client.generate = _counting_generate  # type: ignore[method-assign]

    try:
        app = create_web_app(container, static_dir=tmp_path / "dist")
        client = TestClient(app)

        # 1. Direct chat -> 1 single LLM call + progressive tokens + trace + done
        with client.stream(
            "POST",
            "/api/chat/stream",
            json={"message": "Hola Ian, ¿qué tal?", "session_id": "web:stream", "speak": False},
        ) as resp:
            assert resp.status_code == 200
            events = [json.loads(line[6:]) for line in resp.iter_lines() if line.startswith("data: ")]

        assert call_counter["count"] == 1
        types_seen = [e["type"] for e in events]
        assert "status" in types_seen
        assert "token" in types_seen
        assert "trace" in types_seen
        assert types_seen[-1] == "done"
        trace_ev = next(e for e in events if e["type"] == "trace")
        assert trace_ev["metrics"]["route"] == "direct_chat"
        assert trace_ev["metrics"]["llm_calls"] == 1
        assert len(trace_ev["metrics"]["spans"]) >= 2

        # 2. Single-agent fast-path -> tool_start + tool_end + tokens + trace persisted in SQLite
        with client.stream(
            "POST",
            "/api/chat/stream",
            json={"message": "Resume mis gastos del mes", "session_id": "web:stream", "speak": False},
        ) as resp2:
            assert resp2.status_code == 200
            events2 = [json.loads(line[6:]) for line in resp2.iter_lines() if line.startswith("data: ")]

        types2 = [e["type"] for e in events2]
        assert "tool_start" in types2
        assert "tool_end" in types2
        assert "token" in types2
        assert "trace" in types2
        assert types2[-1] == "done"

        r_traces = client.get("/api/traces", params={"session_id": "web:stream", "limit": 10})
        assert r_traces.status_code == 200
        traces_json = r_traces.json()
        assert traces_json["count"] >= 2
        assert traces_json["traces"][0]["route"] == "single_agent"
        assert traces_json["traces"][0]["spans"]

        r_overview = client.get("/api/backend/overview")
        assert r_overview.status_code == 200
        assert len(r_overview.json()["recent_traces"]) >= 2
        assert r_overview.json()["context_snapshot"]["prompt_block"]
    finally:
        container.db.close()


def test_specialist_parallel_multi_tool_execution(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))
    try:
        from src.agents.base import SpecialistAgent

        def _t1() -> dict[str, Any]:
            time.sleep(0.12)
            return {"status": "ok", "v": 1}

        def _t2() -> dict[str, Any]:
            time.sleep(0.12)
            return {"status": "ok", "v": 2}

        class _MultiToolLLM:
            def __init__(self) -> None:
                self.step = 0

            def make_user_message(self, text: str) -> dict[str, Any]:
                return {"role": "user", "text": text}

            def make_model_message(self, text: str, raw_content: Any = None) -> dict[str, Any]:
                return {"role": "model", "text": text}

            def make_tool_results_message(self, calls: list[ToolCallRequest], results: list[dict[str, Any]]) -> dict[str, Any]:
                return {"role": "tool", "results": results}

            def generate(self, **kwargs: Any) -> LLMTurnResult:
                self.step += 1
                if self.step == 1:
                    return LLMTurnResult(
                        text="",
                        function_calls=[
                            ToolCallRequest(id="c1", name="t1", args={}),
                            ToolCallRequest(id="c2", name="t2", args={}),
                        ],
                    )
                on_tok = kwargs.get("on_token")
                if callable(on_tok):
                    on_tok("Listo ")
                    on_tok("en paralelo.")
                return LLMTurnResult(text="Listo en paralelo.")

            def transcribe_audio(self, **kwargs: Any) -> str:
                return ""

        sp = SpecialistAgent(
            name="calendar",
            description="test",
            system_prompt_builder=lambda: "sys",
            model_name="gemini-3.1-flash-lite",
            tools=[
                ToolSpec(name="t1", description="t1", parameters={"type": "object", "properties": {}}, func=_t1),
                ToolSpec(name="t2", description="t2", parameters={"type": "object", "properties": {}}, func=_t2),
            ],
            llm_client=_MultiToolLLM(),
            db=container.db,
            settings=container.settings,
        )
        tracer = TurnTracer(turn_id="t_par", session_id="s1", user_message="test")
        ev_list: list[dict[str, Any]] = []
        t0 = time.perf_counter()
        res = sp.run(session_id="s1", turn_id="t_par", task="go", on_event=ev_list.append, tracer=tracer, stream_tokens=True)
        dur = time.perf_counter() - t0

        assert dur < 0.23  # Both 0.12s tools ran concurrently
        assert res.reply == "Listo en paralelo."
        assert any(e["type"] == "token" for e in ev_list)
        assert sum(1 for e in ev_list if e["type"] == "tool_end") == 2
    finally:
        container.db.close()


def test_fast_router_sends_route_and_travel_time_questions_to_calendar() -> None:
    from src.core.fast_router import FastPathRouter

    router = FastPathRouter()
    for text in (
        "¿Cuánto se tarda andando de Puerta del Sol al Museo del Prado?",
        "¿Cómo llego en coche a Toledo?",
        "Dame las rutas en bici hasta el Retiro",
        "¿Dónde está la cafetería más cercana a la oficina?",
    ):
        decision = router.classify_deterministic(text)
        assert decision is not None and decision.target_agent == "calendar", (text, decision)
