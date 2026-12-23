"""Local FastAPI web server exposing Ian's SSE chat, audio, calendar, notes, finances, inspector, settings, and SPA."""

from __future__ import annotations

import time
import asyncio
import base64
import gzip
import hmac
import html as html_lib
import json
import logging
import mimetypes
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from src.core.stt import STT_FAILURE_REPLY, TranscriptionError, report_stt_failure
from src.core.client_location import set_client_location
from src.core.user_location import get_location as get_user_location
from src.core.user_location import update_from_coordinates_async


def _remember_client_location(session_id: str, payload: Any) -> None:
    """Keep the GPS for this chat (15 min) AND update Javi's persistent current location/time zone."""
    loc = set_client_location(session_id, payload)
    if loc is not None:
        update_from_coordinates_async(loc.latitude, loc.longitude, source="gps_web")
from src.tools.data_analysis import dataset_prompt, is_data_file
from src.core.artifacts import defer_heavy_artifact, slim_artifact
from src.core.agent_catalog import (
    AGENT_CATALOG,
    AVAILABLE_ENGINEER_SDK_MODELS,
    AVAILABLE_GEMINI_MODELS,
    THINKING_LEVEL_OPTIONS,
    catalog_as_dicts,
    estimate_cost_usd,
    get_agent_profile,
    normalize_thinking_level,
    resolve_model_alias,
)
from src.core.agy_bridge_client import check_agy_bridge_health, fetch_agy_bridge_usage
from src.core.email_triage import MutedSenderStore
from src.core.vault_provenance import personal_writer
from src.factory import AppContainer
from src.interfaces.mcp_server import install_mcp
from src.interfaces.web_security import install_web_security
from src.tools.calendar_api import _get_tz, current_session_var

logger = logging.getLogger(__name__)

_DEFAULT_WEB_SESSION = "web:local"
_VALID_VOICE_POLICIES = {"match_input", "always", "never"}
# Diseño de la web → temas que le pertenecen (el primero es el de respaldo). Debe coincidir con
# `web/src/utils/design.ts`.
_DESIGN_THEMES: dict[str, tuple[str, ...]] = {
    "teatro": ("dark", "light"),
    "vision": ("alba", "medianoche", "aurora", "salvia"),
    "juguete": ("crema", "tinta", "caramelo", "mono"),
    "aero": ("pradera", "boreal", "arrecife", "abisal"),
    "dorfic": ("estudio", "acero"),
}
_DEFAULT_DESIGN = "teatro"
_VALID_DESIGNS = set(_DESIGN_THEMES)
_VALID_THEMES = {theme for themes in _DESIGN_THEMES.values() for theme in themes}
_VALID_WRITING_TONES = {"cercano", "equilibrado", "directo"}


class NoteLinkReview(BaseModel):
    """User review of a relation from the notes panel."""

    source: str = Field(min_length=1, max_length=400)
    target: str = Field(min_length=1, max_length=400)
    action: Literal["accept", "reject", "link"]


_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_MD_NOISE_RE = re.compile(r"[*_`#>|~]+")


def speech_text(markdown: str, max_chars: int = 700) -> str:
    """Markdown reply → something Siri can read aloud (no symbols, links or tables, not too long)."""
    text = re.sub(r"```.*?```", " ", markdown or "", flags=re.DOTALL)
    text = _MD_LINK_RE.sub(r"\1", text)
    lines = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or set(line) <= set("-|: "):
            continue
        line = re.sub(r"^[-*•]\s+|^\d+\.\s+", "", line)
        if "|" in line:  # table row → "a, b, c"
            line = ", ".join(cell.strip() for cell in line.strip("|").split("|") if cell.strip())
        lines.append(_MD_NOISE_RE.sub("", line).strip())
    spoken = ". ".join(ln.rstrip(".:") for ln in lines if ln)
    if len(spoken) > max_chars:
        cut = spoken[:max_chars].rsplit(". ", 1)[0]
        spoken = f"{cut}. Te dejo el resto en el chat."
    return spoken


# Root files of the built SPA (from web/public) that the browser/iOS fetch by fixed URL.
_ROOT_FILE_TYPES = {".webmanifest": "application/manifest+json", ".js": "text/javascript"}
_NO_CACHE_FILES = {"sw.js", "manifest.webmanifest"}


_GZIP_ASSETS = {".js", ".mjs", ".css"}


class _BuiltAssets(StaticFiles):
    """The Vite build: compressed, and cached for good (every file name carries its content hash).

    Only these static files are compressed; the API streams (SSE) stay untouched.
    """

    def __init__(self, directory: str) -> None:
        super().__init__(directory=directory)
        self._zipped: dict[tuple[str, int], bytes] = {}

    async def get_response(self, path: str, scope: Any) -> Response:
        response = await super().get_response(path, scope)
        if response.status_code not in (200, 304):
            return response
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        file = Path(getattr(response, "path", "") or "")
        if response.status_code != 200 or scope["method"] != "GET" or file.suffix not in _GZIP_ASSETS:
            return response
        response.headers["Vary"] = "Accept-Encoding"
        headers = {k.lower(): v for k, v in scope["headers"]}
        if b"gzip" not in headers.get(b"accept-encoding", b"") or b"range" in headers:
            return response
        key = (str(file), file.stat().st_mtime_ns)
        body = self._zipped.get(key)
        if body is None:
            body = await asyncio.to_thread(lambda: gzip.compress(file.read_bytes(), 6))
            self._zipped[key] = body
        kept = {k: v for k, v in response.headers.items() if k not in ("content-length", "accept-ranges")}
        return Response(body, headers={**kept, "Content-Encoding": "gzip"})


class ChatRequest(BaseModel):
    message: str
    session_id: str = _DEFAULT_WEB_SESSION
    speak: bool | None = None
    # GPS del navegador, solo si el usuario lo ha permitido y el mensaje habla de ubicación.
    client_location: dict[str, Any] | None = None


class NoteSaveRequest(BaseModel):
    path: str
    text: str
    base_hash: str = ""


class NoteCreateRequest(BaseModel):
    folder: str = "00_Inbox"
    title: str = ""


class NoteRestoreRequest(BaseModel):
    path: str
    commit: str


class NoteRenameRequest(BaseModel):
    path: str
    new_title: str


class NoteMoveRequest(BaseModel):
    path: str
    folder: str


class ConfirmationActionRequest(BaseModel):
    session_id: str = _DEFAULT_WEB_SESSION
    approve: bool
    allow_overlap: bool = False


class QuickCalendarEventRequest(BaseModel):
    title: str
    start_iso: str
    end_iso: str
    description: str = ""
    location: str = ""
    calendar_id: str = ""
    allow_overlap: bool = False
    session_id: str = _DEFAULT_WEB_SESSION


def _resolve_design_theme(design: object, theme: object) -> tuple[str, str]:
    """Normaliza (diseño, tema): diseño desconocido → teatro; tema ajeno al diseño → el primero de ese diseño."""
    design_clean = str(design or "").strip().lower()
    if design_clean not in _DESIGN_THEMES:
        design_clean = _DEFAULT_DESIGN
    theme_clean = str(theme or "").strip().lower()
    themes = _DESIGN_THEMES[design_clean]
    if theme_clean not in themes:
        theme_clean = themes[0]
    return design_clean, theme_clean


class RuntimeSettingsPatch(BaseModel):
    design: str | None = None
    theme: str | None = None
    voice_reply_policy: str | None = None
    writing_tone: str | None = None
    tts_max_chars: int | None = None
    max_history_messages: int | None = None
    max_tool_iterations: int | None = None
    orchestrator_model: str | None = None
    specialist_model: str | None = None
    agent_models: dict[str, str] | None = None
    agent_thinking_levels: dict[str, str] | None = None
    engineer_sdk_model: str | None = None
    engineer_sdk_effort: str | None = None
    engineer_use_vertex: bool | None = None
    groq_api_key: str | None = None
    openrouter_api_key: str | None = None


def _mask_secret(raw: str) -> str:
    clean = (raw or "").strip()
    if len(clean) <= 8:
        return "••••" if clean else ""
    return f"{clean[:4]}…{clean[-4:]}"


class AgentPromptPatch(BaseModel):
    custom_instructions: str = ""


class MemoryPreferenceCreate(BaseModel):
    scope: str = "global"
    pref_key: str
    rule_text: str
    reason: str = ""


class MemoryFactCreate(BaseModel):
    category: str = "contexto"
    fact_key: str
    summary: str
    details: str = ""
    tags: list[str] = []


class MemoryLearnRequest(BaseModel):
    session_id: str = _DEFAULT_WEB_SESSION
    limit: int = 12


class ConversationCreateRequest(BaseModel):
    title: str = "Nueva conversación"


class ConversationRenameRequest(BaseModel):
    title: str


class AutonomyUpdateRequest(BaseModel):
    enabled: bool | None = None
    garmin_to_calendar: bool | None = None
    garmin_to_obsidian: bool | None = None
    garmin_notify: bool | None = None
    garmin_calendar_name: str | None = None
    garmin_poll_minutes: int | None = None
    outdoor_weather_alerts: bool | None = None
    gmail_triage_alerts: bool | None = None
    travel_from_email: bool | None = None
    default_city: str | None = None
    webhook_secret: str | None = None


def _tool_entry(tool: Any) -> dict[str, Any]:
    """Tool card for the agent inspector: name, description and its policy classification."""
    from src.core.tool_policy import meta_for

    meta = meta_for(tool.name)
    return {
        "name": tool.name,
        "description": tool.description,
        "effect": meta.effect.value,
        "confirm": meta.confirm,
        "taint_gated": meta.taint_gated,
        "grantable": meta.grantable,
    }


def _sse_line(payload: dict[str, Any]) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _get_voice_reply_policy(container: AppContainer) -> str:
    """Read `voice_reply_policy` straight from SQLite without blocking on bridge usage CLI."""
    saved = container.db.get_runtime_settings()
    policy = str(saved.get("voice_reply_policy") or "match_input")
    return policy if policy in _VALID_VOICE_POLICIES else "match_input"


def _attention_settings(container: AppContainer) -> dict[str, Any]:
    """Read-only attention schedule (same source as ``/api/attention`` → ``config``)."""
    from src.interfaces.api_agentic import attention_config

    cfg = attention_config(container)
    quiet = f"{cfg['quiet_start']}-{cfg['quiet_end']}" if cfg["quiet_start"] and cfg["quiet_end"] else "off"
    return {
        "quiet_hours": quiet,
        "quiet_start": cfg["quiet_start"],
        "quiet_end": cfg["quiet_end"],
        "digest_times": cfg["digest_times"],
        "max_push_per_day": cfg["max_push_per_day"],
    }


def _effective_runtime_settings(container: AppContainer, *, refresh_usage: bool = False) -> dict[str, Any]:
    saved = container.db.get_runtime_settings()
    policy = str(saved.get("voice_reply_policy") or "match_input")
    if policy not in _VALID_VOICE_POLICIES:
        policy = "match_input"
    design, theme = _resolve_design_theme(saved.get("design"), saved.get("theme"))
    writing_tone = str(saved.get("writing_tone") or "cercano").strip().lower()
    if writing_tone not in _VALID_WRITING_TONES:
        writing_tone = "cercano"

    agent_models: dict[str, str] = {"orchestrator": container.orchestrator.orchestrator_model}
    for key, spec in container.orchestrator.specialists.items():
        agent_models[key] = spec.model_name

    raw_thinking = saved.get("agent_thinking_levels") if isinstance(saved.get("agent_thinking_levels"), dict) else {}
    agent_thinking_levels: dict[str, str] = {
        key: normalize_thinking_level(raw_thinking.get(key)) for key in agent_models
    }
    engineer_sdk_effort = normalize_thinking_level(saved.get("engineer_sdk_effort"))

    engineer_sdk_model = str(
        saved.get("engineer_sdk_model") or container.settings.engineer_model or "gemini-4-hydrogen"
    ).strip()
    engineer_use_vertex = (
        bool(saved["engineer_use_vertex"])
        if isinstance(saved.get("engineer_use_vertex"), bool)
        else container.settings.engineer_use_vertex
    )

    groq_eff = str(saved.get("groq_api_key") or container.settings.groq_api_key or "").strip()
    or_eff = str(saved.get("openrouter_api_key") or container.settings.openrouter_api_key or "").strip()
    quota_fn = getattr(container.orchestrator.llm_client, "get_quota_snapshot", None)
    live_quota = quota_fn() if callable(quota_fn) else None

    return {
        "design": design,
        "theme": theme,
        "voice_reply_policy": policy,
        "writing_tone": writing_tone,
        "tts_max_chars": getattr(container.tts_provider, "max_chars", container.settings.tts_max_chars),
        "max_history_messages": container.orchestrator.max_history_messages,
        "max_tool_iterations": container.orchestrator.max_tool_iterations,
        "orchestrator_model": container.orchestrator.orchestrator_model,
        "specialist_model": str(saved.get("specialist_model") or container.settings.specialist_model),
        "agent_models": agent_models,
        "agent_thinking_levels": agent_thinking_levels,
        "engineer_sdk_model": engineer_sdk_model,
        "engineer_sdk_effort": engineer_sdk_effort,
        "engineer_use_vertex": engineer_use_vertex,
        "groq_configured": bool(groq_eff),
        "openrouter_configured": bool(or_eff),
        "groq_key_hint": _mask_secret(groq_eff),
        "openrouter_key_hint": _mask_secret(or_eff),
        "live_quota": live_quota,
        "available_models": AVAILABLE_GEMINI_MODELS,
        "available_sdk_models": AVAILABLE_ENGINEER_SDK_MODELS,
        "available_thinking_levels": THINKING_LEVEL_OPTIONS,
        "agy_bridge_status": (
            bridge_health := check_agy_bridge_health(
                container.settings.agy_bridge_url,
                token=container.settings.agy_bridge_token,
                timeout_sec=0.8,
            )
        ),
        "agy_usage": (
            fetch_agy_bridge_usage(
                container.settings.agy_bridge_url,
                token=container.settings.agy_bridge_token,
                force_refresh=refresh_usage,
                timeout_sec=3.0,
            )
            if bridge_health.get("reachable") and bridge_health.get("agy_installed")
            else {"status": "offline", "groups": [], "message": bridge_health.get("message", "")}
        ),
        "api_quota_summary": container.db.get_today_model_usage_summary(),
        "use_mock_google": container.settings.use_mock_google,
        "use_mock_llm": container.settings.use_mock_llm,
        "attention": _attention_settings(container),
    }


def _should_speak(policy: str, input_was_voice: bool, explicit_speak: bool | None) -> bool:
    if explicit_speak is False:
        return False
    if policy == "never":
        return False
    if policy == "always":
        return True
    if explicit_speak is True and input_was_voice:
        return True
    return bool(input_was_voice)


def _audio_failure_payload(status: str, reply: str) -> dict[str, Any]:
    """Graceful /api/chat/audio answer when STT or the turn failed (never a bare 500)."""
    return {
        "stt_status": status,
        "transcript": "",
        "reply": f"⚠️ {reply}",
        "agents_used": [],
        "primary_agent": "orchestrator",
        "pending_confirmations": [],
        "visual_artifacts": [],
        "audio_b64": None,
        "audio_mime": None,
    }

def _serialize_artifacts(artifacts: list[Any]) -> list[dict[str, Any]]:
    from src.core.artifacts import public_artifact_dict

    return [public_artifact_dict(a) for a in artifacts]


_MAX_UPLOAD_BYTES = 20 * 1024 * 1024
_MAX_AUDIO_BYTES = 15 * 1024 * 1024


async def _read_limited(upload: UploadFile, max_bytes: int, too_big_msg: str) -> bytes:
    """Read an upload in chunks, aborting as soon as it exceeds `max_bytes`."""
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await upload.read(1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(status_code=413, detail=too_big_msg)
        chunks.append(chunk)
    return b"".join(chunks)


def create_web_app(container: AppContainer, *, static_dir: Path | None = None) -> FastAPI:
    """Create a FastAPI app wired to the decoupled `AppContainer`."""
    app = FastAPI(title="Ian — Personal Agent Fleet", version="3.0.0")
    install_web_security(
        app,
        auth_token=container.settings.web_auth_token,
        allowed_hosts_raw=container.settings.web_allowed_hosts,
    )
    dist_dir = static_dir or (Path.cwd() / "web" / "dist")
    install_mcp(app, container)
    from src.interfaces.live_voice import install_live_voice

    install_live_voice(app, container)

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "model": container.orchestrator.orchestrator_model,
            "mock_google": container.settings.use_mock_google,
            "mock_llm": container.settings.use_mock_llm,
            "timezone": container.settings.timezone,
        }

    @app.get("/api/quota")
    async def get_live_quota() -> dict[str, Any]:
        quota_fn = getattr(container.orchestrator.llm_client, "get_quota_snapshot", None)
        snap = quota_fn() if callable(quota_fn) else {
            "recommended_model": container.orchestrator.orchestrator_model,
            "recommended_label": container.orchestrator.orchestrator_model,
            "under_pressure": False,
            "healthy_free_count": 1,
            "providers": {"google": {"configured": not container.settings.use_mock_llm, "free_tier": True}},
            "models": [],
        }
        return {
            **snap,
            "api_quota_summary": await asyncio.to_thread(container.db.get_today_model_usage_summary),
        }

    @app.post("/api/chat")
    async def chat_sse(req: ChatRequest) -> StreamingResponse:
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

        def _emit(ev: dict[str, Any]) -> None:
            loop.call_soon_threadsafe(queue.put_nowait, ev)

        async def _runner() -> None:
            try:
                _emit({"type": "thinking", "agent": "orchestrator"})
                _remember_client_location(req.session_id, req.client_location)
                result = await asyncio.to_thread(
                    container.orchestrator.handle_user_message,
                    req.session_id,
                    req.message,
                    _emit,
                )
                voice_policy = await asyncio.to_thread(_get_voice_reply_policy, container)
                reply_agent = next((a for a in reversed(result.agents_used) if a != "orchestrator"), "orchestrator")
                speak_now = _should_speak(voice_policy, False, req.speak)
                tts_pending = bool(speak_now and result.reply)

                # Emit text & visual artifacts IMMEDIATELY without blocking on TTS network latency
                _emit(
                    {
                        "type": "reply",
                        "reply": result.reply,
                        "agents_used": result.agents_used,
                        "primary_agent": reply_agent,
                        "tools_executed": [
                            {"agent": t.agent_name, "tool": t.tool_name, "status": t.status}
                            for t in result.tools_executed
                        ],
                        "pending_confirmations": [
                            {
                                "confirmation_id": c.confirmation_id,
                                "action_type": c.action_type,
                                "summary_text": c.summary_text,
                            }
                            for c in result.pending_confirmations
                        ],
                        "visual_artifacts": _serialize_artifacts(result.visual_artifacts),
                        "audio_b64": None,
                        "audio_mime": None,
                        "tts_pending": tts_pending,
                    }
                )

                if tts_pending:
                    try:
                        _emit({"type": "tts_start", "agent": reply_agent})
                        tts_res = await container.tts_provider.synthesize_async(result.reply, agent_name=reply_agent)
                        if tts_res.audio_bytes:
                            _emit(
                                {
                                    "type": "reply_audio",
                                    "primary_agent": reply_agent,
                                    "agents_used": result.agents_used,
                                    "audio_b64": base64.b64encode(tts_res.audio_bytes).decode("ascii"),
                                    "audio_mime": tts_res.mime_type,
                                }
                            )
                    except Exception:
                        logger.exception("Error sintetizando TTS para /api/chat")
            except Exception as exc:
                logger.exception("Error en /api/chat SSE")
                _emit({"type": "error", "message": str(exc)})
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, None)

        async def _stream():
            task = asyncio.create_task(_runner())
            try:
                while True:
                    item = await queue.get()
                    if item is None:
                        break
                    yield _sse_line(item)
            finally:
                if not task.done():
                    task.cancel()

        return StreamingResponse(
            _stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.post("/api/chat/stream")
    async def chat_stream_v2(req: ChatRequest) -> StreamingResponse:
        """End-to-end typed SSE streaming endpoint (status, tool_start/end, token, artifact, trace, done)."""
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        stream_state = {"tokens_sent": False, "trace_sent": False}

        def _emit_stream(ev: dict[str, Any]) -> None:
            et = str(ev.get("type") or "")
            if et == "token" and ev.get("delta"):
                stream_state["tokens_sent"] = True
            elif et == "trace":
                stream_state["trace_sent"] = True
            loop.call_soon_threadsafe(queue.put_nowait, ev)

        async def _runner() -> None:
            try:
                _emit_stream(
                    {
                        "type": "status",
                        "phase": "routing",
                        "agent": "orchestrator",
                        "detail": "Iniciando turno...",
                    }
                )
                _remember_client_location(req.session_id, req.client_location)
                result = await asyncio.to_thread(
                    container.orchestrator.handle_user_message,
                    req.session_id,
                    req.message,
                    _emit_stream,
                )
                reply_agent = next((a for a in reversed(result.agents_used) if a != "orchestrator"), "orchestrator")
                if not stream_state["tokens_sent"] and result.reply:
                    _emit_stream({"type": "token", "delta": result.reply, "agent": reply_agent})
                if not stream_state["trace_sent"] and result.trace:
                    _emit_stream({"type": "trace", "metrics": result.trace})

                voice_policy = await asyncio.to_thread(_get_voice_reply_policy, container)
                speak_now = _should_speak(voice_policy, False, req.speak)
                tts_pending = bool(speak_now and result.reply)
                msg_id = (result.trace or {}).get("turn_id") or f"msg_{int(datetime.now().timestamp() * 1000)}"

                _emit_stream(
                    {
                        "type": "done",
                        "message_id": msg_id,
                        "turn_id": (result.trace or {}).get("turn_id"),
                        "reply": result.reply,
                        "agents_used": result.agents_used,
                        "primary_agent": reply_agent,
                        "tools_executed": [
                            {"agent": t.agent_name, "tool": t.tool_name, "status": t.status}
                            for t in result.tools_executed
                        ],
                        "pending_confirmations": [
                            {
                                "confirmation_id": c.confirmation_id,
                                "action_type": c.action_type,
                                "summary_text": c.summary_text,
                            }
                            for c in result.pending_confirmations
                        ],
                        "visual_artifacts": _serialize_artifacts(result.visual_artifacts),
                        "tts_pending": tts_pending,
                    }
                )

                if tts_pending:
                    try:
                        _emit_stream({"type": "tts_start", "agent": reply_agent})
                        tts_res = await container.tts_provider.synthesize_async(result.reply, agent_name=reply_agent)
                        if tts_res.audio_bytes:
                            _emit_stream(
                                {
                                    "type": "reply_audio",
                                    "primary_agent": reply_agent,
                                    "agents_used": result.agents_used,
                                    "audio_b64": base64.b64encode(tts_res.audio_bytes).decode("ascii"),
                                    "audio_mime": tts_res.mime_type,
                                }
                            )
                    except Exception:
                        logger.exception("Error sintetizando TTS para /api/chat/stream")
            except Exception as exc:
                logger.exception("Error en /api/chat/stream SSE")
                _emit_stream({"type": "error", "message": str(exc)})
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, None)

        async def _stream():
            task = asyncio.create_task(_runner())
            try:
                while True:
                    item = await queue.get()
                    if item is None:
                        break
                    yield _sse_line(item)
            finally:
                if not task.done():
                    task.cancel()

        return StreamingResponse(
            _stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.get("/api/agents/live")
    async def get_live_agents(session_id: str | None = Query(None)) -> dict[str, Any]:
        return await asyncio.to_thread(container.orchestrator.live_tracker.snapshot, session_id)

    @app.post("/api/agents/live/{job_id}/cancel")
    async def cancel_live_agent_job(job_id: str) -> dict[str, Any]:
        ok = await asyncio.to_thread(container.orchestrator.live_tracker.request_cancel, job_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Trabajo en vivo no encontrado.")
        return {"status": "cancelled", "job_id": job_id}

    @app.post("/api/chat/audio")
    async def chat_audio(
        audio: UploadFile = File(...),
        session_id: str = Form(_DEFAULT_WEB_SESSION),
        speak: bool | None = Form(None),
    ) -> dict[str, Any]:
        raw_bytes = await _read_limited(audio, _MAX_AUDIO_BYTES, "Audio demasiado largo (máximo 15 MB).")
        if not raw_bytes:
            raise HTTPException(status_code=400, detail="Audio vacío.")
        mime_type = (audio.content_type or "audio/wav").split(";")[0].strip()

        stt_t0 = time.perf_counter()
        try:
            transcript, result = await asyncio.to_thread(
                container.orchestrator.handle_user_audio,
                session_id,
                raw_bytes,
                mime_type,
            )
        except TranscriptionError as exc:
            logger.warning("/api/chat/audio STT falló: %s", exc)
            report_stt_failure(
                getattr(container.orchestrator, "trace_exporter", None),
                session_id=session_id,
                error=exc,
                duration_ms=int((time.perf_counter() - stt_t0) * 1000),
            )
            return _audio_failure_payload("stt_error", STT_FAILURE_REPLY)
        except Exception:
            logger.exception("/api/chat/audio falló tras la transcripción")
            return _audio_failure_payload(
                "error", "He entendido tu nota de voz pero algo falló al procesarla. Inténtalo otra vez en un momento."
            )
        logger.info("/api/chat/audio bytes=%s mime=%s transcript=%r", len(raw_bytes), mime_type, transcript[:80])

        voice_policy = await asyncio.to_thread(_get_voice_reply_policy, container)
        reply_agent = next((a for a in reversed(result.agents_used) if a != "orchestrator"), "orchestrator")
        speak_now = _should_speak(voice_policy, True, speak) and bool(transcript)

        audio_b64 = None
        audio_mime = None
        if speak_now and result.reply:
            try:
                tts_res = await container.tts_provider.synthesize_async(result.reply, agent_name=reply_agent)
                if tts_res.audio_bytes:
                    audio_b64 = base64.b64encode(tts_res.audio_bytes).decode("ascii")
                    audio_mime = tts_res.mime_type
            except Exception:
                logger.exception("Error sintetizando TTS para /api/chat/audio")

        return {
            "stt_status": "ok" if transcript else "no_speech",
            "transcript": transcript,
            "reply": result.reply,
            "agents_used": result.agents_used,
            "primary_agent": reply_agent,
            "pending_confirmations": [
                {
                    "confirmation_id": c.confirmation_id,
                    "action_type": c.action_type,
                    "summary_text": c.summary_text,
                }
                for c in result.pending_confirmations
            ],
            "visual_artifacts": _serialize_artifacts(result.visual_artifacts),
            "audio_b64": audio_b64,
            "audio_mime": audio_mime,
        }

    @app.post("/api/chat/upload")
    async def chat_upload(
        file: UploadFile = File(...),
        caption: str = Form(""),
        session_id: str = Form(_DEFAULT_WEB_SESSION),
        speak: bool | None = Form(None),
    ) -> dict[str, Any]:
        raw_bytes = await _read_limited(file, _MAX_UPLOAD_BYTES, "Archivo demasiado grande (máximo 20 MB).")
        if not raw_bytes:
            raise HTTPException(status_code=400, detail="Archivo adjunto vacío.")

        original_name = (file.filename or "adjunto").strip()
        mime_type = (file.content_type or mimetypes.guess_type(original_name)[0] or "application/octet-stream").split(";")[0].strip()
        ext = Path(original_name).suffix.lower()
        is_audio = mime_type.startswith("audio/") or ext in {".ogg", ".mp3", ".m4a", ".wav", ".webm"}
        is_image = mime_type.startswith("image/") or ext in {".png", ".jpg", ".jpeg", ".webp", ".gif"}
        analysis_svc = getattr(container, "data_analysis_service", None)
        is_data = analysis_svc is not None and is_data_file(original_name, mime_type) and not is_audio and not is_image
        if not is_audio and not is_image and not is_data:
            raise HTTPException(
                status_code=400, detail="Solo se admiten imágenes, audio o datos (CSV, TSV, Excel, JSON)."
            )
        kind = "audio" if is_audio else ("dataset" if is_data else "image")

        staged = None
        if is_data:
            try:
                meta = await asyncio.to_thread(
                    analysis_svc.create_from_file, raw_bytes, original_name, session_id=session_id
                )
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"No he podido leer el archivo de datos: {str(exc)[:200]}") from exc
            message = dataset_prompt(meta, original_name, caption)
            result = await asyncio.to_thread(container.orchestrator.handle_user_message, session_id, message)
        else:
            staged, result = await asyncio.to_thread(
                container.orchestrator.handle_user_media,
                session_id=session_id,
                raw_bytes=raw_bytes,
                mime_type=mime_type,
                original_name=original_name,
                kind=kind,
                caption=caption,
            )
        voice_policy = await asyncio.to_thread(_get_voice_reply_policy, container)
        reply_agent = next((a for a in reversed(result.agents_used) if a != "orchestrator"), "orchestrator")
        speak_now = _should_speak(voice_policy, kind == "audio", speak)

        audio_b64 = None
        audio_mime = None
        if speak_now and result.reply:
            try:
                tts_res = await container.tts_provider.synthesize_async(result.reply, agent_name=reply_agent)
                if tts_res.audio_bytes:
                    audio_b64 = base64.b64encode(tts_res.audio_bytes).decode("ascii")
                    audio_mime = tts_res.mime_type
            except Exception:
                logger.exception("Error sintetizando TTS para /api/chat/upload")

        return {
            "status": "ok",
            "media_id": staged.media_id if staged is not None else None,
            "kind": kind,
            "original_name": original_name,
            "analysis": staged.ai_summary_or_transcript if staged is not None else "",
            "reply": result.reply,
            "agents_used": result.agents_used,
            "primary_agent": reply_agent,
            "pending_confirmations": [
                {
                    "confirmation_id": c.confirmation_id,
                    "action_type": c.action_type,
                    "summary_text": c.summary_text,
                }
                for c in result.pending_confirmations
            ],
            "visual_artifacts": _serialize_artifacts(result.visual_artifacts),
            "audio_b64": audio_b64,
            "audio_mime": audio_mime,
        }

    @app.get("/api/chat/history")
    async def get_chat_history(
        session_id: str = Query(_DEFAULT_WEB_SESSION),
        limit: int = Query(80, ge=1, le=500),
    ) -> dict[str, Any]:
        active_limit = container.orchestrator.max_history_messages
        messages = await asyncio.to_thread(container.db.get_chat_history, session_id, limit, active_limit)
        for msg in messages:
            msg["visual_artifacts"] = [defer_heavy_artifact(a, msg["id"]) if isinstance(a, dict) else a for a in msg["visual_artifacts"]]
        return {
            "session_id": session_id,
            "max_history_messages": active_limit,
            "count": len(messages),
            "messages": messages,
        }

    @app.get("/api/chat/artifacts/{message_id}/{artifact_id}")
    async def get_chat_artifact(message_id: int, artifact_id: str) -> JSONResponse:
        art = await asyncio.to_thread(container.db.get_message_artifact, message_id, artifact_id)
        if art is None:
            raise HTTPException(status_code=404, detail="Esa captura ya no existe.")
        # Un artefacto guardado no cambia: el navegador lo pide una sola vez.
        return JSONResponse(slim_artifact(art), headers={"Cache-Control": "private, max-age=31536000, immutable"})

    @app.delete("/api/chat/history")
    async def clear_chat_history(session_id: str = Query(_DEFAULT_WEB_SESSION)) -> dict[str, Any]:
        deleted = await asyncio.to_thread(container.db.clear_session_messages, session_id)
        return {"status": "cleared", "deleted": deleted, "session_id": session_id}

    @app.get("/api/conversations")
    async def list_conversations() -> dict[str, Any]:
        threads = await asyncio.to_thread(container.db.list_conversations, 50)
        return {"conversations": threads}

    @app.post("/api/conversations")
    async def create_conversation(req: ConversationCreateRequest) -> dict[str, Any]:
        conv = await asyncio.to_thread(container.db.create_conversation, req.title)
        return {"conversation": conv}

    @app.patch("/api/conversations/{session_id}")
    async def rename_conversation(session_id: str, req: ConversationRenameRequest) -> dict[str, Any]:
        conv = await asyncio.to_thread(container.db.rename_conversation, session_id, req.title)
        if conv is None:
            raise HTTPException(status_code=400, detail="El título no puede estar vacío.")
        return {"conversation": conv}

    @app.delete("/api/conversations/{session_id}")
    async def delete_conversation(session_id: str) -> dict[str, Any]:
        return await asyncio.to_thread(container.db.delete_conversation, session_id)

    @app.get("/api/budget")
    async def get_budget() -> dict[str, Any]:
        """Estimated LLM spend today per agent vs DAILY_BUDGET_USD."""
        from src.core.budget import BudgetGuard

        guard = getattr(container, "budget_guard", None) or BudgetGuard(
            container.db,
            daily_budget_usd=getattr(container.settings, "daily_budget_usd", 0.0),
            timezone_name=container.settings.timezone,
        )
        return await asyncio.to_thread(guard.spend_today, use_cache=False)

    def _ttl_hours() -> int:
        return int(getattr(container.settings, "confirmation_ttl_hours", 24) or 24)

    @app.get("/api/confirmations")
    async def list_confirmations() -> dict[str, Any]:
        """Unified approval inbox: everything waiting for the user, from any channel."""

        def _load() -> list[dict[str, Any]]:
            container.db.expire_stale_confirmations(_ttl_hours())
            return container.db.list_pending_confirmations(limit=50)

        rows = await asyncio.to_thread(_load)
        return {
            "ttl_hours": _ttl_hours(),
            "pending": [
                {
                    "confirmation_id": r["id"],
                    "session_id": r["session_id"],
                    "action_type": r["action_type"],
                    "summary_text": r["summary_text"],
                    "created_at": r["created_at"],
                }
                for r in rows
            ],
        }

    @app.post("/api/confirmations/{confirmation_id}")
    async def resolve_confirmation(confirmation_id: int, req: ConfirmationActionRequest) -> dict[str, Any]:
        res = await asyncio.to_thread(
            container.orchestrator.resolve_confirmation,
            session_id=req.session_id,
            confirmation_id=confirmation_id,
            approve=req.approve,
            allow_overlap=req.allow_overlap,
        )
        return {
            "reply": res.reply,
            "agents_used": res.agents_used,
            "pending_confirmations": [
                {
                    "confirmation_id": c.confirmation_id,
                    "action_type": c.action_type,
                    "summary_text": c.summary_text,
                }
                for c in res.pending_confirmations
            ],
        }

    @app.get("/api/calendar")
    async def get_calendar(
        days: int = Query(14, ge=1, le=400),
        start: str = Query(""),
        end: str = Query(""),
        max_results: int = Query(250, ge=1, le=500),
        session_id: str = Query(_DEFAULT_WEB_SESSION),
    ) -> dict[str, Any]:
        tz = _get_tz(container.settings.timezone)
        now = datetime.now(tz)
        start_iso = start.strip() or now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
        end_iso = end.strip() or (now + timedelta(days=days)).isoformat()
        data = await asyncio.to_thread(
            container.calendar_service.list_events,
            start_iso,
            end_iso,
            max_results,
        )
        pending = await asyncio.to_thread(container.db.get_latest_pending_confirmation, session_id)
        data["pending_confirmation"] = (
            {
                "confirmation_id": pending["id"],
                "action_type": pending["action_type"],
                "summary_text": pending["summary_text"],
            }
            if pending
            else None
        )
        return data

    @app.post("/api/calendar/events")
    async def create_calendar_event(req: QuickCalendarEventRequest) -> dict[str, Any]:
        def _create() -> dict[str, Any]:
            tok = current_session_var.set(req.session_id)
            try:
                return container.calendar_service.create_event(
                    title=req.title,
                    start_iso=req.start_iso,
                    end_iso=req.end_iso,
                    description=req.description,
                    location=req.location,
                    calendar_name=req.calendar_id,
                    allow_overlap=req.allow_overlap,
                )
            finally:
                current_session_var.reset(tok)

        return await asyncio.to_thread(_create)

    async def _run_note_op(fn: Any) -> dict[str, Any]:
        try:
            return await asyncio.to_thread(fn)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    def _note_result(res: dict[str, Any]) -> dict[str, Any]:
        status = res.get("status")
        if status == "not_found":
            raise HTTPException(status_code=404, detail="Nota no encontrada.")
        if status == "already_exists":
            raise HTTPException(status_code=409, detail=res.get("message") or "Ya existe una nota con ese nombre.")
        if status in {"error", "changed_since"}:
            raise HTTPException(status_code=400, detail=res.get("message") or "No se pudo completar la operación.")
        return res

    @app.get("/api/notes")
    async def get_notes(folder: str = Query("")) -> dict[str, Any]:
        listed = await asyncio.to_thread(container.vault_service.list_notes, folder)
        folders = await asyncio.to_thread(container.vault_service.list_folders)
        return {
            **listed,
            "folders": folders,
            "obsidian_vault": container.settings.obsidian_vault_name,
        }

    @app.get("/api/notes/graph")
    async def get_notes_graph(folder: str = Query("")) -> dict[str, Any]:
        return await asyncio.to_thread(container.vault_service.get_notes_graph, folder)

    @app.get("/api/notes/content")
    async def get_note_content(path: str = Query(...)) -> dict[str, Any]:
        try:
            note = await asyncio.to_thread(container.vault_service.read_note, path)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if note.get("status") == "not_found":
            raise HTTPException(status_code=404, detail="Nota no encontrada.")
        return note

    @app.put("/api/notes/content")
    async def save_note_content(req: NoteSaveRequest) -> dict[str, Any]:
        """The web editor saves the whole file; a click here is the user's own hand."""

        def _run() -> dict[str, Any]:
            with personal_writer():
                return container.vault_service.save_note_text(req.path, req.text, base_hash=req.base_hash)

        try:
            res = await asyncio.to_thread(_run)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if res.get("status") == "not_found":
            raise HTTPException(status_code=404, detail="Nota no encontrada.")
        return res

    @app.post("/api/notes")
    async def create_note_blank(req: NoteCreateRequest) -> dict[str, Any]:
        def _run() -> dict[str, Any]:
            with personal_writer():
                return container.vault_service.create_blank_note(req.folder, req.title)

        try:
            return await asyncio.to_thread(_run)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/api/notes/content")
    async def delete_note_file(path: str = Query(...)) -> dict[str, Any]:
        def _run() -> dict[str, Any]:
            with personal_writer():
                return container.vault_service.delete_note(path, confirmed=True)

        try:
            res = await asyncio.to_thread(_run)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if res.get("status") == "not_found":
            raise HTTPException(status_code=404, detail="Nota no encontrada.")
        return res

    @app.get("/api/notes/relations")
    async def get_note_relations(path: str = Query(...)) -> dict[str, Any]:
        try:
            res = await asyncio.to_thread(container.vault_service.get_note_relations, path)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if res.get("status") == "not_found":
            raise HTTPException(status_code=404, detail="Nota no encontrada.")
        return res

    @app.get("/api/notes/history")
    async def get_note_history(path: str = Query(...)) -> dict[str, Any]:
        try:
            return await asyncio.to_thread(container.vault_service.note_history, path)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/notes/restore")
    async def restore_note_version(req: NoteRestoreRequest) -> dict[str, Any]:
        """Put a note back as it was at ``commit`` (an id from ``/api/notes/history``)."""

        def _run() -> dict[str, Any]:
            with personal_writer():
                return container.vault_service.restore_note_version(req.path, req.commit)

        return _note_result(await _run_note_op(_run))

    @app.post("/api/notes/rename")
    async def rename_note_file(req: NoteRenameRequest) -> dict[str, Any]:
        def _run() -> dict[str, Any]:
            with personal_writer():
                return container.vault_service.rename_note(req.path, req.new_title)

        return _note_result(await _run_note_op(_run))

    @app.post("/api/notes/move")
    async def move_note_file(req: NoteMoveRequest) -> dict[str, Any]:
        def _run() -> dict[str, Any]:
            with personal_writer():
                return container.vault_service.move_note(req.path, req.folder)

        return _note_result(await _run_note_op(_run))

    @app.post("/api/notes/links/review")
    async def review_note_link(req: NoteLinkReview) -> dict[str, Any]:
        """User review of relations: accept/reject an agent relation, or link a suggestion."""
        vault = container.vault_service
        handlers = {
            "accept": vault.accept_agent_link,
            "reject": vault.reject_agent_link,
            "link": vault.suggest_link,
        }

        def _run() -> dict[str, Any]:
            # A click in the UI is the user's own decision, never an autonomous write.
            with personal_writer():
                return handlers[req.action](req.source, req.target)

        try:
            res = await asyncio.to_thread(_run)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if res.get("status") in {"not_found", "error"}:
            raise HTTPException(status_code=400, detail=res.get("message") or "No se pudo actualizar la relación.")
        return res

    @app.get("/api/notes/asset/{asset_path:path}")
    async def get_note_asset(asset_path: str) -> FileResponse:
        try:
            resolved = await asyncio.to_thread(container.vault_service.resolve_asset_file, asset_path)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if resolved is None:
            raise HTTPException(status_code=404, detail="Recurso no encontrado.")
        guessed_type = mimetypes.guess_type(resolved.name)[0] or "application/octet-stream"
        return FileResponse(path=resolved, media_type=guessed_type)

    @app.get("/api/location")
    async def get_current_location() -> dict[str, Any]:
        """Javi's last known location (city + time zone) used by the whole fleet."""
        return {"location": get_user_location()}

    # --- iPhone: "Oye Siri, Ian" shortcut ----------------------------------------------------

    @app.post("/api/shortcuts/ask")
    async def shortcut_ask(payload: dict[str, Any]) -> dict[str, Any]:
        """"Oye Siri, Ian": the Shortcut dictates, posts the text and speaks back `reply`.

        Same conversation as the web chat (Principal), so the exchange also shows up in the app.
        """
        text = str(payload.get("text") or payload.get("message") or "").strip()
        if not text:
            raise HTTPException(status_code=400, detail="No he oído nada.")
        session_id = str(payload.get("session_id") or _DEFAULT_WEB_SESSION)
        result = await asyncio.to_thread(container.orchestrator.handle_user_message, session_id, text[:4000], None)
        full = str(result.reply or "").strip()
        return {"reply": speech_text(full) or "Hecho.", "full_reply": full}

    @app.post("/api/location")
    async def post_current_location(payload: dict[str, Any]) -> dict[str, Any]:
        """The web app reports the device GPS on load (only if the browser already granted permission)."""
        try:
            lat = float(payload.get("latitude"))
            lon = float(payload.get("longitude"))
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail="latitude/longitude inválidas") from exc
        if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
            raise HTTPException(status_code=400, detail="latitude/longitude fuera de rango")
        update_from_coordinates_async(lat, lon, source="gps_web")
        return {"status": "accepted"}

    @app.get("/api/finances")
    async def get_finances(month: str = Query("")) -> dict[str, Any]:
        return await asyncio.to_thread(container.finance_service.get_dashboard_analytics, month)

    @app.get("/api/memory")
    async def get_memory(q: str = Query("")) -> dict[str, Any]:
        if q.strip():
            snapshot = await asyncio.to_thread(container.memory_store.get_full_memory_snapshot)
            search = await asyncio.to_thread(container.memory_store.search_memories, q.strip(), 10)
            return {**snapshot, "search": search}
        return await asyncio.to_thread(container.memory_store.get_full_memory_snapshot)

    @app.post("/api/memory/preferences")
    async def create_memory_preference(req: MemoryPreferenceCreate) -> dict[str, Any]:
        res = await asyncio.to_thread(
            container.memory_store.save_preference,
            req.scope,
            req.pref_key,
            req.rule_text,
            req.reason,
            fuente="usuario",
        )
        if res.get("status") == "rejected_noise":
            raise HTTPException(status_code=400, detail=res.get("reason", "Regla inválida."))
        return res

    @app.delete("/api/memory/preferences/{pref_id}")
    async def delete_memory_preference(pref_id: str) -> dict[str, Any]:
        res = await asyncio.to_thread(container.memory_store.supersede_preference, pref_id)
        if res.get("status") == "not_found":
            raise HTTPException(status_code=404, detail="Preferencia no encontrada.")
        return res

    @app.post("/api/memory/facts")
    async def create_memory_fact(req: MemoryFactCreate) -> dict[str, Any]:
        res = await asyncio.to_thread(
            container.memory_store.save_fact_memory,
            req.category,
            req.fact_key,
            req.summary,
            req.details,
            req.tags,
            fuente="usuario",
        )
        if res.get("status") == "rejected_noise":
            raise HTTPException(status_code=400, detail=res.get("reason", "Hecho inválido."))
        return res

    @app.delete("/api/memory/facts/{fact_id}")
    async def delete_memory_fact(fact_id: str) -> dict[str, Any]:
        res = await asyncio.to_thread(container.memory_store.invalidate_memory, fact_id, "Caducado desde Web")
        if res.get("status") == "not_found":
            raise HTTPException(status_code=404, detail="Hecho de memoria no encontrado.")
        return res

    @app.post("/api/memory/learn")
    async def trigger_memory_learn(req: MemoryLearnRequest) -> dict[str, Any]:
        res = await asyncio.to_thread(container.orchestrator.learn_from_recent_chat, req.session_id, req.limit)
        snapshot = await asyncio.to_thread(container.memory_store.get_full_memory_snapshot)
        return {"status": "ok", "reply": res.reply, **snapshot}

    @app.get("/api/agents")
    async def list_agents() -> dict[str, Any]:
        agents_out = []
        for profile_dict in catalog_as_dicts():
            aid = profile_dict["id"]
            if aid == "orchestrator":
                model_name = container.orchestrator.orchestrator_model
            elif aid in container.orchestrator.specialists:
                model_name = container.orchestrator.specialists[aid].model_name
            else:
                model_name = container.settings.specialist_model
            agents_out.append({**profile_dict, "model": model_name})
        return {"agents": agents_out}

    @app.get("/api/agents/{agent_name}")
    async def get_agent_detail(agent_name: str) -> dict[str, Any]:
        key = agent_name.strip().lower()
        if key not in AGENT_CATALOG:
            raise HTTPException(status_code=404, detail=f"Agente desconocido: {agent_name}")

        profile = get_agent_profile(key)
        metrics = await asyncio.to_thread(container.db.get_agent_metrics, key, 12)
        prefs_all = await asyncio.to_thread(container.memory_store.list_active_preferences)
        scoped_prefs = [
            p for p in prefs_all.get("preferences", []) if p.get("scope") in {"global", key}
        ]

        if key == "orchestrator":
            model_name = container.orchestrator.orchestrator_model
            description = "Coordina la flota, gestiona la memoria de conversación y delega en los especialistas."
            tools_meta = [
                _tool_entry(t)
                for t in container.orchestrator._build_delegation_tools(
                    session_id=_DEFAULT_WEB_SESSION,
                    turn_id="inspect",
                    collected_agents=[],
                    collected_tools=[],
                    collected_confirmations=[],
                    token_acc={"in": 0, "out": 0},
                )
            ]
        else:
            spec = container.orchestrator.specialists.get(key)
            model_name = spec.model_name if spec else container.settings.specialist_model
            description = spec.description if spec else f"{profile.name} - {profile.profession}"
            tools_meta = [_tool_entry(t) for t in (spec.tools if spec else [])]

        total_cost = sum(
            estimate_cost_usd(m["model_name"], int(m["input_tokens"]), int(m["output_tokens"]))
            for m in metrics["by_model"]
        )

        saved_runtime = await asyncio.to_thread(container.db.get_runtime_settings)
        custom_prompts = saved_runtime.get("agent_custom_prompts", {})
        custom_instructions = (
            str(custom_prompts.get(key, "") or "") if isinstance(custom_prompts, dict) else ""
        )
        if key == "orchestrator":
            prompt_preview = container.orchestrator._build_orchestrator_prompt()
        elif key in container.orchestrator.specialists:
            from src.agents.base import apply_runtime_personality

            spec_obj = container.orchestrator.specialists[key]
            prompt_preview = apply_runtime_personality(container.db, key, spec_obj.system_prompt_builder())
        else:
            prompt_preview = ""

        raw_thinking = saved_runtime.get("agent_thinking_levels") if isinstance(saved_runtime.get("agent_thinking_levels"), dict) else {}
        thinking_level = normalize_thinking_level(raw_thinking.get(key))
        live_snap = await asyncio.to_thread(container.orchestrator.live_tracker.snapshot, None, 30)
        agent_recent_jobs = [
            j for j in live_snap["recent"] if j.get("agent_name") == key or j.get("parent_agent") == key
        ][:12]
        agent_running_jobs = [j for j in agent_recent_jobs if j.get("status") == "running"]
        pending_conf = await asyncio.to_thread(container.db.get_latest_pending_confirmation, _DEFAULT_WEB_SESSION)

        return {
            "id": profile.id,
            "name": profile.name,
            "profession": profile.profession,
            "color": profile.color,
            "voice": profile.voice,
            "rate": profile.rate,
            "pitch": profile.pitch,
            "model": model_name,
            "thinking_level": thinking_level,
            "description": description,
            "skills": list(profile.skills),
            "tools": tools_meta,
            "custom_instructions": custom_instructions,
            "system_prompt_preview": prompt_preview,
            "learned_preferences": scoped_prefs,
            "live_jobs": agent_recent_jobs,
            "running_jobs": agent_running_jobs,
            "recent_traces": await asyncio.to_thread(container.db.list_turn_traces, agent_name=key, limit=10),
            "pending_confirmation": (
                {
                    "confirmation_id": pending_conf["id"],
                    "action_type": pending_conf["action_type"],
                    "summary_text": pending_conf["summary_text"],
                }
                if pending_conf
                else None
            ),
            "metrics": {
                "runs_count": metrics["runs_count"],
                "input_tokens": metrics["input_tokens"],
                "output_tokens": metrics["output_tokens"],
                "estimated_cost_usd": round(total_cost, 6),
                "by_model": metrics["by_model"],
                "recent_runs": metrics["recent_runs"],
                "recent_tools": metrics["recent_tools"],
            },
        }

    @app.patch("/api/agents/{agent_name}/prompt")
    async def patch_agent_prompt(agent_name: str, req: AgentPromptPatch) -> dict[str, Any]:
        key = agent_name.strip().lower()
        if key not in AGENT_CATALOG:
            raise HTTPException(status_code=404, detail=f"Agente desconocido: {agent_name}")

        def _save() -> str:
            saved = container.db.get_runtime_settings()
            existing = saved.get("agent_custom_prompts")
            merged = dict(existing) if isinstance(existing, dict) else {}
            cleaned = req.custom_instructions.strip()
            if cleaned:
                merged[key] = cleaned
            else:
                merged.pop(key, None)
            container.db.set_runtime_settings({"agent_custom_prompts": merged})
            return cleaned

        saved_text = await asyncio.to_thread(_save)
        return {"status": "ok", "agent": key, "custom_instructions": saved_text}

    @app.get("/api/repo/git")
    async def get_repo_git(
        path: str = Query(""),
        commit: str = Query(""),
    ) -> dict[str, Any]:
        return await asyncio.to_thread(container.engineer_service.get_repo_git_panel, path, commit)

    @app.get("/api/backend/overview")
    async def get_backend_overview() -> dict[str, Any]:
        raw = await asyncio.to_thread(container.db.get_backend_overview, 30)
        mem_snapshot = await asyncio.to_thread(container.memory_store.get_full_memory_snapshot)

        agent_summary: list[dict[str, Any]] = []
        total_in = 0
        total_out = 0
        total_cost = 0.0
        for row in raw["by_agent_model"]:
            aid = row["agent_name"]
            prof = get_agent_profile(aid)
            inp = int(row["input_tokens"])
            out = int(row["output_tokens"])
            cost = estimate_cost_usd(row["model_name"], inp, out)
            total_in += inp
            total_out += out
            total_cost += cost
            # Los subagentes (`subagent:<rol>`) no están en el catálogo: sin esto se rotulaban como
            # "Ian · Orquestador" y la tabla mostraba a Ian dos veces.
            is_sub = str(aid or "").startswith("subagent:")
            agent_summary.append(
                {
                    **row,
                    "display_name": (
                        str(aid).split(":", 1)[1].replace("-", " ").strip().capitalize() if is_sub else prof.name
                    ),
                    "profession": "Subagente" if is_sub else prof.profession,
                    "color": "#94A3B8" if is_sub else prof.color,
                    "estimated_cost_usd": cost,
                }
            )

        return {
            "services": {
                "llm_mode": "MockLLM ($0)" if container.settings.use_mock_llm else "Google GenAI",
                "google_mode": "Simulador" if container.settings.use_mock_google else "Google API Real",
                "telegram_configured": bool(container.settings.telegram_bot_token),
                "timezone": container.settings.timezone,
                "vault_path": str(container.settings.vault_path),
            },
            "totals": {
                "input_tokens": total_in,
                "output_tokens": total_out,
                "estimated_cost_usd": round(total_cost, 6),
                "total_messages": raw["total_messages"],
            },
            "by_agent_model": agent_summary,
            "recent_runs": raw["recent_runs"],
            "recent_tools": raw["recent_tools"],
            "recent_traces": await asyncio.to_thread(container.db.list_turn_traces, limit=20),
            "context_snapshot": (
                container.context_snapshot.get_snapshot() if container.context_snapshot is not None else {}
            ),
            "preferences": mem_snapshot.get("preferences", []),
            "history_preferences": mem_snapshot.get("history_preferences", []),
            "facts": mem_snapshot.get("facts", []),
            "history_facts": mem_snapshot.get("history_facts", []),
        }

    @app.get("/api/traces")
    async def get_turn_traces(
        session_id: str | None = Query(None),
        agent_name: str | None = Query(None),
        limit: int = Query(25, ge=1, le=100),
    ) -> dict[str, Any]:
        traces = await asyncio.to_thread(
            container.db.list_turn_traces,
            session_id=session_id,
            agent_name=agent_name,
            limit=limit,
        )
        return {"count": len(traces), "traces": traces}

    @app.get("/api/context-snapshot")
    async def get_context_snapshot() -> dict[str, Any]:
        if container.context_snapshot is None:
            return {"status": "disabled", "snapshot": {}}
        return {"status": "ok", "snapshot": container.context_snapshot.get_snapshot()}

    @app.post("/api/context-snapshot/refresh")
    async def refresh_context_snapshot() -> dict[str, Any]:
        if container.context_snapshot is None:
            raise HTTPException(status_code=503, detail="ContextSnapshot no inicializado.")
        snap = await asyncio.to_thread(container.context_snapshot.refresh, force=True)
        return {"status": "ok", "snapshot": snap}

    @app.get("/api/settings")
    async def get_settings(refresh_usage: bool = Query(False)) -> dict[str, Any]:
        return await asyncio.to_thread(_effective_runtime_settings, container, refresh_usage=refresh_usage)

    @app.patch("/api/settings")
    async def patch_settings(patch: RuntimeSettingsPatch) -> dict[str, Any]:
        updates: dict[str, Any] = {}
        if patch.design is not None or patch.theme is not None:
            saved_now = container.db.get_runtime_settings()
            if patch.design is not None and patch.design not in _VALID_DESIGNS:
                raise HTTPException(
                    status_code=400,
                    detail="Diseño inválido (usa uno de: " + ", ".join(_DESIGN_THEMES) + ").",
                )
            if patch.theme is not None and patch.theme not in _VALID_THEMES:
                raise HTTPException(
                    status_code=400,
                    detail="Tema inválido (usa uno de: " + ", ".join(sorted(_VALID_THEMES)) + ").",
                )
            # Solo `theme`: se valida contra el diseño guardado. Solo `design`: se conserva el tema
            # si es suyo; si no, cae al primero de ese diseño.
            design_in = patch.design if patch.design is not None else saved_now.get("design")
            theme_in = patch.theme if patch.theme is not None else saved_now.get("theme")
            design_eff, theme_eff = _resolve_design_theme(design_in, theme_in)
            updates["design"] = design_eff
            updates["theme"] = theme_eff

        if patch.voice_reply_policy is not None:
            if patch.voice_reply_policy not in _VALID_VOICE_POLICIES:
                raise HTTPException(status_code=400, detail="Política de voz inválida.")
            updates["voice_reply_policy"] = patch.voice_reply_policy

        if patch.writing_tone is not None:
            tone_clean = patch.writing_tone.strip().lower()
            if tone_clean not in _VALID_WRITING_TONES:
                raise HTTPException(status_code=400, detail="Tono inválido (usa 'cercano', 'equilibrado' o 'directo').")
            updates["writing_tone"] = tone_clean

        if patch.tts_max_chars is not None:
            val = max(100, min(2000, int(patch.tts_max_chars)))
            updates["tts_max_chars"] = val
            if hasattr(container.tts_provider, "max_chars"):
                setattr(container.tts_provider, "max_chars", val)

        if patch.max_history_messages is not None:
            val = max(2, min(50, int(patch.max_history_messages)))
            updates["max_history_messages"] = val
            container.orchestrator.max_history_messages = val

        if patch.max_tool_iterations is not None:
            val_steps = max(4, min(60, int(patch.max_tool_iterations)))
            updates["max_tool_iterations"] = val_steps
            container.orchestrator.max_tool_iterations = val_steps

        if patch.orchestrator_model is not None and patch.orchestrator_model.strip():
            m = resolve_model_alias(patch.orchestrator_model.strip())
            updates["orchestrator_model"] = m
            container.orchestrator.orchestrator_model = m

        if patch.specialist_model is not None and patch.specialist_model.strip():
            m = resolve_model_alias(patch.specialist_model.strip())
            updates["specialist_model"] = m
            for spec in container.orchestrator.specialists.values():
                spec.model_name = m

        if patch.agent_models is not None:
            saved_map = container.db.get_runtime_settings().get("agent_models", {})
            merged_map = dict(saved_map) if isinstance(saved_map, dict) else {}
            for aid, m in patch.agent_models.items():
                clean_m = resolve_model_alias(m.strip())
                if not clean_m:
                    continue
                if aid == "orchestrator":
                    container.orchestrator.orchestrator_model = clean_m
                    updates["orchestrator_model"] = clean_m
                    merged_map["orchestrator"] = clean_m
                elif aid in container.orchestrator.specialists:
                    container.orchestrator.specialists[aid].model_name = clean_m
                    merged_map[aid] = clean_m
            updates["agent_models"] = merged_map

        if patch.agent_thinking_levels is not None:
            saved_think = container.db.get_runtime_settings().get("agent_thinking_levels", {})
            merged_think = dict(saved_think) if isinstance(saved_think, dict) else {}
            valid_agents = {"orchestrator", *container.orchestrator.specialists.keys()}
            for aid, lvl in patch.agent_thinking_levels.items():
                if aid in valid_agents:
                    merged_think[aid] = normalize_thinking_level(lvl)
            updates["agent_thinking_levels"] = merged_think

        if patch.engineer_sdk_model is not None and patch.engineer_sdk_model.strip():
            updates["engineer_sdk_model"] = patch.engineer_sdk_model.strip()

        if patch.engineer_sdk_effort is not None:
            updates["engineer_sdk_effort"] = normalize_thinking_level(patch.engineer_sdk_effort)

        if patch.engineer_use_vertex is not None:
            updates["engineer_use_vertex"] = bool(patch.engineer_use_vertex)

        if patch.groq_api_key is not None:
            clean_groq = patch.groq_api_key.strip()
            updates["groq_api_key"] = clean_groq
            updater = getattr(container.orchestrator.llm_client, "update_provider_keys", None)
            if callable(updater):
                updater(groq_api_key=clean_groq or container.settings.groq_api_key)

        if patch.openrouter_api_key is not None:
            clean_or = patch.openrouter_api_key.strip()
            updates["openrouter_api_key"] = clean_or
            updater = getattr(container.orchestrator.llm_client, "update_provider_keys", None)
            if callable(updater):
                updater(openrouter_api_key=clean_or or container.settings.openrouter_api_key)

        if updates:
            await asyncio.to_thread(container.db.set_runtime_settings, updates)
        return await asyncio.to_thread(_effective_runtime_settings, container)

    @app.get("/api/notifications")
    async def get_notifications() -> dict[str, Any]:
        notif_data = await asyncio.to_thread(container.db.list_notifications, 50)
        reminders = await asyncio.to_thread(container.db.list_reminders, "")
        return {
            **notif_data,
            "reminders": reminders,
            # The web formats every date in the user's timezone (the calendar's), never the browser's.
            "timezone": str(getattr(container.settings, "timezone", "") or "UTC"),
        }

    # --- Web Push (installed app on the iPhone) ---------------------------------------------

    def _push_service():  # type: ignore[no-untyped-def]
        svc = getattr(container, "push_service", None)
        if svc is None:
            raise HTTPException(status_code=503, detail="Las notificaciones push no están disponibles.")
        return svc

    @app.get("/api/push/public-key")
    async def push_public_key() -> dict[str, Any]:
        svc = _push_service()
        return {"public_key": await asyncio.to_thread(lambda: svc.public_key)}

    @app.post("/api/push/subscribe")
    async def push_subscribe(
        payload: dict[str, Any], user_agent: str = Header(default="")
    ) -> dict[str, Any]:
        svc = _push_service()
        try:
            await asyncio.to_thread(svc.subscribe, payload, user_agent)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True}

    @app.post("/api/push/unsubscribe")
    async def push_unsubscribe(payload: dict[str, Any]) -> dict[str, Any]:
        svc = _push_service()
        await asyncio.to_thread(svc.unsubscribe, str(payload.get("endpoint") or ""))
        return {"ok": True}

    @app.post("/api/push/status")
    async def push_status(payload: dict[str, Any]) -> dict[str, Any]:
        svc = _push_service()
        endpoint = str(payload.get("endpoint") or "")
        subscribed = bool(endpoint) and await asyncio.to_thread(svc.has_subscription, endpoint)
        return {"subscribed": subscribed, "devices": len(await asyncio.to_thread(svc.subscriptions))}

    @app.post("/api/push/test")
    async def push_test() -> dict[str, Any]:
        svc = _push_service()
        result = await asyncio.to_thread(
            svc.send, "Ian", "¡Notificaciones activadas! Así te avisaré a partir de ahora.", tag="push-test"
        )
        if result["sent"] == 0:
            raise HTTPException(status_code=409, detail="No hay ningún dispositivo suscrito o el envío falló.")
        return result

    @app.post("/api/notifications/{notification_id}/read")
    async def mark_notification_read(notification_id: int) -> dict[str, Any]:
        await asyncio.to_thread(container.db.mark_notification_read, notification_id)
        return await asyncio.to_thread(container.db.list_notifications, 50)

    @app.post("/api/notifications/read-all")
    async def mark_all_notifications_read() -> dict[str, Any]:
        await asyncio.to_thread(container.db.mark_all_notifications_read)
        return await asyncio.to_thread(container.db.list_notifications, 50)

    # --- Gmail triage feedback: «No me interesa este remitente» ------------------------------

    muted_senders = MutedSenderStore(container.db)

    def _mute_sender_from_notification(notification_id: int, scope: str) -> dict[str, Any]:
        notif = container.db.get_notification(notification_id)
        if notif is None:
            raise HTTPException(status_code=404, detail="Aviso no encontrado.")
        event_uid = str(notif.get("event_uid") or "")
        if notif.get("kind") != "autonomy_gmail" or not event_uid.startswith("auto:gmail:important:"):
            raise HTTPException(status_code=400, detail="Este aviso no viene de un correo.")
        processed = container.db.get_external_event(event_uid.removeprefix("auto:"))
        raw_from = str((processed.get("metadata") or {}).get("from") or "")
        try:
            muted = muted_senders.mute(raw_from, scope=scope, source_notification_id=notification_id)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        container.db.mark_notification_read(notification_id)
        return {"muted": muted, **container.db.list_notifications(50)}

    @app.post("/api/notifications/{notification_id}/mute-sender")
    async def mute_notification_sender(
        notification_id: int,
        scope: Literal["address", "domain"] = Query("address"),
    ) -> dict[str, Any]:
        return await asyncio.to_thread(_mute_sender_from_notification, notification_id, scope)

    @app.get("/api/muted-senders")
    async def list_muted_senders() -> dict[str, Any]:
        return {"muted_senders": await asyncio.to_thread(muted_senders.list)}

    @app.delete("/api/muted-senders/{pattern}")
    async def unmute_sender(pattern: str) -> dict[str, Any]:
        if not await asyncio.to_thread(muted_senders.unmute, pattern):
            raise HTTPException(status_code=404, detail="Ese remitente no estaba silenciado.")
        return {"muted_senders": await asyncio.to_thread(muted_senders.list)}

    @app.post("/api/reminders/{reminder_id}/complete")
    async def complete_reminder_api(reminder_id: int) -> dict[str, Any]:
        res = await asyncio.to_thread(container.reminder_service.complete_reminder, str(reminder_id))
        if res.get("status") == "not_found":
            raise HTTPException(status_code=404, detail="Recordatorio no encontrado.")
        return res

    @app.get("/api/integrations/oauth")
    async def get_integrations_oauth_status() -> dict[str, Any]:
        sp = container.spotify_service
        st = container.strava_service
        gm = container.gmail_service
        ga = container.garmin_service
        return {
            "spotify": {
                "mode": "mock" if (sp is None or sp.use_mock) else "real",
                "configured": bool(sp and sp.client_id and sp.client_secret),
                "connected": bool(sp and (sp.use_mock or sp.token_path.exists())),
                "auth_url": sp.get_authorization_url("ian_spotify") if (sp and sp.client_id) else "",
                "redirect_uri": sp.redirect_uri if sp else "",
            },
            "strava": {
                "mode": "mock" if (st is None or st.use_mock) else "real",
                "configured": bool(st and st.client_id and st.client_secret),
                "connected": bool(st and (st.use_mock or st.token_path.exists())),
                "auth_url": st.get_authorization_url("ian_strava") if (st and st.client_id) else "",
                "redirect_uri": st.redirect_uri if st else "",
            },
            "gmail": gm.get_oauth_status() if gm is not None else {"mode": "mock", "connected": False},
            "garmin": ga.get_oauth_status() if ga is not None else {"mode": "mock", "connected": False},
        }

    @app.get("/callback/spotify")
    async def spotify_oauth_callback(code: str = Query(""), error: str = Query("")) -> HTMLResponse:
        if error or not code.strip():
            return HTMLResponse(
                f"<html><body style='background:#06080D;color:#FCA5A5;font-family:sans-serif;padding:32px'>"
                f"<h3>Spotify OAuth cancelado o inválido</h3><p>{html_lib.escape(error or 'Falta ?code=')}</p></body></html>",
                status_code=400,
            )
        sp = container.spotify_service
        if sp is None or not sp.client_id or not sp.client_secret:
            raise HTTPException(status_code=400, detail="Falta SPOTIFY_CLIENT_ID / SPOTIFY_CLIENT_SECRET.")
        await asyncio.to_thread(sp.exchange_code, code)
        return HTMLResponse(
            "<html><body style='background:#06080D;color:#A7F3D0;font-family:sans-serif;padding:32px'>"
            "<h2>Spotify conectado correctamente</h2>"
            "<p>Token OAuth2 guardado para Sofía. Ya puedes cerrar esta pestaña.</p></body></html>"
        )

    @app.get("/callback/strava")
    async def strava_oauth_callback(code: str = Query(""), error: str = Query("")) -> HTMLResponse:
        if error or not code.strip():
            return HTMLResponse(
                f"<html><body style='background:#06080D;color:#FCA5A5;font-family:sans-serif;padding:32px'>"
                f"<h3>Strava OAuth cancelado o inválido</h3><p>{html_lib.escape(error or 'Falta ?code=')}</p></body></html>",
                status_code=400,
            )
        st = container.strava_service
        if st is None or not st.client_id or not st.client_secret:
            raise HTTPException(status_code=400, detail="Falta STRAVA_CLIENT_ID / STRAVA_CLIENT_SECRET.")
        await asyncio.to_thread(st.exchange_code, code)
        return HTMLResponse(
            "<html><body style='background:#06080D;color:#FED7AA;font-family:sans-serif;padding:32px'>"
            "<h2>Strava conectado correctamente</h2>"
            "<p>Token OAuth2 guardado para Matías. Ya puedes cerrar esta pestaña.</p></body></html>"
        )

    def _autonomy_snapshot() -> dict[str, Any]:
        raw_cfg = container.db.get_autonomy_config()
        secret = str(raw_cfg.pop("webhook_secret", "") or "")
        calendars = [
            {"id": c.get("id", ""), "name": c.get("name", ""), "primary": bool(c.get("primary"))}
            for c in getattr(container.calendar_service, "calendars", [])
        ]
        recent = container.db.list_recent_external_events(limit=25)
        return {
            "config": {**raw_cfg, "has_webhook_secret": bool(secret)},
            "available_calendars": calendars,
            "recent_events": recent,
        }

    @app.get("/api/autonomy")
    async def get_autonomy_status() -> dict[str, Any]:
        return await asyncio.to_thread(_autonomy_snapshot)

    @app.patch("/api/autonomy")
    async def update_autonomy_config(payload: AutonomyUpdateRequest) -> dict[str, Any]:
        updates = payload.model_dump(exclude_none=True)
        if updates:
            await asyncio.to_thread(container.db.set_autonomy_config, updates)
        return await asyncio.to_thread(_autonomy_snapshot)

    @app.post("/api/autonomy/trigger/{trigger_name}")
    async def trigger_autonomy_workflow(
        trigger_name: str,
        force: bool = Query(True),
    ) -> dict[str, Any]:
        if container.autonomy_engine is None:
            raise HTTPException(status_code=503, detail="Autonomy engine no inicializado.")
        res = await container.autonomy_engine.trigger(trigger_name, force=force)
        snapshot = await asyncio.to_thread(_autonomy_snapshot)
        return {"result": res, **snapshot}

    @app.post("/api/webhooks/{source}")
    async def receive_external_webhook(
        source: str,
        force: bool = Query(False),
        token: str = Query(""),
        x_webhook_token: str = Header(default=""),
    ) -> dict[str, Any]:
        cfg = await asyncio.to_thread(container.db.get_autonomy_config)
        expected_secret = str(cfg.get("webhook_secret") or "").strip()
        if expected_secret:
            provided = (x_webhook_token or token or "").strip()
            if not provided or not hmac.compare_digest(provided, expected_secret):
                raise HTTPException(status_code=401, detail="Webhook token inválido.")
        if container.autonomy_engine is None:
            raise HTTPException(status_code=503, detail="Autonomy engine no inicializado.")

        src_clean = (source or "").strip().lower()
        mapping = {
            "garmin": "garmin_sync",
            "workout": "garmin_sync",
            "weather": "weather_check",
            "calendar": "weather_check",
            "gmail": "gmail_triage",
            "travel": "travel_email",
            "all": "all",
        }
        target_trigger = mapping.get(src_clean, "all")
        res = await container.autonomy_engine.trigger(target_trigger, force=force)
        return {"source": src_clean, "mapped_trigger": target_trigger, "result": res}

    # Feature routers (must be mounted before the SPA catch-all below)
    from src.interfaces.api_agent_activity import build_agent_activity_router
    from src.interfaces.api_agentic import build_agentic_router
    from src.interfaces.api_browser import build_browser_router
    from src.interfaces.api_chat_extras import build_chat_extras_router
    from src.interfaces.api_engineering import build_engineering_router
    from src.interfaces.api_life import build_life_router
    from src.interfaces.api_schedules import build_schedules_router
    from src.interfaces.api_shortcuts import build_shortcuts_router

    for build_router in (
        build_schedules_router,
        build_engineering_router,
        build_browser_router,
        build_life_router,
        build_agent_activity_router,
        build_chat_extras_router,
        build_shortcuts_router,
        build_agentic_router,
    ):
        app.include_router(build_router(container))

    @app.on_event("startup")
    async def _start_schedule_loop_without_telegram() -> None:
        # In production `src.main` owns the 45 s monitor loop (Telegram + schedules).
        # When the web runs alone (local dev), tick schedules here; results go to the web inbox.
        svc = getattr(container, "schedule_service", None)
        if svc is None or getattr(container, "schedule_loop_owner", ""):
            return
        container.schedule_loop_owner = "web"

        async def _tick() -> None:
            while True:
                try:
                    await svc.run_due(None)
                except Exception:
                    logger.exception("Error en el bucle de programación (web)")
                await asyncio.sleep(45.0)

        app.state.schedule_task = asyncio.create_task(_tick())

    # Serve built Vite SPA if present
    assets_dir = dist_dir / "assets"
    if assets_dir.exists():
        app.mount("/assets", _BuiltAssets(str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    async def serve_spa(full_path: str):
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Endpoint no encontrado.")
        if full_path:
            root_file = (dist_dir / full_path).resolve()
            if root_file.is_file() and root_file.is_relative_to(dist_dir.resolve()):
                media_type = _ROOT_FILE_TYPES.get(root_file.suffix)
                headers = {"Cache-Control": "no-cache"} if root_file.name in _NO_CACHE_FILES else None
                return FileResponse(str(root_file), media_type=media_type, headers=headers)
        index_file = dist_dir / "index.html"
        if index_file.exists():
            # Sin esto el navegador decide cuánto la guarda y, tras un despliegue, el móvil sigue con la versión vieja.
            return FileResponse(str(index_file), headers={"Cache-Control": "no-cache"})
        return HTMLResponse(
            "<html><body style='background:#06080D;color:#E5E7EB;font-family:sans-serif;padding:40px'>"
            "<h2>Ian Web UI aún no compilada</h2>"
            "<p>Ejecuta <code>npm run build</code> dentro de <code>web/</code> o levanta con Docker.</p>"
            "</body></html>",
            status_code=200,
        )

    return app
