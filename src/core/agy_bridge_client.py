"""Client inside the app/Docker for calling the Host Antigravity CLI (`agy`) Bridge.

Supports `agy-cli/<model>` targets across Ian and all specialists with a bounded ReAct
JSON tool-calling loop so `agy` can invoke local fleet tools cleanly.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Callable

from src.core.agent_catalog import infer_effort_for_model
from src.core.database import Database
from src.core.interfaces import PendingConfirmationInfo, ToolExecutionRecord, ToolSpec

logger = logging.getLogger(__name__)

_JSON_BLOCK_RE = re.compile(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```", re.IGNORECASE)
_CLIENT_USAGE_LOCK = threading.Lock()
_CLIENT_USAGE_CACHE: dict[str, Any] = {"ts": 0.0, "data": None}


def is_agy_cli_model(model_name: str | None) -> bool:
    """Return True when `model_name` targets the Host Antigravity CLI Bridge (`agy-cli/...`)."""
    clean = (model_name or "").strip().lower()
    return clean.startswith("agy-cli/") or clean == "agy-cli"


def normalize_agy_cli_model(model_name: str | None) -> str:
    """Strip `agy-cli/` prefix; return empty string for `default`."""
    clean = (model_name or "").strip()
    if clean.lower() in {"agy-cli", "agy-cli/default"}:
        return ""
    if clean.lower().startswith("agy-cli/"):
        val = clean.split("/", 1)[1].strip()
        return "" if val.lower() == "default" else val
    return clean


def check_agy_bridge_health(bridge_url: str, token: str = "", timeout_sec: float = 1.2) -> dict[str, Any]:
    """Check whether the host Antigravity CLI bridge is reachable and `agy` is installed."""
    url = (bridge_url or "").strip().rstrip("/")
    if not url:
        return {
            "reachable": False,
            "agy_installed": False,
            "bridge_url": "",
            "message": "AGY_BRIDGE_URL no está configurada.",
        }
    req = urllib.request.Request(f"{url}/health", method="GET")
    if token:
        req.add_header("X-Bridge-Token", token)
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return {
            "reachable": True,
            "agy_installed": bool(data.get("agy_installed")),
            "bridge_url": url,
            "message": str(data.get("message") or "Puente conectado."),
        }
    except Exception as exc:
        return {
            "reachable": False,
            "agy_installed": False,
            "bridge_url": url,
            "message": f"Puente host inactivo ({exc}). Lanza scripts/start_agy_bridge.ps1 en Windows.",
        }


def fetch_agy_bridge_usage(
    bridge_url: str,
    token: str = "",
    *,
    force_refresh: bool = False,
    timeout_sec: float = 4.0,
) -> dict[str, Any]:
    """Fetch live `agy usage --json` quotas from the host bridge with short caching."""
    url = (bridge_url or "").strip().rstrip("/")
    if not url:
        return {"status": "unconfigured", "groups": [], "message": "AGY_BRIDGE_URL no configurada."}

    now = time.monotonic()
    with _CLIENT_USAGE_LOCK:
        cached = _CLIENT_USAGE_CACHE["data"]
        if not force_refresh and cached is not None and (now - float(_CLIENT_USAGE_CACHE["ts"])) < 20.0:
            return cached

    req_url = f"{url}/usage{'?refresh=1' if force_refresh else ''}"
    req = urllib.request.Request(req_url, method="GET")
    if token:
        req.add_header("X-Bridge-Token", token)

    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if isinstance(data, dict):
            with _CLIENT_USAGE_LOCK:
                _CLIENT_USAGE_CACHE["ts"] = time.monotonic()
                _CLIENT_USAGE_CACHE["data"] = data
            return data
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return {
                "status": "bridge_needs_restart",
                "groups": [],
                "message": "Reinicia scripts/start_agy_bridge.ps1 en Windows para activar /usage en vivo.",
            }
        return {"status": "error", "groups": [], "message": f"HTTP {exc.code} al consultar /usage"}
    except Exception as exc:
        return {"status": "offline", "groups": [], "message": f"Puente offline: {exc}"}

    return {"status": "empty", "groups": []}


def call_agy_bridge_prompt(
    *,
    bridge_url: str,
    prompt: str,
    model: str = "",
    effort: str = "low",
    token: str = "",
    timeout_sec: float = 180.0,
) -> dict[str, Any]:
    """Send a single headless prompt to the host `agy` bridge and return parsed JSON."""
    url = (bridge_url or "").strip().rstrip("/")
    if not url:
        raise RuntimeError("AGY_BRIDGE_URL no configurada.")

    body = json.dumps(
        {
            "prompt": prompt,
            "model": model,
            "effort": effort,
            "timeout_sec": int(timeout_sec),
        },
        ensure_ascii=False,
    ).encode("utf-8")
    req = urllib.request.Request(
        f"{url}/run",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    if token:
        req.add_header("X-Bridge-Token", token)

    try:
        with urllib.request.urlopen(req, timeout=timeout_sec + 5.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw_err = exc.read().decode("utf-8", "ignore")
        try:
            err_json = json.loads(raw_err)
            msg = err_json.get("message") or raw_err
        except json.JSONDecodeError:
            msg = raw_err or str(exc)
        raise RuntimeError(f"Error en puente Antigravity CLI ({exc.code}): {msg}") from exc
    except Exception as exc:
        raise RuntimeError(f"No se pudo conectar al puente Antigravity CLI ({url}): {exc}") from exc

    if data.get("status") != "ok":
        raise RuntimeError(str(data.get("message") or "Error desconocido en `agy` CLI"))
    return data


def _extract_tool_call(text: str) -> tuple[str, dict[str, Any]] | None:
    """Parse an optional `{\"tool_call\": {\"name\": ..., \"args\": {...}}}` block from model text."""
    raw = (text or "").strip()
    if not raw or '"tool_call"' not in raw:
        return None

    candidates: list[str] = []
    for match in _JSON_BLOCK_RE.finditer(raw):
        candidates.append(match.group(1))
    if raw.startswith("{") and raw.endswith("}"):
        candidates.append(raw)
    else:
        start = raw.find("{")
        end = raw.rfind("}")
        if start != -1 and end > start:
            candidates.append(raw[start : end + 1])

    for cand in candidates:
        try:
            obj = json.loads(cand)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and isinstance(obj.get("tool_call"), dict):
            tc = obj["tool_call"]
            name = str(tc.get("name") or "").strip()
            args = tc.get("args") if isinstance(tc.get("args"), dict) else {}
            if name:
                return name, args
    return None


def _format_tools_brief(tools: list[ToolSpec]) -> str:
    if not tools:
        return "(Sin herramientas disponibles para este turno)."
    items = []
    for t in tools:
        params = t.parameters.get("properties", {}) if isinstance(t.parameters, dict) else {}
        required = t.parameters.get("required", []) if isinstance(t.parameters, dict) else []
        arg_desc = ", ".join(
            f"{k}{'*' if k in required else ''}: {v.get('type', 'string')}"
            for k, v in params.items()
        )
        items.append(f"- `{t.name}({arg_desc})`: {t.description}")
    return "\n".join(items)


def run_agent_via_agy_bridge(
    *,
    bridge_url: str,
    bridge_token: str,
    agent_name: str,
    model_name: str,
    system_instruction: str,
    prompt_text: str,
    tools: list[ToolSpec],
    session_id: str,
    turn_id: str,
    db: Database,
    max_iterations: int = 5,
    effort: str = "auto",
    on_event: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Run an agent turn through the Host `agy` CLI bridge with full ReAct fleet tool support."""
    cli_model = normalize_agy_cli_model(model_name)
    clean_effort = (effort or "").strip().lower()
    if clean_effort in ("none", "low", "medium", "high", "xhigh", "max"):
        resolved_effort = clean_effort
    else:
        resolved_effort = infer_effort_for_model(cli_model, default="low")
    tool_map = {t.name: t for t in tools}
    tools_executed: list[ToolExecutionRecord] = []
    pending_confirmations: list[PendingConfirmationInfo] = []
    total_in = 0
    total_out = 0
    scratchpad: list[str] = []

    tools_guide = _format_tools_brief(tools)
    final_reply = ""

    for _ in range(max(1, max_iterations)):
        tool_protocol = (
            "\n\nPROTOCOLO DE HERRAMIENTAS DE LA FLOTA:\n"
            f"{tools_guide}\n"
            "Si necesitas ejecutar una herramienta de la lista, responde ÚNICAMENTE con un JSON válido:\n"
            '```json\n{"tool_call": {"name": "nombre_herramienta", "args": {...}}}\n```\n'
            "Cuando ya tengas toda la información (o no necesites herramientas), responde directamente al usuario en español sin formato JSON."
            if tools
            else ""
        )
        history_block = (
            "\n\nEJECUCIÓN PREVIA DE HERRAMIENTAS EN ESTE TURNO:\n" + "\n".join(scratchpad)
            if scratchpad
            else ""
        )
        composed_prompt = (
            f"INSTRUCCIONES DEL SISTEMA:\n{system_instruction}"
            f"{tool_protocol}\n\n"
            f"PETICIÓN / CONTEXTO:\n{prompt_text}"
            f"{history_block}"
        )

        res = call_agy_bridge_prompt(
            bridge_url=bridge_url,
            prompt=composed_prompt,
            model=cli_model,
            effort=resolved_effort,
            token=bridge_token,
        )
        total_in += int(res.get("input_tokens") or 0)
        total_out += int(res.get("output_tokens") or 0)
        raw_reply = str(res.get("reply") or "").strip()

        parsed_call = _extract_tool_call(raw_reply) if tools else None
        if parsed_call is None:
            final_reply = raw_reply or "Listo."
            break

        tool_name, tool_args = parsed_call
        if on_event is not None:
            on_event({"type": "tool_call", "agent": agent_name, "tool": tool_name})

        spec = tool_map.get(tool_name)
        if spec is None:
            payload: dict[str, Any] = {"status": "error", "message": f"Herramienta desconocida: {tool_name}"}
            status = "error"
        else:
            try:
                raw_result = spec.func(**tool_args)
                payload = raw_result if isinstance(raw_result, dict) else {"result": raw_result}
                status = str(payload.get("status", "ok"))
            except Exception as exc:
                logger.exception("Error ejecutando %s vía Puente Antigravity CLI", tool_name)
                payload = {"status": "error", "message": str(exc)}
                status = "error"

        if on_event is not None:
            on_event({"type": "tool_result", "agent": agent_name, "tool": tool_name, "status": status})

        if payload.get("status") == "confirmation_required" and "confirmation_id" in payload:
            conf_id = int(payload["confirmation_id"])
            row = db.get_pending_confirmation(conf_id, session_id=session_id)
            pending_confirmations.append(
                PendingConfirmationInfo(
                    confirmation_id=conf_id,
                    action_type=row["action_type"] if row else tool_name,
                    summary_text=row["summary_text"] if row else payload.get("message", ""),
                )
            )

        preview = json.dumps(payload, ensure_ascii=False, default=str)[:1200]
        db.log_tool_call(
            session_id=session_id,
            turn_id=turn_id,
            agent_name=agent_name,
            tool_name=tool_name,
            arguments=tool_args,
            result_preview=preview[:800],
            status=status,
        )
        tools_executed.append(
            ToolExecutionRecord(
                agent_name=agent_name,
                tool_name=tool_name,
                arguments=tool_args,
                result_preview=preview[:800],
                status=status,
            )
        )
        scratchpad.append(f"- Llamaste `{tool_name}({json.dumps(tool_args, ensure_ascii=False)})` -> {preview}")
    else:
        final_reply = "Alcancé el límite de pasos para esta consulta; prueba a concretar un poco más."

    return {
        "reply": final_reply,
        "input_tokens": total_in,
        "output_tokens": total_out,
        "tools_executed": tools_executed,
        "pending_confirmations": pending_confirmations,
    }
