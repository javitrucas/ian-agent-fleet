"""Speech-to-text failure handling shared by the Telegram bot and the web API."""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

STT_FAILURE_REPLY = (
    "No he podido transcribir tu nota de voz (Google tardó demasiado). Reenvíamela o escríbemelo."
)


class TranscriptionError(RuntimeError):
    """Raised when every speech-to-text model failed for a voice note."""


def report_stt_failure(exporter: Any, *, session_id: str, error: BaseException, duration_ms: int = 0) -> None:
    """Send a failed transcription to Langfuse as an ERROR trace (never raises)."""
    if exporter is None or not hasattr(exporter, "export_error"):
        return
    try:
        cause = error.__cause__ or error
        exporter.export_error(
            session_id=session_id,
            name="stt · fallo",
            error=f"{type(cause).__name__}: {cause}"[:500],
            user_message="[nota de voz]",
            duration_ms=duration_ms,
        )
    except Exception:  # noqa: BLE001 - observability must never break the reply
        logger.debug("No se pudo exportar el fallo de STT a Langfuse", exc_info=True)
