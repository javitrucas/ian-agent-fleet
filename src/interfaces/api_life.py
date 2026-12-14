"""Read-only "Vida" dashboard (`GET /api/life/overview`).

Aggregates what already exists (calendar, reminders, Garmin, weather, finances, notes and pending
approvals) in one call for the web "Vida" page. Every section is optional: a section without
data, or whose service is missing/failing, is simply omitted (the UI never shows "no hay datos").
"""

from __future__ import annotations

import asyncio
import logging
import time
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


_SYSTEM_NOTE_TITLES = ("mapa de contenidos", "resumen de ian")
_SPORT_LABELS = {
    "running": "Carrera",
    "trail_running": "Trail",
    "treadmill_running": "Cinta",
    "indoor_running": "Carrera indoor",
    "cycling": "Ciclismo",
    "road_biking": "Ciclismo",
    "indoor_cycling": "Bici indoor",
    "mountain_biking": "MTB",
    "virtual_ride": "Rodillo",
    "lap_swimming": "Natación",
    "open_water_swimming": "Aguas abiertas",
    "swimming": "Natación",
    "strength_training": "Fuerza",
    "indoor_cardio": "Cardio",
    "cardio": "Cardio",
    "hiit": "HIIT",
    "walking": "Caminata",
    "hiking": "Senderismo",
    "yoga": "Yoga",
    "pilates": "Pilates",
    "elliptical": "Elíptica",
    "indoor_rowing": "Remo",
    "rowing": "Remo",
    "padel": "Pádel",
    "tennis": "Tenis",
}
_GENERIC_ACTIVITY_NAMES = {"", "cardio", "entrenamiento garmin", "strength", "fuerza", "running", "carrera"}


def is_system_note(note: dict[str, Any]) -> bool:
    """Automatic notes Ian writes for itself (MOCs, daily summaries) are not "your" recent notes."""
    path = str(note.get("path") or "").replace("\\", "/").lower()
    title = str(note.get("title") or "").strip().lower()
    if title.startswith(_SYSTEM_NOTE_TITLES):
        return True
    parts = [p for p in path.split("/") if p]
    if parts and parts[0] == "_ian":
        return True
    return any(p in {"moc", "mocs", "_moc", "00 moc", "mapas"} or p.startswith("moc ") for p in parts[:-1])


def sport_label(sport_type: Any) -> str:
    key = str(sport_type or "").strip().lower()
    if not key or key == "other":
        return "Entreno"
    return _SPORT_LABELS.get(key, key.replace("_", " ").capitalize())


def activity_label(act: dict[str, Any]) -> str:
    """"Fuerza · 65 min" / "Carrera · 10,2 km · 52 min": readable even when Garmin just says "Cardio"."""
    sport = sport_label(act.get("sport_type"))
    name = str(act.get("name") or "").strip()
    if name.lower() in _GENERIC_ACTIVITY_NAMES or name.lower() == sport.lower():
        head = sport
    elif sport.lower() in name.lower():
        head = name  # "Fuerza + Hyrox" already says what it is
    else:
        head = f"{sport} · {name}"
    bits = [head]
    dist = act.get("distance_km") or 0
    if dist and float(dist) >= 0.5 and str(act.get("sport_type") or "") != "strength_training":
        bits.append(f"{float(dist):.1f} km".replace(".", ","))
    dur = act.get("duration_min") or 0
    if dur:
        bits.append(f"{round(float(dur))} min")
    return " · ".join(bits)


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
                    **{
                        k: a.get(k)
                        for k in ("id", "name", "sport_type", "start_time_local", "duration_min", "distance_km", "calories", "avg_hr")
                        if a.get(k) is not None
                    },
                    "label": activity_label(a),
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
        items = [n for n in (listed.get("notes") or []) if n.get("updated") and not is_system_note(n)]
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

    def taller() -> dict[str, Any] | None:
        eng = getattr(container, "engineering_service", None)
        if eng is None:
            return None
        tasks = eng.list_tasks("", 8)
        keep = ("id", "title", "status", "status_label", "branch", "pr_url", "pr_number", "test_status", "ci_status", "updated_at", "active")
        items = [{k: t.get(k) for k in keep if t.get(k) not in (None, "")} for t in tasks[:6]]
        if not items:
            return None
        return {"tasks": items, "active": sum(1 for t in tasks if t.get("active"))}

    def schedules() -> dict[str, Any] | None:
        svc = getattr(container, "schedule_service", None)
        if svc is None:
            return None
        # Built-in automations (every 10-15 min) would bury the real plans: they live in Tareas programadas.
        upcoming = [
            svc.to_public(s)
            for s in svc.list()
            if s.get("enabled") and s.get("next_run_at") and s.get("action") != "system"
        ]
        upcoming.sort(key=lambda s: str(s.get("next_run_at")))
        items = [
            {k: s.get(k) for k in ("id", "name", "agent_name", "description", "next_run_local", "next_run_local_iso")}
            for s in upcoming[:6]
        ]
        return {"items": items} if items else None

    sections: dict[str, Callable[[], dict[str, Any] | None]] = {
        "taller": taller,
        "schedules": schedules,
        "agenda": agenda,
        "reminders": reminders,
        "health": health,
        "weather": weather,
        "finance": finance,
        "notes": notes,
        "approvals": approvals,
    }
    # Independent slow APIs (Google, Garmin, Open-Meteo): fetch in parallel, cap the wait.
    # A shared deadline (not 20 s per section) and no wait on shutdown: a hung API is just omitted.
    pool = ThreadPoolExecutor(max_workers=len(sections))
    try:
        futures = {name: pool.submit(fn) for name, fn in sections.items()}
        deadline = time.monotonic() + 20
        for name, fut in futures.items():
            try:
                data = fut.result(timeout=max(0.1, deadline - time.monotonic()))
            except Exception as exc:  # noqa: BLE001 - a broken integration must not break the page
                logger.debug("life overview: sección %s omitida (%s)", name, exc)
                continue
            if data:
                out[name] = data
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return out


def build_life_router(container: Any) -> APIRouter:
    router = APIRouter()

    @router.get("/api/life/overview")
    async def life_overview() -> dict[str, Any]:
        return await asyncio.to_thread(build_life_overview, container)

    @router.get("/api/life/series")
    async def life_series() -> dict[str, Any]:
        from src.interfaces.life_series import build_life_series

        return await asyncio.to_thread(build_life_series, container)

    return router
