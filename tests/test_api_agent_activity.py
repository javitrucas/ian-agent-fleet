"""`GET /api/agents/{id}/activity`: per-agent KPIs, daily series, redacted logs, 404 on unknown."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from src.factory import build_app_container
from src.interfaces.api_agent_activity import build_agent_activity
from src.interfaces.web_api import create_web_app
from tests.test_web_api import _make_settings


def _seed(container) -> None:
    db = container.db
    db.log_agent_run(
        session_id="web:abc", turn_id="t1", agent_name="calendar", model_name="gpt-4o-mini",
        input_tokens=1200, output_tokens=300, summary="Creó el evento",
    )
    db.log_agent_run(
        session_id="tg:1", turn_id="t2", agent_name="orchestrator", model_name="gpt-4o-mini",
        input_tokens=50, output_tokens=10, summary="otro agente",
    )
    db.log_tool_call(
        session_id="web:abc", turn_id="t1", agent_name="calendar", tool_name="create_event",
        arguments={"title": "Dentista", "token": "ghp_" + "a" * 30}, result_preview="ok", status="ok",
    )
    db.log_tool_call(
        session_id="web:abc", turn_id="t1", agent_name="calendar", tool_name="list_events",
        arguments={}, result_preview="timeout de Google", status="error",
    )
    db.save_turn_trace(
        {
            "turn_id": "t1",
            "session_id": "web:abc",
            "user_message": "pon dentista",
            "total_ms": 4000,
            "spans": [
                {"span_id": "a", "name": "calendar", "kind": "agent", "agent": "calendar", "start_ms": 0, "duration_ms": 1500},
                {"span_id": "b", "name": "llm", "kind": "llm", "agent": "calendar", "start_ms": 0, "duration_ms": 900},
            ],
        }
    )


def test_agent_activity_aggregates_and_redacts(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))
    try:
        _seed(container)
        data = build_agent_activity(container, "calendar", 14)
        assert data["agent_id"] == "calendar"
        assert len(data["series"]) == 14
        stats = data["stats_7d"]
        assert stats["turns"] == 1
        assert stats["tool_calls"] == 2
        assert stats["errors"] == 1
        assert stats["error_rate_pct"] == 50.0
        assert stats["tokens_in"] == 1200
        today = data["series"][-1]
        assert today["runs"] == 1 and today["tool_calls"] == 2 and today["errors"] == 1
        assert today["latency_avg_ms"] == 1500  # only the agent span, not the llm span
        assert data["recent_runs"][0]["channel"] == "web"
        calls = data["recent_tool_calls"]
        assert [c["tool_name"] for c in calls] == ["list_events", "create_event"]
        assert calls[0]["is_error"] is True
        assert "ghp_" not in calls[1]["arguments_preview"]
        assert "[REDACTED]" in calls[1]["arguments_preview"]
        assert {t["name"] for t in data["top_tools"]} == {"create_event", "list_events"}
        assert data["langfuse_url"].startswith("https://cloud.langfuse.com/")
    finally:
        container.db.close()


def test_agent_activity_orchestrator_latency_uses_turn_total(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))
    try:
        _seed(container)
        data = build_agent_activity(container, "orchestrator", 7)
        assert data["series"][-1]["latency_avg_ms"] == 4000
        assert data["stats_7d"]["turns"] == 1
        assert data["recent_tool_calls"] == []
    finally:
        container.db.close()


def test_agent_activity_endpoint(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))
    try:
        _seed(container)
        client = TestClient(create_web_app(container))
        res = client.get("/api/agents/calendar/activity?days=3")
        assert res.status_code == 200
        body = res.json()
        assert len(body["series"]) == 3
        json.dumps(body)
        assert client.get("/api/agents/nadie/activity").status_code == 404
        assert client.get("/api/agents/calendar/activity?days=0").status_code == 422
    finally:
        container.db.close()
