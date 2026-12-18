"""API additions requested by the web redesign: tool policy in the agent inspector, attention in
settings, restore / rename / move for notes, and the unread counter ignoring snoozed items."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.core import tool_policy
from src.factory import build_app_container
from src.interfaces.web_api import create_web_app
from tests.test_gmail_and_upgrades import _make_settings


@pytest.fixture()
def container(tmp_path: Path):
    c = build_app_container(_make_settings(tmp_path))
    try:
        yield c
    finally:
        c.db.close()


@pytest.fixture()
def client(container, tmp_path: Path) -> TestClient:
    return TestClient(create_web_app(container, static_dir=tmp_path))


# --- 1. tool policy in /api/agents/{id} ----------------------------------------------------


def test_agent_detail_tools_carry_policy(client: TestClient) -> None:
    body = client.get("/api/agents/orchestrator").json()
    assert body["tools"]
    for t in body["tools"]:
        assert {"name", "description", "effect", "confirm", "taint_gated", "grantable"} <= set(t)
        expected = tool_policy.meta_for(t["name"])
        assert t["effect"] == expected.effect.value
        assert t["confirm"] is expected.confirm
        assert t["taint_gated"] is expected.taint_gated
        assert t["grantable"] is expected.grantable


def test_tool_entry_values_for_known_unknown_and_mcp_tools() -> None:
    from types import SimpleNamespace

    from src.interfaces.web_api import _tool_entry

    entry = _tool_entry(SimpleNamespace(name="update_event", description="d"))
    assert entry["effect"] == "write_reversible" and entry["confirm"] and entry["grantable"] and not entry["taint_gated"]

    unknown = tool_policy.UNKNOWN_META
    entry = _tool_entry(SimpleNamespace(name="herramienta_inventada_xyz", description=""))
    assert entry["effect"] == unknown.effect.value
    assert entry["confirm"] is unknown.confirm
    assert entry["taint_gated"] is unknown.taint_gated
    assert entry["grantable"] is unknown.grantable

    class _FakeMcp:
        def is_mcp_tool(self, name: str) -> bool:
            return name.startswith("mcp_demo__")

        def requires_confirmation(self, name: str) -> bool:
            return name.endswith("write")

    tool_policy.set_mcp_classifier(_FakeMcp())
    try:
        assert _tool_entry(SimpleNamespace(name="mcp_demo__write", description=""))["effect"] == "outward"
        assert _tool_entry(SimpleNamespace(name="mcp_demo__write", description=""))["confirm"] is True
        assert _tool_entry(SimpleNamespace(name="mcp_demo__read", description=""))["effect"] == "read"
    finally:
        tool_policy.set_mcp_classifier(None)


# --- 2. attention block in /api/settings ---------------------------------------------------


def test_settings_exposes_attention_read_only(client: TestClient, container) -> None:
    att = client.get("/api/settings").json()["attention"]
    assert att["quiet_hours"] == "23:00-07:30"
    assert att["digest_times"] == ["09:00", "18:00"]
    assert att["max_push_per_day"] == 10
    # Same source as /api/attention -> config.
    cfg = client.get("/api/attention").json()["config"]
    assert (att["quiet_start"], att["quiet_end"]) == (cfg["quiet_start"], cfg["quiet_end"])
    assert att["digest_times"] == cfg["digest_times"] and att["max_push_per_day"] == cfg["max_push_per_day"]

    container.db.set_runtime_settings({"quiet_hours": "off", "digest_times": "08:15", "max_push_per_day": 3})
    att = client.get("/api/settings").json()["attention"]
    assert att["quiet_hours"] == "off" and att["digest_times"] == ["08:15"] and att["max_push_per_day"] == 3


# --- 3 / 4. notes: restore, rename, move ---------------------------------------------------


def _write_note(container, rel: str, text: str) -> None:
    p = container.vault_service.vault_path / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def _history(client: TestClient, path: str) -> list[dict]:
    return client.get("/api/notes/history", params={"path": path}).json()["history"]


def test_restore_note_to_previous_version(client: TestClient, container) -> None:
    vault = container.vault_service
    _write_note(container, "Ideas/Viaje.md", "# Viaje\n\nv1\n")
    vault._git_commit_if_dirty("test: v1", origin="personal")
    v1 = _history(client, "Ideas/Viaje.md")[0]["sha"]
    r = client.put("/api/notes/content", json={"path": "Ideas/Viaje.md", "text": "# Viaje\n\nv2\n"})
    assert r.json()["status"] == "saved"

    res = client.post("/api/notes/restore", json={"path": "Ideas/Viaje.md", "commit": v1})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "restored" and body["commit"]
    assert (vault.vault_path / "Ideas/Viaje.md").read_text(encoding="utf-8") == "# Viaje\n\nv1\n"
    # The restore is a new commit in the history, attributed to the user.
    top = _history(client, "Ideas/Viaje.md")[0]
    assert top["sha"] == body["commit"] and top["origin"] == "personal"
    assert "restaurar" in top["subject"]

    # Restoring what is already there is a no-op.
    assert client.post("/api/notes/restore", json={"path": "Ideas/Viaje.md", "commit": body["commit"]}).json()["status"] == "noop"


@pytest.mark.parametrize(
    "path", ["../fuera.md", ".git/config", "_templates/nota_base.md", "Ideas/foto.png", "_ian/Skills/Mia.md"]
)
def test_restore_rejects_paths_outside_notes(client: TestClient, container, path: str) -> None:
    _write_note(container, "_ian/Skills/Mia.md", "# s\n")
    container.vault_service._git_commit_if_dirty("test: skill", origin="personal")
    head = container.vault_service._run_git("rev-parse", "--short", "HEAD").stdout.strip()
    res = client.post("/api/notes/restore", json={"path": path, "commit": head})
    assert res.status_code == 400


def test_restore_rejects_bad_commit_and_missing_blob(client: TestClient, container) -> None:
    _write_note(container, "Ideas/A.md", "# a\n")
    container.vault_service._git_commit_if_dirty("test: a", origin="personal")
    assert client.post("/api/notes/restore", json={"path": "Ideas/A.md", "commit": "no-es-hash; rm"}).status_code == 400
    assert client.post("/api/notes/restore", json={"path": "Ideas/A.md", "commit": "abcdef1"}).status_code == 400


def test_rename_note(client: TestClient, container) -> None:
    vault = container.vault_service
    _write_note(container, "Ideas/Viejo.md", "# Viejo\n")
    vault._git_commit_if_dirty("test: viejo", origin="personal")
    res = client.post("/api/notes/rename", json={"path": "Ideas/Viejo.md", "new_title": "Nuevo: título #1"})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "moved" and body["new_path"] == "Ideas/Nuevo título 1.md"
    assert not (vault.vault_path / "Ideas/Viejo.md").exists()
    assert (vault.vault_path / "Ideas/Nuevo título 1.md").exists()
    assert body["commit"]
    assert _history(client, "Ideas/Nuevo título 1.md")[0]["origin"] == "personal"


def test_rename_conflicts_and_validation(client: TestClient, container) -> None:
    _write_note(container, "Ideas/A.md", "# a\n")
    _write_note(container, "Ideas/B.md", "# b\n")
    assert client.post("/api/notes/rename", json={"path": "Ideas/A.md", "new_title": "B"}).status_code == 409
    assert client.post("/api/notes/rename", json={"path": "Ideas/A.md", "new_title": "  "}).status_code == 400
    assert client.post("/api/notes/rename", json={"path": "Ideas/Nada.md", "new_title": "X"}).status_code == 404
    assert client.post("/api/notes/rename", json={"path": "../fuera.md", "new_title": "X"}).status_code == 400


def test_move_note(client: TestClient, container) -> None:
    vault = container.vault_service
    _write_note(container, "Ideas/Mover.md", "# Mover\n")
    vault._git_commit_if_dirty("test: mover", origin="personal")
    res = client.post("/api/notes/move", json={"path": "Ideas/Mover.md", "folder": "Proyectos/Nuevo"})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "moved" and body["new_path"].endswith("/Nuevo/Mover.md")
    assert (vault.vault_path / body["new_path"]).exists()
    assert not (vault.vault_path / "Ideas/Mover.md").exists()


@pytest.mark.parametrize("folder", ["", "../fuera", "_templates", ".git", "_ian/Skills", "_ian"])
def test_move_rejects_invalid_destinations(client: TestClient, container, folder: str) -> None:
    _write_note(container, "Ideas/Fija.md", "# f\n")
    res = client.post("/api/notes/move", json={"path": "Ideas/Fija.md", "folder": folder})
    assert res.status_code == 400
    assert (container.vault_service.vault_path / "Ideas/Fija.md").exists()


def test_move_and_rename_refuse_skills_source(client: TestClient, container) -> None:
    _write_note(container, "_ian/Skills/Mia.md", "# s\n")
    assert client.post("/api/notes/move", json={"path": "_ian/Skills/Mia.md", "folder": "Ideas"}).status_code == 400
    assert client.post("/api/notes/rename", json={"path": "_ian/Skills/Mia.md", "new_title": "Otra"}).status_code == 400
    assert (container.vault_service.vault_path / "_ian/Skills/Mia.md").exists()


# --- 5. unread counter ignores snoozed notifications ---------------------------------------


def test_unread_count_ignores_snoozed(client: TestClient, container) -> None:
    db = container.db
    a = db.create_notification(title="a", body="a", push=False)
    b = db.create_notification(title="b", body="b", push=False)
    assert client.get("/api/notifications").json()["unread_count"] == 2

    future = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
    with db.transaction() as conn:
        conn.execute("UPDATE notifications SET snoozed_until = ? WHERE id = ?", (future, a["id"]))
    body = client.get("/api/notifications").json()
    assert body["unread_count"] == 1
    assert [n["id"] for n in body["notifications"]] == [b["id"]]

    # An expired snooze counts again.
    past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    with db.transaction() as conn:
        conn.execute("UPDATE notifications SET snoozed_until = ? WHERE id = ?", (past, a["id"]))
    assert client.get("/api/notifications").json()["unread_count"] == 2
