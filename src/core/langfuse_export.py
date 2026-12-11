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
import json
import logging
import queue
import secrets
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
}


def _attr(key: str, value: Any) -> dict[str, Any]:
    if isinstance(value, bool):
        return {"key": key, "value": {"boolValue": value}}
    if isinstance(value, int):
        return {"key": key, "value": {"intValue": str(value)}}
    if isinstance(value, float):
        return {"key": key, "value": {"doubleValue": value}}
    return {"key": key, "value": {"stringValue": str(value)}}


def build_otlp_payload(trace: dict[str, Any], *, reply: str = "", service_name: str = "ian-agent-fleet") -> dict[str, Any]:
    """Translate a ``TurnTracer.finalize()`` dict into an OTLP/JSON ``ExportTraceServiceRequest``."""
    trace_id = secrets.token_hex(16)
    root_id = secrets.token_hex(8)
    t0_ns = int(trace.get("started_at_unix_ms") or 0) * 1_000_000
    total_ns = int(trace.get("total_ms") or 0) * 1_000_000
    session_id = str(trace.get("session_id") or "")
    trace_name = f"turno · {trace.get('routed_agent') or 'orchestrator'}"

    # Trace-level attributes are propagated to every span, as Langfuse v4 recommends.
    common = [
        _attr("langfuse.session.id", session_id),
        _attr("langfuse.trace.name", trace_name),
        _attr("langfuse.trace.metadata.route", trace.get("route") or ""),
        _attr("langfuse.trace.metadata.turn_id", trace.get("turn_id") or ""),
    ]
    status_error = str(trace.get("status") or "ok") != "ok"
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
                _attr("langfuse.observation.input", json.dumps(trace.get("user_message") or "", ensure_ascii=False)),
                _attr("langfuse.observation.output", json.dumps(reply[:4000], ensure_ascii=False)),
                _attr("langfuse.observation.metadata.ttft_ms", int(trace.get("ttft_ms") or 0)),
                _attr("langfuse.observation.metadata.estimated_cost_usd", float(trace.get("estimated_cost_usd") or 0.0)),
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
            attrs.append(_attr("langfuse.observation.metadata.detail", span["detail"]))
        if span.get("model"):
            attrs.append(_attr("langfuse.observation.model.name", span["model"]))
        if obs_type == "generation":
            attrs.append(
                _attr(
                    "langfuse.observation.usage_details",
                    json.dumps({"input": int(span.get("tokens_in") or 0), "output": int(span.get("tokens_out") or 0)}),
                )
            )
        failed = str(span.get("status") or "ok") in {"error", "loop_prevented"}
        if failed:
            attrs.append(_attr("langfuse.observation.level", "ERROR"))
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
        self._queue: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=200)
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
            self._queue.put_nowait(build_otlp_payload(trace, reply=reply))
        except queue.Full:
            logger.debug("Cola de Langfuse llena: se descarta una traza")
        except Exception:  # noqa: BLE001 - observability must never break a turn
            logger.debug("No se pudo preparar la traza para Langfuse", exc_info=True)

    def _post(self, payload: dict[str, Any]) -> None:
        req = urllib.request.Request(
            self.endpoint, data=json.dumps(payload).encode("utf-8"), headers=self._headers, method="POST"
        )
        with urllib.request.urlopen(req, timeout=self._timeout) as resp:  # noqa: S310 - configured https endpoint
            resp.read()

    def _loop(self) -> None:
        while True:
            payload = self._queue.get()
            try:
                self._post(payload)
            except Exception as exc:  # noqa: BLE001
                if not self._warned:
                    logger.warning("No se pudo enviar la traza a Langfuse (%s); sigo intentándolo en silencio.", exc)
                    self._warned = True
            finally:
                self._queue.task_done()
