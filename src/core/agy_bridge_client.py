"""Client inside the app/Docker for calling the Host Antigravity CLI (`agy`) Bridge.

Supports `agy-cli/<model>` targets across Ian and all specialists with a bounded ReAct
JSON tool-calling loop so `agy` can invoke local fleet tools cleanly.
"""

from __future__ import annotations

import contextvars
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from threading import Thread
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
            "images": bool(data.get("images")),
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
        if not force_refresh and _CLIENT_USAGE_CACHE.get("url") == url and cached is not None and (now - float(_CLIENT_USAGE_CACHE["ts"])) < 20.0:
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
                _CLIENT_USAGE_CACHE["url"] = url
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


class AgyQuotaGate:
    """Preselects only subscription-backed models with confirmed quota."""

    def __init__(self, bridge_url: str, token: str = "") -> None:
        self.bridge_url = bridge_url
        self.token = token
        self._lock = threading.Lock()
        self._known: dict[str, tuple[bool, float]] = {}
        self._refreshing = False
        self._pending_quota_failures: set[str] = set()

    @staticmethod
    def _group(model: str) -> str:
        name = normalize_agy_cli_model(model).lower()
        if name.startswith(("claude-", "gpt-")):
            return "3p"
        if name.startswith(("gemini-", "orchestrator-")):
            return "gemini"
        return ""

    @staticmethod
    def _active_buckets(usage: dict[str, Any], group: str) -> list[dict[str, Any]]:
        if usage.get("status") != "ok":
            return []
        return [
            bucket
            for entry in usage.get("groups", [])
            for bucket in entry.get("buckets", [])
            if str(bucket.get("id", "")).startswith(group + "-")
            and not bucket.get("disabled")
            and isinstance(bucket.get("remaining_pct"), (int, float))
        ]

    @staticmethod
    def _reset_after(buckets: list[dict[str, Any]], default: float) -> float:
        next_check = default
        for bucket in buckets:
            try:
                reset = datetime.fromisoformat(str(bucket.get("reset_time", "")).replace("Z", "+00:00"))
            except ValueError:
                continue
            if reset.tzinfo is not None:
                next_check = max(next_check, reset.timestamp())
        return next_check

    def is_available(self, model: str) -> bool:
        group = self._group(model)
        if not group or not self.bridge_url:
            return False
        with self._lock:
            now = time.time()
            allowed, until = self._known.get(group, (False, 0.0))
            if now < until:
                return allowed
            self._schedule_refresh_locked()
            return False

    def _schedule_refresh_locked(self) -> None:
        if not self._refreshing:
            self._refreshing = True
            Thread(target=self._refresh, name="ian-agy-quota", daemon=True).start()

    def _refresh(self) -> None:
        while True:
            with self._lock:
                failed = self._pending_quota_failures
                self._pending_quota_failures = set()
            try:
                usage = fetch_agy_bridge_usage(self.bridge_url, self.token, force_refresh=bool(failed))
                buckets_by_group = {group: self._active_buckets(usage, group) for group in ("gemini", "3p")}
            except Exception:
                logger.warning("No se pudo actualizar la cuota de Antigravity.", exc_info=True)
                buckets_by_group = {"gemini": [], "3p": []}
            with self._lock:
                now = time.time()
                for group, buckets in buckets_by_group.items():
                    _, until = self._known.get(group, (False, 0.0))
                    exhausted = [bucket for bucket in buckets if bucket["remaining_pct"] <= 0]
                    if group in failed:
                        self._known[group] = (False, self._reset_after(exhausted, until))
                    elif now >= until:
                        next_check = self._reset_after(exhausted, now + (20 if buckets else 30))
                        self._known[group] = (bool(buckets) and not exhausted, next_check)
                if not self._pending_quota_failures:
                    self._refreshing = False
                    return

    def record_failure(self, model: str, error: Exception) -> None:
        """Invalidate the group's positive snapshot immediately."""
        group = self._group(model)
        if not group or not self.bridge_url:
            return
        exhausted = any(marker in str(error).lower() for marker in ("429", "quota", "resource_exhausted"))
        with self._lock:
            _, current_until = self._known.get(group, (False, 0.0))
            retry = max(current_until, time.time() + (60 if exhausted else 30))
            self._known[group] = (False, retry)
            if exhausted:
                self._pending_quota_failures.add(group)
                self._schedule_refresh_locked()


def call_agy_bridge_prompt(
    *,
    bridge_url: str,
    prompt: str,
    model: str = "",
    effort: str = "low",
    use_repo_cwd: bool = False,
    token: str = "",
    timeout_sec: float = 180.0,
    image_b64: str = "",
) -> dict[str, Any]:
    """Send a single headless prompt to the host `agy` bridge and return parsed JSON.

    `image_b64` (JPEG) is placed by the bridge as `./imagen.jpg` in a throwaway working directory.
    """
    url = (bridge_url or "").strip().rstrip("/")
    if not url:
        raise RuntimeError("AGY_BRIDGE_URL no configurada.")

    body = json.dumps(
        {
            "prompt": prompt,
            "model": model,
            "effort": effort,
            "use_repo_cwd": bool(use_repo_cwd),
            "timeout_sec": int(timeout_sec),
            **({"image_b64": image_b64} if image_b64 else {}),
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


def _extract_tool_calls(text: str) -> list[tuple[str, dict[str, Any]]]:
    """Parse one `{"tool_call": ...}` or batched `{"tool_calls": [...]}` JSON block from model text."""
    raw = (text or "").strip()
    if not raw or ('"tool_call"' not in raw and '"tool_calls"' not in raw):
        return []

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
        if not isinstance(obj, dict):
            continue
        if isinstance(obj.get("tool_calls"), list):
            batch: list[tuple[str, dict[str, Any]]] = []
            for item in obj["tool_calls"]:
                if not isinstance(item, dict):
                    continue
                name = str(item.get("name") or "").strip()
                args = item.get("args") if isinstance(item.get("args"), dict) else {}
                if name:
                    batch.append((name, args))
            if batch:
                return batch
        if isinstance(obj.get("tool_call"), dict):
            tc = obj["tool_call"]
            name = str(tc.get("name") or "").strip()
            args = tc.get("args") if isinstance(tc.get("args"), dict) else {}
            if name:
                return [(name, args)]
    return []


def _extract_tool_call(text: str) -> tuple[str, dict[str, Any]] | None:
    calls = _extract_tool_calls(text)
    return calls[0] if calls else None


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
    bridge_error: Exception | None = None

    for _ in range(max(1, max_iterations)):
        tool_protocol = (
            "\n\nPROTOCOLO DE HERRAMIENTAS DE LA FLOTA:\n"
            f"{tools_guide}\n"
            "Si necesitas ejecutar una herramienta de la lista, responde ÚNICAMENTE con JSON válido:\n"
            '```json\n{"tool_call": {"name": "nombre_herramienta", "args": {...}}}\n```\n'
            'Si necesitas lanzar varias herramientas independientes a la vez en paralelo, usa:\n'
            '```json\n{"tool_calls": [{"name": "t1", "args": {...}}, {"name": "t2", "args": {...}}]}\n```\n'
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

        try:
            res = call_agy_bridge_prompt(
                bridge_url=bridge_url,
                prompt=composed_prompt,
                model=cli_model,
                effort=resolved_effort,
                use_repo_cwd=False,
                token=bridge_token,
            )
        except Exception as exc:
            if not tools_executed:
                raise
            steps = "\n".join(f"- {entry.tool_name} ({entry.status})" for entry in tools_executed)
            final_reply = f"El modelo se interrumpió después de estas llamadas de herramienta:\n{steps}"
            bridge_error = exc
            break
        total_in += int(res.get("input_tokens") or 0)
        total_out += int(res.get("output_tokens") or 0)
        raw_reply = str(res.get("reply") or "").strip()

        parsed_calls = _extract_tool_calls(raw_reply) if tools else []
        if not parsed_calls:
            final_reply = raw_reply or "Listo."
            break

        def _exec_bridge_tool(t_name: str, t_args: dict[str, Any]) -> tuple[dict[str, Any], str]:
            if on_event is not None:
                on_event({"type": "tool_call", "agent": agent_name, "tool": t_name})
            spec = tool_map.get(t_name)
            if spec is None:
                payload: dict[str, Any] = {"status": "error", "message": f"Herramienta desconocida: {t_name}"}
                status = "error"
            else:
                try:
                    raw_result = spec.func(**t_args)
                    payload = raw_result if isinstance(raw_result, dict) else {"result": raw_result}
                    status = str(payload.get("status", "ok"))
                except Exception as exc:
                    logger.exception("Error ejecutando %s vía Puente Antigravity CLI", t_name)
                    payload = {"status": "error", "message": str(exc)}
                    status = "error"
            if on_event is not None:
                on_event({"type": "tool_result", "agent": agent_name, "tool": t_name, "status": status})
            return payload, status

        if len(parsed_calls) > 1:
            with ThreadPoolExecutor(max_workers=min(4, len(parsed_calls))) as pool:
                futs = [
                    pool.submit(contextvars.copy_context().run, _exec_bridge_tool, tn, ta)
                    for tn, ta in parsed_calls
                ]
                outcomes = [f.result() for f in futs]
        else:
            outcomes = [_exec_bridge_tool(parsed_calls[0][0], parsed_calls[0][1])]

        for (tool_name, tool_args), (payload, status) in zip(parsed_calls, outcomes, strict=True):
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
        "bridge_error": bridge_error,
    }
