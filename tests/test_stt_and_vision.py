"""Speech-to-text resilience, graceful STT failures and the descriptive vision prompt."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from src.core.llm_gemini import AUDIO_CAPABLE_MODELS, GoogleGenAIClient, build_vision_prompt
from src.core.stt import STT_FAILURE_REPLY, TranscriptionError, report_stt_failure
from src.factory import build_app_container
from src.interfaces.web_api import create_web_app
from tests.test_telegram_handlers import _build_adapter
from tests.test_web_api import _make_settings


class _Models:
    def __init__(self, behaviour):
        self.behaviour = behaviour
        self.calls: list[tuple[str, object]] = []
        self.contents: list[object] = []

    def generate_content(self, *, model, contents, config):
        self.calls.append((model, config))
        self.contents.append(contents)
        outcome = self.behaviour(model)
        if isinstance(outcome, BaseException):
            raise outcome
        return SimpleNamespace(text=outcome)


def _client_with(behaviour) -> tuple[GoogleGenAIClient, _Models]:
    client = GoogleGenAIClient.__new__(GoogleGenAIClient)
    models = _Models(behaviour)
    client._client = SimpleNamespace(models=models)
    client._cooldown_until = {}
    client._last_cooldown_error = {}
    client._preferred_embed_model = None
    return client, models


def test_transcribe_audio_never_uses_gemma_and_has_long_timeout() -> None:
    def behaviour(model):
        return TimeoutError("The read operation timed out")

    client, models = _client_with(behaviour)
    with pytest.raises(TranscriptionError):
        client.transcribe_audio(audio_bytes=b"ogg", model="gemini-3.1-flash-lite")
    tried = [m for m, _ in models.calls]
    assert tried[0] == "gemini-3.1-flash-lite"
    assert not any(m.startswith("gemma") for m in tried)
    assert set(tried) <= set(AUDIO_CAPABLE_MODELS) | {"gemini-3.1-flash-lite"}
    assert all(cfg.http_options.timeout >= 60_000 for _, cfg in models.calls)


def test_transcribe_audio_skips_models_without_audio_modality() -> None:
    def behaviour(model):
        if model == "gemini-flash-lite-latest":
            return RuntimeError("400 INVALID_ARGUMENT. Audio input modality is not enabled for this model")
        return "hola Ian"

    client, models = _client_with(behaviour)
    assert client.transcribe_audio(audio_bytes=b"ogg", model="gemini-flash-lite-latest") == "hola Ian"
    assert [m for m, _ in models.calls][:2] == ["gemini-flash-lite-latest", "gemini-3.5-flash-lite"]


def test_vision_prompt_is_descriptive_and_caption_is_only_context() -> None:
    prompt = build_vision_prompt("añade esta foto a la nota de la receta")
    assert "PROHIBIDO" in prompt
    assert "no lo respondas" in prompt
    assert "añade esta foto" in prompt

    client, models = _client_with(lambda _m: "Un cuenco de ramen con huevo.")
    assert client.analyze_image(image_bytes=b"jpg", prompt="añade esta foto a la nota") == "Un cuenco de ramen con huevo."
    sent_prompt = models.contents[0][0].parts[0].text
    assert sent_prompt.startswith("Eres un módulo de visión")
    assert "«añade esta foto a la nota»" in sent_prompt


def test_report_stt_failure_exports_error_trace() -> None:
    seen = {}

    class _Exp:
        def export_error(self, **kw):
            seen.update(kw)

    report_stt_failure(_Exp(), session_id="telegram:1", error=TranscriptionError("boom"), duration_ms=12)
    assert seen["name"] == "stt · fallo"
    assert seen["session_id"] == "telegram:1"
    assert "boom" in seen["error"]
    report_stt_failure(None, session_id="x", error=RuntimeError("ignored"))  # no exporter: no crash


def test_web_audio_stt_failure_returns_friendly_reply(tmp_path: Path, monkeypatch) -> None:
    container = build_app_container(_make_settings(tmp_path))
    try:
        exported = []
        container.orchestrator.trace_exporter = SimpleNamespace(export_error=lambda **kw: exported.append(kw))

        def _fail(**_kw):
            raise TranscriptionError("timeout")

        monkeypatch.setattr(container.orchestrator.llm_client, "transcribe_audio", _fail)
        client = TestClient(create_web_app(container, static_dir=tmp_path))
        r = client.post(
            "/api/chat/audio",
            files={"audio": ("call_turn.wav", b"RIFF\x24\x00\x00\x00WAVEfmt ", "audio/wav")},
            data={"session_id": "web:wavfail"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["stt_status"] == "stt_error"
        assert STT_FAILURE_REPLY in body["reply"]
        assert exported and exported[0]["name"] == "stt · fallo"
    finally:
        container.db.close()


def test_telegram_voice_stt_failure_replies_friendly(tmp_path: Path, monkeypatch) -> None:
    container, adapter = _build_adapter(tmp_path)

    def _fail(**_kw):
        raise TranscriptionError("timeout")

    monkeypatch.setattr(container.orchestrator.llm_client, "transcribe_audio", _fail)

    async def _run() -> None:
        fake_file = SimpleNamespace(download_as_bytearray=AsyncMock(return_value=bytearray(b"OggS")))
        context = SimpleNamespace(bot=SimpleNamespace(send_chat_action=AsyncMock(), get_file=AsyncMock(return_value=fake_file)))
        voice_msg = SimpleNamespace(
            text=None,
            caption=None,
            voice=SimpleNamespace(file_id="v1", file_size=1024, mime_type="audio/ogg"),
            audio=None,
            reply_text=AsyncMock(),
        )
        update = SimpleNamespace(
            effective_user=SimpleNamespace(id=555),
            effective_chat=SimpleNamespace(id=555),
            effective_message=voice_msg,
            message=voice_msg,
        )
        await adapter.handle_voice_or_audio(update, context)
        reply = voice_msg.reply_text.call_args[0][0]
        assert STT_FAILURE_REPLY in reply

    try:
        asyncio.run(_run())
    finally:
        container.db.close()
