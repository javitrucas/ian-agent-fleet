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


def test_trace_name_tags_user_errors_and_redaction() -> None:
    from src.core.langfuse_export import build_error_trace, build_trace_name, redact_secrets

    tracer = TurnTracer(
        turn_id="t2", session_id="telegram:9", user_message="usa este token ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ0123 para el push"
    )
    tracer.route_kind = "single_agent"
    tracer.routed_agent = "engineer"
    tracer.record_span(name="llm", kind="llm", agent="engineer", start_ms=0, duration_ms=10,
                       tokens_in=100, tokens_out=20, model="gemini-3.1-flash-lite")
    tracer.record_span(name="detect_anomalies", kind="tool", agent="finance", start_ms=10, duration_ms=5,
                       status="error", detail="HttpError 503 Sheets")
    payload = build_otlp_payload(tracer.finalize(), reply="ok")
    root, _gen, tool = payload["resourceSpans"][0]["scopeSpans"][0]["spans"]
    ra = _attrs(root)
    assert ra["langfuse.trace.name"].startswith("engineer · usa este token")
    assert "ghp_" not in json.dumps(payload)
    assert ra["langfuse.user.id"] == "javi"
    assert [v["stringValue"] for v in ra["langfuse.trace.tags"]["values"]][:2] == ["single_agent", "telegram"]
    assert ra["langfuse.observation.metadata.tokens_in"] == "100"
    assert ra["langfuse.observation.level"] == "WARNING"
    ta = _attrs(tool)
    assert ta["langfuse.observation.level"] == "ERROR"
    assert ta["langfuse.observation.status_message"] == "HttpError 503 Sheets"

    assert build_trace_name({"session_id": "schedule:sch_1", "user_message": "[Tarea programada «Briefing matutino» · x]"}) == "schedule · Briefing matutino"
    assert redact_secrets("key AIza" + "x" * 35) == "key [REDACTED]"

    err = build_otlp_payload(build_error_trace(session_id="web:1", name="stt · fallo", error="timeout"))
    ea = _attrs(err["resourceSpans"][0]["scopeSpans"][0]["spans"][0])
    assert ea["langfuse.trace.name"] == "stt · fallo"
    assert ea["langfuse.observation.level"] == "ERROR"
    assert ea["langfuse.observation.status_message"] == "timeout"


def test_span_io_is_redacted_and_images_are_uploaded_once(monkeypatch) -> None:
    exp = LangfuseExporter(host="https://cloud.langfuse.com", public_key="pk", secret_key="sk")
    calls: list[tuple] = []

    def call(method, path, body):
        calls.append((method, path, body))
        return b'{"mediaId": "m", "uploadUrl": null}'

    monkeypatch.setattr(exp, "_post", lambda payload: calls.append(("OTLP", payload)))
    monkeypatch.setattr(exp, "_call", call)
    tracer = TurnTracer(turn_id="t", session_id="web:1", user_message="")
    tracer.record_span(name="live:visión", kind="tool", agent="orchestrator", start_ms=0,
                       input={"pregunta": "clave ghp_" + "a" * 36}, output={"respuesta": "un pato"}, image=b"jpeg")
    exp.export(tracer.finalize() | {"screen": [{"panel": 1}]})
    exp._queue.join()

    root, span = calls[0][1]["resourceSpans"][0]["scopeSpans"][0]["spans"]
    given = json.loads(_attrs(span)["langfuse.observation.input"])
    assert given["pregunta"] == "clave [REDACTED]" and given["imagen"].startswith("@@@langfuseMedia:type=image/jpeg|id=")
    assert json.loads(_attrs(span)["langfuse.observation.output"]) == {"respuesta": "un pato"}
    assert json.loads(_attrs(root)["langfuse.observation.metadata.screen"]) == [{"panel": 1}]
    assert calls[1:] == [("POST", "/api/public/media", calls[1][2])] and calls[1][2]["traceId"] == root["traceId"]
