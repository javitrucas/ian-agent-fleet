"""Container entrypoint running Telegram Bot and optional local FastAPI Web UI together."""

from __future__ import annotations

import asyncio
import logging
import sys

import uvicorn
from telegram import Update

from src.config import Settings
from src.factory import build_app_container
from src.interfaces.telegram_bot import TelegramBotAdapter
from src.interfaces.telegram_flashcards import register_flashcard_handlers
from src.interfaces.web_api import create_web_app


def configure_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        stream=sys.stdout,
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)


async def _run_services(settings: Settings) -> None:
    container = build_app_container(settings)
    bot_adapter = TelegramBotAdapter(
        settings=settings,
        orchestrator=container.orchestrator,
        db=container.db,
        tts_provider=container.tts_provider,
    )
    bot_adapter.data_analysis_service = container.data_analysis_service
    tg_app = bot_adapter.build_application()
    if container.flashcard_service is not None:
        register_flashcard_handlers(tg_app, container.flashcard_service, settings.telegram_allowed_user_id)

    monitor_task: asyncio.Task[None] | None = None
    try:
        async with tg_app:
            await tg_app.initialize()
            await tg_app.start()
            assert tg_app.updater is not None
            await tg_app.updater.start_polling(allowed_updates=Update.ALL_TYPES)
            logging.getLogger(__name__).info(
                "Telegram long-polling activo (usuario permitido=%s, web_enabled=%s)",
                settings.telegram_allowed_user_id,
                settings.web_enabled,
            )

            async def _send_proactive_tg(msg_text: str) -> None:
                try:
                    await tg_app.bot.send_message(
                        chat_id=settings.telegram_allowed_user_id,
                        text=msg_text,
                        parse_mode="Markdown",
                    )
                except Exception:
                    await tg_app.bot.send_message(
                        chat_id=settings.telegram_allowed_user_id,
                        text=msg_text,
                    )

            if container.autonomy_engine is not None:
                container.autonomy_engine.default_telegram_send_fn = _send_proactive_tg
            if container.schedule_service is not None:
                # Bind delivery + loop now so "run now" (web/chat) and Taller notices reach Telegram.
                container.schedule_service.default_telegram_send_fn = _send_proactive_tg
                container.schedule_service._loop = asyncio.get_running_loop()
                container.schedule_loop_owner = "main"

            async def _on_monitor_tick() -> None:
                if container.autonomy_engine is not None:
                    await container.autonomy_engine.run_tick(telegram_send_fn=_send_proactive_tg)
                if container.schedule_service is not None:
                    await container.schedule_service.run_due(_send_proactive_tg)

            monitor_task = asyncio.create_task(
                container.reminder_service.run_loop(
                    telegram_send_fn=_send_proactive_tg,
                    interval_seconds=45.0,
                    on_tick=_on_monitor_tick,
                )
            )

            if settings.web_enabled:
                web_app = create_web_app(container)
                uvi_config = uvicorn.Config(
                    web_app,
                    host=settings.web_host,
                    port=settings.web_port,
                    log_level=settings.log_level.lower(),
                )
                server = uvicorn.Server(uvi_config)
                await server.serve()
            else:
                await asyncio.Event().wait()

            if monitor_task is not None:
                monitor_task.cancel()
                try:
                    await monitor_task
                except asyncio.CancelledError:
                    pass
                monitor_task = None

            await tg_app.updater.stop()
            await tg_app.stop()
    finally:
        if monitor_task is not None and not monitor_task.done():
            monitor_task.cancel()
            try:
                await monitor_task
            except asyncio.CancelledError:
                pass
        for svc in (container.engineering_service, container.browser_service):
            if svc is not None:
                try:
                    svc.shutdown()
                except Exception:
                    logging.getLogger(__name__).warning("Error cerrando %s", type(svc).__name__, exc_info=True)
        container.db.close()


def main() -> None:
    settings = Settings.from_env()
    configure_logging(settings.log_level)
    settings.validate_for_runtime()
    asyncio.run(_run_services(settings))


if __name__ == "__main__":
    main()
