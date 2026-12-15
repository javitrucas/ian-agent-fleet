"""Universal Google Antigravity SDK adapter allowing any fleet agent or orchestrator to run Antigravity models."""

from __future__ import annotations

import asyncio
import threading
import os
import importlib.util
import inspect
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, get_type_hints

from src.core.database import Database
from src.core.interfaces import PendingConfirmationInfo, ToolExecutionRecord, ToolSpec

logger = logging.getLogger(__name__)


def is_antigravity_model(model_name: str | None) -> bool:
    """Return True when `model_name` targets the Google Antigravity SDK (`gemini-4-hydrogen` or `antigravity/*`)."""
    clean = (model_name or "").strip().lower()
    if not clean:
        return False
    return clean.startswith("antigravity/") or "hydrogen" in clean


def normalize_antigravity_model_name(model_name: str) -> str:
    """Strip optional `antigravity/` prefix for `LocalAgentConfig(model=...)`."""
    clean = (model_name or "").strip()
    if clean.lower().startswith("antigravity/"):
        return clean.split("/", 1)[1].strip() or "gemini-4-hydrogen"
    return clean or "gemini-4-hydrogen"


# Antigravity reintenta los 503 por su cuenta con esperas crecientes (minutos) y sin límite: en un turno
# de chat eso dejaba la web colgada. Tope de tiempo por sesión; las tareas largas del Taller pasan el suyo.
CHAT_TIMEOUT_SEC = float(os.getenv("ANTIGRAVITY_CHAT_TIMEOUT_SEC", "75") or 75)


UNAVAILABLE_ABORT_AFTER = 2  # 503 seguidos antes de abandonar la sesión


class AntigravityUnavailableError(RuntimeError):
    """El modelo de Antigravity está saturado (503)."""


class _UnavailableWatcher(logging.Handler):
    def __init__(self, thread_id: int) -> None:
        super().__init__(level=logging.WARNING)
        self.thread_id = thread_id
        self.count = 0

    def emit(self, record: logging.LogRecord) -> None:
        if record.thread != self.thread_id:
            return
        msg = record.getMessage().lower()
        if "503" in msg and ("high demand" in msg or "unavailable" in msg or "system step error" in msg):
            self.count += 1


class AntigravityTimeoutError(TimeoutError):
    """La sesión de Antigravity no terminó a tiempo (modelo saturado o colgado)."""


def _run_coro_sync(coro_fn: Callable[[], Any], *, timeout: float = 180.0) -> Any:
    """Run an async coroutine safely whether or not an event loop is already active, always with a timeout."""

    async def _bounded() -> Any:
        try:
            return await asyncio.wait_for(coro_fn(), timeout=timeout)
        except asyncio.TimeoutError as exc:
            raise AntigravityTimeoutError(
                f"timeout: Antigravity no respondió en {int(timeout)} s (modelo no disponible o saturado)"
            ) from exc

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(_bounded())
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(lambda: asyncio.run(_bounded())).result(timeout=timeout + 15)


def _build_callable_from_toolspec(
    spec: ToolSpec,
    *,
    agent_name: str,
    session_id: str,
    turn_id: str,
    db: Database,
    on_event: Callable[[dict[str, Any]], None] | None,
    tools_executed: list[ToolExecutionRecord],
    pending_confirmations: list[PendingConfirmationInfo],
) -> Callable[..., dict[str, Any]]:
    """Wrap a `ToolSpec` as a typed Python callable inspectable by `google.antigravity` ToolRunner."""
    props = spec.parameters.get("properties", {}) if isinstance(spec.parameters, dict) else {}
    required = set(spec.parameters.get("required", [])) if isinstance(spec.parameters, dict) else set()

    # Preserve exact parameter names & sensible defaults from ToolSpec JSON Schema / target signature
    json_type_map: dict[str, Any] = {
        "string": str,
        "integer": int,
        "number": float,
        "boolean": bool,
        "array": list,
        "object": dict,
    }
    try:
        orig_sig = inspect.signature(spec.func)
    except (ValueError, TypeError):
        orig_sig = None

    try:
        resolved_hints = get_type_hints(spec.func)
    except Exception:
        resolved_hints = {}

    wrapped_annotations: dict[str, Any] = {}
    params: list[inspect.Parameter] = []
    if orig_sig is not None and len(orig_sig.parameters) > 0:
        for pname, p in orig_sig.parameters.items():
            if p.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
                continue
            ann = resolved_hints.get(pname)
            if ann is None or isinstance(ann, str):
                if p.annotation is not inspect.Parameter.empty and not isinstance(p.annotation, str):
                    ann = p.annotation
                else:
                    ann = json_type_map.get(str(props.get(pname, {}).get("type", "string")).lower(), str)
            wrapped_annotations[pname] = ann
            params.append(
                inspect.Parameter(
                    pname,
                    inspect.Parameter.KEYWORD_ONLY if len(orig_sig.parameters) > 1 else inspect.Parameter.POSITIONAL_OR_KEYWORD,
                    default=p.default,
                    annotation=ann,
                )
            )
    else:
        for pname, pdef in props.items():
            ann = json_type_map.get(str(pdef.get("type", "string")).lower(), str)
            wrapped_annotations[pname] = ann
            default = inspect.Parameter.empty if pname in required else None
            params.append(
                inspect.Parameter(
                    pname,
                    inspect.Parameter.POSITIONAL_OR_KEYWORD,
                    default=default,
                    annotation=ann,
                )
            )

    def _wrapped(**kwargs: Any) -> dict[str, Any]:
        if on_event is not None:
            on_event({"type": "tool_call", "agent": agent_name, "tool": spec.name})
        try:
            raw_result = spec.func(**kwargs)
            payload = raw_result if isinstance(raw_result, dict) else {"result": raw_result}
            status = str(payload.get("status", "ok"))
        except Exception as exc:
            logger.exception("Error ejecutando herramienta %s vía Antigravity SDK en %s", spec.name, agent_name)
            payload = {"status": "error", "message": str(exc)}
            status = "error"

        if on_event is not None:
            on_event({"type": "tool_result", "agent": agent_name, "tool": spec.name, "status": status})

        if payload.get("status") == "confirmation_required" and "confirmation_id" in payload:
            conf_id = int(payload["confirmation_id"])
            row = db.get_pending_confirmation(conf_id, session_id=session_id)
            pending_confirmations.append(
                PendingConfirmationInfo(
                    confirmation_id=conf_id,
                    action_type=row["action_type"] if row else spec.name,
                    summary_text=row["summary_text"] if row else payload.get("message", ""),
                )
            )

        preview = json.dumps(payload, ensure_ascii=False, default=str)[:800]
        db.log_tool_call(
            session_id=session_id,
            turn_id=turn_id,
            agent_name=agent_name,
            tool_name=spec.name,
            arguments=kwargs,
            result_preview=preview,
            status=status,
        )
        tools_executed.append(
            ToolExecutionRecord(
                agent_name=agent_name,
                tool_name=spec.name,
                arguments=kwargs,
                result_preview=preview,
                status=status,
            )
        )
        return payload

    wrapped_annotations["return"] = dict[str, Any]
    _wrapped.__name__ = spec.name
    _wrapped.__doc__ = spec.description or spec.name
    _wrapped.__annotations__ = wrapped_annotations
    _wrapped.__signature__ = inspect.Signature(parameters=params, return_annotation=dict[str, Any])  # type: ignore[attr-defined]
    return _wrapped


def run_agent_via_antigravity_sdk(
    *,
    agent_name: str,
    model_name: str,
    api_key: str,
    use_vertex: bool,
    workspace_path: Path,
    system_instruction: str,
    prompt_text: str,
    tools: list[ToolSpec],
    session_id: str,
    turn_id: str,
    db: Database,
    on_event: Callable[[dict[str, Any]], None] | None = None,
    timeout_sec: float | None = None,
) -> dict[str, Any]:
    """Run one agent/orchestrator turn using `google.antigravity.Agent` with the agent's exact fleet tools."""
    if importlib.util.find_spec("google.antigravity") is None:
        raise RuntimeError("El paquete `google-antigravity` no está instalado.")

    from google.antigravity import Agent, BuiltinTools, CapabilitiesConfig, LocalAgentConfig
    from google.antigravity.hooks import policy

    tools_executed: list[ToolExecutionRecord] = []
    pending_confirmations: list[PendingConfirmationInfo] = []

    sdk_tools = [
        _build_callable_from_toolspec(
            spec,
            agent_name=agent_name,
            session_id=session_id,
            turn_id=turn_id,
            db=db,
            on_event=on_event,
            tools_executed=tools_executed,
            pending_confirmations=pending_confirmations,
        )
        for spec in tools
    ]

    effective_model = normalize_antigravity_model_name(model_name)

    async def _run() -> dict[str, Any]:
        # Strip all built-in filesystem/shell tools so each fleet agent only sees its own curated ToolSpecs
        caps = CapabilitiesConfig(
            disabled_tools=BuiltinTools.default(),
        )
        cfg_kwargs: dict[str, Any] = {
            "system_instructions": system_instruction,
            "workspaces": [str(workspace_path)],
            "capabilities": caps,
            "tools": sdk_tools,
            "policies": [policy.confirm_run_command()],
            "api_key": api_key,
            "model": effective_model,
        }
        if use_vertex:
            cfg_kwargs["vertex"] = True

        config = LocalAgentConfig(**cfg_kwargs)
        text_parts: list[str] = []
        usage = None
        async with Agent(config) as agent:
            response = await agent.chat(prompt_text)
            async for delta in response:
                text_parts.append(str(delta))
            usage = getattr(response, "_usage_metadata", None)

        in_tok = int(getattr(usage, "input_tokens", 0) or 0) if usage else 0
        out_tok = int(getattr(usage, "output_tokens", 0) or 0) if usage else 0
        return {
            "reply": "".join(text_parts).strip() or "Tarea completada.",
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "tools_executed": tools_executed,
            "pending_confirmations": pending_confirmations,
        }

    async def _run_watched() -> dict[str, Any]:
        """Corta en cuanto el SDK informa de 503 repetidos (modelo saturado) en vez de esperar al tope."""
        watcher = _UnavailableWatcher(threading.get_ident())
        root = logging.getLogger()
        root.addHandler(watcher)
        task = asyncio.ensure_future(_run())
        try:
            while not task.done():
                await asyncio.sleep(0.5)
                if watcher.count >= UNAVAILABLE_ABORT_AFTER:
                    task.cancel()
                    raise AntigravityUnavailableError(
                        f"503 unavailable: {effective_model} saturado (high demand) en Antigravity"
                    )
            return task.result()
        finally:
            root.removeHandler(watcher)
            if not task.done():
                task.cancel()

    return _run_coro_sync(_run_watched, timeout=float(timeout_sec or CHAT_TIMEOUT_SEC))
