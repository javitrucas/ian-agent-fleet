"""Read-only per-agent activity feed (`GET /api/agents/{agent_id}/activity?days=14`).

Feeds the agent detail view of the web "Agentes" page: 7-day KPIs, a per-day series (runs, tool
calls, errors, tokens, cost, latency) and the most recent runs, tool calls, background jobs and
schedules owned by the agent. Everything comes from SQLite; previews are secret-redacted.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, HTTPException, Query

from src.core.agent_catalog import AGENT_CATALOG, estimate_cost_usd
from src.core.langfuse_export import redact_secrets

logger = logging.getLogger(__name__)

LANGFUSE_TRACES_URL = "https://cloud.langfuse.com/project/cmxjizs1301gkad0j8nsdp1p9/traces"
_ERROR_STATUSES = {"error", "failed", "timeout", "loop_prevented", "conflict_detected", "denied", "cancelled"}
_MAX_ROWS = 5000


def _tz(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name or "UTC")
    except ZoneInfoNotFoundError:
        return ZoneInfo("UTC")


def _parse(ts: Any) -> datetime | None:
    try:
        dt = datetime.fromisoformat(str(ts))
    except (TypeError, ValueError):
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _clip(text: Any, limit: int) -> str:
    out = redact_secrets(text)
    return out if len(out) <= limit else out[: limit - 1] + "…"


def _channel(session_id: str) -> str:
    head = (session_id or "").split(":", 1)[0].strip().lower()
    return {"tg": "telegram", "telegram": "telegram", "web": "web", "schedule": "programada"}.get(head, head or "—")


def is_error_status(status: Any) -> bool:
    return str(status or "").strip().lower() in _ERROR_STATUSES


def _rows(container: Any, sql: str, params: tuple[Any, ...]) -> list[dict[str, Any]]:
    try:
        with container.db.transaction() as conn:
            return [dict(r) for r in conn.execute(sql, params).fetchall()]
    except Exception as exc:  # noqa: BLE001 - a missing optional table must not break the view
        logger.debug("agent activity: consulta omitida (%s)", exc)
        return []


def _p95(values: list[int]) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    return int(ordered[min(len(ordered) - 1, math.ceil(0.95 * len(ordered)) - 1)])


def build_agent_activity(container: Any, agent_id: str, days: int = 14) -> dict[str, Any]:
    key = (agent_id or "").strip().lower()
    if key not in AGENT_CATALOG:
        raise KeyError(key)
    days = max(1, min(60, int(days)))
    tz = _tz(getattr(container.settings, "timezone", "UTC"))
    now = datetime.now(timezone.utc)
    since = now - timedelta(days=days)
    since_iso = since.isoformat()
    week_ago = now - timedelta(days=7)

    runs = _rows(
        container,
        "SELECT session_id, turn_id, model_name, input_tokens, output_tokens, summary, created_at "
        "FROM agent_runs WHERE agent_name = ? AND created_at >= ? ORDER BY id DESC LIMIT ?",
        (key, since_iso, _MAX_ROWS),
    )
    calls = _rows(
        container,
        "SELECT id, session_id, turn_id, tool_name, arguments_json, result_preview, status, created_at "
        "FROM tool_calls WHERE agent_name = ? AND created_at >= ? ORDER BY id DESC LIMIT ?",
        (key, since_iso, _MAX_ROWS),
    )
    traces = _rows(
        container,
        "SELECT turn_id, routed_agent, total_ms, status, spans_json, created_at "
        "FROM turn_traces WHERE created_at >= ? ORDER BY created_at DESC LIMIT ?",
        (since_iso, _MAX_ROWS),
    )
    jobs = _rows(
        container,
        "SELECT job_id, session_id, task, status, started_at, finished_at, reply_preview, error "
        "FROM background_jobs WHERE agent_name = ? ORDER BY started_at DESC LIMIT 15",
        (key,),
    )

    # -- per-day series in the user's timezone -------------------------------------------------
    today = now.astimezone(tz).date()
    day_keys = [(today - timedelta(days=i)).isoformat() for i in range(days - 1, -1, -1)]
    series: dict[str, dict[str, Any]] = {
        d: {"date": d, "runs": 0, "tool_calls": 0, "errors": 0, "tokens_in": 0, "tokens_out": 0, "cost_usd": 0.0}
        for d in day_keys
    }
    latencies: dict[str, list[int]] = defaultdict(list)

    def _day(ts: Any) -> tuple[str | None, datetime | None]:
        dt = _parse(ts)
        return (dt.astimezone(tz).date().isoformat(), dt) if dt else (None, None)

    stats = {"turns": 0, "tool_calls": 0, "errors": 0, "tokens_in": 0, "tokens_out": 0, "cost_usd": 0.0}
    for r in runs:
        d, dt = _day(r["created_at"])
        tin, tout = int(r["input_tokens"] or 0), int(r["output_tokens"] or 0)
        cost = estimate_cost_usd(str(r["model_name"]), tin, tout)
        if d in series:
            s = series[d]
            s["runs"] += 1
            s["tokens_in"] += tin
            s["tokens_out"] += tout
            s["cost_usd"] += cost
        if dt and dt >= week_ago:
            stats["turns"] += 1
            stats["tokens_in"] += tin
            stats["tokens_out"] += tout
            stats["cost_usd"] += cost
    tool_counter: Counter[str] = Counter()
    tool_errors: Counter[str] = Counter()
    for c in calls:
        d, dt = _day(c["created_at"])
        err = is_error_status(c["status"])
        tool_counter[str(c["tool_name"])] += 1
        if err:
            tool_errors[str(c["tool_name"])] += 1
        if d in series:
            series[d]["tool_calls"] += 1
            series[d]["errors"] += int(err)
        if dt and dt >= week_ago:
            stats["tool_calls"] += 1
            stats["errors"] += int(err)

    # Latency: the orchestrator owns the whole turn; specialists own their "agent" spans.
    for t in traces:
        d, _ = _day(t["created_at"])
        if d not in series:
            continue
        if key == "orchestrator":
            if int(t["total_ms"] or 0) > 0:
                latencies[d].append(int(t["total_ms"]))
            continue
        try:
            spans = json.loads(t["spans_json"] or "[]")
        except (TypeError, ValueError):
            continue
        for sp in spans if isinstance(spans, list) else []:
            if isinstance(sp, dict) and sp.get("agent") == key and sp.get("kind") == "agent":
                dur = int(sp.get("duration_ms") or 0)
                if dur > 0:
                    latencies[d].append(dur)
    for d, s in series.items():
        lat = latencies.get(d) or []
        s["latency_avg_ms"] = int(sum(lat) / len(lat)) if lat else None
        s["latency_p95_ms"] = _p95(lat) if lat else None
        s["cost_usd"] = round(s["cost_usd"], 5)
    stats["cost_usd"] = round(stats["cost_usd"], 4)
    stats["error_rate_pct"] = round(100 * stats["errors"] / stats["tool_calls"], 1) if stats["tool_calls"] else 0.0
    all_lat = [v for d in day_keys[-7:] for v in latencies.get(d, [])]
    stats["latency_avg_ms"] = int(sum(all_lat) / len(all_lat)) if all_lat else None

    # -- recent lists --------------------------------------------------------------------------
    recent_runs = [
        {
            "created_at": r["created_at"],
            "session_id": r["session_id"],
            "channel": _channel(str(r["session_id"])),
            "turn_id": r["turn_id"],
            "model": r["model_name"],
            "tokens_in": int(r["input_tokens"] or 0),
            "tokens_out": int(r["output_tokens"] or 0),
            "summary": _clip(r["summary"], 400),
        }
        for r in runs[:40]
    ]
    recent_tools = [
        {
            "id": c["id"],
            "created_at": c["created_at"],
            "channel": _channel(str(c["session_id"])),
            "turn_id": c["turn_id"],
            "tool_name": c["tool_name"],
            "status": c["status"],
            "is_error": is_error_status(c["status"]),
            "arguments_preview": _clip(c["arguments_json"], 800),
            "result_preview": _clip(c["result_preview"], 1000),
        }
        for c in calls[:80]
    ]
    bg_jobs = [
        {
            "job_id": j["job_id"],
            "channel": _channel(str(j["session_id"])),
            "task": _clip(j["task"], 300),
            "status": j["status"],
            "started_at": j["started_at"],
            "finished_at": j["finished_at"] or None,
            "reply_preview": _clip(j["reply_preview"], 400),
            "error": _clip(j["error"], 400),
        }
        for j in jobs
    ]

    schedules: list[dict[str, Any]] = []
    svc = getattr(container, "schedule_service", None)
    if svc is not None:
        try:
            for s in svc.list():
                if str(s.get("agent") or "orchestrator") != key:
                    continue
                pub = svc.to_public(s)
                schedules.append(
                    {
                        k: pub.get(k)
                        for k in ("id", "name", "description", "enabled", "next_run_local", "next_run_local_iso", "last_run_local", "last_status", "running")
                    }
                )
        except Exception as exc:  # noqa: BLE001
            logger.debug("agent activity: programaciones omitidas (%s)", exc)

    return {
        "agent_id": key,
        "days": days,
        "timezone": str(tz),
        "stats_7d": stats,
        "series": [series[d] for d in day_keys],
        "top_tools": [
            {"name": name, "count": n, "errors": tool_errors.get(name, 0)} for name, n in tool_counter.most_common(8)
        ],
        "recent_runs": recent_runs,
        "recent_tool_calls": recent_tools,
        "background_jobs": bg_jobs,
        "schedules": schedules,
        "langfuse_url": LANGFUSE_TRACES_URL,
    }


def build_agent_activity_router(container: Any) -> APIRouter:
    router = APIRouter()

    @router.get("/api/agents/{agent_id}/activity")
    async def agent_activity(agent_id: str, days: int = Query(14, ge=1, le=60)) -> dict[str, Any]:
        try:
            return await asyncio.to_thread(build_agent_activity, container, agent_id, days)
        except KeyError:
            raise HTTPException(status_code=404, detail=f"Agente desconocido: {agent_id}") from None

    return router
