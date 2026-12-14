"""Read-only "Vida" dashboard (`GET /api/life/overview`).

Aggregates what already exists (calendar, reminders, Garmin, weather, finances, notes and pending
approvals) in one call for the web "Vida" page. Every section is optional: a section without
data, or whose service is missing/failing, is simply omitted (the UI never shows "no hay datos").
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter

logger = logging.getLogger(__name__)

_WEEKDAYS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
_HEALTH_KEYS = (
    "steps",
    "step_goal",
    "resting_hr",
    "body_battery_most_recent",
    "stress_avg",
    "sleep_hours",
    "sleep_score",
    "hrv_last_night_avg",
    "calories_total",
)


def _tz(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name or "UTC")
    except ZoneInfoNotFoundError:
        return ZoneInfo("UTC")


def _has_values(stats: dict[str, Any]) -> bool:
    return any(stats.get(k) not in (None, "", 0) for k in ("steps", "resting_hr", "body_battery_most_recent", "stress_avg", "sleep_hours"))


def build_life_overview(container: Any) -> dict[str, Any]:
    settings = container.settings
    tz = _tz(getattr(settings, "timezone", "UTC"))
    now = datetime.now(tz)
    out: dict[str, Any] = {
        "now": {
            "iso": now.isoformat(),
            "date": now.date().isoformat(),
            # Weekday computed server-side in the user's timezone (Monday-first, never shifted).
            "weekday": _WEEKDAYS[now.weekday()],
            "timezone": str(tz),
        }
    }

    def agenda() -> dict[str, Any] | None:
        cal = getattr(container, "calendar_service", None)
        if cal is None:
            return None
        res = cal.list_events(start_iso=now.isoformat(), end_iso=(now + timedelta(days=7)).isoformat(), max_results=25)
        events = [
            {k: ev.get(k) for k in ("id", "title", "start", "end", "location", "calendar_name")}
            for ev in (res.get("events") or [])
        ]
        return {"events": events} if events else None

    def reminders() -> dict[str, Any] | None:
        rows = container.db.list_reminders("pending")
        items = [
            {k: r.get(k) for k in ("id", "title", "due_at", "notes")}
            for r in rows[:12]
        ]
        return {"items": items} if items else None

    def health() -> dict[str, Any] | None:
        garmin = getattr(container, "garmin_service", None)
        if garmin is None:
            return None
        section: dict[str, Any] = {}
        hs = garmin.get_garmin_health_stats()
        stats = hs.get("stats") or {}
        if hs.get("status") == "ok" and _has_values(stats):
            section["date"] = hs.get("date")
            section["stats"] = {k: stats.get(k) for k in _HEALTH_KEYS if stats.get(k) is not None}
        else:
            prev = hs.get("previous_day") or {}
            pstats = prev.get("stats") or {}
            if _has_values(pstats):
                section["date"] = prev.get("date")
                section["stats"] = {k: pstats.get(k) for k in _HEALTH_KEYS if pstats.get(k) is not None}
        acts = garmin.get_garmin_activities(limit=4)
        if acts.get("status") == "ok" and acts.get("activities"):
            section["activities"] = [
                {
                    k: a.get(k)
                    for k in ("id", "name", "sport_type", "start_time_local", "duration_min", "distance_km", "calories", "avg_hr")
                    if a.get(k) is not None
                }
                for a in acts["activities"][:4]
            ]
        return section or None

    def weather() -> dict[str, Any] | None:
        ws = getattr(container, "weather_service", None)
        if ws is None:
            return None
        city = ""
        snap = getattr(container, "context_snapshot", None)
        resolver = getattr(snap, "_resolve_city", None)
        if callable(resolver):
            city = str(resolver() or "")
        city = city or str(getattr(settings, "default_city", "") or "")
        if not city:
            return None
        res = ws.get_weather_forecast(location=city, days=3)
        if res.get("status") != "ok":
            return None
        return {
            "location": (res.get("location") or {}).get("name") or city,
            "current": res.get("current") or {},
            "daily": (res.get("daily") or [])[:3],
        }

    def finance() -> dict[str, Any] | None:
        fin = getattr(container, "finance_service", None)
        if fin is None:
            return None
        month = now.strftime("%Y-%m")
        res = fin.summarize_expenses(month=month, group_by="category", tipo="Gasto")
        if res.get("status") == "error":
            return None
        spent = res.get("total_gastos_corrientes_eur", res.get("total_eur"))
        if not spent and not res.get("total_ingresos_eur"):
            return None
        breakdown = res.get("breakdown") or res.get("by_category") or []
        return {
            "month": month,
            "spent_eur": spent,
            "income_eur": res.get("total_ingresos_eur"),
            "savings_eur": res.get("ahorro_total_eur", res.get("ahorro_neto_eur")),
            "savings_rate_pct": res.get("tasa_ahorro_pct"),
            "top_categories": breakdown[:5] if isinstance(breakdown, list) else [],
        }

    def notes() -> dict[str, Any] | None:
        listed = container.vault_service.list_notes("")
        items = [n for n in (listed.get("notes") or []) if n.get("updated")]
        items.sort(key=lambda n: str(n.get("updated")), reverse=True)
        items = [{k: n.get(k) for k in ("path", "title", "updated", "summary")} for n in items[:6]]
        return {"items": items} if items else None

    def approvals() -> dict[str, Any] | None:
        rows = container.db.list_pending_confirmations(10)
        items = [
            {"id": r["id"], "summary": r.get("summary_text"), "created_at": r.get("created_at")}
            for r in rows
        ]
        return {"items": items} if items else None

    sections: dict[str, Callable[[], dict[str, Any] | None]] = {
        "agenda": agenda,
        "reminders": reminders,
        "health": health,
        "weather": weather,
        "finance": finance,
        "notes": notes,
        "approvals": approvals,
    }
    # Independent slow APIs (Google, Garmin, Open-Meteo): fetch in parallel, cap the wait.
    with ThreadPoolExecutor(max_workers=len(sections)) as pool:
        futures = {name: pool.submit(fn) for name, fn in sections.items()}
        for name, fut in futures.items():
            try:
                data = fut.result(timeout=20)
            except Exception as exc:  # noqa: BLE001 - a broken integration must not break the page
                logger.debug("life overview: sección %s omitida (%s)", name, exc)
                continue
            if data:
                out[name] = data
    return out


def build_life_router(container: Any) -> APIRouter:
    router = APIRouter()

    @router.get("/api/life/overview")
    async def life_overview() -> dict[str, Any]:
        return await asyncio.to_thread(build_life_overview, container)

    return router
