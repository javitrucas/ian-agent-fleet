"""Chat-page helpers: @mention routing, turn lookup and message search."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from src.agents.orchestrator import _task_without_mention
from src.core.fast_router import FastPathRouter, RouteDecision, parse_leading_mention
from src.factory import build_app_container
from src.interfaces.web_api import create_web_app
from tests.test_web_api import _make_settings


def test_parse_leading_mention_variants() -> None:
    assert parse_leading_mention("@Natalia analiza esto") == ("graphics", "analiza esto")
    assert parse_leading_mention("@valencia, revisa el repo") == ("engineer", "revisa el repo")
    assert parse_leading_mention("@ELIAS: busca vuelos") == ("browser", "busca vuelos")
    assert parse_leading_mention("@elias busca vuelos") == ("browser", "busca vuelos")
    assert parse_leading_mention("@nadie hola") is None
    assert parse_leading_mention("@Claudia hola") is None  # retired: Ian handles agenda itself
    assert parse_leading_mention("hola @Natalia") is None
    assert parse_leading_mention("correo a x@y.com") is None


def test_mention_forces_single_agent_route_over_keywords() -> None:
    router = FastPathRouter()
    # Without the mention this would be a finance turn.
    route = router.classify("@Natalia apunta que pagué 20€ de gasolina", use_mock_llm=True)
    assert route == RouteDecision("single_agent", "graphics", 1.0, "mention:graphics")
    # Greeting addressed to a specialist still goes to the specialist.
    assert router.classify("@Elias hola").target_agent == "browser"
    # "@Ian" just routes normally without the mention.
    assert router.classify("@Ian hola").route_kind == "direct_chat"
    # Unavailable specialist → mention ignored.
    limited = FastPathRouter(available_specialists={"calendar"})
    assert limited.classify("@Elias hola").reason != "mention:browser"


def test_task_without_mention_only_strips_when_routed_by_mention() -> None:
    by_mention = RouteDecision("single_agent", "browser", 1.0, "mention:browser")
    by_keyword = RouteDecision("single_agent", "browser", 0.92, "single_domain:browser")
    assert _task_without_mention("@Elias busca vuelos", by_mention) == "busca vuelos"
    assert _task_without_mention("@Elias busca vuelos", by_keyword) == "@Elias busca vuelos"
    assert _task_without_mention("@Elias", by_mention) == "@Elias"


def test_turn_lookup_and_message_search(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))
    try:
        client = TestClient(create_web_app(container))
        sid = client.post("/api/conversations", json={"title": "Viaje"}).json()["conversation"]["session_id"]
        result = container.orchestrator.handle_user_message(sid, "qué tengo mañana en el calendario en Granada")
        turn_id = (result.trace or {}).get("turn_id")
        assert turn_id

        # The assistant message is linked to its turn in history.
        history = client.get("/api/chat/history", params={"session_id": sid}).json()["messages"]
        assistant = [m for m in history if m["role"] == "assistant"]
        assert assistant and assistant[-1].get("turn_id") == turn_id
        summary = assistant[-1]["turn_summary"]
        assert summary["route"] == "single_agent"
        assert summary["routed_agent"] == "calendar"  # agenda package preloaded for Ian
        assert summary["agents"] == []  # only Ian (never listed) worked, with its own tools
        assert summary["tool_count"] >= 1
        assert summary["total_ms"] >= 0

        turn = client.get(f"/api/turns/{turn_id}").json()
        assert turn["turn_id"] == turn_id
        assert turn["routed_agent"] == "calendar"
        assert any(s.get("kind") == "routing" for s in turn["spans"])
        assert client.get("/api/turns/nope").status_code == 404

        # Secrets are redacted in trace payloads.
        container.db.save_turn_trace(
            {
                "turn_id": "secret1",
                "session_id": sid,
                "user_message": "usa ghp_abcdefghijklmnopqrstuvwxyz0123456789",
                "route": "single_agent",
                "routed_agent": "engineer",
                "spans": [
                    {"name": "tool:x", "kind": "tool", "detail": "token ghp_abcdefghijklmnopqrstuvwxyz0123456789"}
                ],
            }
        )
        red = client.get("/api/turns/secret1").json()
        assert "ghp_" not in red["user_message"]
        assert "ghp_" not in red["spans"][0]["detail"]

        # Search over messages
        res = client.get("/api/messages/search", params={"q": "granada"}).json()["results"]
        assert res and res[0]["session_id"] == sid
        assert res[0]["conversation_title"] == "Viaje"
        assert "Granada" in res[0]["snippet"]
        assert client.get("/api/messages/search", params={"q": "x"}).json()["results"] == []
        # LIKE wildcards are escaped
        assert client.get("/api/messages/search", params={"q": "%%"}).json()["results"] == []
    finally:
        container.db.close()
