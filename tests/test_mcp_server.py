"""The fleet exposed as an MCP server at /mcp (Streamable HTTP, token-protected)."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

from fastapi.testclient import TestClient

from src.factory import build_app_container
from src.interfaces.web_api import create_web_app
from tests.test_web_api import _make_settings

_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


def _rpc(client: TestClient, method: str, params: dict | None = None, *, rid: int = 1, headers: dict | None = None):
    body = {"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}}
    return client.post("/mcp", json=body, headers={**_HEADERS, **(headers or {})})


def _init(client: TestClient, headers: dict | None = None):
    return _rpc(
        client,
        "initialize",
        {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "pytest", "version": "1"}},
        headers=headers,
    )


def test_mcp_lists_tools_and_answers_via_ian(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))
    app = create_web_app(container, static_dir=tmp_path / "nodist")
    with TestClient(app) as client:
        assert _init(client).status_code == 200
        tools = _rpc(client, "tools/list", rid=2).json()["result"]["tools"]
        names = {t["name"] for t in tools}
        assert {"ask_ian", "list_agents", "search_memory", "list_pending_approvals", "get_spend_today"} <= names
        assert not any("approve" in n for n in names), "un cliente MCP no puede aprobar acciones"

        res = _rpc(client, "tools/call", {"name": "ask_ian", "arguments": {"message": "hola"}}, rid=3).json()
        payload = json.loads(res["result"]["content"][0]["text"])
        assert payload["reply"]

        agents = _rpc(client, "tools/call", {"name": "list_agents", "arguments": {}}, rid=4).json()
        assert "Ian" in agents["result"]["content"][0]["text"]
    container.db.close()


def test_mcp_requires_token_when_configured(tmp_path: Path) -> None:
    settings = dataclasses.replace(_make_settings(tmp_path), web_auth_token="secreto-de-prueba")
    container = build_app_container(settings)
    app = create_web_app(container, static_dir=tmp_path / "nodist")
    with TestClient(app) as client:
        assert _init(client).status_code == 401
        ok = _init(client, headers={"Authorization": "Bearer secreto-de-prueba"})
        assert ok.status_code == 200
    container.db.close()
