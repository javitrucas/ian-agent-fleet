"""SQLite persistence for conversation context, agent/tool audit logs, and confirmations."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class Database:
    """Thread-safe SQLite storage at `/app/data/demo.db`."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), timeout=30.0, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock, self._conn:
            self._conn.executescript(
                """
                PRAGMA journal_mode=DELETE;
                PRAGMA busy_timeout=10000;

                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    role TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, id);

                CREATE TABLE IF NOT EXISTS agent_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    turn_id TEXT NOT NULL,
                    agent_name TEXT NOT NULL,
                    model_name TEXT NOT NULL,
                    input_tokens INTEGER NOT NULL DEFAULT 0,
                    output_tokens INTEGER NOT NULL DEFAULT 0,
                    summary TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_agent_runs_session ON agent_runs(session_id, id);

                CREATE TABLE IF NOT EXISTS tool_calls (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    turn_id TEXT NOT NULL,
                    agent_name TEXT NOT NULL,
                    tool_name TEXT NOT NULL,
                    arguments_json TEXT NOT NULL,
                    result_preview TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_tool_calls_session ON tool_calls(session_id, id);

                CREATE TABLE IF NOT EXISTS pending_confirmations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    action_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    summary_text TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at TEXT NOT NULL,
                    resolved_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_pending_conf_session
                    ON pending_confirmations(session_id, status, id);

                CREATE TABLE IF NOT EXISTS learned_preferences (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    scope TEXT NOT NULL,
                    pref_key TEXT NOT NULL,
                    rule_text TEXT NOT NULL,
                    reason TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active', 'superseded')),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_learned_prefs_scope_status
                    ON learned_preferences(scope, status, id);

                CREATE TABLE IF NOT EXISTS session_settings (
                    session_id TEXT PRIMARY KEY,
                    tts_mode TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS runtime_settings (
                    key TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS note_embeddings (
                    path TEXT PRIMARY KEY,
                    content_hash TEXT NOT NULL,
                    embedding_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS reminders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    notes TEXT NOT NULL DEFAULT '',
                    due_at TEXT NOT NULL DEFAULT '',
                    notify_before_minutes INTEGER NOT NULL DEFAULT 15,
                    status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'notified', 'done')),
                    obsidian_path TEXT NOT NULL DEFAULT '',
                    calendar_event_id TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    notified_at TEXT,
                    completed_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_reminders_status_due ON reminders(status, due_at);

                CREATE TABLE IF NOT EXISTS notifications (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    body TEXT NOT NULL,
                    kind TEXT NOT NULL DEFAULT 'reminder',
                    source_agent TEXT NOT NULL DEFAULT 'librarian',
                    reminder_id INTEGER,
                    event_uid TEXT NOT NULL DEFAULT '',
                    link_path TEXT NOT NULL DEFAULT '',
                    is_read INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_notifications_read ON notifications(is_read, id);
                """
            )

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def add_message(self, session_id: str, role: str, content: str) -> int:
        with self._lock, self._conn:
            cur = self._conn.execute(
                "INSERT INTO messages (session_id, role, content, created_at) VALUES (?, ?, ?, ?)",
                (session_id, role, content, _utc_now_iso()),
            )
            return int(cur.lastrowid)

    def get_recent_messages(self, session_id: str, limit: int = 12) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, role, content, created_at
                FROM messages
                WHERE session_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (session_id, limit),
            ).fetchall()
        return [dict(r) for r in reversed(rows)]

    def clear_session_messages(self, session_id: str) -> int:
        """Clear conversational history for a session while preserving audit logs."""
        with self._lock, self._conn:
            cur = self._conn.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
            return cur.rowcount

    def log_agent_run(
        self,
        *,
        session_id: str,
        turn_id: str,
        agent_name: str,
        model_name: str,
        input_tokens: int,
        output_tokens: int,
        summary: str,
    ) -> int:
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO agent_runs
                    (session_id, turn_id, agent_name, model_name, input_tokens, output_tokens, summary, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    turn_id,
                    agent_name,
                    model_name,
                    input_tokens,
                    output_tokens,
                    summary[:500],
                    _utc_now_iso(),
                ),
            )
            return int(cur.lastrowid)

    def log_tool_call(
        self,
        *,
        session_id: str,
        turn_id: str,
        agent_name: str,
        tool_name: str,
        arguments: dict[str, Any],
        result_preview: str,
        status: str,
    ) -> int:
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO tool_calls
                    (session_id, turn_id, agent_name, tool_name, arguments_json, result_preview, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    turn_id,
                    agent_name,
                    tool_name,
                    json.dumps(arguments, ensure_ascii=False, default=str),
                    result_preview[:1000],
                    status,
                    _utc_now_iso(),
                ),
            )
            return int(cur.lastrowid)

    def get_recent_activity(self, session_id: str, limit: int = 10) -> dict[str, Any]:
        """Fetch recent agent runs, tool calls, and token totals for diagnostics."""
        with self._lock:
            runs = self._conn.execute(
                """
                SELECT agent_name, model_name, input_tokens, output_tokens, summary, created_at
                FROM agent_runs
                WHERE session_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (session_id, limit),
            ).fetchall()
            tools = self._conn.execute(
                """
                SELECT agent_name, tool_name, status, result_preview, created_at
                FROM tool_calls
                WHERE session_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (session_id, limit),
            ).fetchall()
            totals = self._conn.execute(
                """
                SELECT
                    COALESCE(SUM(input_tokens), 0) AS total_input_tokens,
                    COALESCE(SUM(output_tokens), 0) AS total_output_tokens
                FROM agent_runs
                WHERE session_id = ?
                """,
                (session_id,),
            ).fetchone()
        return {
            "agent_runs": [dict(r) for r in runs],
            "tool_calls": [dict(t) for t in tools],
            "total_input_tokens": int(totals["total_input_tokens"]) if totals else 0,
            "total_output_tokens": int(totals["total_output_tokens"]) if totals else 0,
        }

    def create_pending_confirmation(
        self,
        *,
        session_id: str,
        action_type: str,
        payload: dict[str, Any],
        summary_text: str,
    ) -> int:
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO pending_confirmations
                    (session_id, action_type, payload_json, summary_text, status, created_at)
                VALUES (?, ?, ?, ?, 'pending', ?)
                """,
                (
                    session_id,
                    action_type,
                    json.dumps(payload, ensure_ascii=False),
                    summary_text,
                    _utc_now_iso(),
                ),
            )
            return int(cur.lastrowid)

    def get_pending_confirmation(self, confirmation_id: int, session_id: str | None = None) -> dict[str, Any] | None:
        with self._lock:
            if session_id is not None:
                row = self._conn.execute(
                    "SELECT * FROM pending_confirmations WHERE id = ? AND session_id = ?",
                    (confirmation_id, session_id),
                ).fetchone()
            else:
                row = self._conn.execute(
                    "SELECT * FROM pending_confirmations WHERE id = ?",
                    (confirmation_id,),
                ).fetchone()
        if not row:
            return None
        data = dict(row)
        data["payload"] = json.loads(data["payload_json"])
        return data

    def get_latest_pending_confirmation(self, session_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT * FROM pending_confirmations
                WHERE session_id = ? AND status = 'pending'
                ORDER BY id DESC
                LIMIT 1
                """,
                (session_id,),
            ).fetchone()
        if not row:
            return None
        data = dict(row)
        data["payload"] = json.loads(data["payload_json"])
        return data

    def resolve_pending_confirmation(self, confirmation_id: int, status: str) -> None:
        if status not in {"confirmed", "cancelled"}:
            raise ValueError(f"Estado de confirmación inválido: {status}")
        with self._lock, self._conn:
            self._conn.execute(
                "UPDATE pending_confirmations SET status = ?, resolved_at = ? WHERE id = ?",
                (status, _utc_now_iso(), confirmation_id),
            )

    def cancel_all_pending_confirmations(self, session_id: str) -> int:
        """Expire stale pending confirmations when the user starts a new unrelated request."""
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                UPDATE pending_confirmations
                SET status = 'cancelled', resolved_at = ?
                WHERE session_id = ? AND status = 'pending'
                """,
                (_utc_now_iso(), session_id),
            )
            return cur.rowcount


    def upsert_preference(
        self,
        *,
        scope: str,
        pref_key: str,
        rule_text: str,
        reason: str = "",
    ) -> dict[str, Any]:
        """Insert a new active preference and supersede any older rule with the same key."""
        now = _utc_now_iso()
        clean_scope = scope.strip().lower() or "global"
        clean_key = pref_key.strip().lower().replace(" ", "_")
        with self._lock, self._conn:
            superseded_cur = self._conn.execute(
                """
                UPDATE learned_preferences
                SET status = 'superseded', updated_at = ?
                WHERE pref_key = ? AND status = 'active'
                """,
                (now, clean_key),
            )
            cur = self._conn.execute(
                """
                INSERT INTO learned_preferences
                    (scope, pref_key, rule_text, reason, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, 'active', ?, ?)
                """,
                (clean_scope, clean_key, rule_text.strip(), reason.strip(), now, now),
            )
            return {
                "id": int(cur.lastrowid),
                "scope": clean_scope,
                "pref_key": clean_key,
                "rule_text": rule_text.strip(),
                "superseded_count": superseded_cur.rowcount,
                "updated_at": now,
            }

    def supersede_preference(self, pref_key_or_id: str) -> int:
        """Mark an active preference as superseded by key or numeric ID."""
        now = _utc_now_iso()
        with self._lock, self._conn:
            if str(pref_key_or_id).isdigit():
                cur = self._conn.execute(
                    "UPDATE learned_preferences SET status = 'superseded', updated_at = ? WHERE id = ? AND status = 'active'",
                    (now, int(pref_key_or_id)),
                )
            else:
                clean_key = pref_key_or_id.strip().lower().replace(" ", "_")
                cur = self._conn.execute(
                    "UPDATE learned_preferences SET status = 'superseded', updated_at = ? WHERE pref_key = ? AND status = 'active'",
                    (now, clean_key),
                )
            return cur.rowcount

    def get_active_preferences(self, scopes: list[str] | None = None) -> list[dict[str, Any]]:
        """Return active learned preferences ordered chronologically."""
        with self._lock:
            if scopes:
                placeholders = ",".join("?" for _ in scopes)
                rows = self._conn.execute(
                    f"""
                    SELECT id, scope, pref_key, rule_text, reason, created_at, updated_at
                    FROM learned_preferences
                    WHERE status = 'active' AND scope IN ({placeholders})
                    ORDER BY updated_at ASC, id ASC
                    """,
                    [s.lower() for s in scopes],
                ).fetchall()
            else:
                rows = self._conn.execute(
                    """
                    SELECT id, scope, pref_key, rule_text, reason, created_at, updated_at
                    FROM learned_preferences
                    WHERE status = 'active'
                    ORDER BY updated_at ASC, id ASC
                    """
                ).fetchall()
        return [dict(r) for r in rows]

    def list_all_preferences(self, limit: int = 50) -> list[dict[str, Any]]:
        """Return both active and superseded preferences (newest first) for Obsidian changelog."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, scope, pref_key, rule_text, reason, status, created_at, updated_at
                FROM learned_preferences
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]


    def get_session_tts_mode(self, session_id: str) -> str | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT tts_mode FROM session_settings WHERE session_id = ?",
                (session_id,),
            ).fetchone()
        return str(row["tts_mode"]) if row else None

    def set_session_tts_mode(self, session_id: str, tts_mode: str) -> None:
        if tts_mode not in {"auto", "on", "off"}:
            raise ValueError(f"Modo TTS inválido: {tts_mode}")
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO session_settings (session_id, tts_mode, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET tts_mode = excluded.tts_mode, updated_at = excluded.updated_at
                """,
                (session_id, tts_mode, _utc_now_iso()),
            )

    def get_runtime_settings(self) -> dict[str, Any]:
        """Return persisted global runtime settings overrides."""
        with self._lock:
            rows = self._conn.execute("SELECT key, value_json FROM runtime_settings").fetchall()
        out: dict[str, Any] = {}
        for row in rows:
            try:
                out[str(row["key"])] = json.loads(str(row["value_json"]))
            except json.JSONDecodeError:
                continue
        return out

    def set_runtime_settings(self, updates: dict[str, Any]) -> dict[str, Any]:
        """Persist global runtime settings overrides cleanly."""
        now = _utc_now_iso()
        with self._lock, self._conn:
            for key, value in updates.items():
                self._conn.execute(
                    """
                    INSERT INTO runtime_settings (key, value_json, updated_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at
                    """,
                    (str(key), json.dumps(value, ensure_ascii=False), now),
                )
        return self.get_runtime_settings()

    def get_chat_history(self, session_id: str, limit: int = 80, active_limit: int = 12) -> list[dict[str, Any]]:
        """Return chronological chat history annotated with whether each message is in active LLM context."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, role, content, created_at
                FROM messages
                WHERE session_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (session_id, limit),
            ).fetchall()
        chronological = [dict(r) for r in reversed(rows)]
        cutoff = max(0, len(chronological) - max(0, active_limit))
        for idx, item in enumerate(chronological):
            item["in_active_context"] = idx >= cutoff
        return chronological

    def get_agent_metrics(self, agent_name: str, limit: int = 15) -> dict[str, Any]:
        """Aggregate runs, tokens, and recent tool calls for one agent."""
        with self._lock:
            totals_rows = self._conn.execute(
                """
                SELECT
                    model_name,
                    COUNT(*) AS runs_count,
                    COALESCE(SUM(input_tokens), 0) AS input_tokens,
                    COALESCE(SUM(output_tokens), 0) AS output_tokens
                FROM agent_runs
                WHERE agent_name = ?
                GROUP BY model_name
                """,
                (agent_name,),
            ).fetchall()
            recent_runs = self._conn.execute(
                """
                SELECT session_id, turn_id, model_name, input_tokens, output_tokens, summary, created_at
                FROM agent_runs
                WHERE agent_name = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (agent_name, limit),
            ).fetchall()
            recent_tools = self._conn.execute(
                """
                SELECT session_id, turn_id, tool_name, arguments_json, result_preview, status, created_at
                FROM tool_calls
                WHERE agent_name = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (agent_name, limit),
            ).fetchall()
        by_model = [dict(r) for r in totals_rows]
        return {
            "runs_count": sum(int(r["runs_count"]) for r in by_model),
            "input_tokens": sum(int(r["input_tokens"]) for r in by_model),
            "output_tokens": sum(int(r["output_tokens"]) for r in by_model),
            "by_model": by_model,
            "recent_runs": [dict(r) for r in recent_runs],
            "recent_tools": [dict(t) for t in recent_tools],
        }

    def get_backend_overview(self, limit: int = 25) -> dict[str, Any]:
        """Return global token/run breakdown across all agents and recent tool executions."""
        with self._lock:
            by_agent_model = self._conn.execute(
                """
                SELECT
                    agent_name,
                    model_name,
                    COUNT(*) AS runs_count,
                    COALESCE(SUM(input_tokens), 0) AS input_tokens,
                    COALESCE(SUM(output_tokens), 0) AS output_tokens
                FROM agent_runs
                GROUP BY agent_name, model_name
                ORDER BY runs_count DESC
                """
            ).fetchall()
            recent_runs = self._conn.execute(
                """
                SELECT agent_name, model_name, input_tokens, output_tokens, summary, created_at
                FROM agent_runs
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            recent_tools = self._conn.execute(
                """
                SELECT agent_name, tool_name, status, result_preview, created_at
                FROM tool_calls
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            msg_count_row = self._conn.execute("SELECT COUNT(*) AS cnt FROM messages").fetchone()
        return {
            "by_agent_model": [dict(r) for r in by_agent_model],
            "recent_runs": [dict(r) for r in recent_runs],
            "recent_tools": [dict(t) for t in recent_tools],
            "total_messages": int(msg_count_row["cnt"]) if msg_count_row else 0,
        }

    # --- Note Embeddings Cache ---

    def get_note_embeddings_map(self) -> dict[str, tuple[str, list[float]]]:
        with self._lock:
            rows = self._conn.execute("SELECT path, content_hash, embedding_json FROM note_embeddings").fetchall()
        out: dict[str, tuple[str, list[float]]] = {}
        for r in rows:
            try:
                vec = json.loads(str(r["embedding_json"]))
                if isinstance(vec, list):
                    out[str(r["path"])] = (str(r["content_hash"]), [float(x) for x in vec])
            except (json.JSONDecodeError, TypeError, ValueError):
                continue
        return out

    def upsert_note_embedding(self, path: str, content_hash: str, vector: list[float]) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO note_embeddings (path, content_hash, embedding_json, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(path) DO UPDATE SET
                    content_hash = excluded.content_hash,
                    embedding_json = excluded.embedding_json,
                    updated_at = excluded.updated_at
                """,
                (path, content_hash, json.dumps(vector), _utc_now_iso()),
            )

    # --- Reminders & Proactive Web Notification Inbox ---

    def create_reminder(
        self,
        *,
        title: str,
        notes: str = "",
        due_at: str = "",
        notify_before_minutes: int = 15,
        obsidian_path: str = "",
        calendar_event_id: str = "",
    ) -> dict[str, Any]:
        now = _utc_now_iso()
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO reminders
                    (title, notes, due_at, notify_before_minutes, status, obsidian_path, calendar_event_id, created_at)
                VALUES (?, ?, ?, ?, 'pending', ?, ?, ?)
                """,
                (
                    title.strip(),
                    notes.strip(),
                    due_at.strip(),
                    max(0, int(notify_before_minutes)),
                    obsidian_path,
                    calendar_event_id,
                    now,
                ),
            )
            rid = int(cur.lastrowid)
        return self.get_reminder(rid) or {"id": rid, "title": title}

    def get_reminder(self, reminder_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM reminders WHERE id = ?", (reminder_id,)).fetchone()
        return dict(row) if row else None

    def list_reminders(self, status: str = "") -> list[dict[str, Any]]:
        with self._lock:
            if status.strip():
                rows = self._conn.execute(
                    "SELECT * FROM reminders WHERE status = ? ORDER BY CASE WHEN due_at='' THEN 1 ELSE 0 END, due_at ASC, id DESC",
                    (status.strip(),),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM reminders ORDER BY CASE WHEN status='done' THEN 1 ELSE 0 END, CASE WHEN due_at='' THEN 1 ELSE 0 END, due_at ASC, id DESC"
                ).fetchall()
        return [dict(r) for r in rows]

    def mark_reminder_notified(self, reminder_id: int) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "UPDATE reminders SET status = 'notified', notified_at = ? WHERE id = ? AND status = 'pending'",
                (_utc_now_iso(), reminder_id),
            )

    def complete_reminder(self, reminder_id_or_title: str | int) -> dict[str, Any] | None:
        now = _utc_now_iso()
        with self._lock, self._conn:
            key = str(reminder_id_or_title).strip()
            if key.isdigit():
                row = self._conn.execute("SELECT * FROM reminders WHERE id = ?", (int(key),)).fetchone()
            else:
                row = self._conn.execute(
                    "SELECT * FROM reminders WHERE LOWER(title) LIKE ? AND status != 'done' ORDER BY id DESC LIMIT 1",
                    (f"%{key.lower()}%",),
                ).fetchone()
            if not row:
                return None
            rid = int(row["id"])
            self._conn.execute(
                "UPDATE reminders SET status = 'done', completed_at = ? WHERE id = ?",
                (now, rid),
            )
        return self.get_reminder(rid)

    def create_notification(
        self,
        *,
        title: str,
        body: str,
        kind: str = "reminder",
        source_agent: str = "librarian",
        reminder_id: int | None = None,
        event_uid: str = "",
        link_path: str = "",
    ) -> dict[str, Any]:
        now = _utc_now_iso()
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO notifications
                    (title, body, kind, source_agent, reminder_id, event_uid, link_path, is_read, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (title.strip(), body.strip(), kind, source_agent, reminder_id, event_uid, link_path, now),
            )
            nid = int(cur.lastrowid)
            row = self._conn.execute("SELECT * FROM notifications WHERE id = ?", (nid,)).fetchone()
        return dict(row) if row else {"id": nid, "title": title}

    def has_event_notification(self, event_uid: str) -> bool:
        if not event_uid.strip():
            return False
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM notifications WHERE event_uid = ? LIMIT 1",
                (event_uid.strip(),),
            ).fetchone()
        return row is not None

    def list_notifications(self, limit: int = 40) -> dict[str, Any]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM notifications ORDER BY is_read ASC, id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            unread_row = self._conn.execute("SELECT COUNT(*) AS cnt FROM notifications WHERE is_read = 0").fetchone()
        return {
            "unread_count": int(unread_row["cnt"]) if unread_row else 0,
            "notifications": [dict(r) for r in rows],
        }

    def mark_notification_read(self, notification_id: int) -> None:
        with self._lock, self._conn:
            self._conn.execute("UPDATE notifications SET is_read = 1 WHERE id = ?", (notification_id,))

    def mark_all_notifications_read(self) -> int:
        with self._lock, self._conn:
            cur = self._conn.execute("UPDATE notifications SET is_read = 1 WHERE is_read = 0")
            return cur.rowcount
