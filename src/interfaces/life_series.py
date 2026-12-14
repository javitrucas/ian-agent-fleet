"""Chart series for the web "Vida" page (`GET /api/life/series`).

Every section is independent (own thread, shared deadline) and omitted when it has no data or its
service is slow/broken. Garmin daily stats are cached server-side: closed days barely change.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import defaultdict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

logger = logging.getLogger(__name__)

_GARMIN_DAY_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_GARMIN_CACHE_LOCK = threading.Lock()
_GARMIN_PAST_TTL_SEC = 6 * 3600.0
_GARMIN_TODAY_TTL_SEC = 15 * 60.0
_GARMIN_MAX_PARALLEL = 4
_SERIES_HEALTH_KEYS = ("steps", "body_battery_most_recent", "sleep_hours", "resting_hr")
_SECTION_DEADLINE_SEC = 25.0


def _tz(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name or "UTC")
    except ZoneInfoNotFoundError:
        return ZoneInfo("UTC")


def clear_garmin_day_cache() -> None:
    with _GARMIN_CACHE_LOCK:
        _GARMIN_DAY_CACHE.clear()


def garmin_day(garmin: Any, day: str, *, is_today: bool) -> dict[str, Any]:
    """One day of Garmin stats, cached per service instance + date. Errors are not cached."""
    cache_key = f"{id(garmin)}:{day}"
    ttl = _GARMIN_TODAY_TTL_SEC if is_today else _GARMIN_PAST_TTL_SEC
    with _GARMIN_CACHE_LOCK:
        hit = _GARMIN_DAY_CACHE.get(cache_key)
        if hit and time.monotonic() - hit[0] < ttl:
            return hit[1]
    res = garmin.get_garmin_health_stats(target_date=day)
    if res.get("status") != "ok":
        return {}
    stats = res.get("stats") or {}
    clean = {k: stats.get(k) for k in _SERIES_HEALTH_KEYS if stats.get(k) not in (None, "")}
    with _GARMIN_CACHE_LOCK:
        _GARMIN_DAY_CACHE[cache_key] = (time.monotonic(), clean)
        if len(_GARMIN_DAY_CACHE) > 400:
            for k in sorted(_GARMIN_DAY_CACHE, key=lambda k: _GARMIN_DAY_CACHE[k][0])[:100]:
                _GARMIN_DAY_CACHE.pop(k, None)
    return clean


def _week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _resolve_city(container: Any) -> str:
    resolver = getattr(getattr(container, "context_snapshot", None), "_resolve_city", None)
    city = str(resolver() or "") if callable(resolver) else ""
    return city or str(getattr(container.settings, "default_city", "") or "")


def build_life_series(container: Any) -> dict[str, Any]:
    from src.interfaces.api_life import sport_label

    tz = _tz(getattr(container.settings, "timezone", "UTC"))
    today = datetime.now(tz).date()
    out: dict[str, Any] = {"now": {"date": today.isoformat(), "timezone": str(tz)}}

    def spending() -> dict[str, Any] | None:
        fin = getattr(container, "finance_service", None)
        if fin is None:
            return None
        month = today.strftime("%Y-%m")
        last_prev = today.replace(day=1) - timedelta(days=1)
        prev_month = last_prev.strftime("%Y-%m")

        def rows(m: str) -> list[dict[str, Any]]:
            res = fin.read_expense_rows(month=m, tipo="Gasto", limit=100000)
            # Same definition as "Gastado" on the overview: investments are savings, not spending.
            return [r for r in (res.get("rows") or []) if "inversi" not in str(r.get("categoria", "")).lower()]

        cur, prev = rows(month), rows(prev_month)
        if not cur and not prev:
            return None
        by_cat: dict[str, float] = defaultdict(float)
        for r in cur:
            by_cat[str(r.get("categoria") or "Sin categoría")] += float(r.get("importe") or 0)

        def cumulative(items: list[dict[str, Any]], n_days: int) -> list[float]:
            per_day = [0.0] * 31
            for r in items:
                try:
                    per_day[int(str(r.get("fecha"))[8:10]) - 1] += float(r.get("importe") or 0)
                except (ValueError, IndexError):
                    continue
            acc: list[float] = []
            total = 0.0
            for v in per_day[:n_days]:
                total += v
                acc.append(round(total, 2))
            return acc

        return {
            "month": month,
            "previous_month": prev_month,
            "by_category": [
                {"category": k, "total_eur": round(v, 2)}
                for k, v in sorted(by_cat.items(), key=lambda kv: kv[1], reverse=True)
                if v > 0
            ],
            # The current month stops today: never draw the future as a flat line.
            "cumulative": {"current": cumulative(cur, today.day), "previous": cumulative(prev, last_prev.day)},
        }

    def health() -> dict[str, Any] | None:
        garmin = getattr(container, "garmin_service", None)
        if garmin is None:
            return None
        days = [today - timedelta(days=i) for i in range(13, -1, -1)]
        with ThreadPoolExecutor(max_workers=_GARMIN_MAX_PARALLEL) as pool:
            results = list(pool.map(lambda d: garmin_day(garmin, d.isoformat(), is_today=d == today), days))
        points = [{"date": d.isoformat(), **r} for d, r in zip(days, results, strict=True)]
        if not any(p.get(k) for p in points for k in _SERIES_HEALTH_KEYS):
            return None
        return {"days": points}

    def workouts() -> dict[str, Any] | None:
        garmin = getattr(container, "garmin_service", None)
        if garmin is None:
            return None
        res = garmin.get_garmin_activities(limit=30)
        acts = (res.get("activities") or []) if res.get("status") == "ok" else []
        if not acts:
            return None
        first = _week_start(today) - timedelta(weeks=7)
        weeks: dict[str, dict[str, Any]] = {}
        for i in range(8):
            ws = (first + timedelta(weeks=i)).isoformat()
            weeks[ws] = {"week_start": ws, "minutes": 0.0, "sessions": 0, "by_sport": defaultdict(float)}
        for a in acts:
            try:
                d = date.fromisoformat(str(a.get("start_time_local") or "")[:10])
            except ValueError:
                continue
            wk = weeks.get(_week_start(d).isoformat())
            if wk is None:
                continue
            mins = float(a.get("duration_min") or 0)
            wk["minutes"] += mins
            wk["sessions"] += 1
            wk["by_sport"][sport_label(a.get("sport_type"))] += mins
        if not any(w["sessions"] for w in weeks.values()):
            return None
        return {
            "weeks": [
                {**w, "minutes": round(w["minutes"]), "by_sport": {k: round(v) for k, v in w["by_sport"].items()}}
                for w in weeks.values()
            ]
        }

    def forecast() -> dict[str, Any] | None:
        ws = getattr(container, "weather_service", None)
        city = _resolve_city(container) if ws is not None else ""
        if not city:
            return None
        res = ws.get_weather_forecast(location=city, days=7)
        if res.get("status") != "ok" or not res.get("daily"):
            return None
        return {
            "location": (res.get("location") or {}).get("name") or city,
            "days": [
                {k: d.get(k) for k in ("date", "temp_min_c", "temp_max_c", "precipitation_prob_max_pct", "precipitation_mm")}
                for d in res["daily"][:7]
            ],
        }

    def usage() -> dict[str, Any] | None:
        start = datetime.combine(today - timedelta(days=13), datetime.min.time(), tz)
        with container.db.transaction() as conn:
            rows = conn.execute(
                "SELECT created_at, estimated_cost_usd FROM turn_traces WHERE created_at >= ?",
                (start.astimezone(timezone.utc).isoformat(),),
            ).fetchall()
        days = {(today - timedelta(days=i)).isoformat(): {"turns": 0, "cost_usd": 0.0} for i in range(13, -1, -1)}
        for r in rows:
            try:
                dt = datetime.fromisoformat(str(r["created_at"]))
            except ValueError:
                continue
            key = (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(tz).date().isoformat()
            if key in days:
                days[key]["turns"] += 1
                days[key]["cost_usd"] += float(r["estimated_cost_usd"] or 0)
        if not any(v["turns"] for v in days.values()):
            return None
        return {"days": [{"date": k, "turns": v["turns"], "cost_usd": round(v["cost_usd"], 4)} for k, v in days.items()]}

    sections: dict[str, Callable[[], dict[str, Any] | None]] = {
        "spending": spending,
        "health": health,
        "workouts": workouts,
        "forecast": forecast,
        "usage": usage,
    }
    pool = ThreadPoolExecutor(max_workers=len(sections))
    try:
        futures = {name: pool.submit(fn) for name, fn in sections.items()}
        deadline = time.monotonic() + _SECTION_DEADLINE_SEC
        for name, fut in futures.items():
            try:
                data = fut.result(timeout=max(0.1, deadline - time.monotonic()))
            except Exception as exc:  # noqa: BLE001 - one slow/broken source never blocks the rest
                logger.debug("life series: sección %s omitida (%s)", name, exc)
                continue
            if data:
                out[name] = data
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return out
