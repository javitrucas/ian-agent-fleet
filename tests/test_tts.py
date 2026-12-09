"""Tests for TTS speech sanitization, EdgeTTSProvider conversion fallback, and /voz command."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from src.config import Settings
from src.core.tts import EdgeTTSProvider, MockTTSProvider, sanitize_for_speech
from src.factory import build_app_container
from src.interfaces.telegram_bot import TelegramBotAdapter


def test_sanitize_for_speech_removes_markdown_and_code_blocks() -> None:
    raw = (
        "### Resumen\n"
        "**Gastos totales:** `150.00 €` en [Control de Gastos](https://example.com).\n"
        "```json\n{\"secret\": 123}\n```\n"
        "• Alquiler: 100 €\n• Ocio: 50 €"
    )
    clean = sanitize_for_speech(raw, max_chars=500)
    assert "**" not in clean
    assert "```" not in clean
    assert "https://" not in clean
    assert "Control de Gastos" in clean
    assert "tienes los detalles técnicos en el mensaje" in clean


def test_sanitize_for_speech_truncates_gracefully() -> None:
    long_text = "Primera frase completa. " + ("palabra " * 120)
    clean = sanitize_for_speech(long_text, max_chars=120)
    assert len(clean) <= 170
    assert clean.endswith("Tienes el detalle completo en el texto.")


def test_edge_tts_provider_ogg_and_mp3_fallback(monkeypatch) -> None:
    class _FakeCommunicate:
        def __init__(self, text, voice):
            self.text = text
            self.voice = voice

        async def stream(self):
            yield {"type": "audio", "data": b"ID3-fake-mp3"}

    monkeypatch.setattr("src.core.tts.edge_tts.Communicate", _FakeCommunicate)

    # Without ffmpeg -> falls back cleanly to MP3
    monkeypatch.setattr("src.core.tts._convert_mp3_to_ogg_opus", lambda _b: None)
    provider = EdgeTTSProvider(voice="es-ES-AlvaroNeural")
    res_mp3 = provider.synthesize("**Hola** mundo")
    assert res_mp3.is_voice_note is False
    assert res_mp3.mime_type == "audio/mpeg"
    assert res_mp3.audio_bytes == b"ID3-fake-mp3"

    # With ffmpeg -> returns OGG/Opus voice note
    monkeypatch.setattr("src.core.tts._convert_mp3_to_ogg_opus", lambda _b: b"OggS-opus")
    res_ogg = provider.synthesize("**Hola** mundo")
    assert res_ogg.is_voice_note is True
    assert res_ogg.mime_type == "audio/ogg"
    assert res_ogg.audio_bytes == b"OggS-opus"


def test_telegram_voz_command_and_auto_voice_reply(tmp_path: Path) -> None:
    settings = Settings(
        telegram_bot_token="test-token",
        telegram_allowed_user_id=555,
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
    container = build_app_container(settings)
    adapter = TelegramBotAdapter(
        settings=settings,
        orchestrator=container.orchestrator,
        db=container.db,
        tts_provider=MockTTSProvider(),
    )

    async def _run() -> None:
        fake_file = SimpleNamespace(download_as_bytearray=AsyncMock(return_value=bytearray(b"OggS-voice-in")))
        context = SimpleNamespace(
            args=["on"],
            bot=SimpleNamespace(
                send_chat_action=AsyncMock(),
                get_file=AsyncMock(return_value=fake_file),
            ),
        )
        msg = SimpleNamespace(
            text="Hola",
            caption=None,
            voice=SimpleNamespace(file_id="v1", file_size=500, mime_type="audio/ogg"),
            audio=None,
            reply_text=AsyncMock(),
            reply_voice=AsyncMock(),
            reply_audio=AsyncMock(),
        )
        update = SimpleNamespace(
            effective_user=SimpleNamespace(id=555),
            effective_chat=SimpleNamespace(id=555),
            effective_message=msg,
            message=msg,
        )

        # In auto mode: voice input -> voice reply
        await adapter.handle_voice_or_audio(update, context)
        msg.reply_text.assert_awaited()
        msg.reply_voice.assert_awaited_once()

        # In auto mode: text input -> NO voice reply
        msg.reply_voice.reset_mock()
        await adapter.handle_message(update, context)
        msg.reply_voice.assert_not_called()

        # /voz on -> text input ALSO sends voice reply
        await adapter.cmd_voz(update, context)
        await adapter.handle_message(update, context)
        msg.reply_voice.assert_awaited_once()

    try:
        asyncio.run(_run())
    finally:
        container.db.close()


def test_sanitize_for_speech_normalizes_currency_percent_and_tables() -> None:
    raw = (
        "| Categoría | Importe | Peso |\n"
        "|---|---|---|\n"
        "| Supermercado | 142,50 € | 38% |\n"
        "Resumen — todo bajo control · sin picos."
    )
    spoken = sanitize_for_speech(raw, max_chars=400)
    assert "|" not in spoken
    assert "---" not in spoken
    assert "€" not in spoken
    assert "142,50 euros" in spoken
    assert "38 por ciento" in spoken
    assert "Resumen, todo bajo control, sin picos." in spoken
