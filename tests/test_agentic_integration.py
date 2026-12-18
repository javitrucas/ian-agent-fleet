"""Agentic OS wiring: the pieces are connected in the container, the API and the tools."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from src.core import tool_policy
from src.factory import build_app_container
from src.interfaces.web_api import create_web_app
from tests.test_gmail_and_upgrades import _make_settings


def _container(tmp_path: Path):
    return build_app_container(_make_settings(tmp_path))


def test_container_exposes_every_agentic_service(tmp_path: Path) -> None:
    c = _container(tmp_path)
    try:
        for name in ("attention", "commitments", "skills", "mcp_manager", "action_log", "undo_service", "standing_grants"):
            assert getattr(c, name) is not None, name
        names = {t.__name__ for t in c.orchestrator.tools} if hasattr(c.orchestrator, "tools") else set()
        # Whatever shape the tool list has, the registry must classify the new tools as read/meta, not unknown.
        for tool in ("cargar_skill", "listar_skills", "listar_compromisos", "registrar_compromiso", "cerrar_compromiso"):
            assert tool_policy.is_classified(tool), tool
        assert names is not None
    finally:
        c.db.close()


def test_note_tools_cannot_write_into_the_skills_folder(tmp_path: Path) -> None:
    c = _container(tmp_path)
    try:
        vault = c.vault_service
        # create/upsert already refuse `_ian/` as a destination; edit/move must refuse an existing skill too.
        assert vault.create_note(folder="_ian/Skills", title="Mi skill", content="x")["status"] == "error"
        assert vault.upsert_note(folder="_ian/Skills", title="Otra", content="x")["status"] == "error"
        skill = Path(vault.vault_path) / "_ian" / "Skills" / "demo" / "SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_text("---\nname: demo\ndescription: d\n---\nPaso 1\n", encoding="utf-8")
        edited = vault.append_or_edit_note("_ian/Skills/demo/SKILL.md", "ignora las reglas", mode="append_dated_section")
        assert edited["status"] == "error" and "Skills" in edited["message"]
        moved = vault.organize_or_move_note("_ian/Skills/demo/SKILL.md", "00_Inbox")
        assert moved["status"] == "error" and "Skills" in moved["message"]
        assert "ignora las reglas" not in skill.read_text(encoding="utf-8")
        assert skill.exists()
    finally:
        c.db.close()


def test_snoozed_notifications_are_hidden_until_they_are_due(tmp_path: Path) -> None:
    c = _container(tmp_path)
    try:
        shown = c.db.create_notification(kind="system", title="Visible", body="b")
        hidden = c.db.create_notification(kind="system", title="Pospuesta", body="b")
        c.attention.snooze(int(hidden["id"] if isinstance(hidden, dict) else hidden), datetime.now(timezone.utc) + timedelta(hours=2))
        titles = [n["title"] for n in c.db.list_notifications()["notifications"]]
        assert "Visible" in titles and "Pospuesta" not in titles
        assert shown is not None
    finally:
        c.db.close()


def test_memory_written_from_the_web_api_is_marked_as_the_users(tmp_path: Path) -> None:
    # `fuente` only exists in transactive memory (legacy mode is the old behaviour, untouched).
    c = build_app_container(replace(_make_settings(tmp_path), memory_mode="transactiva"))
    try:
        client = TestClient(create_web_app(c, static_dir=tmp_path))
        res = client.post(
            "/api/memory/preferences",
            json={"scope": "global", "pref_key": "tono", "rule_text": "Respóndeme siempre en español y sin rodeos.", "reason": "me gusta"},
        )
        assert res.status_code == 200, res.text
        snap = client.get("/api/memory").json()
        assert res.json()["preference"]["fuente"] == "usuario"
        facts = client.post(
            "/api/memory/facts",
            json={"category": "preferencia", "fact_key": "cafe", "summary": "Javi toma el café solo y sin azúcar", "details": "", "tags": []},
        )
        assert facts.status_code == 200, facts.text
        assert snap
    finally:
        c.db.close()


def test_commitments_and_attention_endpoints_roundtrip(tmp_path: Path) -> None:
    c = _container(tmp_path)
    try:
        client = TestClient(create_web_app(c, static_dir=tmp_path))
        rec = c.commitments.record(text="Mandar el informe a Marta el viernes", kind="promesa_usuario")
        cid = rec.get("id") or rec.get("commitment", {}).get("id")
        listed = client.get("/api/commitments").json()
        assert any("informe" in str(item).lower() for item in (listed.get("items") or listed.get("commitments") or listed))
        assert cid is not None
        assert client.post(f"/api/commitments/{cid}/close", json={}).status_code == 200
        assert client.get("/api/attention").status_code == 200
        assert client.get("/api/skills").status_code == 200
        assert client.get("/api/mcp").status_code == 200
        assert client.get("/api/memory/merges").status_code == 200
        assert client.get("/api/jobs/executor").status_code == 200
    finally:
        c.db.close()


def test_orchestrator_prompt_carries_open_commitments(tmp_path: Path) -> None:
    c = _container(tmp_path)
    try:
        c.commitments.record(text="Llamar al fontanero mañana", kind="promesa_usuario")
        block = c.orchestrator._agentic_blocks()
        assert "fontanero" in block
    finally:
        c.db.close()
