"""Tests for ResilientLLMRouter quota tracking, multi-provider fallback, and graceful post-tool recovery."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from src.agents.base import SpecialistAgent
from src.config import Settings
from src.core.database import Database
from src.core.interfaces import LLMTurnResult, ToolCallRequest, ToolSpec
from src.core.llm_gemini import GoogleGenAIClient
from src.core.llm_router import ResilientLLMRouter
from src.factory import build_app_container
from src.interfaces.web_api import create_web_app


def _make_settings(tmp_path: Path, *, max_tool_iterations: int = 24) -> Settings:
    return Settings(
        telegram_bot_token="test-token",
        telegram_allowed_user_id=123456,
        gemini_api_key="fake-gem",
        gemini_model="auto",
        orchestrator_model="auto",
        specialist_model="auto",
        max_output_tokens=512,
        max_history_messages=8,
        max_tool_iterations=max_tool_iterations,
        thinking_budget=0,
        use_mock_google=True,
        use_mock_llm=True,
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
    )


def test_router_preselects_healthy_model_and_skips_cooldown() -> None:
    calls: list[str] = []

    class _FakeGemini(GoogleGenAIClient):
        def __init__(self) -> None:
            self._preferred_embed_model = None
            self._cooldown_until = {}
            self._last_cooldown_error = {}

        def generate(self, *, model: str, **kwargs: Any) -> LLMTurnResult:
            calls.append(model)
            if model in {"gemini-3.1-flash-lite", "gemini-3.1-flash-lite-preview"}:
                raise RuntimeError("429 RESOURCE_EXHAUSTED: limit: 20 perDay on Free Tier")
            if model == "gemini-flash-lite-latest":
                raise RuntimeError("504 DEADLINE_EXCEEDED: Deadline expired before operation could complete.")
            return LLMTurnResult(text=f"OK desde {model}", input_tokens=10, output_tokens=5)

    router = ResilientLLMRouter(gemini_client=_FakeGemini())

    r1 = router.generate(model="auto", system_instruction="test", messages=[router.make_user_message("hola")])
    assert r1.text == "OK desde gemini-3.5-flash-lite"
    assert calls == [
        "gemini-3.1-flash-lite",
        "gemini-3.1-flash-lite-preview",
        "gemini-flash-lite-latest",
        "gemini-3.5-flash-lite",
    ]

    # Second call with "auto" skips both throttled/exhausted models BEFORE making wasted HTTP calls!
    calls.clear()
    assert router.choose_best_model("auto") == "gemini-3.5-flash-lite"
    r2 = router.generate(model="auto", system_instruction="test", messages=[router.make_user_message("hola2")])
    assert r2.text == "OK desde gemini-3.5-flash-lite"
    assert calls == ["gemini-3.5-flash-lite"]
    assert router.is_under_quota_pressure() is True

    snap = router.get_quota_snapshot()
    assert snap["recommended_model"] == "gemini-3.5-flash-lite"
    assert snap["under_pressure"] is True
    by_id = {m["id"]: m for m in snap["models"]}
    assert by_id["gemini-3.1-flash-lite"]["status"] == "daily_exhausted"
    assert by_id["gemini-flash-lite-latest"]["status"] == "overloaded_503"
    assert by_id["gemini-3.5-flash-lite"]["status"] == "healthy"


def test_web_calendar_question_uses_fast_model_for_tools_and_reply(tmp_path: Path) -> None:
    from google.genai import types

    calls: list[str] = []

    class CalendarGemini(GoogleGenAIClient):
        def generate(self, *, model: str, tools=None, **kwargs: Any) -> LLMTurnResult:
            calls.append(model)
            assert model == "gemini-3.1-flash-lite"
            assert any(tool.name == "list_events" for tool in tools)
            if len(calls) == 1:
                return LLMTurnResult(
                    text="", input_tokens=10, output_tokens=5,
                    function_calls=[ToolCallRequest(id="calendar-test", name="list_events", args={})],
                    raw_content=types.Content(role="model", parts=[
                        types.Part.from_function_call(name="list_events", args={}),
                    ]),
                )
            return LLMTurnResult(text="Agenda consultada.", input_tokens=10, output_tokens=5)

    container = build_app_container(_make_settings(tmp_path))
    container.orchestrator.llm_client = ResilientLLMRouter(gemini_client=CalendarGemini(api_key="test-key"))
    try:
        client = TestClient(create_web_app(container, static_dir=tmp_path))
        response = client.post("/api/chat", json={
            "session_id": "web:calendar-test", "message": "¿Qué tengo en la agenda mañana?", "speak": False,
        })
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
        reply = next(event for event in events if event["type"] == "reply")
        assert reply["reply"] == "Agenda consultada."
        assert any(tool["tool"] == "list_events" and tool["status"] == "ok" for tool in reply["tools_executed"])
        assert calls == ["gemini-3.1-flash-lite"] * 2
    finally:
        container.db.close()


def test_router_auto_smart_intelligence_order_and_gemma_token_bump() -> None:
    seen_tokens: dict[str, int] = {}

    class _FakeGemini(GoogleGenAIClient):
        def __init__(self) -> None:
            self._preferred_embed_model = None
            self._cooldown_until = {}
            self._last_cooldown_error = {}

        def generate(self, *, model: str, max_output_tokens: int = 1024, **kwargs: Any) -> LLMTurnResult:
            seen_tokens[model] = max_output_tokens
            if model == "gemma-4-31b-it":
                return LLMTurnResult(text="Gemma ok", input_tokens=10, output_tokens=5)
            # Simulate all faster / smart Gemini models hitting 429 retryDelay > 300s
            raise RuntimeError("429 RESOURCE_EXHAUSTED: 'retryDelay': '49380s'")

    router = ResilientLLMRouter(gemini_client=_FakeGemini())
    smart_first = router.choose_best_model("auto-smart")
    assert smart_first == "gemini-3.8-flash"

    res = router.generate(
        model="auto-smart",
        system_instruction="test",
        messages=[router.make_user_message("hola")],
        max_output_tokens=512,
    )
    assert res.text == "Gemma ok"
    # Gemma 4 receives bumped output budget >= 2048 so hidden thoughts don't starve reply
    assert seen_tokens["gemma-4-31b-it"] >= 2048
    # Models that returned retryDelay=49380s are automatically marked daily_exhausted
    snap = {m["id"]: m for m in router.get_quota_snapshot()["models"]}
    assert snap["gemini-3.8-flash"]["status"] == "daily_exhausted"
    assert snap["gemini-3.8-flash"]["cooldown_remaining_sec"] > 3600


def test_router_falls_back_to_groq_with_tool_calling(monkeypatch: Any) -> None:
    gemini_attempts: list[str] = []

    class _Always429Gemini(GoogleGenAIClient):
        def __init__(self) -> None:
            self._preferred_embed_model = None
            self._cooldown_until = {}
            self._last_cooldown_error = {}

        def generate(self, *, model: str, **kwargs: Any) -> LLMTurnResult:
            gemini_attempts.append(model)
            raise RuntimeError("429 RESOURCE_EXHAUSTED: Free tier quota exceeded perDay")

    captured_urls: list[str] = []

    class _FakeResp:
        def __init__(self, data: dict[str, Any]) -> None:
            self._raw = json.dumps(data).encode("utf-8")
            self.headers = {"x-ratelimit-remaining-requests": "999"}

        def read(self) -> bytes:
            return self._raw

        def __enter__(self) -> "_FakeResp":
            return self

        def __exit__(self, *args: Any) -> bool:
            return False

    def _fake_urlopen(req: Any, timeout: float = 25.0) -> _FakeResp:
        captured_urls.append(req.full_url)
        body = json.loads(req.data.decode("utf-8"))
        # First turn returns a tool call, second returns final text
        if not any(m.get("role") == "tool" for m in body["messages"]):
            return _FakeResp(
                {
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "",
                                "tool_calls": [
                                    {
                                        "id": "call_123",
                                        "type": "function",
                                        "function": {"name": "upsert_note", "arguments": '{"title": "MCPs"}'},
                                    }
                                ],
                            }
                        }
                    ],
                    "usage": {"prompt_tokens": 50, "completion_tokens": 12},
                }
            )
        return _FakeResp(
            {
                "choices": [{"message": {"role": "assistant", "content": "Guardado en Groq gratis."}}],
                "usage": {"prompt_tokens": 60, "completion_tokens": 8},
            }
        )

    monkeypatch.setattr("src.core.llm_openai_compat.urllib.request.urlopen", _fake_urlopen)

    router = ResilientLLMRouter(gemini_client=_Always429Gemini(), groq_api_key="gsk_test_secret_12345")
    tool = ToolSpec(
        name="upsert_note",
        description="Save note",
        parameters={"type": "object", "properties": {"title": {"type": "string"}}},
        func=lambda title="": {"status": "updated", "path": f"Ideas/{title}.md"},
    )
    msgs: list[Any] = [router.make_user_message("Guarda MCPs")]
    res1 = router.generate(model="auto", system_instruction="Sys", messages=msgs, tools=[tool])
    assert len(res1.function_calls) == 1
    assert res1.function_calls[0].name == "upsert_note"

    first_step_attempts = gemini_attempts.copy()
    assert first_step_attempts[0] == "gemini-3.1-flash-lite"
    msgs.append(router.make_model_message(res1.text, res1.raw_content))
    msgs.append(router.make_tool_results_message(res1.function_calls, [{"status": "updated", "path": "Ideas/MCPs.md"}]))
    res2 = router.generate(model="auto", system_instruction="Sys", messages=msgs, tools=[tool])
    assert res2.text == "Guardado en Groq gratis."
    assert router.last_provider_used == "groq"
    assert router.last_model_used == "groq/openai/gpt-oss-20b"
    assert gemini_attempts == first_step_attempts
    assert all("api.groq.com" in u for u in captured_urls)


def test_graceful_tool_recovery_preserves_executed_action_on_429(tmp_path: Path) -> None:
    db = Database(tmp_path / "demo.db")
    try:
        settings = _make_settings(tmp_path)

        class _FailAfterToolLLM:
            def __init__(self) -> None:
                self.turn = 0

            def make_user_message(self, text: str) -> dict[str, Any]:
                return {"role": "user", "text": text}

            def make_model_message(self, text: str, raw_content: Any = None) -> dict[str, Any]:
                return {"role": "model", "text": text}

            def make_tool_results_message(self, calls: list[ToolCallRequest], results: list[dict[str, Any]]) -> dict[str, Any]:
                return {"role": "tool", "results": results}

            def generate(self, **kwargs: Any) -> LLMTurnResult:
                self.turn += 1
                if self.turn == 1:
                    return LLMTurnResult(
                        text="",
                        function_calls=[ToolCallRequest(id="c1", name="upsert_note", args={"title": "MCPs"})],
                    )
                raise RuntimeError("429 RESOURCE_EXHAUSTED: Free tier quota exceeded")

        agent = SpecialistAgent(
            name="librarian",
            description="Librarian",
            system_prompt_builder=lambda: "sys",
            model_name="gemini-flash-lite-latest",
            tools=[
                ToolSpec(
                    name="upsert_note",
                    description="upsert",
                    parameters={"type": "object", "properties": {"title": {"type": "string"}}},
                    func=lambda title="": {"status": "updated", "path": f"Ideas/{title}.md"},
                )
            ],
            llm_client=_FailAfterToolLLM(),
            db=db,
            settings=settings,
        )
        res = agent.run(session_id="s1", turn_id="t1", task="Actualiza MCPs.md")
        assert "sí llegaron a ejecutarse" in res.reply
        assert "Ideas/MCPs.md" in res.reply
        assert len(res.tools_executed) == 1
        assert res.tools_executed[0].status == "updated"
    finally:
        db.close()


def test_quota_endpoint_and_masked_provider_keys(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))
    try:
        app = create_web_app(container, static_dir=tmp_path)
        client = TestClient(app)

        r_q = client.get("/api/quota")
        assert r_q.status_code == 200
        q_json = r_q.json()
        assert "recommended_model" in q_json
        assert "api_quota_summary" in q_json

        r_patch = client.patch(
            "/api/settings",
            json={"groq_api_key": "gsk_super_secret_abcd", "agent_models": {"orchestrator": "gratis"}},
        )
        assert r_patch.status_code == 200
        s_json = r_patch.json()
        assert s_json["groq_configured"] is True
        assert s_json["groq_key_hint"] == "gsk_…abcd"
        assert "gsk_super_secret_abcd" not in json.dumps(s_json)
        assert s_json["agent_models"]["orchestrator"] == "auto"

        r_steps = client.patch("/api/settings", json={"max_tool_iterations": 36})
        assert r_steps.status_code == 200
        assert r_steps.json()["max_tool_iterations"] == 36
    finally:
        container.db.close()


def test_specialist_runs_more_than_six_steps_and_synthesizes_when_budget_hit(tmp_path: Path) -> None:
    db = Database(tmp_path / "demo.db")
    try:
        settings = _make_settings(tmp_path)
        assert settings.max_tool_iterations == 24

        class _MultiStepLLM:
            def __init__(self, steps_before_answer: int) -> None:
                self.steps_before_answer = steps_before_answer
                self.calls = 0
                self.saw_tools_none_on_final = False

            def make_user_message(self, text: str) -> dict[str, Any]:
                return {"role": "user", "text": text}

            def make_model_message(self, text: str, raw_content: Any = None) -> dict[str, Any]:
                return {"role": "model", "text": text}

            def make_tool_results_message(self, calls: list[ToolCallRequest], results: list[dict[str, Any]]) -> dict[str, Any]:
                return {"role": "tool", "results": results}

            def generate(self, **kwargs: Any) -> LLMTurnResult:
                self.calls += 1
                if kwargs.get("tools") is None:
                    self.saw_tools_none_on_final = True
                    return LLMTurnResult(text="Síntesis final con todos los datos recopilados.", input_tokens=20, output_tokens=10)
                if self.calls <= self.steps_before_answer:
                    return LLMTurnResult(
                        text="",
                        function_calls=[ToolCallRequest(id=f"c{self.calls}", name="step_tool", args={"idx": self.calls})],
                    )
                return LLMTurnResult(text=f"Completado en {self.calls - 1} pasos.", input_tokens=10, output_tokens=5)

        llm8 = _MultiStepLLM(steps_before_answer=8)
        agent = SpecialistAgent(
            name="engineer",
            description="Engineer",
            system_prompt_builder=lambda: "sys",
            model_name="gemini-flash-lite-latest",
            tools=[
                ToolSpec(
                    name="step_tool",
                    description="step",
                    parameters={"type": "object", "properties": {"idx": {"type": "integer"}}},
                    func=lambda idx=0: {"status": "ok", "idx": idx},
                )
            ],
            llm_client=llm8,
            db=db,
            settings=settings,
        )
        res8 = agent.run(session_id="s1", turn_id="t_eight", task="Analiza 8 ficheros")
        assert res8.reply == "Completado en 8 pasos."
        assert len(res8.tools_executed) == 8

        # Now cap at 4 steps while model tries 10 -> must synthesize cleanly with tools=None instead of canned cutoff
        db.set_runtime_settings({"max_tool_iterations": 4})
        llm_capped = _MultiStepLLM(steps_before_answer=10)
        agent.llm_client = llm_capped
        res_cap = agent.run(session_id="s1", turn_id="t_cap", task="Tarea muy larga")
        assert llm_capped.saw_tools_none_on_final is True
        assert "Síntesis final" in res_cap.reply
        assert "Alcancé el límite máximo" not in res_cap.reply
    finally:
        db.close()


def test_specialist_prevents_identical_tool_loop(tmp_path: Path) -> None:
    db = Database(tmp_path / "demo.db")
    try:
        settings = _make_settings(tmp_path)
        db.set_runtime_settings({"max_tool_iterations": 8})
        exec_count = {"n": 0}

        def _read_same(path: str = "x") -> dict[str, Any]:
            exec_count["n"] += 1
            return {"status": "ok", "path": path}

        class _RepeatSameCallLLM:
            def __init__(self) -> None:
                self.turns = 0

            def make_user_message(self, text: str) -> dict[str, Any]:
                return {"role": "user", "text": text}

            def make_model_message(self, text: str, raw_content: Any = None) -> dict[str, Any]:
                return {"role": "model", "text": text}

            def make_tool_results_message(self, calls: list[ToolCallRequest], results: list[dict[str, Any]]) -> dict[str, Any]:
                return {"role": "tool", "results": results}

            def generate(self, **kwargs: Any) -> LLMTurnResult:
                self.turns += 1
                if self.turns <= 3:
                    return LLMTurnResult(
                        text="",
                        function_calls=[ToolCallRequest(id=f"r{self.turns}", name="read_same", args={"path": "a.md"})],
                    )
                return LLMTurnResult(text="Ya entendí, cierro sin repetir.")

        agent = SpecialistAgent(
            name="librarian",
            description="Lib",
            system_prompt_builder=lambda: "sys",
            model_name="gemini-flash-lite-latest",
            tools=[
                ToolSpec(
                    name="read_same",
                    description="read",
                    parameters={"type": "object", "properties": {"path": {"type": "string"}}},
                    func=_read_same,
                )
            ],
            llm_client=_RepeatSameCallLLM(),
            db=db,
            settings=settings,
        )
        res = agent.run(session_id="s1", turn_id="t_loop", task="Lee a.md")
        assert res.reply == "Ya entendí, cierro sin repetir."
        # 2nd identical read is served from the per-run cache; the 3rd is blocked as a loop.
        assert exec_count["n"] == 1
        assert res.tools_executed[1].status == "ok"
        assert res.tools_executed[2].status == "loop_prevented"
    finally:
        db.close()


def test_router_escalates_503_cooldown_and_resets_on_success() -> None:
    class _FakeGemini(GoogleGenAIClient):
        def __init__(self) -> None:
            self._preferred_embed_model = None
            self._cooldown_until = {}
            self._last_cooldown_error = {}

    router = ResilientLLMRouter(gemini_client=_FakeGemini())
    _, cd1 = router._record_failure("gemma-4-31b-it", RuntimeError("503 UNAVAILABLE"))
    _, cd2 = router._record_failure("gemma-4-31b-it", RuntimeError("504 DEADLINE_EXCEEDED"))
    _, cd3 = router._record_failure("gemma-4-31b-it", RuntimeError("503 UNAVAILABLE"))
    _, cd4 = router._record_failure("gemma-4-31b-it", RuntimeError("503 UNAVAILABLE"))
    assert (cd1, cd2, cd3, cd4) == (20.0, 40.0, 80.0, 120.0)

    router._record_success("gemma-4-31b-it", "google", 500)
    _, cd_after = router._record_failure("gemma-4-31b-it", RuntimeError("503 UNAVAILABLE"))
    assert cd_after == 20.0


def test_media_calls_never_send_router_mode_as_gemini_model() -> None:
    """GEMINI_MODEL=auto must not reach the Gemini API as model 'auto' (404 on web voice notes)."""

    class _MediaGemini(GoogleGenAIClient):
        def __init__(self) -> None:
            self._preferred_embed_model = None
            self._cooldown_until = {}
            self._last_cooldown_error = {}
            self.models: list[str] = []

        def transcribe_audio(self, *, audio_bytes: bytes, mime_type: str, model: str) -> str:
            self.models.append(model)
            return "hola"

        def analyze_image(self, *, image_bytes: bytes, mime_type: str, prompt: str, model: str) -> str:
            self.models.append(model)
            return "foto"

    gem = _MediaGemini()
    router = ResilientLLMRouter(gemini_client=gem)
    for mode in ("auto", "AUTO-SMART", "", "groq/openai/gpt-oss-120b"):
        assert router.transcribe_audio(audio_bytes=b"x", mime_type="audio/webm", model=mode) == "hola"
        router.analyze_image(image_bytes=b"x", model=mode)
    assert all(m.startswith("gemini") for m in gem.models), gem.models
    router.transcribe_audio(audio_bytes=b"x", model="gemini-3.5-flash")
    assert gem.models[-1] == "gemini-3.5-flash"


def test_turn_selection_skips_subscription_group_until_provider_reset(monkeypatch: Any) -> None:
    from datetime import datetime, timezone

    from src.core.agy_bridge_client import AgyQuotaGate

    now = [1_800_000_000.0]
    checks = []
    scheduled = []

    class DeferredThread:
        def __init__(self, *, target, **kwargs):
            self.target = target

        def start(self):
            scheduled.append(self.target)

    monkeypatch.setattr("src.core.agy_bridge_client.Thread", DeferredThread)
    remaining = [0]
    reset = datetime.fromtimestamp(now[0] + 900, tz=timezone.utc).isoformat()

    def usage(*args: Any, **kwargs: Any) -> dict[str, Any]:
        checks.append(True)
        return {"status": "ok", "groups": [{"buckets": [
            {"id": "gemini-weekly", "remaining_pct": remaining[0], "reset_time": reset},
            {"id": "gemini-5h", "remaining_pct": 0, "disabled": True},
            {"id": "3p-weekly", "remaining_pct": 10},
        ]}]}

    monkeypatch.setattr("src.core.agy_bridge_client.time.time", lambda: now[0])
    monkeypatch.setattr("src.core.agy_bridge_client.fetch_agy_bridge_usage", usage)
    router = ResilientLLMRouter(gemini_client=None, agy_quota=AgyQuotaGate("https://bridge.test"))

    assert router.choose_turn_model("auto", workload="chat") == "auto"
    assert router.choose_turn_model("auto-smart", workload="chat") == "auto-smart"
    assert len(scheduled) == 1 and not checks
    scheduled.pop()()
    assert router.choose_turn_model("auto", workload="tools") == "auto"
    assert router.choose_turn_model("auto-smart", workload="tools") == "auto-smart"
    assert router.choose_turn_model("agy-cli/claude-sonnet-5-5-low", workload="tools") == "agy-cli/claude-sonnet-5-5-low"
    assert len(checks) == 1

    now[0] += 901
    remaining[0] = 100
    assert router.choose_turn_model("auto", workload="chat") == "auto"
    assert len(scheduled) == 1
    scheduled.pop()()
    assert router.choose_turn_model("auto", workload="chat") == "agy-cli/gemini-4-hydrogen-low"
    assert router.choose_turn_model("auto-smart", workload="chat") == "agy-cli/gemini-4-neon-medium"
    assert len(checks) == 2

    router.record_agy_failure("agy-cli/gemini-4-hydrogen-low", TimeoutError())
    assert router.choose_turn_model("auto", workload="chat") == "auto"
    assert router.choose_turn_model("auto-smart", workload="chat") == "auto-smart"
    assert len(checks) == 2


def test_paid_fallback_requires_explicit_mode() -> None:
    router = ResilientLLMRouter(gemini_client=None, openrouter_api_key="test-key")
    paid = "openrouter/google/gemini-2.5-flash-lite"
    assert paid not in router._budget_aware_candidates("auto")
    assert paid not in router._budget_aware_candidates("auto-smart")
    assert paid in router._budget_aware_candidates("auto-cheap")
    router.budget_exceeded_fn = lambda: True
    assert paid not in router._budget_aware_candidates("auto-cheap")


def test_groq_skips_model_when_last_success_consumed_quota(monkeypatch: Any) -> None:
    time_now = [1000.0]
    monkeypatch.setattr("src.core.llm_router.time.monotonic", lambda: time_now[0])
    router = ResilientLLMRouter(gemini_client=None, groq_api_key="test-key")
    primary = "groq/openai/gpt-oss-20b"
    router._record_success(primary, "groq", 10, {
        "x-ratelimit-remaining-requests": "0",
        "x-ratelimit-reset-requests": "1h2m3s",
    })
    assert router.choose_best_model("auto") == "groq/openai/gpt-oss-120b"
    time_now[0] += 3724
    assert router.choose_best_model("auto") == primary


def test_foreign_tool_history_keeps_results_and_supplies_gemini_compatibility_signature():
    from google.genai import types
    from src.core.llm_router import _ensure_portable_to_gemini_messages

    native = types.Content(role="model", parts=[
        types.Part(function_call=types.FunctionCall(name="native", args={}), thought_signature=b"native-signature"),
    ])
    history = _ensure_portable_to_gemini_messages([
        native,
        {"role": "assistant", "tool_calls": [
            {"function": {"name": "lookup", "arguments": "{}"}},
            {"function": {"name": "catalogue", "arguments": "{}"}},
        ]},
        {"_tool_result": {"name": "lookup", "result": {"found": True}}},
        {"_tool_result": {"name": "catalogue", "result": {"count": 2}}},
    ])
    assert history[0] is native
    assert history[0].parts[0].thought_signature == b"native-signature"
    assert history[1].parts[0].thought_signature == b"skip_thought_signature_validator"
    assert history[1].parts[1].thought_signature is None
    assert history[2].parts[0].function_response.response == {"found": True}
    assert history[3].parts[0].function_response.response == {"count": 2}


def test_gemini_retries_unsigned_native_tool_history_without_running_tools():
    from google.genai import types

    class FakeGemini(GoogleGenAIClient):
        models: list[str] = []

        def __init__(self) -> None:
            pass

        def generate(self, *, model: str, messages: list[Any], **kwargs: Any) -> LLMTurnResult:
            self.models.append(model)
            if not messages[0].parts[0].thought_signature:
                raise RuntimeError("400 INVALID_ARGUMENT: Function call is missing a thought_signature")
            assert messages[1].parts[0].function_response.response == {"color": "azul"}
            return LLMTurnResult(text="azul")

    client = FakeGemini()
    router = ResilientLLMRouter(gemini_client=client)
    native = types.Content(role="model", parts=[types.Part.from_function_call(name="lookup", args={})])
    result = router.generate(model="gemini-3.1-flash-lite", system_instruction="Resume", messages=[
        native, {"_tool_result": {"name": "lookup", "result": {"color": "azul"}}},
    ])
    assert result.text == "azul"
    assert client.models == ["gemini-3.1-flash-lite"] * 2
    assert native.parts[0].thought_signature is None


def test_recovery_does_not_claim_quota_or_success_after_only_loading_tools():
    from src.agents.base import format_graceful_tool_recovery
    from src.core.interfaces import ToolExecutionRecord

    error = RuntimeError("400 INVALID_ARGUMENT: Function call is missing a thought_signature")
    setup = ToolExecutionRecord("orchestrator", "cargar_herramientas", {}, '{"reglas":"internas', "ok")
    reply = format_graceful_tool_recovery([setup], error)
    assert "No pude completar" in reply
    assert all(text not in reply for text in ("cuota", "cargar_herramientas", "reglas", "thought_signature"))
