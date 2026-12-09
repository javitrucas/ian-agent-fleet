"""Decoupled Text-to-Speech (TTS) providers with Markdown cleanup and OGG/Opus voice output."""

from __future__ import annotations

import asyncio
import logging
import re
import shutil
import subprocess
from dataclasses import dataclass
from typing import Protocol

import edge_tts

from src.core.agent_catalog import get_agent_profile

logger = logging.getLogger(__name__)

_CODE_BLOCK_RE = re.compile(r"```[\s\S]*?```", re.MULTILINE)
_TABLE_SEP_RE = re.compile(r"^\s*\|?(?:\s*:?-+:?\s*\|)+\s*:?-+:?\s*\|?\s*$", re.MULTILINE)
_TABLE_PIPE_RE = re.compile(r"\s*\|\s*")
_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_INLINE_CODE_RE = re.compile(r"`([^`]*)`")
_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+", re.MULTILINE)
_BULLET_RE = re.compile(r"^\s*[-*•]\s+", re.MULTILINE)
_EURO_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*€")
_PCT_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*%")
_MULTISPACE_RE = re.compile(r"\s+")
_EMOJI_NOISE_RE = re.compile(r"[🎙️🤖📚📅💰🧠✅❌⚠️«»]")


@dataclass(frozen=True)
class TTSResult:
    """Synthesized audio payload ready for Telegram voice/audio or REST API."""

    audio_bytes: bytes
    mime_type: str
    filename: str
    is_voice_note: bool
    spoken_text: str


class TTSProvider(Protocol):
    """Abstract interface for TTS engines (Edge TTS, Gemini TTS, Piper, Mock)."""

    async def synthesize_async(self, text: str, *, agent_name: str | None = None) -> TTSResult:
        """Synthesize `text` asynchronously into audio bytes."""
        ...

    def synthesize(self, text: str, *, agent_name: str | None = None) -> TTSResult:
        """Synchronous wrapper for non-async callers."""
        ...


def sanitize_for_speech(text: str, max_chars: int = 600) -> str:
    """Strip Markdown/JSON/symbols and normalize units so spoken replies sound natural."""
    cleaned = _CODE_BLOCK_RE.sub(" (tienes los detalles técnicos en el mensaje) ", text or "")
    cleaned = _TABLE_SEP_RE.sub("", cleaned)
    cleaned = _TABLE_PIPE_RE.sub(", ", cleaned)
    cleaned = _LINK_RE.sub(r"\1", cleaned)
    cleaned = _INLINE_CODE_RE.sub(r"\1", cleaned)
    cleaned = _HEADING_RE.sub("", cleaned)
    cleaned = _BULLET_RE.sub(". ", cleaned)
    cleaned = cleaned.replace("**", "").replace("__", "").replace("~~", "")
    cleaned = _EURO_RE.sub(r"\1 euros", cleaned).replace("€", " euros")
    cleaned = _PCT_RE.sub(r"\1 por ciento", cleaned)
    cleaned = cleaned.replace(" — ", ", ").replace(" · ", ", ")
    cleaned = _EMOJI_NOISE_RE.sub("", cleaned)
    cleaned = _MULTISPACE_RE.sub(" ", cleaned).strip(" ,")
    cleaned = re.sub(r"^\.\s*", "", cleaned)
    cleaned = re.sub(r"(,\s*){2,}", ", ", cleaned)

    if not cleaned:
        return ""
    if len(cleaned) <= max_chars:
        return cleaned

    cut = cleaned.rfind(". ", 0, max_chars)
    if cut < max_chars // 2:
        cut = cleaned.rfind(" ", 0, max_chars)
    if cut <= 0:
        cut = max_chars
    return cleaned[:cut].rstrip(" ,.;:") + ". Tienes el detalle completo en el texto."


def _convert_mp3_to_ogg_opus(mp3_bytes: bytes) -> bytes | None:
    """Convert MP3 bytes to OGG/Opus for native Telegram voice notes when `ffmpeg` is available."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        return None
    proc = subprocess.run(
        [
            ffmpeg_bin,
            "-y",
            "-loglevel",
            "error",
            "-f",
            "mp3",
            "-i",
            "pipe:0",
            "-c:a",
            "libopus",
            "-b:a",
            "32k",
            "-vbr",
            "on",
            "-application",
            "voip",
            "-f",
            "ogg",
            "pipe:1",
        ],
        input=mp3_bytes,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout:
        logger.warning("ffmpeg no pudo convertir a OGG/Opus (rc=%s): %s", proc.returncode, proc.stderr.decode("utf-8", "ignore"))
        return None
    return proc.stdout


class EdgeTTSProvider:
    """Zero-cost neural TTS using `edge-tts` with per-agent Spain (es-ES) voices."""

    def __init__(self, *, voice: str = "es-ES-AlvaroNeural", max_chars: int = 600) -> None:
        self.voice = voice
        self.max_chars = max_chars

    def _resolve_voice_params(self, agent_name: str | None) -> tuple[str, str, str]:
        if agent_name:
            profile = get_agent_profile(agent_name)
            return profile.voice, profile.rate, profile.pitch
        return self.voice, "+0%", "+0Hz"

    async def synthesize_async(self, text: str, *, agent_name: str | None = None) -> TTSResult:
        spoken = sanitize_for_speech(text, max_chars=self.max_chars)
        if not spoken:
            return TTSResult(audio_bytes=b"", mime_type="audio/ogg", filename="empty.ogg", is_voice_note=True, spoken_text="")

        voice, rate, pitch = self._resolve_voice_params(agent_name)
        comm_kwargs: dict[str, str] = {}
        if rate != "+0%":
            comm_kwargs["rate"] = rate
        if pitch != "+0Hz":
            comm_kwargs["pitch"] = pitch
        communicate = edge_tts.Communicate(spoken, voice, **comm_kwargs)
        mp3_chunks = bytearray()
        async for chunk in communicate.stream():
            if chunk.get("type") == "audio":
                mp3_chunks.extend(chunk["data"])

        mp3_bytes = bytes(mp3_chunks)
        if not mp3_bytes:
            return TTSResult(audio_bytes=b"", mime_type="audio/mpeg", filename="empty.mp3", is_voice_note=False, spoken_text=spoken)

        ogg_bytes = await asyncio.to_thread(_convert_mp3_to_ogg_opus, mp3_bytes)
        if ogg_bytes:
            return TTSResult(
                audio_bytes=ogg_bytes,
                mime_type="audio/ogg",
                filename="respuesta.ogg",
                is_voice_note=True,
                spoken_text=spoken,
            )

        return TTSResult(
            audio_bytes=mp3_bytes,
            mime_type="audio/mpeg",
            filename="respuesta.mp3",
            is_voice_note=False,
            spoken_text=spoken,
        )

    def synthesize(self, text: str, *, agent_name: str | None = None) -> TTSResult:
        return asyncio.run(self.synthesize_async(text, agent_name=agent_name))


class MockTTSProvider:
    """Deterministic zero-network TTS stub for tests and `USE_MOCK_LLM=true`."""

    def __init__(self, *, max_chars: int = 600) -> None:
        self.max_chars = max_chars

    async def synthesize_async(self, text: str, *, agent_name: str | None = None) -> TTSResult:
        spoken = sanitize_for_speech(text, max_chars=self.max_chars)
        return TTSResult(
            audio_bytes=b"OggS-mock-tts" if spoken else b"",
            mime_type="audio/ogg",
            filename="mock_reply.ogg",
            is_voice_note=True,
            spoken_text=spoken,
        )

    def synthesize(self, text: str, *, agent_name: str | None = None) -> TTSResult:
        return asyncio.run(self.synthesize_async(text, agent_name=agent_name))
