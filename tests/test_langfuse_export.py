"""OTLP payload built for Langfuse from a turn trace, and exporter wiring."""

from __future__ import annotations

import json
from types import SimpleNamespace

from src.core.langfuse_export import LangfuseExporter, build_otlp_payload
from src.core.tracing import TurnTracer


def _attrs(span: dict) -> dict:
    out = {}
    for a in span["attributes"]:
        v = a["value"]
        out[a["key"]] = next(iter(v.values()))
    return out


def test_payload_maps_spans_to_langfuse_observations() -> None:
    tracer = TurnTracer(turn_id="t1", session_id="telegram:1", user_message="¿Qué tengo mañana?")
    tracer.record_span(name="fast_router:single_agent", kind="routing", agent="orchestrator", start_ms=0, duration_ms=3)
    tracer.record_span(name="llm", kind="llm", agent="calendar", start_ms=5, duration_ms=800,
                       tokens_in=1200, tokens_out=90, model="gemini-3.1-flash-lite")
    tracer.record_span(name="list_events", kind="tool", agent="calendar", start_ms=810, duration_ms=40, status="error")
    payload = build_otlp_payload(tracer.finalize(), reply="Mañana tienes dentista a las 10.")

    spans = payload["resourceSpans"][0]["scopeSpans"][0]["spans"]
    root, routing, gen, tool = spans
    assert {s["traceId"] for s in spans} == {root["traceId"]} and len(root["traceId"]) == 32
    assert all(s["parentSpanId"] == root["spanId"] for s in spans[1:])
    ra = _attrs(root)
    assert ra["langfuse.session.id"] == "telegram:1"
    assert json.loads(ra["langfuse.observation.output"]).startswith("Mañana")
    ga = _attrs(gen)
    assert ga["langfuse.observation.type"] == "generation"
    assert ga["langfuse.observation.model.name"] == "gemini-3.1-flash-lite"
    assert json.loads(ga["langfuse.observation.usage_details"]) == {"input": 1200, "output": 90}
    assert ga["langfuse.session.id"] == "telegram:1"  # propagated to every span
    assert _attrs(tool)["langfuse.observation.level"] == "ERROR" and tool["status"]["code"] == 2
    assert int(gen["startTimeUnixNano"]) >= int(root["startTimeUnixNano"])


def test_exporter_disabled_without_keys_and_posts_with_auth(monkeypatch) -> None:
    assert LangfuseExporter.from_settings(SimpleNamespace(langfuse_host="", langfuse_public_key="", langfuse_secret_key="")) is None
    exp = LangfuseExporter(host="https://cloud.langfuse.com/", public_key="pk", secret_key="sk")
    assert exp.endpoint == "https://cloud.langfuse.com/api/public/otel/v1/traces"
    assert exp._headers["x-langfuse-ingestion-version"] == "4"
    sent: list[dict] = []
    monkeypatch.setattr(exp, "_post", lambda payload: sent.append(payload))
    tracer = TurnTracer(turn_id="t", session_id="s", user_message="hola")
    exp.export(tracer.finalize(), reply="hola")
    exp._queue.join()
    assert len(sent) == 1 and "resourceSpans" in sent[0]
