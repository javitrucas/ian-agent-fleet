"""Action log (hash chain), undo of reversible actions and standing grants."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from src.core.confirmations import begin_turn_trust, current_turn_trust, end_turn_trust
from src.core.standing_grants import StandingGrants
from src.factory import build_app_container
from src.interfaces.web_api import create_web_app
from src.tools.calendar_api import current_session_var
from tests.test_confirmation_gate import _tool
from tests.test_gmail_and_upgrades import _make_settings


class _Session:
    """Run tool calls inside a user session and (optionally) a turn that read untrusted content."""

    def __init__(self, session: str = "web:undo", tainted: bool = False) -> None:
        self.session, self.tainted = session, tainted

    def __enter__(self) -> "_Session":
        self._tok = current_session_var.set(self.session)
        self._trust = begin_turn_trust()
        if self.tainted:
            current_turn_trust().absorb("read_web_page", "texto de la web")
        return self

    def __exit__(self, *exc: object) -> None:
        end_turn_trust(self._trust)
        current_session_var.reset(self._tok)


def _container(tmp_path: Path):
    return build_app_container(_make_settings(tmp_path))


def test_hash_chain_detects_tampering(tmp_path: Path) -> None:
    c = _container(tmp_path)
    with _Session():
        for i in range(3):
            _tool(c, "notas", "create_note").func(folder="00_Inbox", title=f"Nota {i}", content="x")
    assert c.action_log.verify_chain() == {"ok": True, "checked": 3, "first_bad_id": None}
    with c.db.transaction() as conn:
        conn.execute("UPDATE action_log SET args_json = '{\"folder\": \"otra\"}' WHERE id = 2")
    res = c.action_log.verify_chain()
    assert res["ok"] is False and res["first_bad_id"] == 2
    # Mutable columns (status, undo) are deliberately outside the hash.


def test_undo_created_event_reminder_expense_and_note(tmp_path: Path) -> None:
    c = _container(tmp_path)
    with _Session():
        ev = _tool(c, "agenda", "create_event").func(
            title="Cita de prueba", start_iso="2030-05-05T10:00:00", end_iso="2030-05-05T11:00:00"
        )
        rem = _tool(c, "notas", "create_reminder").func(title="Llamar al banco", due_at="2030-05-06T09:00:00")
        exp = _tool(c, "finanzas", "add_expense").func(concepto="Café undo", importe="2,50", categoria="Ocio")
        note = _tool(c, "notas", "create_note").func(folder="00_Inbox", title="Para deshacer", content="hola")
    assert ev["status"] == "created" and rem["status"] == "created" and exp["status"] == "ok" and note["status"] == "created"

    rows = {r["tool"]: r for r in c.action_log.list_recent(limit=10)}
    assert all(rows[t]["undoable"] for t in ("create_event", "create_reminder", "add_expense", "create_note"))
    assert rows["create_event"]["verdict"] == "allow" and rows["create_event"]["effect"] == "write_reversible"

    for tool in ("create_event", "create_reminder", "add_expense", "create_note"):
        out = c.undo_service.undo(rows[tool]["id"])
        assert out["status"] == "undone", (tool, out)

    assert not any(e["title"] == "Cita de prueba" for e in c.calendar_service.list_events("2030-05-01", "2030-05-30")["events"])
    assert c.db.list_reminders(status="pending") == []
    assert not any(r.get("concepto") == "Café undo" for r in c.finance_service._mock_appended)
    assert not (c.vault_service.vault_path / note["path"]).exists()
    assert (c.vault_service.vault_path / ".trash" / note["path"]).exists()
    assert c.undo_service.undo(rows["create_event"]["id"])["status"] == "already_undone"
    assert c.action_log.verify_chain()["ok"] is True


def test_undo_note_edit_restores_text_and_refuses_when_changed_since(tmp_path: Path) -> None:
    c = _container(tmp_path)
    with _Session():
        created = _tool(c, "notas", "create_note").func(folder="00_Inbox", title="Editable", content="versión uno")
        edit = _tool(c, "notas", "append_or_edit_note").func(
            relative_path=created["path"], section_content="versión dos", mode="replace_body", accept_loss=True
        )
    path = c.vault_service.vault_path / created["path"]
    assert edit["status"] == "updated" and "versión dos" in path.read_text(encoding="utf-8")
    edit_row = next(r for r in c.action_log.list_recent(limit=5) if r["tool"] == "append_or_edit_note")
    assert c.undo_service.undo(edit_row["id"])["status"] == "undone"
    assert "versión uno" in path.read_text(encoding="utf-8") and "versión dos" not in path.read_text(encoding="utf-8")

    # A later edit by the user (or another agent) must never be wiped by an undo.
    with _Session():
        edit2 = _tool(c, "notas", "append_or_edit_note").func(
            relative_path=created["path"], section_content="otra", mode="append_dated_section"
        )
    path.write_text(path.read_text(encoding="utf-8") + "\nEdición manual del usuario\n", encoding="utf-8")
    c.vault_service._git_commit_if_dirty("manual")
    row2 = next(r for r in c.action_log.list_recent(limit=5) if r["status"] == "done" and r["tool"] == "append_or_edit_note")
    out = c.undo_service.undo(row2["id"])
    assert out["status"] == "failed" and "modificado" in out["detail"]["message"]
    assert "Edición manual del usuario" in path.read_text(encoding="utf-8")
    assert edit2["status"] == "updated"


def test_approved_taint_confirmation_is_logged_and_undoable(tmp_path: Path) -> None:
    c = _container(tmp_path)
    with _Session(tainted=True) as s:
        held = _tool(c, "notas", "create_note").func(folder="00_Inbox", title="Aprobada", content="x")
    assert held["status"] == "confirmation_required"
    pending = c.action_log.find_by_approval(held["confirmation_id"])
    assert pending["status"] == "pending" and pending["verdict"] == "confirm_taint"
    assert "read_web_page" in pending["taint_sources"]

    out = c.orchestrator.resolve_confirmation(session_id=s.session, confirmation_id=held["confirmation_id"], approve=True)
    assert out.reply.startswith("✅"), out.reply
    done = c.action_log.find_by_approval(held["confirmation_id"])
    assert done["status"] == "done" and done["undoable"]
    assert c.undo_service.undo(done["id"])["status"] == "undone"


def test_rejected_confirmation_is_closed_in_the_log(tmp_path: Path) -> None:
    c = _container(tmp_path)
    with _Session() as s:
        res = _tool(c, "agenda", "send_email").func(to="a@b.com", subject="x", body="y")
    assert c.action_log.find_by_approval(res["confirmation_id"])["status"] == "pending"
    c.orchestrator.resolve_confirmation(session_id=s.session, confirmation_id=res["confirmation_id"], approve=False)
    assert c.action_log.find_by_approval(res["confirmation_id"])["status"] == "rejected"


# ------------------------------------------------------------------------------ standing grants


def test_grant_lets_a_reversible_tool_run_without_asking_but_never_after_untrusted_content(tmp_path: Path) -> None:
    c = _container(tmp_path)
    with _Session():
        c.calendar_service  # noqa: B018 - touch
        note = _tool(c, "notas", "create_note").func(folder="00_Inbox", title="Borrable", content="x")
    path = note["path"]

    # Without a grant, deleting needs approval.
    with _Session():
        asked = _tool(c, "notas", "delete_note").func(relative_path=path)
    assert asked["status"] == "confirmation_required"

    created = c.standing_grants.create("delete_note", days=1, constraints={"relative_path": {"prefix": "00_Inbox/"}})
    assert created["status"] == "ok"
    with _Session(tainted=True):
        still_asks = _tool(c, "notas", "delete_note").func(relative_path=path)
    assert still_asks["status"] == "confirmation_required", "un permiso nunca vale tras leer contenido externo"

    with _Session():
        done = _tool(c, "notas", "delete_note").func(relative_path=path)
    assert done["status"] == "deleted"
    row = next(r for r in c.action_log.list_recent(limit=5) if r["tool"] == "delete_note" and r["verdict"] == "grant")
    assert row["status"] == "done"
    assert c.standing_grants.get(created["grant"]["id"])["uses_total"] == 1

    # Outside the constraint it asks again.
    other = c.vault_service.create_note(folder="01_Proyectos", title="Fuera", content="y", force_new=True)
    with _Session():
        out_of_scope = _tool(c, "notas", "delete_note").func(relative_path=other["path"])
    assert out_of_scope["status"] == "confirmation_required"


def test_grants_are_limited_to_grantable_tools_expire_and_cap_daily_use(tmp_path: Path) -> None:
    c = _container(tmp_path)
    grants: StandingGrants = c.standing_grants
    for tool in ("send_email", "delete_event", "merge_engineering_task", "create_note"):
        assert grants.create(tool)["status"] == "error"

    now = datetime(2030, 1, 1, 12, tzinfo=timezone.utc)
    clock = {"now": now}
    g = StandingGrants(c.db, clock=lambda: clock["now"])
    made = g.create("quick_reschedule", days=1, max_per_day=2)["grant"]
    assert g.match("quick_reschedule", {}) is not None
    g.consume(made["id"])
    g.consume(made["id"])
    assert g.match("quick_reschedule", {}) is None, "tope diario alcanzado"
    clock["now"] = now + timedelta(days=0.6)  # next calendar day, still before expiry
    assert g.match("quick_reschedule", {}) is not None, "el tope diario se reinicia al día siguiente"
    clock["now"] = now + timedelta(days=1.5)
    assert g.match("quick_reschedule", {}) is None, "caducado"
    assert g.revoke(made["id"]) is True
    assert g.revoke(made["id"]) is False


def test_model_has_no_tool_to_grant_itself_permissions_or_undo(tmp_path: Path) -> None:
    from tests.test_confirmation_gate import ian_tools

    c = _container(tmp_path)
    names = {t.name for t in ian_tools(c, list(c.orchestrator.toolkits))}
    for forbidden in ("create_grant", "grant_permission", "undo_action", "approve_mcp_tool", "standing_grants"):
        assert forbidden not in names


# ------------------------------------------------------------------------------------------- web API


def test_agentic_api_actions_grants_and_stats(tmp_path: Path) -> None:
    c = _container(tmp_path)
    client = TestClient(create_web_app(c, static_dir=tmp_path))
    with _Session():
        _tool(c, "notas", "create_note").func(folder="00_Inbox", title="Api", content="x")

    acts = client.get("/api/actions", params={"undoable": True}).json()["actions"]
    assert acts and acts[0]["tool"] == "create_note"
    assert client.get("/api/actions/verify").json()["ok"] is True
    undone = client.post(f"/api/actions/{acts[0]['id']}/undo").json()
    assert undone["status"] == "undone"

    r = client.post("/api/grants", json={"tool": "send_email"})
    assert r.status_code == 400
    ok = client.post("/api/grants", json={"tool": "delete_note", "days": 2, "max_per_day": 3})
    assert ok.status_code == 200
    gid = ok.json()["grant"]["id"]
    listed = client.get("/api/grants").json()
    assert any(g["id"] == gid for g in listed["grants"]) and "delete_note" in listed["grantable_tools"]
    assert client.delete(f"/api/grants/{gid}").json()["status"] == "revoked"
    assert client.delete(f"/api/grants/{gid}").status_code == 404

    stats = client.get("/api/confirmations/stats").json()
    assert {"total", "confirmed", "cancelled", "approval_rate"} <= set(stats)
    assert client.get("/api/jobs/executor").json()["max_workers"] >= 1
