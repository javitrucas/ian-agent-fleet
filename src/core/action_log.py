"""Tamper-evident log of what the agents did, with an inverse operation when one exists.

Every call to a tool with lasting effects (and every confirmation that was asked) is written
here with the verdict the policy gave it, the untrusted sources the turn had read, and the
approval that allowed it. Rows are chained: each ``hash`` covers the previous hash plus the
immutable fields, so editing or deleting an old row breaks :meth:`ActionLog.verify_chain`.
Only ``status``, ``result_json``, ``inverse_json`` and the undo columns are mutable, and they
are deliberately outside the hash.

``UndoService`` replays the inverse through the services directly (bypassing the model and the
confirmation gate, because the *user* is the one asking for the undo).
"""

from __future__ import annotations

import contextvars
import hashlib
import json
import logging
from datetime import datetime, timezone
from typing import Any, Callable

logger = logging.getLogger(__name__)

# Set by the agents so rows can say which turn and which agent produced an action.
current_turn_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("action_turn_id", default="")

_DDL = """
CREATE TABLE IF NOT EXISTS action_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    session_id TEXT NOT NULL DEFAULT '',
    turn_id TEXT NOT NULL DEFAULT '',
    agent TEXT NOT NULL DEFAULT '',
    tool TEXT NOT NULL,
    effect TEXT NOT NULL DEFAULT '',
    verdict TEXT NOT NULL,
    args_json TEXT NOT NULL,
    taint_sources TEXT NOT NULL DEFAULT '',
    approval_id INTEGER,
    prev_hash TEXT NOT NULL DEFAULT '',
    hash TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'done',
    result_json TEXT NOT NULL DEFAULT '',
    inverse_json TEXT NOT NULL DEFAULT '',
    undone_at TEXT NOT NULL DEFAULT '',
    undo_note TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_action_log_session ON action_log(session_id, id);
"""

MAX_ARGS_CHARS = 4000
MAX_RESULT_CHARS = 8000
GENESIS = "0" * 64


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _dump(value: Any, limit: int) -> str:
    try:
        text = json.dumps(value, ensure_ascii=False, default=str, sort_keys=True)
    except (TypeError, ValueError):
        text = str(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _row_hash(prev: str, fields: tuple[Any, ...]) -> str:
    payload = json.dumps([prev, *fields], ensure_ascii=False, default=str, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------------------------
# Inverse builders: pure functions of what the tool was asked and what it returned.
# ---------------------------------------------------------------------------------------------


def _inv_calendar_create(args: dict[str, Any], result: dict[str, Any]) -> dict[str, Any] | None:
    event = result.get("event") if isinstance(result.get("event"), dict) else None
    if result.get("status") != "created" or not event or not event.get("id"):
        return None
    return {"op": "calendar.delete_event", "event_id": event["id"], "calendar_id": event.get("calendar_id", ""),
            "label": f"borrar el evento «{event.get('title', '')}»"}


def _inv_reminder_create(args: dict[str, Any], result: dict[str, Any]) -> dict[str, Any] | None:
    reminder = result.get("reminder") if isinstance(result.get("reminder"), dict) else None
    if result.get("status") != "created" or not reminder or not reminder.get("id"):
        return None
    return {"op": "reminder.cancel", "reminder_id": reminder["id"],
            "calendar_event_id": reminder.get("calendar_event_id") or "",
            "label": f"cancelar el recordatorio «{reminder.get('title', '')}»"}


def _inv_finance_add(args: dict[str, Any], result: dict[str, Any]) -> dict[str, Any] | None:
    if result.get("status") != "ok" or not isinstance(result.get("row"), dict):
        return None
    row = result["row"]
    return {"op": "finance.remove_rows", "rows": [row], "updated_range": result.get("updated_range", ""),
            "label": f"retirar el gasto «{row.get('concepto', '')}» de la hoja"}


def _inv_vault_create(args: dict[str, Any], result: dict[str, Any]) -> dict[str, Any] | None:
    if result.get("status") != "created" or not result.get("path"):
        return None
    return {"op": "vault.trash_note", "path": result["path"], "label": f"mover la nota {result['path']} a la papelera"}


def _inv_vault_edit(args: dict[str, Any], result: dict[str, Any]) -> dict[str, Any] | None:
    if result.get("status") == "created":
        return _inv_vault_create(args, result)
    if result.get("status") in {"updated", "saved"} and result.get("path") and result.get("commit"):
        return {"op": "vault.restore_note", "path": result["path"], "post_commit": result["commit"],
                "label": f"restaurar la nota {result['path']} a como estaba"}
    return None


INVERSE_BUILDERS: dict[str, Callable[[dict[str, Any], dict[str, Any]], dict[str, Any] | None]] = {
    "calendar.create_event": _inv_calendar_create,
    "reminder.create": _inv_reminder_create,
    "finance.add_expense": _inv_finance_add,
    "vault.create_note": _inv_vault_create,
    "vault.upsert_note": _inv_vault_edit,
    "vault.restore_note": _inv_vault_edit,
}


def build_inverse(undo_key: str, args: dict[str, Any], result: Any) -> dict[str, Any] | None:
    builder = INVERSE_BUILDERS.get(undo_key)
    if builder is None or not isinstance(result, dict):
        return None
    try:
        return builder(args, result)
    except Exception:  # noqa: BLE001 - an undo hint must never break the action itself
        logger.exception("No se pudo construir la inversa de %s", undo_key)
        return None


class ActionLog:
    """Append-only, hash-chained journal of agent actions."""

    def __init__(self, db: Any) -> None:
        self.db = db
        db.ensure_schema(_DDL)

    # -- writing -------------------------------------------------------------------------------

    def record(
        self,
        *,
        session_id: str,
        tool: str,
        effect: str,
        verdict: str,
        args: dict[str, Any],
        agent: str = "",
        turn_id: str = "",
        taint_sources: list[str] | tuple[str, ...] = (),
        approval_id: int | None = None,
        result: Any = None,
        inverse: dict[str, Any] | None = None,
        status: str = "done",
    ) -> int:
        created_at = _now()
        args_json = _dump(args, MAX_ARGS_CHARS)
        taint = ",".join(sorted(set(taint_sources)))
        with self.db.transaction() as conn:
            last = conn.execute("SELECT hash FROM action_log ORDER BY id DESC LIMIT 1").fetchone()
            prev = last["hash"] if last else GENESIS
            digest = _row_hash(
                prev,
                (created_at, session_id, turn_id, agent, tool, effect, verdict, args_json, taint, approval_id),
            )
            cur = conn.execute(
                """
                INSERT INTO action_log
                    (created_at, session_id, turn_id, agent, tool, effect, verdict, args_json, taint_sources,
                     approval_id, prev_hash, hash, status, result_json, inverse_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    created_at, session_id, turn_id, agent, tool, effect, verdict, args_json, taint,
                    approval_id, prev, digest, status,
                    _dump(result, MAX_RESULT_CHARS) if result is not None else "",
                    json.dumps(inverse, ensure_ascii=False) if inverse else "",
                ),
            )
            return int(cur.lastrowid)

    def settle(self, action_id: int, *, status: str, result: Any = None, inverse: dict[str, Any] | None = None) -> None:
        """Fill in the outcome of an action that was logged when the verdict was taken."""
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE action_log SET status = ?, result_json = ?, inverse_json = ? WHERE id = ?",
                (
                    status,
                    _dump(result, MAX_RESULT_CHARS) if result is not None else "",
                    json.dumps(inverse, ensure_ascii=False) if inverse else "",
                    action_id,
                ),
            )

    def find_by_approval(self, approval_id: int) -> dict[str, Any] | None:
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM action_log WHERE approval_id = ? ORDER BY id DESC LIMIT 1", (approval_id,)
            ).fetchone()
        return self._public(row) if row else None

    def mark_undone(self, action_id: int, *, ok: bool, note: str = "") -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE action_log SET status = ?, undone_at = ?, undo_note = ? WHERE id = ?",
                ("undone" if ok else "undo_failed", _now() if ok else "", note[:400], action_id),
            )

    # -- reading -------------------------------------------------------------------------------

    @staticmethod
    def _public(row: Any) -> dict[str, Any]:
        data = dict(row)
        for key in ("inverse_json", "result_json"):
            raw = data.pop(key, "") or ""
            name = key.removesuffix("_json")
            try:
                data[name] = json.loads(raw) if raw else None
            except ValueError:
                data[name] = None
        data["undoable"] = bool(data.get("inverse")) and data.get("status") == "done"
        return data

    def get(self, action_id: int) -> dict[str, Any] | None:
        with self.db.transaction() as conn:
            row = conn.execute("SELECT * FROM action_log WHERE id = ?", (action_id,)).fetchone()
        return self._public(row) if row else None

    def list_recent(self, *, limit: int = 50, session_id: str = "", undoable_only: bool = False) -> list[dict[str, Any]]:
        sql = "SELECT * FROM action_log"
        clauses, params = [], []
        if session_id:
            clauses.append("session_id = ?")
            params.append(session_id)
        if undoable_only:
            clauses.append("status = 'done' AND inverse_json != ''")
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(max(1, min(500, int(limit))))
        with self.db.transaction() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._public(r) for r in rows]

    def last_undoable(self, session_id: str = "") -> dict[str, Any] | None:
        found = self.list_recent(limit=1, session_id=session_id, undoable_only=True)
        return found[0] if found else None

    def verify_chain(self) -> dict[str, Any]:
        """Recompute every hash. ``ok`` is False at the first row that was altered or removed."""
        prev = GENESIS
        checked = 0
        with self.db.transaction() as conn:
            rows = conn.execute("SELECT * FROM action_log ORDER BY id").fetchall()
        for row in rows:
            expected = _row_hash(
                prev,
                (
                    row["created_at"], row["session_id"], row["turn_id"], row["agent"], row["tool"], row["effect"],
                    row["verdict"], row["args_json"], row["taint_sources"], row["approval_id"],
                ),
            )
            if row["prev_hash"] != prev or row["hash"] != expected:
                return {"ok": False, "checked": checked, "first_bad_id": int(row["id"])}
            prev = row["hash"]
            checked += 1
        return {"ok": True, "checked": checked, "first_bad_id": None}


class UndoService:
    """Runs the inverse of a logged action through the real services."""

    def __init__(self, log: ActionLog, *, calendar: Any = None, reminders: Any = None, finance: Any = None,
                 vault: Any = None, db: Any = None) -> None:
        self.log = log
        self.calendar = calendar
        self.reminders = reminders
        self.finance = finance
        self.vault = vault
        self.db = db

    def undo(self, action_id: int) -> dict[str, Any]:
        entry = self.log.get(action_id)
        if entry is None:
            return {"status": "not_found", "message": f"No existe la acción {action_id}."}
        if entry["status"] == "undone":
            return {"status": "already_undone", "message": "Esa acción ya se había deshecho."}
        inverse = entry.get("inverse")
        if not inverse:
            return {"status": "not_undoable", "message": "Esta acción no se puede deshacer automáticamente."}
        try:
            result = self._run(inverse)
        except Exception as exc:  # noqa: BLE001 - report instead of crashing the chat
            logger.exception("Error deshaciendo la acción %s", action_id)
            result = {"status": "error", "message": str(exc)}
        ok = result.get("status") in {"ok", "deleted", "restored", "cancelled"}
        self.log.mark_undone(action_id, ok=ok, note=str(result.get("message") or result.get("status") or ""))
        label = inverse.get("label", "deshacer")
        message = f"Hecho: he vuelto a {label}." if ok else f"No he podido {label}: {result.get('message') or result.get('status')}"
        return {"status": "undone" if ok else "failed", "message": message, "detail": result, "action_id": action_id}

    def _run(self, inv: dict[str, Any]) -> dict[str, Any]:
        op = inv.get("op")
        if op == "calendar.delete_event" and self.calendar is not None:
            res = self.calendar.delete_event(event_id=inv["event_id"], calendar_id=inv.get("calendar_id", ""), confirmed=True)
            return {**res, "status": "ok" if res.get("status") in {"deleted", "not_found"} else res.get("status", "error")}
        if op == "reminder.cancel" and self.db is not None:
            row = self.db.complete_reminder(inv["reminder_id"])
            if inv.get("calendar_event_id") and self.calendar is not None:
                try:
                    self.calendar.delete_event(event_id=inv["calendar_event_id"], confirmed=True)
                except Exception:  # noqa: BLE001
                    logger.warning("No se pudo borrar el evento espejo del recordatorio", exc_info=True)
            return {"status": "cancelled" if row else "error", "message": "" if row else "El recordatorio ya no existe."}
        if op == "finance.remove_rows" and self.finance is not None:
            return self.finance.remove_appended_rows(inv.get("rows") or [], inv.get("updated_range", ""))
        if op == "vault.trash_note" and self.vault is not None:
            res = self.vault.delete_note(inv["path"], confirmed=True)
            return {**res, "status": "ok" if res.get("status") == "deleted" else res.get("status", "error")}
        if op == "vault.restore_note" and self.vault is not None:
            res = self.vault.restore_note_from_commit(inv["path"], inv.get("post_commit", ""))
            return {**res, "status": "ok" if res.get("status") in {"restored", "deleted"} else res.get("status", "error")}
        return {"status": "error", "message": f"Operación de deshacer desconocida: {op}"}
