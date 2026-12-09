"""Async tests for TelegramBotAdapter commands, messages, and inline confirmations."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from src.config import Settings
from src.factory import build_app_container
from src.interfaces.telegram_bot import TelegramBotAdapter


def _build_adapter(tmp_path: Path):
    settings = Settings(
        telegram_bot_token="test-token",
        telegram_allowed_user_id=555,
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
    adapter = TelegramBotAdapter(settings=settings, orchestrator=container.orchestrator, db=container.db)
    return container, adapter


def test_telegram_handlers_flow_and_unauthorized_block(tmp_path: Path) -> None:
    container, adapter = _build_adapter(tmp_path)

    async def _run() -> None:
        context = SimpleNamespace(bot=SimpleNamespace(send_chat_action=AsyncMock()))

        # Unauthorized user is silently ignored
        bad_msg = SimpleNamespace(text="Hola", reply_text=AsyncMock())
        bad_update = SimpleNamespace(
            effective_user=SimpleNamespace(id=999),
            effective_chat=SimpleNamespace(id=999),
            effective_message=bad_msg,
            message=bad_msg,
        )
        await adapter.handle_message(bad_update, context)
        bad_msg.reply_text.assert_not_called()

        # Authorized user: /start, message requiring calendar confirmation, inline button confirm, /status, /clear
        ok_msg = SimpleNamespace(text="Elimina el evento del calendario", reply_text=AsyncMock())
        ok_update = SimpleNamespace(
            effective_user=SimpleNamespace(id=555),
            effective_chat=SimpleNamespace(id=555),
            effective_message=ok_msg,
            message=ok_msg,
        )
        await adapter.cmd_start(ok_update, context)
        assert ok_msg.reply_text.call_count == 1

        await adapter.handle_message(ok_update, context)
        assert ok_msg.reply_text.call_count == 2
        _, kwargs = ok_msg.reply_text.call_args
        assert kwargs["reply_markup"] is not None
        callback_data = kwargs["reply_markup"].inline_keyboard[0][0].callback_data
        assert callback_data.startswith("conf:yes:")

        cb_msg = SimpleNamespace(reply_text=AsyncMock())
        cb_query = SimpleNamespace(
            data=callback_data,
            answer=AsyncMock(),
            edit_message_reply_markup=AsyncMock(),
        )
        cb_update = SimpleNamespace(
            effective_user=SimpleNamespace(id=555),
            effective_message=cb_msg,
            callback_query=cb_query,
        )
        await adapter.handle_confirmation_callback(cb_update, context)
        cb_query.answer.assert_awaited_once()
        cb_query.edit_message_reply_markup.assert_awaited_once()
        assert "Acción confirmada" in cb_msg.reply_text.call_args[0][0]

        await adapter.cmd_status(ok_update, context)
        await adapter.cmd_clear(ok_update, context)
        assert "Contexto de conversación limpiado" in ok_msg.reply_text.call_args[0][0]

    try:
        asyncio.run(_run())
    finally:
        container.db.close()


def test_telegram_voice_message_transcribes_and_routes_to_orchestrator(tmp_path: Path) -> None:
    container, adapter = _build_adapter(tmp_path)

    async def _run() -> None:
        fake_file = SimpleNamespace(download_as_bytearray=AsyncMock(return_value=bytearray(b"OggS-fake-voice")))
        context = SimpleNamespace(
            bot=SimpleNamespace(
                send_chat_action=AsyncMock(),
                get_file=AsyncMock(return_value=fake_file),
            )
        )
        voice_msg = SimpleNamespace(
            text=None,
            caption=None,
            voice=SimpleNamespace(file_id="v123", file_size=1024, mime_type="audio/ogg"),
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
        assert "🎙️ «¿Qué tengo en mi calendario esta semana?»" in reply
        assert "evt_demo_001" in reply

    try:
        asyncio.run(_run())
    finally:
        container.db.close()
