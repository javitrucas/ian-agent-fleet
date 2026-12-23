"""SQLite persistence for conversation context, agent/tool audit logs, and confirmations."""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()



def summarize_turn_row(row: dict[str, Any]) -> dict[str, Any]:
    """Compact per-turn summary for chat bubbles (no span payloads)."""
    try:
        spans = json.loads(row.get("spans_json") or "[]")
    except Exception:
        spans = []
    if not isinstance(spans, list):
        spans = []
    agents: list[str] = []
    tool_count = 0
    error_count = 0
    for span in spans:
        if not isinstance(span, dict):
            continue
        agent = str(span.get("agent") or "")
        if agent and agent != "orchestrator" and agent not in agents:
            agents.append(agent)
        if span.get("kind") == "tool":
            tool_count += 1
        if str(span.get("status") or "ok") == "error":
            error_count += 1
    return {
        "route": row.get("route_kind") or row.get("route") or "multi_agent",
        "routed_agent": row.get("routed_agent") or "orchestrator",
        "total_ms": int(row.get("total_ms") or 0),
        "llm_calls": int(row.get("llm_calls") or 0),
        "cost_usd": float(row.get("estimated_cost_usd") or 0.0),
        "status": row.get("status") or "ok",
        "agents": agents,
        "tool_count": tool_count,
        "error_count": error_count,
    }

class Database:
    """Thread-safe SQLite storage at `/app/data/demo.db`."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), timeout=30.0, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        # Called with each new inbox row (e.g. web push). Run outside the DB lock.
        self._notification_listeners: list[Callable[[dict[str, Any]], None]] = []
        self._init_schema()

    def add_notification_listener(self, listener: Callable[[dict[str, Any]], None]) -> None:
        self._notification_listeners.append(listener)

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Yield the shared connection under the DB lock inside a transaction.

        Feature modules (schedules, flashcards, engineering tasks...) use this to
        own their tables without adding more methods to this class.
        """
        with self._lock, self._conn:
            yield self._conn

    def ensure_schema(self, ddl: str) -> None:
        """Run idempotent `CREATE TABLE/INDEX IF NOT EXISTS` DDL for a feature module."""
        with self._lock, self._conn:
            self._conn.executescript(ddl)

    def _init_schema(self) -> None:
        with self._lock, self._conn:
            self._conn.executescript(
                """
                PRAGMA journal_mode=WAL;
                PRAGMA synchronous=NORMAL;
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
                    kind TEXT NOT NULL DEFAULT 'preference',
                    confidence REAL NOT NULL DEFAULT 0.9,
                    evidence_count INTEGER NOT NULL DEFAULT 1,
                    valid_from TEXT NOT NULL DEFAULT '',
                    valid_until TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active', 'superseded')),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_learned_prefs_scope_status
                    ON learned_preferences(scope, status, id);

                CREATE TABLE IF NOT EXISTS semantic_memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    category TEXT NOT NULL DEFAULT 'contexto',
                    fact_key TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    details TEXT NOT NULL DEFAULT '',
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    confidence REAL NOT NULL DEFAULT 0.9,
                    evidence_count INTEGER NOT NULL DEFAULT 1,
                    status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active', 'superseded')),
                    valid_from TEXT NOT NULL,
                    valid_until TEXT NOT NULL DEFAULT '',
                    superseded_by_id INTEGER,
                    obsidian_path TEXT NOT NULL DEFAULT '',
                    embedding_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_semantic_mem_status_key
                    ON semantic_memories(status, fact_key, id);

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

                CREATE TABLE IF NOT EXISTS note_links (
                    source TEXT NOT NULL,
                    target TEXT NOT NULL,
                    kind TEXT NOT NULL DEFAULT 'agente',
                    status TEXT NOT NULL DEFAULT 'active',
                    reason TEXT NOT NULL DEFAULT '',
                    score REAL NOT NULL DEFAULT 0,
                    created_by TEXT NOT NULL DEFAULT 'librarian',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (source, target)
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

                CREATE TABLE IF NOT EXISTS feature_plans (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    slug TEXT UNIQUE NOT NULL,
                    title TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    architecture_plan TEXT NOT NULL,
                    files_to_touch_json TEXT NOT NULL DEFAULT '[]',
                    test_plan TEXT NOT NULL DEFAULT '',
                    branch_name TEXT NOT NULL DEFAULT '',
                    obsidian_path TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'planned' CHECK(status IN ('proposed', 'planned', 'in_progress', 'implemented', 'rejected')),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS chat_threads (
                    session_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_chat_threads_updated ON chat_threads(updated_at DESC);

                CREATE TABLE IF NOT EXISTS processed_external_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_key TEXT UNIQUE NOT NULL,
                    source TEXT NOT NULL,
                    summary TEXT NOT NULL DEFAULT '',
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_processed_events_source ON processed_external_events(source, id DESC);

                CREATE TABLE IF NOT EXISTS turn_traces (
                    turn_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    user_message TEXT NOT NULL DEFAULT '',
                    route_kind TEXT NOT NULL DEFAULT 'multi_agent',
                    routed_agent TEXT NOT NULL DEFAULT 'orchestrator',
                    total_ms INTEGER NOT NULL DEFAULT 0,
                    ttft_ms INTEGER NOT NULL DEFAULT 0,
                    llm_calls INTEGER NOT NULL DEFAULT 0,
                    tokens_in INTEGER NOT NULL DEFAULT 0,
                    tokens_out INTEGER NOT NULL DEFAULT 0,
                    estimated_cost_usd REAL NOT NULL DEFAULT 0.0,
                    status TEXT NOT NULL DEFAULT 'ok',
                    spans_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_turn_traces_session ON turn_traces(session_id, created_at DESC);
                """
            )
            # Lossless schema migrations for existing SQLite databases
            existing_pref_cols = {
                str(r["name"])
                for r in self._conn.execute("PRAGMA table_info(learned_preferences)").fetchall()
            }
            for col_name, col_def in (
                ("kind", "TEXT NOT NULL DEFAULT 'preference'"),
                ("confidence", "REAL NOT NULL DEFAULT 0.9"),
                ("evidence_count", "INTEGER NOT NULL DEFAULT 1"),
                ("valid_from", "TEXT NOT NULL DEFAULT ''"),
                ("valid_until", "TEXT NOT NULL DEFAULT ''"),
            ):
                if col_name not in existing_pref_cols:
                    self._conn.execute(f"ALTER TABLE learned_preferences ADD COLUMN {col_name} {col_def}")

            # Memory provenance (`fuente`: usuario|inferido|herramienta|web|agente) and why a fact was
            # superseded (`superseded_reason`: contradiccion|actualizacion|fusion|caducidad|usuario|invalidada).
            if "fuente" not in existing_pref_cols:
                self._conn.execute("ALTER TABLE learned_preferences ADD COLUMN fuente TEXT NOT NULL DEFAULT 'agente'")
            existing_fact_cols = {
                str(r["name"])
                for r in self._conn.execute("PRAGMA table_info(semantic_memories)").fetchall()
            }
            for col_name, col_def in (
                ("fuente", "TEXT NOT NULL DEFAULT 'agente'"),
                ("superseded_reason", "TEXT NOT NULL DEFAULT ''"),
            ):
                if col_name not in existing_fact_cols:
                    self._conn.execute(f"ALTER TABLE semantic_memories ADD COLUMN {col_name} {col_def}")

            # Attention policy columns (urgency/topic/dedupe/snooze/feedback) on the web inbox.
            existing_notif_cols = {
                str(r["name"])
                for r in self._conn.execute("PRAGMA table_info(notifications)").fetchall()
            }
            for col_name, col_def in (
                ("urgency", "INTEGER NOT NULL DEFAULT 0"),
                ("topic", "TEXT NOT NULL DEFAULT ''"),
                ("dedupe_key", "TEXT NOT NULL DEFAULT ''"),
                ("snoozed_until", "TEXT NOT NULL DEFAULT ''"),
                ("feedback", "TEXT NOT NULL DEFAULT ''"),
            ):
                if col_name not in existing_notif_cols:
                    self._conn.execute(f"ALTER TABLE notifications ADD COLUMN {col_name} {col_def}")
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_notifications_dedupe ON notifications(dedupe_key, id)"
            )

            existing_msg_cols = {
                str(r["name"])
                for r in self._conn.execute("PRAGMA table_info(messages)").fetchall()
            }
            if "artifacts_json" not in existing_msg_cols:
                self._conn.execute("ALTER TABLE messages ADD COLUMN artifacts_json TEXT NOT NULL DEFAULT '[]'")
            if "agent_id" not in existing_msg_cols:
                self._conn.execute("ALTER TABLE messages ADD COLUMN agent_id TEXT")
            if "turn_id" not in existing_msg_cols:
                self._conn.execute("ALTER TABLE messages ADD COLUMN turn_id TEXT")

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def add_message(
        self,
        session_id: str,
        role: str,
        content: str,
        *,
        visual_artifacts: list[dict[str, Any]] | None = None,
        agent_id: str | None = None,
        turn_id: str | None = None,
    ) -> int:
        artifacts_payload = json.dumps(visual_artifacts or [], ensure_ascii=False)
        now = _utc_now_iso()
        with self._lock, self._conn:
            cur = self._conn.execute(
                "INSERT INTO messages (session_id, role, content, artifacts_json, created_at, agent_id, turn_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (session_id, role, content, artifacts_payload, now, agent_id, turn_id),
            )
            if session_id.startswith("web:"):
                existing = self._conn.execute(
                    "SELECT title FROM chat_threads WHERE session_id = ?",
                    (session_id,),
                ).fetchone()
                if existing is None:
                    clean_snippet = " ".join((content or "").strip().split())
                    if session_id == "web:local":
                        auto_title = "Principal"
                    elif role == "user" and clean_snippet:
                        auto_title = (clean_snippet[:42] + "…") if len(clean_snippet) > 42 else clean_snippet
                    else:
                        auto_title = "Nueva conversación"
                    self._conn.execute(
                        "INSERT INTO chat_threads (session_id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
                        (session_id, auto_title, now, now),
                    )
                else:
                    if (
                        role == "user"
                        and str(existing["title"]) in {"Nueva conversación", "Conversación"}
                        and session_id != "web:local"
                    ):
                        clean_snippet = " ".join((content or "").strip().split())
                        if clean_snippet:
                            new_title = (clean_snippet[:42] + "…") if len(clean_snippet) > 42 else clean_snippet
                            self._conn.execute(
                                "UPDATE chat_threads SET title = ?, updated_at = ? WHERE session_id = ?",
                                (new_title, now, session_id),
                            )
                    else:
                        self._conn.execute(
                            "UPDATE chat_threads SET updated_at = ? WHERE session_id = ?",
                            (now, session_id),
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
        payload_json = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        with self._lock, self._conn:
            # The model sometimes re-issues the same gated call in a later step/turn: reuse the
            # identical pending row instead of piling up duplicates the user has to approve twice.
            dup = self._conn.execute(
                "SELECT id, payload_json FROM pending_confirmations "
                "WHERE session_id = ? AND action_type = ? AND status = 'pending' ORDER BY id DESC LIMIT 50",
                (session_id, action_type),
            ).fetchall()
            for row in dup:
                try:
                    same = json.dumps(json.loads(row["payload_json"]), ensure_ascii=False, sort_keys=True) == payload_json
                except (TypeError, ValueError):
                    same = False
                if same:
                    return int(row["id"])
            cur = self._conn.execute(
                """
                INSERT INTO pending_confirmations
                    (session_id, action_type, payload_json, summary_text, status, created_at)
                VALUES (?, ?, ?, ?, 'pending', ?)
                """,
                (
                    session_id,
                    action_type,
                    payload_json,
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

    def list_session_pending_confirmations(self, session_id: str) -> list[dict[str, Any]]:
        """All pending approvals of one session, oldest first (a bare "confirmo" approves them all)."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM pending_confirmations WHERE session_id = ? AND status = 'pending' ORDER BY id ASC",
                (session_id,),
            ).fetchall()
        out = []
        for row in rows:
            data = dict(row)
            data["payload"] = json.loads(data["payload_json"])
            out.append(data)
        return out

    def list_pending_confirmations(self, limit: int = 20) -> list[dict[str, Any]]:
        """Every pending approval across channels (Telegram, web, schedules): one inbox."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM pending_confirmations WHERE status = 'pending' ORDER BY id DESC LIMIT ?",
                (max(1, int(limit)),),
            ).fetchall()
        out = []
        for row in rows:
            data = dict(row)
            data["payload"] = json.loads(data["payload_json"])
            out.append(data)
        return out

    def expire_stale_confirmations(self, max_age_hours: float) -> int:
        """Cancel approvals older than ``max_age_hours`` so stale context never runs late."""
        from datetime import timedelta

        cutoff = (datetime.now(timezone.utc) - timedelta(hours=float(max_age_hours))).isoformat()
        with self._lock, self._conn:
            cur = self._conn.execute(
                "UPDATE pending_confirmations SET status = 'cancelled', resolved_at = ? "
                "WHERE status = 'pending' AND created_at < ?",
                (_utc_now_iso(), cutoff),
            )
            return int(cur.rowcount or 0)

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
        kind: str = "preference",
        confidence: float = 0.9,
        fuente: str = "agente",
    ) -> dict[str, Any]:
        """Insert a new active preference, reinforce identical ones, or supersede older rules with same key."""
        now = _utc_now_iso()
        clean_scope = scope.strip().lower() or "global"
        clean_key = pref_key.strip().lower().replace(" ", "_")
        clean_rule = rule_text.strip()
        clean_kind = (kind or "preference").strip().lower()
        clean_conf = max(0.1, min(1.0, float(confidence)))
        with self._lock, self._conn:
            existing_same = self._conn.execute(
                """
                SELECT id, evidence_count, confidence, valid_from, created_at
                FROM learned_preferences
                WHERE pref_key = ? AND scope = ? AND status = 'active' AND LOWER(rule_text) = LOWER(?)
                ORDER BY id DESC LIMIT 1
                """,
                (clean_key, clean_scope, clean_rule),
            ).fetchone()
            if existing_same:
                new_ev = int(existing_same["evidence_count"] or 1) + 1
                new_conf = min(1.0, max(float(existing_same["confidence"] or 0.9), clean_conf) + 0.05)
                self._conn.execute(
                    """
                    UPDATE learned_preferences
                    SET evidence_count = ?, confidence = ?, reason = CASE WHEN ? != '' THEN ? ELSE reason END, updated_at = ?
                    WHERE id = ?
                    """,
                    (new_ev, new_conf, reason.strip(), reason.strip(), now, int(existing_same["id"])),
                )
                return {
                    "id": int(existing_same["id"]),
                    "scope": clean_scope,
                    "pref_key": clean_key,
                    "rule_text": clean_rule,
                    "kind": clean_kind,
                    "confidence": round(new_conf, 2),
                    "evidence_count": new_ev,
                    "superseded_count": 0,
                    "reinforced": True,
                    "valid_from": existing_same["valid_from"] or existing_same["created_at"],
                    "updated_at": now,
                }

            superseded_cur = self._conn.execute(
                """
                UPDATE learned_preferences
                SET status = 'superseded', valid_until = ?, updated_at = ?
                WHERE pref_key = ? AND status = 'active'
                """,
                (now, now, clean_key),
            )
            cur = self._conn.execute(
                """
                INSERT INTO learned_preferences
                    (scope, pref_key, rule_text, reason, kind, confidence, evidence_count, valid_from, valid_until, status, created_at, updated_at, fuente)
                VALUES (?, ?, ?, ?, ?, ?, 1, ?, '', 'active', ?, ?, ?)
                """,
                (clean_scope, clean_key, clean_rule, reason.strip(), clean_kind, clean_conf, now, now, now, (fuente or "agente").strip().lower()),
            )
            return {
                "id": int(cur.lastrowid),
                "scope": clean_scope,
                "pref_key": clean_key,
                "rule_text": clean_rule,
                "kind": clean_kind,
                "confidence": round(clean_conf, 2),
                "evidence_count": 1,
                "superseded_count": superseded_cur.rowcount,
                "reinforced": False,
                "fuente": (fuente or "agente").strip().lower(),
                "valid_from": now,
                "updated_at": now,
            }

    def supersede_preference(self, pref_key_or_id: str) -> int:
        """Mark an active preference as superseded by key or numeric ID."""
        now = _utc_now_iso()
        with self._lock, self._conn:
            if str(pref_key_or_id).isdigit():
                cur = self._conn.execute(
                    "UPDATE learned_preferences SET status = 'superseded', valid_until = ?, updated_at = ? WHERE id = ? AND status = 'active'",
                    (now, now, int(pref_key_or_id)),
                )
            else:
                clean_key = pref_key_or_id.strip().lower().replace(" ", "_")
                cur = self._conn.execute(
                    "UPDATE learned_preferences SET status = 'superseded', valid_until = ?, updated_at = ? WHERE pref_key = ? AND status = 'active'",
                    (now, now, clean_key),
                )
            return cur.rowcount

    def get_active_preferences(self, scopes: list[str] | None = None) -> list[dict[str, Any]]:
        """Return active learned preferences ordered chronologically."""
        with self._lock:
            if scopes:
                placeholders = ",".join("?" for _ in scopes)
                rows = self._conn.execute(
                    f"""
                    SELECT id, scope, pref_key, rule_text, reason, kind, confidence, evidence_count, valid_from, valid_until, created_at, updated_at, fuente
                    FROM learned_preferences
                    WHERE status = 'active' AND scope IN ({placeholders})
                    ORDER BY updated_at ASC, id ASC
                    """,
                    [s.lower() for s in scopes],
                ).fetchall()
            else:
                rows = self._conn.execute(
                    """
                    SELECT id, scope, pref_key, rule_text, reason, kind, confidence, evidence_count, valid_from, valid_until, created_at, updated_at, fuente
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
                SELECT id, scope, pref_key, rule_text, reason, kind, confidence, evidence_count, valid_from, valid_until, status, created_at, updated_at, fuente
                FROM learned_preferences
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def upsert_semantic_memory(
        self,
        *,
        category: str,
        fact_key: str,
        summary: str,
        details: str = "",
        tags: list[str] | None = None,
        confidence: float = 0.9,
        obsidian_path: str = "",
        embedding: list[float] | None = None,
        fuente: str = "agente",
    ) -> dict[str, Any]:
        """Store an atomic Zettelkasten fact with bi-temporal history (ADD / UPDATE / REINFORCE)."""
        now = _utc_now_iso()
        clean_cat = category.strip().lower() or "contexto"
        clean_key = fact_key.strip().lower().replace(" ", "_")
        clean_summary = summary.strip()
        clean_tags = json.dumps([str(t).strip().lower() for t in (tags or []) if str(t).strip()], ensure_ascii=False)
        clean_emb = json.dumps([float(x) for x in (embedding or [])])
        clean_conf = max(0.1, min(1.0, float(confidence)))
        clean_fuente = (fuente or "agente").strip().lower()

        with self._lock, self._conn:
            existing_same = self._conn.execute(
                """
                SELECT id, evidence_count, confidence, valid_from
                FROM semantic_memories
                WHERE fact_key = ? AND status = 'active' AND LOWER(summary) = LOWER(?)
                ORDER BY id DESC LIMIT 1
                """,
                (clean_key, clean_summary),
            ).fetchone()
            if existing_same:
                new_ev = int(existing_same["evidence_count"] or 1) + 1
                new_conf = min(1.0, max(float(existing_same["confidence"] or 0.9), clean_conf) + 0.05)
                self._conn.execute(
                    """
                    UPDATE semantic_memories
                    SET evidence_count = ?, confidence = ?, details = CASE WHEN ? != '' THEN ? ELSE details END,
                        tags_json = ?, obsidian_path = CASE WHEN ? != '' THEN ? ELSE obsidian_path END,
                        embedding_json = CASE WHEN ? != '[]' THEN ? ELSE embedding_json END,
                        fuente = CASE WHEN ? = 'usuario' THEN 'usuario' ELSE fuente END,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        new_ev,
                        new_conf,
                        details.strip(),
                        details.strip(),
                        clean_tags,
                        obsidian_path,
                        obsidian_path,
                        clean_emb,
                        clean_emb,
                        clean_fuente,
                        now,
                        int(existing_same["id"]),
                    ),
                )
                row = self._conn.execute("SELECT * FROM semantic_memories WHERE id = ?", (int(existing_same["id"]),)).fetchone()
                out = self._hydrate_semantic_memory(row)
                out["reinforced"] = True
                out["superseded_count"] = 0
                return out

            cur = self._conn.execute(
                """
                INSERT INTO semantic_memories
                    (category, fact_key, summary, details, tags_json, confidence, evidence_count, status,
                     valid_from, valid_until, obsidian_path, embedding_json, created_at, updated_at, fuente)
                VALUES (?, ?, ?, ?, ?, ?, 1, 'active', ?, '', ?, ?, ?, ?, ?)
                """,
                (clean_cat, clean_key, clean_summary, details.strip(), clean_tags, clean_conf, now, obsidian_path, clean_emb, now, now, clean_fuente),
            )
            new_id = int(cur.lastrowid)
            sup_cur = self._conn.execute(
                """
                UPDATE semantic_memories
                SET status = 'superseded', valid_until = ?, superseded_by_id = ?, superseded_reason = 'actualizacion', updated_at = ?
                WHERE fact_key = ? AND status = 'active' AND id != ?
                """,
                (now, new_id, now, clean_key, new_id),
            )
            row = self._conn.execute("SELECT * FROM semantic_memories WHERE id = ?", (new_id,)).fetchone()
            out = self._hydrate_semantic_memory(row)
            out["reinforced"] = False
            out["superseded_count"] = sup_cur.rowcount
            return out

    @staticmethod
    def _hydrate_semantic_memory(row: sqlite3.Row | None) -> dict[str, Any]:
        if not row:
            return {}
        d = dict(row)
        try:
            d["tags"] = json.loads(d.pop("tags_json", "[]") or "[]")
        except json.JSONDecodeError:
            d["tags"] = []
        try:
            d["embedding"] = json.loads(d.pop("embedding_json", "[]") or "[]")
        except json.JSONDecodeError:
            d["embedding"] = []
        return d

    def invalidate_semantic_memory(self, memory_id_or_key: str | int, reason: str = "") -> int:
        """Bi-temporally expire a semantic memory without deleting audit history."""
        now = _utc_now_iso()
        key = str(memory_id_or_key).strip()
        with self._lock, self._conn:
            if key.isdigit():
                cur = self._conn.execute(
                    "UPDATE semantic_memories SET status = 'superseded', valid_until = ?, superseded_reason = ?, updated_at = ? WHERE id = ? AND status = 'active'",
                    (now, reason, now, int(key)),
                )
            else:
                clean_key = key.lower().replace(" ", "_")
                cur = self._conn.execute(
                    "UPDATE semantic_memories SET status = 'superseded', valid_until = ?, superseded_reason = ?, updated_at = ? WHERE fact_key = ? AND status = 'active'",
                    (now, reason, now, clean_key),
                )
            return cur.rowcount

    def list_semantic_memories(self, *, status: str = "active", limit: int = 80, include_embeddings: bool = False) -> list[dict[str, Any]]:
        """List atomic semantic memories filtered by status ('active', 'superseded', or '' for all)."""
        with self._lock:
            if status:
                rows = self._conn.execute(
                    "SELECT * FROM semantic_memories WHERE status = ? ORDER BY updated_at DESC, id DESC LIMIT ?",
                    (status, limit),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM semantic_memories ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        items = [self._hydrate_semantic_memory(r) for r in rows]
        if not include_embeddings:
            for item in items:
                item.pop("embedding", None)
        return items

    # --- Vault-backed memory (the notes are the truth; these rows are their index) ---

    def semantic_memory_versions(self, fact_key_or_id: str | int) -> list[dict[str, Any]]:
        """All versions of a fact (newest first), by key or by the id of any version."""
        key = str(fact_key_or_id).strip()
        with self._lock:
            if key.isdigit():
                row = self._conn.execute("SELECT fact_key FROM semantic_memories WHERE id = ?", (int(key),)).fetchone()
                if row is None:
                    return []
                key = str(row["fact_key"])
            rows = self._conn.execute(
                "SELECT * FROM semantic_memories WHERE fact_key = ? ORDER BY id DESC",
                (key.lower().replace(" ", "_"),),
            ).fetchall()
        items = [self._hydrate_semantic_memory(r) for r in rows]
        for item in items:
            item.pop("embedding", None)
        return items

    def preference_versions(self, pref_key_or_id: str | int) -> list[dict[str, Any]]:
        """All versions of a rule (newest first), by key or by the id of any version."""
        key = str(pref_key_or_id).strip()
        with self._lock:
            if key.isdigit():
                row = self._conn.execute("SELECT pref_key FROM learned_preferences WHERE id = ?", (int(key),)).fetchone()
                if row is None:
                    return []
                key = str(row["pref_key"])
            rows = self._conn.execute(
                "SELECT * FROM learned_preferences WHERE pref_key = ? ORDER BY id DESC",
                (key.lower().replace(" ", "_"),),
            ).fetchall()
        return [dict(r) for r in rows]

    def update_semantic_memory_from_note(
        self,
        memory_id: int,
        *,
        summary: str,
        details: str,
        category: str,
        tags: list[str],
        confidence: float | None,
        embedding: list[float] | None,
        obsidian_path: str,
        fuente: str | None = None,
    ) -> None:
        """In-place correction made by the user in the note (not a new version)."""
        with self._lock, self._conn:
            self._conn.execute(
                """
                UPDATE semantic_memories
                SET summary = ?, details = ?, category = ?, tags_json = ?,
                    confidence = COALESCE(?, confidence), obsidian_path = ?,
                    embedding_json = CASE WHEN ? != '[]' THEN ? ELSE embedding_json END,
                    fuente = COALESCE(?, fuente),
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    summary.strip(),
                    details.strip(),
                    category.strip().lower() or "contexto",
                    json.dumps(tags, ensure_ascii=False),
                    confidence,
                    obsidian_path,
                    json.dumps([float(x) for x in (embedding or [])]),
                    json.dumps([float(x) for x in (embedding or [])]),
                    fuente,
                    _utc_now_iso(),
                    int(memory_id),
                ),
            )

    def update_preference_from_note(
        self,
        pref_id: int,
        *,
        scope: str,
        rule_text: str,
        reason: str,
        confidence: float | None,
        fuente: str | None = None,
    ) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                """
                UPDATE learned_preferences
                SET scope = ?, rule_text = ?, reason = CASE WHEN ? != '' THEN ? ELSE reason END,
                    confidence = COALESCE(?, confidence), fuente = COALESCE(?, fuente), updated_at = ?
                WHERE id = ?
                """,
                (scope, rule_text.strip(), reason.strip(), reason.strip(), confidence, fuente, _utc_now_iso(), int(pref_id)),
            )

    def get_semantic_memory(self, memory_id: int) -> dict[str, Any]:
        """One semantic memory row by id (any status), without its embedding; ``{}`` if missing."""
        with self._lock:
            row = self._conn.execute("SELECT * FROM semantic_memories WHERE id = ?", (int(memory_id),)).fetchone()
        item = self._hydrate_semantic_memory(row)
        item.pop("embedding", None)
        return item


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
                SELECT id, role, content, artifacts_json, created_at, agent_id, turn_id
                FROM messages
                WHERE session_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (session_id, limit),
            ).fetchall()
        chronological: list[dict[str, Any]] = []
        for r in reversed(rows):
            item = dict(r)
            raw_arts = item.pop("artifacts_json", "[]") or "[]"
            try:
                parsed = json.loads(raw_arts)
                item["visual_artifacts"] = parsed if isinstance(parsed, list) else []
            except Exception:
                item["visual_artifacts"] = []
            if not item.get("agent_id"):
                item.pop("agent_id", None)
            if not item.get("turn_id"):
                item.pop("turn_id", None)
            chronological.append(item)
        cutoff = max(0, len(chronological) - max(0, active_limit))
        for idx, item in enumerate(chronological):
            item["in_active_context"] = idx >= cutoff
        self._attach_turn_summaries(chronological)
        return chronological

    def get_message_artifact(self, message_id: int, artifact_id: str) -> dict[str, Any] | None:
        """One stored visual artifact, complete (the chat history leaves the heavy ones out)."""
        with self._lock:
            row = self._conn.execute("SELECT artifacts_json FROM messages WHERE id = ?", (message_id,)).fetchone()
        try:
            stored = json.loads((row["artifacts_json"] if row else None) or "[]")
        except ValueError:
            return None
        items = stored if isinstance(stored, list) else []
        return next((a for a in items if isinstance(a, dict) and a.get("artifact_id") == artifact_id), None)

    def _attach_turn_summaries(self, items: list[dict[str, Any]]) -> None:
        """Add a compact ``turn_summary`` (agents, tools, duration, cost) to assistant messages."""
        turn_ids = sorted({str(i["turn_id"]) for i in items if i.get("turn_id")})
        if not turn_ids:
            return
        placeholders = ",".join("?" for _ in turn_ids)
        with self._lock:
            rows = self._conn.execute(
                "SELECT turn_id, route_kind, routed_agent, total_ms, llm_calls, estimated_cost_usd, status, spans_json "
                f"FROM turn_traces WHERE turn_id IN ({placeholders})",
                turn_ids,
            ).fetchall()
        by_id = {str(r["turn_id"]): summarize_turn_row(dict(r)) for r in rows}
        for item in items:
            summary = by_id.get(str(item.get("turn_id") or ""))
            if summary is not None:
                item["turn_summary"] = summary

    def list_conversations(self, limit: int = 50) -> list[dict[str, Any]]:
        """List web conversation threads ordered by most recently active."""
        with self._lock, self._conn:
            # Ensure default `web:local` row exists cleanly
            now = _utc_now_iso()
            self._conn.execute(
                "INSERT OR IGNORE INTO chat_threads (session_id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
                ("web:local", "Principal", now, now),
            )
            rows = self._conn.execute(
                """
                SELECT
                    t.session_id,
                    t.title,
                    t.created_at,
                    t.updated_at,
                    (SELECT COUNT(*) FROM messages m WHERE m.session_id = t.session_id) AS message_count,
                    (SELECT content FROM messages m2 WHERE m2.session_id = t.session_id ORDER BY m2.id DESC LIMIT 1) AS last_message
                FROM chat_threads t
                WHERE t.session_id LIKE 'web:%' AND t.session_id NOT LIKE 'bench:%'
                ORDER BY t.updated_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            item["last_message"] = (item.get("last_message") or "")[:90]
            out.append(item)
        return out

    def create_conversation(self, title: str = "Nueva conversación") -> dict[str, Any]:
        """Create a new isolated web conversation thread."""
        import uuid as _uuid

        clean_title = " ".join((title or "").strip().split())[:64] or "Nueva conversación"
        sid = f"web:{_uuid.uuid4().hex[:8]}"
        now = _utc_now_iso()
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO chat_threads (session_id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (sid, clean_title, now, now),
            )
        return {
            "session_id": sid,
            "title": clean_title,
            "created_at": now,
            "updated_at": now,
            "message_count": 0,
            "last_message": "",
        }

    def rename_conversation(self, session_id: str, title: str) -> dict[str, Any] | None:
        """Rename an existing web conversation thread."""
        clean_title = " ".join((title or "").strip().split())[:64]
        if not clean_title:
            return None
        now = _utc_now_iso()
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO chat_threads (session_id, title, created_at, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET title = excluded.title, updated_at = excluded.updated_at
                """,
                (session_id, clean_title, now, now),
            )
            row = self._conn.execute(
                "SELECT session_id, title, created_at, updated_at FROM chat_threads WHERE session_id = ?",
                (session_id,),
            ).fetchone()
        return dict(row) if row else None

    def delete_conversation(self, session_id: str) -> dict[str, Any]:
        """Delete a non-default web conversation (or clear default `web:local` cleanly)."""
        with self._lock, self._conn:
            deleted_msgs = self._conn.execute("DELETE FROM messages WHERE session_id = ?", (session_id,)).rowcount
            if session_id != "web:local":
                self._conn.execute("DELETE FROM chat_threads WHERE session_id = ?", (session_id,))
        return {"status": "deleted", "session_id": session_id, "deleted_messages": int(deleted_msgs or 0)}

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

    def get_today_model_usage_summary(self, hydrogen_daily_limit: int = 20) -> dict[str, Any]:
        """Return today's UTC usage counts per model and remaining free-tier Hydrogen quota."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT
                    model_name,
                    COUNT(*) AS runs_today,
                    COALESCE(SUM(input_tokens), 0) AS input_tokens_today,
                    COALESCE(SUM(output_tokens), 0) AS output_tokens_today
                FROM agent_runs
                WHERE substr(created_at, 1, 10) = date('now')
                GROUP BY model_name
                ORDER BY runs_today DESC
                """
            ).fetchall()
        models_today = [dict(r) for r in rows]
        hydrogen_used = sum(
            int(r["runs_today"])
            for r in models_today
            if str(r.get("model_name") or "").strip().lower() == "gemini-4-hydrogen"
        )
        rem_h = max(0, hydrogen_daily_limit - hydrogen_used)
        rem_pct = round((rem_h / max(1, hydrogen_daily_limit)) * 100.0, 1)
        return {
            "date_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            "hydrogen_daily_limit": hydrogen_daily_limit,
            "hydrogen_used_today": hydrogen_used,
            "hydrogen_remaining_today": rem_h,
            "hydrogen_remaining_pct": rem_pct,
            "hydrogen_used_pct": round(100.0 - rem_pct, 1),
            "by_model_today": models_today,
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

    def prune_note_embeddings(self, keep_paths: set[str]) -> int:
        """Drop cached vectors of notes that no longer exist (renamed/deleted)."""
        with self._lock, self._conn:
            rows = self._conn.execute("SELECT path FROM note_embeddings").fetchall()
            stale = [str(r["path"]) for r in rows if str(r["path"]) not in keep_paths]
            for path in stale:
                self._conn.execute("DELETE FROM note_embeddings WHERE path = ?", (path,))
        return len(stale)

    # --- Agent note links (auto-relations with review) ---

    @staticmethod
    def _link_pair(a: str, b: str) -> tuple[str, str]:
        return (a, b) if a <= b else (b, a)

    def get_note_link(self, a: str, b: str) -> dict[str, Any] | None:
        src, dst = self._link_pair(a, b)
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM note_links WHERE source = ? AND target = ?", (src, dst)
            ).fetchone()
        return dict(row) if row else None

    def upsert_note_link(
        self, a: str, b: str, *, status: str, reason: str = "", score: float = 0.0,
        kind: str = "agente", created_by: str = "librarian",
    ) -> None:
        src, dst = self._link_pair(a, b)
        now = _utc_now_iso()
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO note_links (source, target, kind, status, reason, score, created_by, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source, target) DO UPDATE SET
                    kind = excluded.kind,
                    status = excluded.status,
                    reason = CASE WHEN excluded.reason != '' THEN excluded.reason ELSE note_links.reason END,
                    score = CASE WHEN excluded.score > 0 THEN excluded.score ELSE note_links.score END,
                    updated_at = excluded.updated_at
                """,
                (src, dst, kind, status, reason, float(score), created_by, now, now),
            )

    def list_note_links(self, path: str = "", status: str = "") -> list[dict[str, Any]]:
        query = "SELECT * FROM note_links WHERE 1=1"
        params: list[Any] = []
        if path:
            query += " AND (source = ? OR target = ?)"
            params.extend([path, path])
        if status:
            query += " AND status = ?"
            params.append(status)
        query += " ORDER BY score DESC"
        with self._lock:
            rows = self._conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]

    def rename_note_links(self, old_path: str, new_path: str) -> None:
        for row in self.list_note_links(old_path):
            other = row["target"] if row["source"] == old_path else row["source"]
            with self._lock, self._conn:
                self._conn.execute(
                    "DELETE FROM note_links WHERE source = ? AND target = ?", (row["source"], row["target"])
                )
            self.upsert_note_link(
                new_path, other, status=row["status"], reason=row["reason"], score=row["score"],
                kind=row["kind"], created_by=row["created_by"],
            )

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
        push: bool = True,
        urgency: int = 0,
        topic: str = "",
        dedupe_key: str = "",
    ) -> dict[str, Any]:
        """Insert an inbox row. ``push=False`` skips the listeners (web push) for queued/inbox-only items.

        ``urgency``/``topic``/``dedupe_key`` are set by the attention policy (0 = unclassified).
        """
        now = _utc_now_iso()
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO notifications
                    (title, body, kind, source_agent, reminder_id, event_uid, link_path, is_read, created_at,
                     urgency, topic, dedupe_key)
                VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?)
                """,
                (
                    title.strip(), body.strip(), kind, source_agent, reminder_id, event_uid, link_path, now,
                    int(urgency), topic.strip(), dedupe_key.strip(),
                ),
            )
            nid = int(cur.lastrowid)
            row = self._conn.execute("SELECT * FROM notifications WHERE id = ?", (nid,)).fetchone()
        notification = dict(row) if row else {"id": nid, "title": title, "body": body}
        if push:
            self.push_notification(notification)
        return notification

    def push_notification(self, notification: dict[str, Any]) -> None:
        """Run the notification listeners (web push) for an inbox row, outside the DB lock."""
        for listener in self._notification_listeners:
            try:
                listener(notification)
            except Exception:  # noqa: BLE001 - a delivery failure must never break the inbox
                logging.getLogger(__name__).exception("Notification listener failed")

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
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM notifications "
                "WHERE snoozed_until IS NULL OR snoozed_until = '' OR snoozed_until <= ? "
                "ORDER BY is_read ASC, id DESC LIMIT ?",
                (now_iso, limit),
            ).fetchall()
            # Snoozed items are hidden from the list, so they must not count as unread either.
            unread_row = self._conn.execute(
                "SELECT COUNT(*) AS cnt FROM notifications WHERE is_read = 0 "
                "AND (snoozed_until IS NULL OR snoozed_until = '' OR snoozed_until <= ?)",
                (now_iso,),
            ).fetchone()
        return {
            "unread_count": int(unread_row["cnt"]) if unread_row else 0,
            "notifications": [dict(r) for r in rows],
        }

    def get_notification(self, notification_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM notifications WHERE id = ?", (notification_id,)).fetchone()
        return dict(row) if row else None

    def mark_notification_read(self, notification_id: int) -> None:
        with self._lock, self._conn:
            self._conn.execute("UPDATE notifications SET is_read = 1 WHERE id = ?", (notification_id,))

    def mark_all_notifications_read(self) -> int:
        with self._lock, self._conn:
            cur = self._conn.execute("UPDATE notifications SET is_read = 1 WHERE is_read = 0")
            return cur.rowcount

    # --- Proactive Autonomy Config & Deduplication Log ---

    DEFAULT_AUTONOMY_CONFIG: dict[str, Any] = {
        "enabled": True,
        "garmin_to_calendar": True,
        "garmin_to_obsidian": True,
        "garmin_notify": True,
        "garmin_calendar_name": "",
        "garmin_poll_minutes": 20,
        "outdoor_weather_alerts": True,
        "gmail_triage_alerts": True,
        "travel_from_email": True,
        "sleep_cycle_enabled": True,
        "sleep_cycle_hour": 3,
        "sleep_cycle_minute": 0,
        "vault_gardening_enabled": True,
        "vault_gardening_weekday": 6,
        "default_city": "Madrid",
        "webhook_secret": "",
    }

    def get_autonomy_config(self) -> dict[str, Any]:
        """Return merged autonomy watcher configuration from SQLite runtime_settings."""
        cfg = dict(self.DEFAULT_AUTONOMY_CONFIG)
        saved = self.get_runtime_settings().get("autonomy_config")
        if isinstance(saved, dict):
            for key, default_val in self.DEFAULT_AUTONOMY_CONFIG.items():
                if key not in saved:
                    continue
                val = saved[key]
                if isinstance(default_val, bool):
                    cfg[key] = bool(val)
                elif isinstance(default_val, int):
                    try:
                        cfg[key] = int(val)
                    except (TypeError, ValueError):
                        pass
                else:
                    cfg[key] = str(val or "").strip()
        cfg["garmin_poll_minutes"] = max(5, min(180, int(cfg["garmin_poll_minutes"])))
        cfg["sleep_cycle_hour"] = max(0, min(23, int(cfg["sleep_cycle_hour"])))
        cfg["sleep_cycle_minute"] = max(0, min(59, int(cfg["sleep_cycle_minute"])))
        cfg["vault_gardening_weekday"] = max(0, min(6, int(cfg["vault_gardening_weekday"])))
        if not cfg["default_city"]:
            cfg["default_city"] = "Madrid"
        return cfg

    def set_autonomy_config(self, updates: dict[str, Any]) -> dict[str, Any]:
        """Validate and persist autonomy watcher settings cleanly."""
        current = self.get_autonomy_config()
        merged = dict(current)
        for key, default_val in self.DEFAULT_AUTONOMY_CONFIG.items():
            if key not in updates or updates[key] is None:
                continue
            val = updates[key]
            if isinstance(default_val, bool):
                merged[key] = bool(val)
            elif isinstance(default_val, int):
                try:
                    merged[key] = int(val)
                except (TypeError, ValueError):
                    continue
            else:
                merged[key] = str(val).strip()
        self.set_runtime_settings({"autonomy_config": merged})
        return self.get_autonomy_config()

    def is_external_event_processed(self, event_key: str) -> bool:
        """Check whether an external event key has already been processed."""
        clean = (event_key or "").strip()
        if not clean:
            return False
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM processed_external_events WHERE event_key = ?",
                (clean,),
            ).fetchone()
        return row is not None

    def mark_external_event_processed(
        self,
        event_key: str,
        source: str,
        summary: str = "",
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Record an external event key idempotently and return the stored entry."""
        clean_key = (event_key or "").strip()
        if not clean_key:
            raise ValueError("event_key is required")
        now = _utc_now_iso()
        meta_json = json.dumps(metadata or {}, ensure_ascii=False)
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO processed_external_events (event_key, source, summary, metadata_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(event_key) DO UPDATE SET
                    summary = CASE WHEN excluded.summary != '' THEN excluded.summary ELSE processed_external_events.summary END,
                    metadata_json = excluded.metadata_json
                """,
                (clean_key, (source or "system").strip(), (summary or "").strip(), meta_json, now),
            )
            row = self._conn.execute(
                "SELECT id, event_key, source, summary, metadata_json, created_at FROM processed_external_events WHERE event_key = ?",
                (clean_key,),
            ).fetchone()
        return self._hydrate_external_event(row)

    def get_external_event(self, event_key: str) -> dict[str, Any]:
        """Return a processed external event (with decoded metadata) or `{}`."""
        with self._lock:
            row = self._conn.execute(
                "SELECT id, event_key, source, summary, metadata_json, created_at FROM processed_external_events WHERE event_key = ?",
                ((event_key or "").strip(),),
            ).fetchone()
        return self._hydrate_external_event(row)

    @staticmethod
    def _hydrate_external_event(row: sqlite3.Row | None) -> dict[str, Any]:
        if not row:
            return {}
        d = dict(row)
        try:
            d["metadata"] = json.loads(d.pop("metadata_json", "{}") or "{}")
        except json.JSONDecodeError:
            d["metadata"] = {}
        return d

    def list_recent_external_events(self, source: str = "", limit: int = 30) -> list[dict[str, Any]]:
        """List recent processed autonomous external events (newest first)."""
        lim = max(1, min(100, int(limit or 30)))
        with self._lock:
            if source.strip():
                rows = self._conn.execute(
                    """
                    SELECT id, event_key, source, summary, metadata_json, created_at
                    FROM processed_external_events
                    WHERE source = ?
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (source.strip(), lim),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    """
                    SELECT id, event_key, source, summary, metadata_json, created_at
                    FROM processed_external_events
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (lim,),
                ).fetchall()
        return [self._hydrate_external_event(r) for r in rows]

    def upsert_feature_plan(
        self,
        *,
        slug: str,
        title: str,
        summary: str,
        architecture_plan: str,
        files_to_touch: list[str] | None = None,
        test_plan: str = "",
        branch_name: str = "",
        obsidian_path: str = "",
        status: str = "planned",
    ) -> dict[str, Any]:
        now = _utc_now_iso()
        clean_slug = slug.strip().lower().replace(" ", "-")
        clean_status = status if status in {"proposed", "planned", "in_progress", "implemented", "rejected"} else "planned"
        files_json = json.dumps(list(files_to_touch or []), ensure_ascii=False)
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO feature_plans
                    (slug, title, summary, architecture_plan, files_to_touch_json, test_plan, branch_name, obsidian_path, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(slug) DO UPDATE SET
                    title = excluded.title,
                    summary = excluded.summary,
                    architecture_plan = excluded.architecture_plan,
                    files_to_touch_json = excluded.files_to_touch_json,
                    test_plan = excluded.test_plan,
                    branch_name = CASE WHEN excluded.branch_name != '' THEN excluded.branch_name ELSE feature_plans.branch_name END,
                    obsidian_path = CASE WHEN excluded.obsidian_path != '' THEN excluded.obsidian_path ELSE feature_plans.obsidian_path END,
                    status = excluded.status,
                    updated_at = excluded.updated_at
                """,
                (clean_slug, title.strip(), summary.strip(), architecture_plan.strip(), files_json, test_plan.strip(), branch_name.strip(), obsidian_path.strip(), clean_status, now, now),
            )
            row = self._conn.execute("SELECT * FROM feature_plans WHERE slug = ?", (clean_slug,)).fetchone()
        return self._hydrate_feature_plan(row)

    @staticmethod
    def _hydrate_feature_plan(row: sqlite3.Row | None) -> dict[str, Any]:
        if not row:
            return {}
        d = dict(row)
        try:
            d["files_to_touch"] = json.loads(d.pop("files_to_touch_json", "[]") or "[]")
        except json.JSONDecodeError:
            d["files_to_touch"] = []
        return d

    def update_feature_plan_status(self, slug_or_id: str, status: str, branch_name: str = "") -> dict[str, Any] | None:
        now = _utc_now_iso()
        key = str(slug_or_id).strip()
        with self._lock, self._conn:
            if key.isdigit():
                row = self._conn.execute("SELECT * FROM feature_plans WHERE id = ?", (int(key),)).fetchone()
            else:
                row = self._conn.execute("SELECT * FROM feature_plans WHERE slug = ?", (key.lower(),)).fetchone()
            if not row:
                return None
            pid = int(row["id"])
            self._conn.execute(
                """
                UPDATE feature_plans
                SET status = ?, branch_name = CASE WHEN ? != '' THEN ? ELSE branch_name END, updated_at = ?
                WHERE id = ?
                """,
                (status, branch_name, branch_name, now, pid),
            )
            updated = self._conn.execute("SELECT * FROM feature_plans WHERE id = ?", (pid,)).fetchone()
        return self._hydrate_feature_plan(updated)

    def list_feature_plans(self, status: str = "", limit: int = 30) -> list[dict[str, Any]]:
        with self._lock:
            if status.strip():
                rows = self._conn.execute(
                    "SELECT * FROM feature_plans WHERE status = ? ORDER BY updated_at DESC, id DESC LIMIT ?",
                    (status.strip().lower(), limit),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM feature_plans ORDER BY updated_at DESC, id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [self._hydrate_feature_plan(r) for r in rows]

    def save_turn_trace(self, trace: dict[str, Any]) -> None:
        """Persist a completed turn waterfall trace into SQLite."""
        now = _utc_now_iso()
        spans_payload = json.dumps(trace.get("spans") or [], ensure_ascii=False, default=str)
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO turn_traces (
                    turn_id, session_id, user_message, route_kind, routed_agent,
                    total_ms, ttft_ms, llm_calls, tokens_in, tokens_out,
                    estimated_cost_usd, status, spans_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(turn_id) DO UPDATE SET
                    total_ms = excluded.total_ms,
                    ttft_ms = excluded.ttft_ms,
                    llm_calls = excluded.llm_calls,
                    tokens_in = excluded.tokens_in,
                    tokens_out = excluded.tokens_out,
                    estimated_cost_usd = excluded.estimated_cost_usd,
                    status = excluded.status,
                    spans_json = excluded.spans_json
                """,
                (
                    str(trace.get("turn_id") or ""),
                    str(trace.get("session_id") or ""),
                    str(trace.get("user_message") or "")[:200],
                    str(trace.get("route") or "multi_agent"),
                    str(trace.get("routed_agent") or "orchestrator"),
                    int(trace.get("total_ms") or 0),
                    int(trace.get("ttft_ms") or 0),
                    int(trace.get("llm_calls") or 0),
                    int(trace.get("tokens_in") or 0),
                    int(trace.get("tokens_out") or 0),
                    float(trace.get("estimated_cost_usd") or 0.0),
                    str(trace.get("status") or "ok"),
                    spans_payload,
                    now,
                ),
            )

    def get_turn_trace(self, turn_id: str) -> dict[str, Any] | None:
        """Return one persisted turn trace (spans decoded) or None."""
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM turn_traces WHERE turn_id = ?", ((turn_id or "").strip(),)
            ).fetchone()
        if row is None:
            return None
        d = dict(row)
        try:
            spans = json.loads(d.pop("spans_json", "[]") or "[]")
        except Exception:
            spans = []
        d["route"] = d.pop("route_kind", "multi_agent")
        d["spans"] = spans if isinstance(spans, list) else []
        return d

    def search_messages(self, query: str, *, limit: int = 30) -> list[dict[str, Any]]:
        """Case-insensitive LIKE search over web chat messages, newest first."""
        q = " ".join((query or "").split())
        if len(q) < 2:
            return []
        escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        safe_limit = max(1, min(100, int(limit or 30)))
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT m.id, m.session_id, m.role, m.content, m.created_at, m.agent_id,
                       COALESCE(t.title, '') AS conversation_title
                FROM messages m
                LEFT JOIN chat_threads t ON t.session_id = m.session_id
                WHERE m.session_id LIKE 'web:%' AND m.content LIKE ? ESCAPE '\\'
                ORDER BY m.id DESC
                LIMIT ?
                """,
                (f"%{escaped}%", safe_limit),
            ).fetchall()
        out: list[dict[str, Any]] = []
        low_q = q.lower()
        for r in rows:
            item = dict(r)
            content = str(item.pop("content") or "")
            pos = content.lower().find(low_q)
            start = max(0, pos - 60) if pos >= 0 else 0
            snippet = content[start : start + 180]
            item["snippet"] = ("…" if start > 0 else "") + snippet + ("…" if start + 180 < len(content) else "")
            if not item.get("agent_id"):
                item.pop("agent_id", None)
            out.append(item)
        return out

    def list_turn_traces(
        self,
        *,
        session_id: str | None = None,
        agent_name: str | None = None,
        limit: int = 25,
    ) -> list[dict[str, Any]]:
        """Retrieve recent turn waterfall traces, optionally filtered by session or agent."""
        safe_limit = max(1, min(100, int(limit or 25)))
        with self._lock:
            if session_id and session_id.strip():
                rows = self._conn.execute(
                    """
                    SELECT * FROM turn_traces
                    WHERE session_id = ?
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (session_id.strip(), safe_limit * 2 if agent_name else safe_limit),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    """
                    SELECT * FROM turn_traces
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (safe_limit * 2 if agent_name else safe_limit,),
                ).fetchall()
        out: list[dict[str, Any]] = []
        agent_filter = (agent_name or "").strip().lower()
        for r in rows:
            d = dict(r)
            try:
                spans = json.loads(d.pop("spans_json", "[]") or "[]")
            except Exception:
                spans = []
            d["route"] = d.pop("route_kind", "multi_agent")
            d["spans"] = spans if isinstance(spans, list) else []
            if agent_filter:
                involved = d.get("routed_agent", "").lower() == agent_filter or any(
                    str(sp.get("agent") or "").lower() == agent_filter for sp in d["spans"]
                )
                if not involved:
                    continue
            out.append(d)
            if len(out) >= safe_limit:
                break
        return out
