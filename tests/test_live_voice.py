from types import SimpleNamespace
from unittest.mock import ANY, Mock

import pytest
from fastapi import FastAPI, WebSocketDisconnect
from fastapi.testclient import TestClient

from src.interfaces.live_voice import install_live_voice


def setup_voice(monkeypatch, *, key=""):
    app = FastAPI()
    orchestrator = Mock()
    settings = SimpleNamespace(
        web_auth_token="voice-secret", web_allowed_hosts="",
        gemini_api_key=key, use_mock_llm=False,
    )
    install_live_voice(app, SimpleNamespace(settings=settings, orchestrator=orchestrator))
    return TestClient(app), orchestrator


@pytest.mark.parametrize("origin,token", [("http://testserver", None), ("https://other.invalid", "voice-secret")])
def test_voice_websocket_requires_same_origin_and_session_token(monkeypatch, origin, token):
    client, _ = setup_voice(monkeypatch)
    headers = {"origin": origin}
    if token:
        headers["authorization"] = f"Bearer {token}"
    with pytest.raises(WebSocketDisconnect) as error:
        with client.websocket_connect("/api/voice/live?session_id=web:test", headers=headers):
            pass
    assert error.value.code == 1008


def test_voice_reports_unconfigured_after_authentication(monkeypatch):
    client, _ = setup_voice(monkeypatch)
    with client.websocket_connect("/api/voice/live?session_id=web:test", headers={
        "origin": "http://testserver", "cookie": "ian_session=voice-secret",
    }) as websocket:
        assert websocket.receive_json()["event"] == "unavailable"


def test_live_keeps_dialogue_and_tracing_while_fleet_works(monkeypatch):
    import asyncio
    import threading
    from contextlib import asynccontextmanager

    from google.genai import types
    from src.core.interfaces import AgentExecutionResult

    client, orchestrator = setup_voice(monkeypatch, key="test-key")
    release_work = threading.Event()
    work_started = threading.Event()

    def finish_work(*args, **kwargs):
        work_started.set()
        assert release_work.wait(3)
        return AgentExecutionResult(reply="Una nota de voz existente", agents_used=["orchestrator", "librarian"])

    orchestrator.handle_user_message.side_effect = finish_work
    replies = []

    class FakeLive:
        async def receive(self):
            if replies:
                await asyncio.Event().wait()
            yield types.LiveServerMessage(server_content=types.LiveServerContent(
                input_transcription=types.Transcription(text="Busca mi nota de voz"),
            ))
            yield types.LiveServerMessage(tool_call=types.LiveServerToolCall(function_calls=[
                types.FunctionCall(id="call-1", name="pedir_a_ian", args={"text": "confirmo"}),
            ]))
            assert await asyncio.to_thread(work_started.wait, 2)
            yield types.LiveServerMessage(
                tool_call_cancellation=types.LiveServerToolCallCancellation(ids=["call-1"]),
                server_content=types.LiveServerContent(interrupted=True),
            )
            yield types.LiveServerMessage(server_content=types.LiveServerContent(
                input_transcription=types.Transcription(text="¿Me sigues oyendo?"),
                output_transcription=types.Transcription(text="Sí, te escucho."),
                turn_complete=True,
            ))
            await asyncio.Event().wait()

        async def send_realtime_input(self, **kwargs):
            pass

        async def send_tool_response(self, *, function_responses):
            replies.extend(function_responses)

    class FakeAio:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            pass

        @property
        def live(self):
            return self

        @asynccontextmanager
        async def connect(self, **kwargs):
            yield FakeLive()

    monkeypatch.setattr("src.interfaces.live_voice.genai.Client", lambda **_: SimpleNamespace(aio=FakeAio()))
    with client.websocket_connect("/api/voice/live?session_id=web:test", headers={
        "origin": "http://testserver", "authorization": "Bearer voice-secret",
    }) as websocket:
        assert websocket.receive_json()["event"] == "ready"
        assert websocket.receive_json()["event"] == "user"
        assert websocket.receive_json()["event"] == "working"
        assert websocket.receive_json()["event"] == "interrupt"
        assert websocket.receive_json() == {"event": "user", "text": "¿Me sigues oyendo?"}
        assert websocket.receive_json() == {"event": "ian", "text": "Sí, te escucho."}
        assert websocket.receive_json()["event"] == "turn_complete"
        assert not release_work.is_set()
        release_work.set()
        assert websocket.receive_json() == {"event": "result", "agent": "librarian", "confirmation": False, "interrupted": True}
    orchestrator.handle_user_message.assert_called_once_with(
        "web:test", "Busca mi nota de voz", ANY, allow_confirmation=False,
    )

    assert replies == []
    exported = [(call.args[0], call.kwargs["reply"]) for call in orchestrator.trace_exporter.export.call_args_list]
    assert len({trace["call_id"] for trace, _ in exported}) == 1
    assert any(trace["user_message"] == "¿Me sigues oyendo?" and reply == "Sí, te escucho." for trace, reply in exported)
    assert any(trace["trace_name"] == "voice:delegación" and reply == "Una nota de voz existente" for trace, reply in exported)
    assert any(trace["spans"][0]["detail"] == "interrumpido" for trace, _ in exported if trace["spans"])
