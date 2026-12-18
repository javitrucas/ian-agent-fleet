"""Standing grants: pre-approvals the *user* gives to cut approval fatigue, within hard limits.

A grant lets one specific, reversible tool (``update_event``, ``quick_reschedule``,
``correct_expense``, ``delete_note``) run without asking, for a limited time, a limited number of
times per day and optionally only when an argument matches a constraint
(``{"relative_path": {"prefix": "00_Inbox/"}}``).

Rules that are enforced in code, not by the model:
* only tools whose registry entry says ``grantable`` can be granted: never e-mail, deletions of
  events, Strava, deploys or anything else with outward or irreversible effects;
* a grant is never used in a turn that read untrusted content (the policy refuses it);
* grants are created and revoked only through the web API or Telegram: there is no tool for the
  model to create one.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from src.core import tool_policy

logger = logging.getLogger(__name__)

_DDL = """
CREATE TABLE IF NOT EXISTS standing_grants (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tool TEXT NOT NULL,
    constraints_json TEXT NOT NULL DEFAULT '{}',
    max_per_day INTEGER NOT NULL DEFAULT 10,
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    revoked_at TEXT NOT NULL DEFAULT '',
    uses_total INTEGER NOT NULL DEFAULT 0,
    uses_day TEXT NOT NULL DEFAULT '',
    uses_today INTEGER NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_standing_grants_tool ON standing_grants(tool);
"""

MAX_DAYS = 30


def _now() -> datetime:
    return datetime.now(timezone.utc)


def grantable_tools() -> list[str]:
    return sorted(n for n, m in tool_policy.TOOL_REGISTRY.items() if m.grantable)


def _constraint_ok(rule: Any, value: Any) -> bool:
    text = "" if value is None else str(value)
    if isinstance(rule, dict):
        if "prefix" in rule:
            return text.startswith(str(rule["prefix"]))
        if "equals" in rule:
            return text == str(rule["equals"])
        if "in" in rule and isinstance(rule["in"], list):
            return text in {str(x) for x in rule["in"]}
        return False
    return text == str(rule)


class StandingGrants:
    def __init__(self, db: Any, *, clock: Any = None) -> None:
        self.db = db
        self._clock = clock or _now
        db.ensure_schema(_DDL)

    # -- user-facing management ------------------------------------------------------------------

    def create(
        self,
        tool: str,
        *,
        days: float = 7,
        max_per_day: int = 10,
        constraints: dict[str, Any] | None = None,
        note: str = "",
    ) -> dict[str, Any]:
        meta = tool_policy.TOOL_REGISTRY.get(tool)
        if meta is None or not meta.grantable:
            return {
                "status": "error",
                "message": f"`{tool}` no admite permisos permanentes. Admiten: {', '.join(grantable_tools())}.",
            }
        days = max(0.01, min(float(days), MAX_DAYS))
        now = self._clock()
        expires = (now + timedelta(days=days)).isoformat()
        with self.db.transaction() as conn:
            cur = conn.execute(
                "INSERT INTO standing_grants (tool, constraints_json, max_per_day, expires_at, created_at, note) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (tool, json.dumps(constraints or {}, ensure_ascii=False), max(1, min(100, int(max_per_day))),
                 expires, now.isoformat(), note[:200]),
            )
            gid = int(cur.lastrowid)
        return {"status": "ok", "grant": self.get(gid)}

    def revoke(self, grant_id: int) -> bool:
        with self.db.transaction() as conn:
            cur = conn.execute(
                "UPDATE standing_grants SET revoked_at = ? WHERE id = ? AND revoked_at = ''",
                (self._clock().isoformat(), int(grant_id)),
            )
            return cur.rowcount > 0

    def get(self, grant_id: int) -> dict[str, Any] | None:
        with self.db.transaction() as conn:
            row = conn.execute("SELECT * FROM standing_grants WHERE id = ?", (int(grant_id),)).fetchone()
        return self._public(row) if row else None

    def list(self, *, active_only: bool = True) -> list[dict[str, Any]]:
        with self.db.transaction() as conn:
            rows = conn.execute("SELECT * FROM standing_grants ORDER BY id DESC LIMIT 200").fetchall()
        out = [self._public(r) for r in rows]
        return [g for g in out if g["active"]] if active_only else out

    def _public(self, row: Any) -> dict[str, Any]:
        data = dict(row)
        try:
            data["constraints"] = json.loads(data.pop("constraints_json") or "{}")
        except ValueError:
            data["constraints"] = {}
        data["active"] = not data["revoked_at"] and data["expires_at"] > self._clock().isoformat()
        return data

    # -- runtime ----------------------------------------------------------------------------------

    def match(self, tool: str, args: dict[str, Any]) -> dict[str, Any] | None:
        """The first active grant covering this call, or None. Does not consume it."""
        today = self._clock().date().isoformat()
        for grant in self.list(active_only=True):
            if grant["tool"] != tool:
                continue
            used = grant["uses_today"] if grant["uses_day"] == today else 0
            if used >= grant["max_per_day"]:
                continue
            if all(_constraint_ok(rule, args.get(name)) for name, rule in (grant["constraints"] or {}).items()):
                return grant
        return None

    def consume(self, grant_id: int) -> None:
        today = self._clock().date().isoformat()
        with self.db.transaction() as conn:
            row = conn.execute("SELECT uses_day, uses_today FROM standing_grants WHERE id = ?", (grant_id,)).fetchone()
            if row is None:
                return
            used = row["uses_today"] if row["uses_day"] == today else 0
            conn.execute(
                "UPDATE standing_grants SET uses_total = uses_total + 1, uses_day = ?, uses_today = ? WHERE id = ?",
                (today, used + 1, grant_id),
            )
