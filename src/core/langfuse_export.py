"""Export turn traces to Langfuse over OTLP/HTTP (JSON), without extra dependencies.

Langfuse removed its legacy ``/api/public/ingestion`` trace API on 2026-11-16; the supported
path is the OpenTelemetry endpoint ``/api/public/otel/v1/traces``. Each conversation turn
becomes one trace: a root span (the user turn) with one child observation per recorded span
(routing, LLM generations with model + token usage, tool calls, agents).

Enable with LANGFUSE_HOST, LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY in ``.env``.
Exports run on a background thread and never block or break a turn.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import queue
import re
import secrets
import time
import threading
import urllib.request
from typing import Any

logger = logging.getLogger(__name__)

_KIND_TO_OBSERVATION = {
    "llm": "generation",
    "tool": "tool",
    "agent": "agent",
    "routing": "span",
    "tts": "span",
    "event": "event",
}
_MAX_IO_CHARS = 12_000


def _attr(key: str, value: Any) -> dict[str, Any]:
    if isinstance(value, bool):
        return {"key": key, "value": {"boolValue": value}}
    if isinstance(value, int):
        return {"key": key, "value": {"intValue": str(value)}}
    if isinstance(value, float):
        return {"key": key, "value": {"doubleValue": value}}
    return {"key": key, "value": {"stringValue": str(value)}}


_SECRET_PATTERNS = (
    re.compile(r"ghp_[A-Za-z0-9]{20,}"),
    re.compile(r"gh[ousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"\b(?:pk|sk)-lf-[A-Za-z0-9-]{8,}"),
    re.compile(r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}"),
    re.compile(r"AIza[0-9A-Za-z_-]{30,}"),
    re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}"),
)

_ERROR_STATUSES = {"error", "loop_prevented", "conflict_detected", "failed", "timeout"}
_SCHEDULE_NAME_RE = re.compile(r"«([^»]{1,80})»")
TRACE_USER_ID = "javi"


def redact_secrets(text: Any) -> str:
    """Mask API keys / tokens so they never leave the box inside a trace."""
    out = "" if text is None else str(text)
    for pat in _SECRET_PATTERNS:
        out = pat.sub("[REDACTED]", out)
    return out


def _io(value: Any) -> str:
    """Input or output of a span as bounded JSON without secrets."""
    text = redact_secrets(json.dumps(value, ensure_ascii=False, default=str))
    return text if len(text) <= _MAX_IO_CHARS else json.dumps(text[:_MAX_IO_CHARS] + "…", ensure_ascii=False)


def media_token(jpeg: bytes) -> str:
    """Reference Langfuse shows as an image. The id is derived from the content, as its SDKs do."""
    digest = base64.b64encode(hashlib.sha256(jpeg).digest()).decode()
    media_id = digest.replace("+", "-").replace("/", "_")[:22]
    return f"@@@langfuseMedia:type=image/jpeg|id={media_id}|source=bytes@@@"


def _channel(session_id: str) -> str:
    head = (session_id or "").split(":", 1)[0].strip().lower()
    return head or "unknown"


def build_trace_name(trace: dict[str, Any]) -> str:
    """Readable trace name: '<agent> · <first words>' or 'schedule · <task name>'."""
    session_id = str(trace.get("session_id") or "")
    message = redact_secrets(trace.get("user_message") or "").strip()
    if _channel(session_id) == "schedule":
        m = _SCHEDULE_NAME_RE.search(message)
        return f"schedule · {m.group(1).strip() if m else session_id.split(':', 1)[-1]}"
    agent = str(trace.get("routed_agent") or "orchestrator")
    words = message.split()
    snippet = " ".join(words[:6])
    if len(words) > 6:
        snippet += "…"
    snippet = snippet[:80]
    return f"{agent} · {snippet}" if snippet else f"turno · {agent}"


def _is_failed(status: Any) -> bool:
    return str(status or "ok").strip().lower() in _ERROR_STATUSES


def build_otlp_payload(trace: dict[str, Any], *, reply: str = "", service_name: str = "ian-agent-fleet") -> dict[str, Any]:
    """Translate a ``TurnTracer.finalize()`` dict into an OTLP/JSON ``ExportTraceServiceRequest``."""
    trace_id = secrets.token_hex(16)
    root_id = secrets.token_hex(8)
    t0_ns = int(trace.get("started_at_unix_ms") or 0) * 1_000_000
    total_ns = int(trace.get("total_ms") or 0) * 1_000_000
    session_id = str(trace.get("session_id") or "")
    trace_name = str(trace.get("trace_name") or "") or build_trace_name(trace)
    route = str(trace.get("route") or "")
    tags = [t for t in (route, _channel(session_id), str(trace.get("routed_agent") or "")) if t]

    # Trace-level attributes are propagated to every span, as Langfuse v4 recommends.
    common = [
        _attr("langfuse.session.id", session_id),
        _attr("langfuse.trace.name", trace_name),
        _attr("langfuse.user.id", TRACE_USER_ID),
        {"key": "langfuse.trace.tags", "value": {"arrayValue": {"values": [{"stringValue": t} for t in tags]}}},
        _attr("langfuse.trace.metadata.route", trace.get("route") or ""),
        _attr("langfuse.trace.metadata.turn_id", trace.get("turn_id") or ""),
    ]
    if trace.get("call_id"):
        common.append(_attr("langfuse.trace.metadata.call_id", trace["call_id"]))
    status_error = str(trace.get("status") or "ok") != "ok"
    failed_spans = [sp for sp in (trace.get("spans") or []) if _is_failed(sp.get("status"))]
    root_level_attrs: list[dict[str, Any]] = []
    if status_error or failed_spans:
        first = failed_spans[0] if failed_spans else {}
        msg = str(trace.get("error") or "") or (
            f"{first.get('name')}: {first.get('detail') or first.get('status')}" if first else str(trace.get("status"))
        )
        root_level_attrs = [
            _attr("langfuse.observation.level", "ERROR" if status_error else "WARNING"),
            _attr("langfuse.observation.status_message", redact_secrets(msg)[:500]),
        ]
    spans: list[dict[str, Any]] = [
        {
            "traceId": trace_id,
            "spanId": root_id,
            "name": trace_name,
            "kind": 1,
            "startTimeUnixNano": str(t0_ns),
            "endTimeUnixNano": str(t0_ns + total_ns),
            "attributes": [
                *common,
                _attr("langfuse.observation.type", "agent"),
                _attr("langfuse.trace.input", json.dumps(redact_secrets(trace.get("user_message") or ""), ensure_ascii=False)),
                _attr("langfuse.trace.output", json.dumps(redact_secrets(reply[:4000]), ensure_ascii=False)),
                _attr("langfuse.observation.input", json.dumps(redact_secrets(trace.get("user_message") or ""), ensure_ascii=False)),
                _attr("langfuse.observation.output", json.dumps(redact_secrets(reply[:4000]), ensure_ascii=False)),
                *([_attr("langfuse.observation.metadata.screen", _io(trace["screen"]))] if trace.get("screen") else []),
                _attr("langfuse.observation.metadata.ttft_ms", int(trace.get("ttft_ms") or 0)),
                _attr("langfuse.observation.metadata.llm_calls", int(trace.get("llm_calls") or 0)),
                _attr("langfuse.observation.metadata.tokens_in", int(trace.get("tokens_in") or 0)),
                _attr("langfuse.observation.metadata.tokens_out", int(trace.get("tokens_out") or 0)),
                _attr("langfuse.observation.metadata.estimated_cost_usd", float(trace.get("estimated_cost_usd") or 0.0)),
                _attr("langfuse.trace.metadata.total_tokens", int(trace.get("tokens_in") or 0) + int(trace.get("tokens_out") or 0)),
                _attr("langfuse.trace.metadata.estimated_cost_usd", float(trace.get("estimated_cost_usd") or 0.0)),
                *root_level_attrs,
            ],
            "status": {"code": 2 if status_error else 1},
        }
    ]
    for span in trace.get("spans") or []:
        start_ns = t0_ns + int(span.get("start_ms") or 0) * 1_000_000
        end_ns = start_ns + int(span.get("duration_ms") or 0) * 1_000_000
        obs_type = _KIND_TO_OBSERVATION.get(str(span.get("kind")), "span")
        attrs = [
            *common,
            _attr("langfuse.observation.type", obs_type),
            _attr("langfuse.observation.metadata.agent", span.get("agent") or ""),
        ]
        if span.get("detail"):
            attrs.append(_attr("langfuse.observation.metadata.detail", redact_secrets(span["detail"])))
        shown = {"imagen": media_token(span["image"])} if span.get("image") else {}
        if span.get("input") is not None or shown:
            given = span.get("input")
            attrs.append(_attr("langfuse.observation.input", _io({**(given if isinstance(given, dict) else {"entrada": given}), **shown} if shown else given)))
        if span.get("output") is not None:
            attrs.append(_attr("langfuse.observation.output", _io(span["output"])))
        if span.get("model"):
            attrs.append(_attr("langfuse.observation.model.name", span["model"]))
        if obs_type == "generation":
            attrs.append(
                _attr(
                    "langfuse.observation.usage_details",
                    json.dumps({"input": int(span.get("tokens_in") or 0), "output": int(span.get("tokens_out") or 0)}),
                )
            )
        failed = _is_failed(span.get("status"))
        if failed:
            attrs.append(_attr("langfuse.observation.level", "ERROR"))
            attrs.append(
                _attr(
                    "langfuse.observation.status_message",
                    redact_secrets(span.get("detail") or f"status={span.get('status')}")[:500],
                )
            )
        spans.append(
            {
                "traceId": trace_id,
                "spanId": secrets.token_hex(8),
                "parentSpanId": root_id,
                "name": str(span.get("name") or obs_type),
                "kind": 1,
                "startTimeUnixNano": str(start_ns),
                "endTimeUnixNano": str(end_ns),
                "attributes": attrs,
                "status": {"code": 2 if failed else 1},
            }
        )
    return {
        "resourceSpans": [
            {
                "resource": {"attributes": [_attr("service.name", service_name)]},
                "scopeSpans": [{"scope": {"name": "ian-agent-fleet.tracing"}, "spans": spans}],
            }
        ]
    }


def build_error_trace(
    *, session_id: str, name: str, error: str, user_message: str = "", duration_ms: int = 0
) -> dict[str, Any]:
    """A minimal trace dict (TurnTracer.finalize() shape) for failures that happen outside a turn."""
    now_ms = int(time.time() * 1000)
    return {
        "turn_id": secrets.token_hex(6),
        "session_id": session_id,
        "started_at_unix_ms": now_ms - max(0, int(duration_ms)),
        "user_message": user_message,
        "route": "error",
        "routed_agent": "",
        "total_ms": max(0, int(duration_ms)),
        "ttft_ms": 0,
        "llm_calls": 0,
        "tokens_in": 0,
        "tokens_out": 0,
        "estimated_cost_usd": 0.0,
        "status": "error",
        "error": error,
        "trace_name": name,
        "spans": [],
    }


class LangfuseExporter:
    """Fire-and-forget OTLP exporter with a bounded queue and a single worker thread."""

    def __init__(self, *, host: str, public_key: str, secret_key: str, timeout_sec: float = 5.0) -> None:
        self.endpoint = f"{host.rstrip('/')}/api/public/otel/v1/traces"
        token = base64.b64encode(f"{public_key}:{secret_key}".encode()).decode()
        self._headers = {
            "Authorization": f"Basic {token}",
            "Content-Type": "application/json",
            "x-langfuse-ingestion-version": "4",
        }
        self._timeout = timeout_sec
        self._base = host.rstrip("/")
        self._queue: queue.Queue[tuple[dict[str, Any], list[bytes]]] = queue.Queue(maxsize=200)
        self._warned = False
        self._worker = threading.Thread(target=self._loop, name="langfuse-export", daemon=True)
        self._worker.start()

    @classmethod
    def from_settings(cls, settings: Any) -> "LangfuseExporter | None":
        host = getattr(settings, "langfuse_host", "")
        pk = getattr(settings, "langfuse_public_key", "")
        sk = getattr(settings, "langfuse_secret_key", "")
        if not (host and pk and sk):
            return None
        return cls(host=host, public_key=pk, secret_key=sk)

    def export(self, trace: dict[str, Any], *, reply: str = "") -> None:
        try:
            images = [span["image"] for span in trace.get("spans") or [] if span.get("image")]
            self._queue.put_nowait((build_otlp_payload(trace, reply=reply), images))
        except queue.Full:
            logger.debug("Cola de Langfuse llena: se descarta una traza")
        except Exception:  # noqa: BLE001 - observability must never break a turn
            logger.debug("No se pudo preparar la traza para Langfuse", exc_info=True)

    def export_error(self, *, session_id: str, name: str, error: str, user_message: str = "", duration_ms: int = 0) -> None:
        """Report a failure that never became a turn (e.g. speech-to-text) as an ERROR trace."""
        self.export(
            build_error_trace(
                session_id=session_id, name=name, error=error, user_message=user_message, duration_ms=duration_ms
            )
        )

    def _post(self, payload: dict[str, Any]) -> None:
        req = urllib.request.Request(
            self.endpoint, data=json.dumps(payload).encode("utf-8"), headers=self._headers, method="POST"
        )
        with urllib.request.urlopen(req, timeout=self._timeout) as resp:  # noqa: S310 - configured https endpoint
            resp.read()

    def _call(self, method: str, path: str, body: dict[str, Any]) -> bytes:
        req = urllib.request.Request(
            f"{self._base}{path}", data=json.dumps(body).encode("utf-8"), headers=self._headers, method=method
        )
        with urllib.request.urlopen(req, timeout=self._timeout) as resp:  # noqa: S310 - configured https endpoint
            return resp.read()

    def _upload(self, jpeg: bytes, trace_id: str) -> None:
        digest = base64.b64encode(hashlib.sha256(jpeg).digest()).decode()
        answer = json.loads(self._call("POST", "/api/public/media", {
            "traceId": trace_id, "contentType": "image/jpeg", "contentLength": len(jpeg), "sha256Hash": digest, "field": "input",
        }))
        if not answer.get("uploadUrl"):  # Langfuse already has this very image
            return
        put = urllib.request.Request(answer["uploadUrl"], data=jpeg, method="PUT", headers={
            "Content-Type": "image/jpeg", "x-amz-checksum-sha256": digest,
        })
        with urllib.request.urlopen(put, timeout=20) as resp:  # noqa: S310 - presigned by Langfuse
            status = resp.status
        self._call("PATCH", f"/api/public/media/{answer['mediaId']}", {
            "uploadedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "uploadHttpStatus": status,
        })

    def _loop(self) -> None:
        while True:
            payload, images = self._queue.get()
            try:
                self._post(payload)
                trace_id = payload["resourceSpans"][0]["scopeSpans"][0]["spans"][0]["traceId"]
                for jpeg in images:
                    self._upload(jpeg, trace_id)
            except Exception as exc:  # noqa: BLE001
                if not self._warned:
                    logger.warning("No se pudo enviar la traza a Langfuse (%s); sigo intentándolo en silencio.", exc)
                    self._warned = True
            finally:
                self._queue.task_done()
