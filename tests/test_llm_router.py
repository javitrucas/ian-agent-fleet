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


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        telegram_bot_token="test-token",
        telegram_allowed_user_id=123456,
        gemini_api_key="fake-gem",
        gemini_model="auto",
        orchestrator_model="auto",
        specialist_model="auto",
        max_output_tokens=512,
        max_history_messages=8,
        max_tool_iterations=4,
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
            if model == "gemini-flash-lite-latest":
                raise RuntimeError("429 RESOURCE_EXHAUSTED: limit: 20 perDay on Free Tier")
            if model == "gemini-3.5-flash-lite":
                raise RuntimeError("503 UNAVAILABLE")
            return LLMTurnResult(text=f"OK desde {model}", input_tokens=10, output_tokens=5)

    router = ResilientLLMRouter(gemini_client=_FakeGemini())

    r1 = router.generate(model="auto", system_instruction="test", messages=[router.make_user_message("hola")])
    assert r1.text == "OK desde gemma-4-31b-it"
    assert calls == ["gemini-flash-lite-latest", "gemini-3.5-flash-lite", "gemma-4-31b-it"]

    # Second call with "auto" skips both throttled/exhausted models BEFORE making wasted HTTP calls!
    calls.clear()
    assert router.choose_best_model("auto") == "gemma-4-31b-it"
    r2 = router.generate(model="auto", system_instruction="test", messages=[router.make_user_message("hola2")])
    assert r2.text == "OK desde gemma-4-31b-it"
    assert calls == ["gemma-4-31b-it"]
    assert router.is_under_quota_pressure() is True

    snap = router.get_quota_snapshot()
    assert snap["recommended_model"] == "gemma-4-31b-it"
    assert snap["under_pressure"] is True
    by_id = {m["id"]: m for m in snap["models"]}
    assert by_id["gemini-flash-lite-latest"]["status"] == "daily_exhausted"
    assert by_id["gemini-3.5-flash-lite"]["status"] == "overloaded_503"
    assert by_id["gemma-4-31b-it"]["status"] == "healthy"


def test_router_falls_back_to_groq_with_tool_calling(monkeypatch: Any) -> None:
    class _Always429Gemini(GoogleGenAIClient):
        def __init__(self) -> None:
            self._preferred_embed_model = None
            self._cooldown_until = {}
            self._last_cooldown_error = {}

        def generate(self, *, model: str, **kwargs: Any) -> LLMTurnResult:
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

    msgs.append(router.make_model_message(res1.text, res1.raw_content))
    msgs.append(router.make_tool_results_message(res1.function_calls, [{"status": "updated", "path": "Ideas/MCPs.md"}]))
    res2 = router.generate(model="auto", system_instruction="Sys", messages=msgs, tools=[tool])
    assert res2.text == "Guardado en Groq gratis."
    assert router.last_provider_used == "groq"
    assert router.last_model_used == "groq/llama-3.3-70b-versatile"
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
    finally:
        container.db.close()
