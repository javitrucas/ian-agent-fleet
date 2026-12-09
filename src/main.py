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
    tg_app = bot_adapter.build_application()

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

            await tg_app.updater.stop()
            await tg_app.stop()
    finally:
        container.db.close()


def main() -> None:
    settings = Settings.from_env()
    configure_logging(settings.log_level)
    settings.validate_for_runtime()
    asyncio.run(_run_services(settings))


if __name__ == "__main__":
    main()
