"""Thread-safe live agent tracker and non-blocking background job runner."""

from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from src.core import job_executor

logger = logging.getLogger(__name__)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class AgentJobRecord:
    """Live telemetry state for a foreground, background, or temporary subagent run."""

    job_id: str
    session_id: str
    agent_name: str
    task: str
    mode: str = "foreground"  # "foreground" | "background" | "subagent"
    parent_agent: str = "orchestrator"
    is_subagent: bool = False
    role_name: str = ""
    model_name: str = ""
    status: str = "running"  # "queued" | "running" | "done" | "error" | "confirmation_required" | "cancelled"
    current_tool: str = ""
    started_at: str = field(default_factory=_now_iso)
    started_mono: float = field(default_factory=time.monotonic)
    finished_at: str = ""
    duration_ms: int = 0
    reply_preview: str = ""
    error: str = ""
    cancel_requested: bool = False
    steps: list[dict[str, Any]] = field(default_factory=list)
    pending_confirmations: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        elapsed = (
            self.duration_ms
            if self.finished_at
            else max(0, round((time.monotonic() - self.started_mono) * 1000))
        )
        return {
            "job_id": self.job_id,
            "session_id": self.session_id,
            "agent_name": self.agent_name,
            "task": self.task[:240],
            "mode": self.mode,
            "parent_agent": self.parent_agent,
            "is_subagent": self.is_subagent,
            "role_name": self.role_name,
            "model_name": self.model_name,
            "status": self.status,
            "current_tool": self.current_tool,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "elapsed_ms": elapsed,
            "reply_preview": self.reply_preview,
            "error": self.error,
            "cancel_requested": self.cancel_requested,
            "steps": list(self.steps[-24:]),
            "pending_confirmations": list(self.pending_confirmations),
        }


_BACKGROUND_JOBS_DDL = """
CREATE TABLE IF NOT EXISTS background_jobs (
    job_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    agent_name TEXT NOT NULL,
    task TEXT NOT NULL,
    status TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL DEFAULT '',
    reply_preview TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_background_jobs_status ON background_jobs(status);
"""


class LiveAgentTracker:
    """Live registry of running & recent agent tasks.

    Foreground runs live only in memory. Background runs are also journaled to SQLite
    (when a ``db`` is given) so a restart or deploy never loses them silently: on boot,
    :meth:`recover_interrupted_jobs` marks the ones that were still running as
    ``interrupted`` so the user can be told and relaunch them.
    """

    def __init__(self, max_recent: int = 40, db: Any | None = None) -> None:
        self._lock = threading.RLock()
        self._jobs: dict[str, AgentJobRecord] = {}
        self._order: list[str] = []
        self._max_recent = max_recent
        self._db = db
        if db is not None:
            db.ensure_schema(_BACKGROUND_JOBS_DDL)

    def _journal(self, rec: AgentJobRecord) -> None:
        if self._db is None or rec.mode != "background":
            return
        try:
            with self._db.transaction() as conn:
                conn.execute(
                    """
                    INSERT INTO background_jobs
                        (job_id, session_id, agent_name, task, status, started_at, finished_at, reply_preview, error)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(job_id) DO UPDATE SET
                        status = excluded.status, finished_at = excluded.finished_at,
                        reply_preview = excluded.reply_preview, error = excluded.error
                    """,
                    (
                        rec.job_id, rec.session_id, rec.agent_name, rec.task[:2000], rec.status,
                        rec.started_at, rec.finished_at, rec.reply_preview, rec.error,
                    ),
                )
        except Exception:  # noqa: BLE001 - journaling must never break an agent run
            logger.exception("No se pudo registrar el trabajo en segundo plano %s", rec.job_id)

    def recover_interrupted_jobs(self) -> list[dict[str, Any]]:
        """Mark background jobs left ``running`` by a previous process as ``interrupted``.

        Returns the affected jobs. They are not re-run automatically: a half-finished
        task may already have had side effects, so the user decides whether to relaunch.
        """
        if self._db is None:
            return []
        with self._db.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM background_jobs WHERE status IN ('running', 'queued') ORDER BY started_at"
            ).fetchall()
            if rows:
                conn.execute(
                    "UPDATE background_jobs SET status = 'interrupted', finished_at = ?, "
                    "error = 'El servicio se reinició mientras la tarea corría.' WHERE status IN ('running', 'queued')",
                    (_now_iso(),),
                )
        return [dict(r) | {"status": "interrupted"} for r in rows]

    def start_job(
        self,
        *,
        session_id: str,
        agent_name: str,
        task: str,
        mode: str = "foreground",
        parent_agent: str = "orchestrator",
        is_subagent: bool = False,
        role_name: str = "",
        model_name: str = "",
        job_id: str | None = None,
        status: str = "running",
    ) -> str:
        jid = job_id or f"job_{uuid.uuid4().hex[:10]}"
        if is_subagent:
            # Cancelling the parent must also stop the subagents it launched.
            job_executor.register_child(jid, job_executor.current_job_var.get())
        rec = AgentJobRecord(
            job_id=jid,
            session_id=session_id,
            agent_name=agent_name,
            task=task,
            mode=mode,
            parent_agent=parent_agent,
            is_subagent=is_subagent,
            role_name=role_name,
            model_name=model_name,
            status=status,
        )
        with self._lock:
            self._jobs[jid] = rec
            self._order.append(jid)
            self._prune_locked()
        self._journal(rec)
        return jid

    def record_step(
        self,
        job_id: str,
        *,
        kind: str,
        tool: str = "",
        status: str = "running",
        detail: str = "",
    ) -> None:
        with self._lock:
            rec = self._jobs.get(job_id)
            if rec is None:
                return
            if kind == "tool_call" and status == "running":
                rec.current_tool = tool
            elif kind == "tool_result" and rec.current_tool == tool:
                rec.current_tool = ""
            rec.steps.append(
                {
                    "kind": kind,
                    "tool": tool,
                    "status": status,
                    "detail": detail[:200],
                    "elapsed_ms": max(0, round((time.monotonic() - rec.started_mono) * 1000)),
                    "at": _now_iso(),
                }
            )

    def finish_job(
        self,
        job_id: str,
        *,
        status: str = "done",
        reply: str = "",
        error: str = "",
        pending_confirmations: list[dict[str, Any]] | None = None,
    ) -> None:
        with self._lock:
            rec = self._jobs.get(job_id)
            if rec is None:
                return
            rec.status = status
            rec.current_tool = ""
            rec.finished_at = _now_iso()
            job_executor.forget(job_id)
            rec.duration_ms = max(0, round((time.monotonic() - rec.started_mono) * 1000))
            rec.reply_preview = (reply or "").strip()[:800]
            rec.error = (error or "").strip()[:400]
            if pending_confirmations is not None:
                rec.pending_confirmations = list(pending_confirmations)
        self._journal(rec)

    def request_cancel(self, job_id: str) -> bool:
        with self._lock:
            rec = self._jobs.get(job_id)
            if rec is None:
                return False
            rec.cancel_requested = True
            job_executor.request_cancel(job_id)
            if rec.status in {"running", "queued"}:
                rec.status = "cancelled"
                rec.finished_at = _now_iso()
                rec.duration_ms = max(0, round((time.monotonic() - rec.started_mono) * 1000))
        self._journal(rec)
        return True

    def is_cancelled(self, job_id: str) -> bool:
        with self._lock:
            rec = self._jobs.get(job_id)
            return bool(rec and rec.cancel_requested)

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            rec = self._jobs.get(job_id)
            return rec.to_dict() if rec else None

    def snapshot(self, session_id: str | None = None, limit: int = 24) -> dict[str, Any]:
        with self._lock:
            items: list[AgentJobRecord] = []
            for jid in reversed(self._order):
                rec = self._jobs.get(jid)
                if rec is None:
                    continue
                if session_id and rec.session_id != session_id:
                    continue
                items.append(rec)
                if len(items) >= limit:
                    break
            running = [r.to_dict() for r in items if r.status == "running"]
            queued = [r.to_dict() for r in items if r.status == "queued"]
            recent = [r.to_dict() for r in items]
        return {"running": running, "queued": queued, "recent": recent}

    def mark_running(self, job_id: str) -> bool:
        """A queued job got a worker. False if it was cancelled while waiting."""
        with self._lock:
            rec = self._jobs.get(job_id)
            if rec is None or rec.cancel_requested:
                return False
            rec.status = "running"
            rec.started_mono = time.monotonic()
            rec.started_at = _now_iso()
        self._journal(rec)
        return True

    def submit_background(
        self,
        *,
        session_id: str,
        agent_name: str,
        task: str,
        runner_fn: Callable[[str], dict[str, Any]],
        parent_agent: str = "orchestrator",
        is_subagent: bool = False,
        role_name: str = "",
        model_name: str = "",
        on_done: Callable[[dict[str, Any]], None] | None = None,
    ) -> str:
        """Start an agent task asynchronously in a background thread without blocking caller latency."""
        job_id = self.start_job(
            session_id=session_id,
            agent_name=agent_name,
            task=task,
            mode="background",
            parent_agent=parent_agent,
            is_subagent=is_subagent,
            role_name=role_name,
            model_name=model_name,
            status="queued",
        )

        def _worker() -> None:
            if not self.mark_running(job_id):
                self.finish_job(job_id, status="cancelled")
                return
            token = job_executor.current_job_var.set(job_id)
            try:
                outcome = runner_fn(job_id)
                confs = outcome.get("pending_confirmations") or []
                status = "confirmation_required" if confs else str(outcome.get("status") or "done")
                if status == "ok":
                    status = "done"
                if not self.is_cancelled(job_id):
                    self.finish_job(
                        job_id,
                        status=status,
                        reply=str(outcome.get("reply") or ""),
                        error=str(outcome.get("error") or ""),
                        pending_confirmations=confs,
                    )
                if on_done is not None:
                    on_done({"job_id": job_id, "agent_name": agent_name, "status": status, **outcome})
            except Exception as exc:
                logger.exception("Error ejecutando tarea asíncrona (%s) para %s", job_id, agent_name)
                if not self.is_cancelled(job_id):
                    self.finish_job(job_id, status="error", error=str(exc))
            finally:
                job_executor.current_job_var.reset(token)
                job_executor.forget(job_id)

        job_executor.background_executor.submit(_worker, priority=job_executor.PRIORITY_DEFAULT)
        return job_id

    def _prune_locked(self) -> None:
        if len(self._order) <= self._max_recent:
            return
        keep: list[str] = []
        removed = 0
        excess = len(self._order) - self._max_recent
        for jid in self._order:
            rec = self._jobs.get(jid)
            if rec is not None and rec.status == "running":
                keep.append(jid)
                continue
            if removed < excess:
                self._jobs.pop(jid, None)
                removed += 1
            else:
                keep.append(jid)
        self._order = keep
