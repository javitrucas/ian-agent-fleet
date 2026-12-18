"""REST API for the agentic-OS layer: action log + undo, standing grants, approvals stats, MCP
servers, skills, attention (snooze / feedback), commitments and memory merges.

Everything here is *human-only*: none of these operations is exposed through the MCP server or as
a model tool, so the model can never grant itself a permission, approve an MCP tool or undo/redo
history. Mounted with ``app.include_router(build_agentic_router(container))``.
"""

from __future__ import annotations

import asyncio
import statistics
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel


class GrantCreateRequest(BaseModel):
    tool: str
    days: float = 7
    max_per_day: int = 10
    constraints: dict[str, Any] | None = None
    note: str = ""


class McpApproveRequest(BaseModel):
    tool: str | None = None


class SnoozeRequest(BaseModel):
    minutes: int = 60


class FeedbackRequest(BaseModel):
    useful: bool


class CommitmentCloseRequest(BaseModel):
    status: str = "hecho"


def approval_stats(db: Any, *, days: int = 30) -> dict[str, Any]:
    """How the user treats approvals: a ~100 % approval rate means the control is theatre."""
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    with db.transaction() as conn:
        rows = conn.execute(
            "SELECT status, created_at, resolved_at FROM pending_confirmations WHERE created_at >= ?", (since,)
        ).fetchall()
    counts = {"confirmed": 0, "cancelled": 0, "pending": 0}
    delays: list[float] = []
    for row in rows:
        status = row["status"] if row["status"] in counts else "pending"
        counts[status] += 1
        if status == "confirmed" and row["resolved_at"]:
            try:
                delta = datetime.fromisoformat(row["resolved_at"]) - datetime.fromisoformat(row["created_at"])
                delays.append(max(0.0, delta.total_seconds()))
            except ValueError:
                continue
    decided = counts["confirmed"] + counts["cancelled"]
    return {
        "days": days,
        "total": len(rows),
        **counts,
        "approval_rate": round(counts["confirmed"] / decided, 3) if decided else None,
        "median_seconds_to_approve": round(statistics.median(delays), 1) if delays else None,
        "note": "Con una tasa cercana al 100 % las aprobaciones se hacen sin mirar: conviene un permiso permanente acotado.",
    }


def attention_config(container: Any) -> dict[str, Any]:
    """Quiet hours, digest times and push cap as the attention policy sees them (runtime override > settings > default)."""
    from src.core import attention as att

    try:
        rs = container.db.get_runtime_settings() or {}
    except Exception:  # noqa: BLE001 - a status page must not fail because of this
        rs = {}
    settings = getattr(container, "settings", None)

    def pick(key: str, default: Any) -> Any:
        if rs.get(key) not in (None, ""):
            return rs[key]
        val = getattr(settings, key, None) if settings is not None else None
        return default if val in (None, "") else val

    quiet = att.parse_quiet_hours(str(pick("quiet_hours", att.DEFAULT_QUIET_HOURS)))
    digest = att.parse_digest_times(str(pick("digest_times", att.DEFAULT_DIGEST_TIMES))) or att.parse_digest_times(
        att.DEFAULT_DIGEST_TIMES
    )
    try:
        cap = max(1, int(pick("max_push_per_day", att.DEFAULT_MAX_PUSH_PER_DAY)))
    except (TypeError, ValueError):
        cap = att.DEFAULT_MAX_PUSH_PER_DAY
    tz_name = str(getattr(settings, "timezone", "") or "UTC")
    try:
        from zoneinfo import ZoneInfo

        local_time = datetime.now(ZoneInfo(tz_name)).strftime("%H:%M")
    except Exception:  # noqa: BLE001 - unknown timezone: fall back to UTC
        tz_name, local_time = "UTC", datetime.now(timezone.utc).strftime("%H:%M")
    return {
        "quiet_start": quiet[0].strftime("%H:%M") if quiet else None,
        "quiet_end": quiet[1].strftime("%H:%M") if quiet else None,
        "digest_times": [t.strftime("%H:%M") for t in digest],
        "max_push_per_day": cap,
        "timezone": tz_name,
        "local_time": local_time,
    }


def build_agentic_router(container: Any) -> APIRouter:
    router = APIRouter(prefix="/api", tags=["agentic-os"])

    def _need(name: str) -> Any:
        svc = getattr(container, name, None)
        if svc is None:
            raise HTTPException(status_code=503, detail=f"{name} no está disponible.")
        return svc

    # -- action log and undo ----------------------------------------------------------------------
    @router.get("/actions")
    async def list_actions(limit: int = Query(50, ge=1, le=500), undoable: bool = False) -> dict[str, Any]:
        log = _need("action_log")
        rows = await asyncio.to_thread(log.list_recent, limit=limit, undoable_only=undoable)
        return {"actions": rows}

    @router.get("/actions/verify")
    async def verify_actions() -> dict[str, Any]:
        return await asyncio.to_thread(_need("action_log").verify_chain)

    @router.post("/actions/{action_id}/undo")
    async def undo_action(action_id: int) -> dict[str, Any]:
        return await asyncio.to_thread(_need("undo_service").undo, action_id)

    # -- standing grants ---------------------------------------------------------------------------
    @router.get("/grants")
    async def list_grants(active_only: bool = True) -> dict[str, Any]:
        from src.core.standing_grants import grantable_tools

        grants = _need("standing_grants")
        return {"grants": await asyncio.to_thread(grants.list, active_only=active_only), "grantable_tools": grantable_tools()}

    @router.post("/grants")
    async def create_grant(body: GrantCreateRequest) -> dict[str, Any]:
        res = await asyncio.to_thread(
            _need("standing_grants").create,
            body.tool, days=body.days, max_per_day=body.max_per_day, constraints=body.constraints, note=body.note,
        )
        if res.get("status") != "ok":
            raise HTTPException(status_code=400, detail=res.get("message", "No se pudo crear el permiso."))
        return res

    @router.delete("/grants/{grant_id}")
    async def revoke_grant(grant_id: int) -> dict[str, Any]:
        if not await asyncio.to_thread(_need("standing_grants").revoke, grant_id):
            raise HTTPException(status_code=404, detail="Permiso no encontrado o ya revocado.")
        return {"status": "revoked", "id": grant_id}

    @router.get("/confirmations/stats")
    async def confirmations_stats(days: int = Query(30, ge=1, le=365)) -> dict[str, Any]:
        return await asyncio.to_thread(approval_stats, container.db, days=days)

    # -- execution plane ----------------------------------------------------------------------------
    @router.get("/jobs/executor")
    async def executor_stats() -> dict[str, Any]:
        from src.core import job_executor

        return job_executor.background_executor.stats()

    # -- MCP servers (approval is a human decision) ----------------------------------------------------
    @router.get("/mcp")
    async def mcp_status() -> dict[str, Any]:
        mgr = _need("mcp_manager")
        return {"servers": await asyncio.to_thread(mgr.servers_info), "tools": await asyncio.to_thread(mgr.status)}

    def _refresh_toolkits() -> None:
        mgr = container.mcp_manager
        container.orchestrator.refresh_external_toolkits(mgr.toolkits())

    @router.post("/mcp/{server}/approve")
    async def mcp_approve(server: str, body: McpApproveRequest | None = None) -> dict[str, Any]:
        mgr = _need("mcp_manager")
        res = await asyncio.to_thread(mgr.approve, server, (body.tool if body else None))
        await asyncio.to_thread(_refresh_toolkits)
        return {"status": "ok", "result": res}

    @router.post("/mcp/{server}/disable")
    async def mcp_disable(server: str, body: McpApproveRequest | None = None) -> dict[str, Any]:
        mgr = _need("mcp_manager")
        res = await asyncio.to_thread(mgr.disable, server, (body.tool if body else None))
        await asyncio.to_thread(_refresh_toolkits)
        return {"status": "ok", "result": res}

    # -- skills --------------------------------------------------------------------------------------------
    @router.get("/skills")
    async def list_skills() -> dict[str, Any]:
        store = _need("skills")
        return {"skills": await asyncio.to_thread(store.list_skills)}

    # -- attention -----------------------------------------------------------------------------------------------
    @router.get("/attention")
    async def attention_overview() -> dict[str, Any]:
        att = _need("attention")
        return {
            "topics": await asyncio.to_thread(att.topic_stats),
            "queued": await asyncio.to_thread(att.pending),
            "pushes_today": await asyncio.to_thread(att.pushes_today),
            "config": await asyncio.to_thread(attention_config, container),
        }

    @router.post("/notifications/{notification_id}/snooze")
    async def snooze_notification(notification_id: int, body: SnoozeRequest) -> dict[str, Any]:
        until = datetime.now(timezone.utc) + timedelta(minutes=max(1, min(60 * 24 * 7, body.minutes)))
        await asyncio.to_thread(_need("attention").snooze, notification_id, until)
        return {"status": "snoozed", "until": until.isoformat()}

    @router.post("/notifications/{notification_id}/feedback")
    async def notification_feedback(notification_id: int, body: FeedbackRequest) -> dict[str, Any]:
        await asyncio.to_thread(_need("attention").feedback, notification_id, body.useful)
        return {"status": "ok"}

    # -- commitments -------------------------------------------------------------------------------------------------
    @router.get("/commitments")
    async def list_commitments(limit: int = Query(50, ge=1, le=200)) -> dict[str, Any]:
        return {"commitments": await asyncio.to_thread(_need("commitments").list_open, limit)}

    @router.post("/commitments/{commitment_id}/close")
    async def close_commitment(commitment_id: int, body: CommitmentCloseRequest) -> dict[str, Any]:
        res = await asyncio.to_thread(_need("commitments").close, commitment_id, body.status)
        return {"status": "ok", "result": res}

    # -- memory consolidation (reversible) ---------------------------------------------------------------------------------
    @router.get("/memory/merges")
    async def memory_merges(limit: int = Query(20, ge=1, le=200)) -> dict[str, Any]:
        return await asyncio.to_thread(_need("memory_store").list_merges, limit)

    @router.post("/memory/merges/{merge_id}/undo")
    async def undo_memory_merge(merge_id: int) -> dict[str, Any]:
        return await asyncio.to_thread(_need("memory_store").undo_merge, merge_id)

    return router
