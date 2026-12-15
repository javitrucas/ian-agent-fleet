"""Garmin Connect client (garminconnect >= 0.3) with TTL cache and offline mock mode."""

from __future__ import annotations

import logging
import threading
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from src.core.interfaces import ToolSpec
from src.tools._http_cache import TTLCache
from src.core.user_location import DynamicTimezone

logger = logging.getLogger(__name__)

_SPORT_ALIASES: dict[str, str] = {
    "run": "running",
    "correr": "running",
    "carrera": "running",
    "running": "running",
    "trail": "trail_running",
    "gym": "strength_training",
    "fuerza": "strength_training",
    "gimnasio": "strength_training",
    "pesas": "strength_training",
    "strength": "strength_training",
    "hyrox": "hiit",
    "hiit": "hiit",
    "ride": "cycling",
    "bici": "cycling",
    "ciclismo": "cycling",
    "cycling": "cycling",
    "swim": "lap_swimming",
    "natacion": "lap_swimming",
    "natación": "lap_swimming",
    "walk": "walking",
    "caminar": "walking",
}


def _normalize_sport(raw: str) -> str:
    clean = (raw or "").strip().lower().replace(" ", "_")
    return _SPORT_ALIASES.get(clean, clean)


def _has_daily_data(stats: dict[str, Any]) -> bool:
    """True when Garmin returned real numbers for the day (not just goals)."""
    keys = ("steps", "resting_hr", "body_battery_most_recent", "stress_avg")
    return any(stats.get(k) is not None for k in keys)


def _today_str(tz_name: str) -> str:
    try:
        tz = ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        tz = None
    return datetime.now(tz).date().isoformat()


def _compute_end_time_local(start_str: str, dur_sec: float) -> str:
    clean = (start_str or "").strip()
    if not clean or dur_sec <= 0:
        return ""
    try:
        dt = datetime.fromisoformat(clean.replace(" ", "T"))
        return (dt + timedelta(seconds=dur_sec)).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return ""


def _format_activity(act: dict[str, Any]) -> dict[str, Any]:
    act_type_raw = act.get("activityType")
    if isinstance(act_type_raw, dict):
        act_type = str(act_type_raw.get("typeKey") or "other")
    else:
        act_type = str(act_type_raw or "other")

    dur_sec = float(act.get("duration") or act.get("elapsedDuration") or 0.0)
    dist_m = float(act.get("distance") or 0.0)
    start_str = str(act.get("startTimeLocal") or act.get("startTimeGMT") or "")
    lat_raw = act.get("startLatitude")
    lon_raw = act.get("startLongitude")
    return {
        "id": act.get("activityId"),
        "name": str(act.get("activityName") or "Entrenamiento Garmin"),
        "sport_type": act_type,
        "start_time_local": start_str,
        "end_time_local": str(act.get("endTimeLocal") or _compute_end_time_local(start_str, dur_sec)),
        "duration_sec": int(round(dur_sec)),
        "duration_min": round(dur_sec / 60.0, 1),
        "distance_km": round(dist_m / 1000.0, 2),
        "calories": int(round(float(act.get("calories") or 0))),
        "avg_hr": act.get("averageHR"),
        "max_hr": act.get("maxHR"),
        "aerobic_te": act.get("aerobicTrainingEffect"),
        "elevation_gain_m": round(float(act.get("elevationGain") or 0.0), 1),
        "start_latitude": float(lat_raw) if lat_raw is not None else None,
        "start_longitude": float(lon_raw) if lon_raw is not None else None,
        "location_name": str(act.get("locationName") or "").strip(),
        # Javi's own notes on the session ("Sentadilla 4x6…"): the most useful field for "¿qué hice?".
        "description": str(act.get("description") or "").strip(),
    }


MAX_HEALTH_DAYS = 31
MAX_ACTIVITY_DAYS = 366
_HEALTH_AVG_KEYS = (
    "steps", "resting_hr", "body_battery_most_recent", "stress_avg", "calories_active",
    "sleep_hours", "sleep_score", "hrv_last_night_avg",
)


def _clamp_days(days: Any, *, default: int, maximum: int) -> int:
    try:
        value = int(days) if days not in (None, "") else default
    except (TypeError, ValueError):
        value = default
    return max(1, min(maximum, value))


class GarminService:
    """Zero-cost Garmin Connect integration for activities, gym strength, sleep, HRV & Body Battery."""

    # Follows Javi's current location (Cork, Granada…); the constructor value is only the fallback.
    timezone_name = DynamicTimezone()

    def __init__(
        self,
        *,
        use_mock: bool = True,
        token_path: Path | str = Path("data/garmin_tokens"),
        timezone_name: str = "Europe/Madrid",
        cache_ttl_sec: float = 180.0,
    ) -> None:
        self.use_mock = bool(use_mock)
        self.token_path = Path(token_path)
        self.timezone_name = timezone_name
        self._cache_ttl_sec = max(0.0, float(cache_ttl_sec))
        self._cache = TTLCache(max_entries=128)
        self._client_lock = threading.Lock()
        self._client: Any | None = None

        now = datetime.now()
        self._mock_activities: list[dict[str, Any]] = [
            {
                "activityId": 990011,
                "activityName": "Fuerza + Simulación Hyrox (Gimnasio)",
                "activityType": {"typeKey": "strength_training"},
                "startTimeLocal": (now - timedelta(days=1)).strftime("%Y-%m-%d 19:15:00"),
                "duration": 3900,
                "distance": 1800.0,
                "calories": 540,
                "averageHR": 138,
                "maxHR": 171,
                "aerobicTrainingEffect": 3.4,
                "elevationGain": 0.0,
                "locationName": "Madrid",
                "description": "Sentadilla 4x6, Sled Push 4x50m y Wall Balls.",
            },
            {
                "activityId": 990012,
                "activityName": "Rodaje 10K umbral",
                "activityType": {"typeKey": "running"},
                "startTimeLocal": (now - timedelta(days=2)).strftime("%Y-%m-%d 08:10:00"),
                "duration": 2940,
                "distance": 10050.0,
                "calories": 690,
                "averageHR": 161,
                "maxHR": 179,
                "aerobicTrainingEffect": 4.1,
                "elevationGain": 48.0,
                "startLatitude": 40.4153,
                "startLongitude": -3.6844,
                "locationName": "Parque del Retiro, Madrid",
                "description": "Buenas sensaciones en los últimos 3 km a 4:32/km.",
            },
            {
                "activityId": 990013,
                "activityName": "Zona 2 · Bici indoor",
                "activityType": {"typeKey": "cycling"},
                "startTimeLocal": (now - timedelta(days=4)).strftime("%Y-%m-%d 18:30:00"),
                "duration": 3600,
                "distance": 32400.0,
                "calories": 580,
                "averageHR": 134,
                "maxHR": 149,
                "aerobicTrainingEffect": 2.9,
                "elevationGain": 0.0,
                "description": "Cadencia constante 90 rpm.",
            },
        ]

    def _tokens_exist(self) -> bool:
        if not self.token_path.exists():
            return False
        if self.token_path.is_dir():
            return any(self.token_path.iterdir())
        return self.token_path.is_file() and self.token_path.stat().st_size > 2

    def get_oauth_status(self) -> dict[str, Any]:
        present = self._tokens_exist()
        return {
            "mode": "mock" if self.use_mock else "real",
            "token_present": present,
            "connected": bool(self.use_mock or present),
            "hint": (
                "Ejecuta `python scripts/generate_garmin_tokens.py` en local y sube data/garmin_tokens a la VPS."
                if not self.use_mock and not present
                else ""
            ),
        }

    def _auth_required_payload(self, reason: str) -> dict[str, Any]:
        return {
            "status": "auth_required",
            "source": "garmin",
            "message": (
                f"Garmin Connect aún no está autenticado en el servidor ({reason}). "
                "Ejecuta `python scripts/generate_garmin_tokens.py` en tu ordenador y sube `data/garmin_tokens` a la VPS."
            ),
        }

    def _get_client(self) -> Any:
        if not self._tokens_exist():
            raise RuntimeError(f"No hay tokens de Garmin en '{self.token_path}'")
        with self._client_lock:
            if self._client is not None:
                return self._client
            from garminconnect import Garmin

            client = Garmin()
            client.login(str(self.token_path))
            self._client = client
            return client

    def _reset_client(self) -> None:
        with self._client_lock:
            self._client = None

    def _cutoff_day(self, days: int) -> str:
        """First day (inclusive) of a window of `days` days ending today, in Javi's time zone."""
        today = date.fromisoformat(_today_str(self.timezone_name))
        return (today - timedelta(days=days - 1)).isoformat()

    def get_garmin_activities(self, *, limit: int | None = None, sport_type: str = "", days: int = 0) -> dict[str, Any]:
        """List recent activities from Garmin Connect (runs, gym strength, cycling, swimming, etc.).

        `days` > 0 keeps only activities of the last N days (today included) and lets `limit`
        go up to 200 so "este año" covers the whole period.
        """
        window = _clamp_days(days, default=0, maximum=MAX_ACTIVITY_DAYS) if days else 0
        safe_limit = max(1, min(200 if window else 30, int(limit or (50 if window else 10))))
        sport_filter = _normalize_sport(sport_type)
        cutoff = self._cutoff_day(window) if window else ""

        def _in_window(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
            if not cutoff:
                return items
            return [a for a in items if str(a.get("start_time_local") or "")[:10] >= cutoff]

        if self.use_mock:
            items = _in_window([_format_activity(a) for a in self._mock_activities])
            if sport_filter:
                items = [a for a in items if sport_filter in str(a["sport_type"]).lower()]
            res = {
                "status": "ok",
                "source": "mock_garmin",
                "count": len(items[:safe_limit]),
                "activities": items[:safe_limit],
            }
            if window:
                res.update({"days": window, "since": cutoff})
            return res

        cache_key = f"activities:{safe_limit}:{sport_filter}:{window}"
        hit, cached = self._cache.get(cache_key)
        if hit and cached is not None:
            return dict(cached)

        try:
            client = self._get_client()
            raw_list: Any = None
            if window and hasattr(client, "get_activities_by_date"):
                try:
                    raw_list = client.get_activities_by_date(cutoff, _today_str(self.timezone_name))
                except Exception as exc:  # noqa: BLE001 - fall back to the paged list
                    logger.debug("Garmin get_activities_by_date failed, using get_activities: %s", exc)
                    raw_list = None
            if raw_list is None:
                fetch_count = safe_limit * 2 if sport_filter else safe_limit
                raw_list = client.get_activities(0, fetch_count)
            rows = raw_list if isinstance(raw_list, list) else []
            formatted = _in_window([_format_activity(r) for r in rows if isinstance(r, dict)])
            formatted.sort(key=lambda a: str(a.get("start_time_local") or ""), reverse=True)
            if sport_filter:
                formatted = [
                    a
                    for a in formatted
                    if sport_filter in str(a["sport_type"]).lower() or sport_filter in str(a["name"]).lower()
                ]
            res = {
                "status": "ok",
                "source": "garmin",
                "count": len(formatted[:safe_limit]),
                "activities": formatted[:safe_limit],
            }
            if window:
                res.update({"days": window, "since": cutoff})
            self._cache.set(cache_key, res, ttl_sec=self._cache_ttl_sec)
            return res
        except Exception as exc:
            msg = str(exc)
            if "tokens" in msg.lower() or "auth" in msg.lower() or "401" in msg or "required" in msg.lower():
                self._reset_client()
                return self._auth_required_payload(msg)
            return {"status": "error", "source": "garmin", "message": f"Error leyendo actividades de Garmin: {msg}"}

    def get_garmin_activity_detail(self, *, activity_id: int) -> dict[str, Any]:
        """Fetch full metrics for one Garmin activity by numeric ID."""
        aid = int(activity_id)
        if self.use_mock:
            for a in self._mock_activities:
                if int(a["activityId"]) == aid:
                    detail = _format_activity(a)
                    detail["description"] = a.get("description", "")
                    return {"status": "ok", "source": "mock_garmin", "activity": detail}
            return {"status": "not_found", "source": "mock_garmin", "message": f"Actividad Garmin {aid} no encontrada."}

        cache_key = f"activity_detail:{aid}"
        hit, cached = self._cache.get(cache_key)
        if hit and cached is not None:
            return dict(cached)

        try:
            client = self._get_client()
            raw = client.get_activity(str(aid))
            summary = raw.get("summaryDTO") if isinstance(raw.get("summaryDTO"), dict) else {}
            merged = {
                "activityId": raw.get("activityId", aid),
                "activityName": raw.get("activityName"),
                "activityType": raw.get("activityTypeDTO") or raw.get("activityType"),
                "startTimeLocal": summary.get("startTimeLocal") or raw.get("startTimeLocal"),
                "duration": summary.get("duration") or raw.get("duration"),
                "distance": summary.get("distance") or raw.get("distance"),
                "calories": summary.get("calories") or raw.get("calories"),
                "averageHR": summary.get("averageHR") or raw.get("averageHR"),
                "maxHR": summary.get("maxHR") or raw.get("maxHR"),
                "aerobicTrainingEffect": summary.get("trainingEffect") or raw.get("aerobicTrainingEffect"),
                "elevationGain": summary.get("elevationGain") or raw.get("elevationGain"),
                "startLatitude": summary.get("startLatitude") or raw.get("startLatitude"),
                "startLongitude": summary.get("startLongitude") or raw.get("startLongitude"),
                "locationName": raw.get("locationName") or summary.get("locationName") or "",
            }
            detail = _format_activity(merged)
            detail["avg_speed_kmh"] = (
                round(float(summary["averageSpeed"]) * 3.6, 2) if summary.get("averageSpeed") else None
            )
            detail["avg_cadence"] = summary.get("averageRunCadence") or summary.get("averageBikeCadence")
            detail["description"] = raw.get("description") or ""
            res = {"status": "ok", "source": "garmin", "activity": detail}
            self._cache.set(cache_key, res, ttl_sec=self._cache_ttl_sec)
            return res
        except Exception as exc:
            msg = str(exc)
            if "tokens" in msg.lower() or "auth" in msg.lower() or "401" in msg:
                self._reset_client()
                return self._auth_required_payload(msg)
            return {"status": "error", "source": "garmin", "message": f"Error leyendo actividad {aid}: {msg}"}

    def get_garmin_health_stats(self, *, target_date: str = "", days: int = 1) -> dict[str, Any]:
        """Get daily Garmin health readiness stats (steps, resting HR, Body Battery, sleep, HRV).

        `days` > 1 returns one entry per day for the N days ending on `target_date` (default
        today; max 31) plus averages, instead of a single day.
        """
        cdate = (target_date or "").strip() or _today_str(self.timezone_name)
        try:
            date.fromisoformat(cdate)
        except ValueError:
            return {"status": "error", "message": "target_date debe tener formato AAAA-MM-DD (o vacío para hoy)."}
        requested_days = _clamp_days(days, default=1, maximum=10_000)
        if requested_days > 1:
            return self._health_range(cdate, requested_days)

        if self.use_mock:
            return {
                "status": "ok",
                "source": "mock_garmin",
                "date": cdate,
                "stats": {
                    "steps": 9420,
                    "step_goal": 10000,
                    "resting_hr": 49,
                    "body_battery_most_recent": 74,
                    "body_battery_charged": 68,
                    "body_battery_drained": 41,
                    "stress_avg": 26,
                    "calories_active": 610,
                    "calories_total": 2480,
                    "sleep_hours": 7.6,
                    "sleep_score": 84,
                    "hrv_last_night_avg": 63,
                    "hrv_status": "BALANCED",
                },
            }

        cache_key = f"health:{cdate}"
        hit, cached = self._cache.get(cache_key)
        if hit and cached is not None:
            return dict(cached)

        try:
            client = self._get_client()
            res = self._fetch_health_day(client, cdate)
            if not _has_daily_data(res["stats"]):
                # 08:30 briefing: the watch usually hasn't synced today's numbers yet. Hand back
                # yesterday's in the same call so the agent doesn't loop asking other dates.
                prev = (date.fromisoformat(cdate) - timedelta(days=1)).isoformat()
                try:
                    prev_res = self._fetch_health_day(client, prev)
                    res["previous_day"] = {"date": prev, "stats": prev_res["stats"]}
                    res["note"] = (
                        "Hoy aún no se ha sincronizado; datos de ayer incluidos en previous_day "
                        "(el sueño de 'stats' es el de anoche, si existe). No vuelvas a llamar con otra fecha. "
                        "No le digas al usuario que faltan datos: usa lo que haya o no menciones Garmin."
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.debug("Garmin previous-day fetch skipped for %s: %s", prev, exc)
            self._cache.set(cache_key, res, ttl_sec=self._cache_ttl_sec)
            return res
        except Exception as exc:
            msg = str(exc)
            if "tokens" in msg.lower() or "auth" in msg.lower() or "401" in msg:
                self._reset_client()
                return self._auth_required_payload(msg)
            return {"status": "error", "source": "garmin", "message": f"Error leyendo métricas Garmin ({cdate}): {msg}"}

    def _health_range(self, end_date: str, requested_days: int) -> dict[str, Any]:
        n_days = min(requested_days, MAX_HEALTH_DAYS)
        end = date.fromisoformat(end_date)
        dates = [(end - timedelta(days=i)).isoformat() for i in range(n_days - 1, -1, -1)]
        daily: list[dict[str, Any]] = []
        for i, d in enumerate(dates):
            if self.use_mock:
                # Deterministic small variations so averages/trends look like real data.
                wobble = (i % 5) - 2
                stats = {
                    "steps": 9420 + wobble * 650,
                    "resting_hr": 49 + (wobble // 2),
                    "body_battery_most_recent": 74 + wobble * 3,
                    "stress_avg": 26 + wobble,
                    "calories_active": 610 + wobble * 40,
                    "sleep_hours": round(7.6 + wobble * 0.2, 2),
                    "sleep_score": 84 + wobble,
                    "hrv_last_night_avg": 63 + wobble,
                    "hrv_status": "BALANCED",
                }
                daily.append({"date": d, "stats": stats})
                continue
            cache_key = f"health:{d}"
            hit, cached = self._cache.get(cache_key)
            if hit and cached is not None:
                daily.append({"date": d, "stats": dict(cached.get("stats") or {})})
                continue
            try:
                res = self._fetch_health_day(self._get_client(), d)
            except Exception as exc:  # noqa: BLE001
                msg = str(exc)
                if "tokens" in msg.lower() or "auth" in msg.lower() or "401" in msg:
                    self._reset_client()
                    return self._auth_required_payload(msg)
                daily.append({"date": d, "stats": {}, "error": msg[:200]})
                continue
            if d != _today_str(self.timezone_name):
                self._cache.set(cache_key, res, ttl_sec=self._cache_ttl_sec)
            daily.append({"date": d, "stats": res["stats"]})

        averages: dict[str, float] = {}
        for key in _HEALTH_AVG_KEYS:
            vals = [float(e["stats"][key]) for e in daily if isinstance(e["stats"].get(key), (int, float))]
            if vals:
                averages[key] = round(sum(vals) / len(vals), 2)
        out: dict[str, Any] = {
            "status": "ok",
            "source": "mock_garmin" if self.use_mock else "garmin",
            "date_from": dates[0],
            "date_to": dates[-1],
            "days": n_days,
            "days_with_data": sum(1 for e in daily if _has_daily_data(e["stats"])),
            "averages": averages,
            "daily": daily,
        }
        if requested_days > n_days:
            out["note"] = (
                f"Se pidieron {requested_days} días; las métricas de salud se consultan como máximo "
                f"{MAX_HEALTH_DAYS} días (del {dates[0]} al {dates[-1]}). Díselo al usuario."
            )
        return out

    def _fetch_health_day(self, client: Any, cdate: str) -> dict[str, Any]:
        """Fetch one day of Garmin health stats (raises on API errors)."""
        raw_stats = client.get_stats(cdate) or {}
        sleep_raw: dict[str, Any] = {}
        hrv_raw: dict[str, Any] = {}
        try:
            sleep_raw = client.get_sleep_data(cdate) or {}
        except Exception as exc:
            logger.debug("Garmin sleep fetch skipped for %s: %s", cdate, exc)
        try:
            hrv_raw = client.get_hrv_data(cdate) or {}
        except Exception as exc:
            logger.debug("Garmin HRV fetch skipped for %s: %s", cdate, exc)

        daily_sleep = sleep_raw.get("dailySleepDTO") if isinstance(sleep_raw.get("dailySleepDTO"), dict) else {}
        sleep_sec = float(daily_sleep.get("sleepTimeSeconds") or 0.0)
        sleep_scores = (
            daily_sleep.get("sleepScores") if isinstance(daily_sleep.get("sleepScores"), dict) else {}
        )
        overall_sleep = sleep_scores.get("overall") if isinstance(sleep_scores.get("overall"), dict) else {}
        hrv_summary = hrv_raw.get("hrvSummary") if isinstance(hrv_raw.get("hrvSummary"), dict) else {}

        res = {
            "status": "ok",
            "source": "garmin",
            "date": cdate,
            "stats": {
                "steps": raw_stats.get("totalSteps"),
                "step_goal": raw_stats.get("dailyStepGoal"),
                "resting_hr": raw_stats.get("restingHeartRate"),
                "body_battery_most_recent": raw_stats.get("bodyBatteryMostRecentValue"),
                "body_battery_charged": raw_stats.get("bodyBatteryChargedValue"),
                "body_battery_drained": raw_stats.get("bodyBatteryDrainedValue"),
                "stress_avg": raw_stats.get("averageStressLevel"),
                "calories_active": raw_stats.get("activeKilocalories"),
                "calories_total": raw_stats.get("totalKilocalories"),
                "sleep_hours": round(sleep_sec / 3600.0, 2) if sleep_sec > 0 else None,
                "sleep_score": overall_sleep.get("value"),
                "hrv_last_night_avg": hrv_summary.get("lastNightAvg"),
                "hrv_status": hrv_summary.get("status"),
            },
        }
        return res

    def get_garmin_training_summary(self, *, days: int = 7) -> dict[str, Any]:
        """Summarize training sessions, duration, distance, and calories over the last N days (today included)."""
        safe_days = _clamp_days(days, default=7, maximum=MAX_ACTIVITY_DAYS)
        acts_res = self.get_garmin_activities(limit=200, days=safe_days)
        if acts_res.get("status") != "ok":
            return acts_res

        cutoff = self._cutoff_day(safe_days)
        by_sport: dict[str, dict[str, Any]] = {}
        total_sessions = 0
        total_min = 0.0
        total_km = 0.0
        total_kcal = 0

        for act in acts_res.get("activities") or []:
            start_day = str(act.get("start_time_local") or "")[:10]
            if start_day and start_day < cutoff:
                continue
            sport = str(act.get("sport_type") or "other")
            dur = float(act.get("duration_min") or 0.0)
            km = float(act.get("distance_km") or 0.0)
            kcal = int(act.get("calories") or 0)
            total_sessions += 1
            total_min += dur
            total_km += km
            total_kcal += kcal

            bucket = by_sport.setdefault(sport, {"sessions": 0, "duration_min": 0.0, "distance_km": 0.0, "calories": 0})
            bucket["sessions"] += 1
            bucket["duration_min"] = round(bucket["duration_min"] + dur, 1)
            bucket["distance_km"] = round(bucket["distance_km"] + km, 2)
            bucket["calories"] += kcal

        return {
            "status": "ok",
            "source": acts_res.get("source", "garmin"),
            "days": safe_days,
            "since": cutoff,
            "total_sessions": total_sessions,
            "total_duration_min": round(total_min, 1),
            "total_distance_km": round(total_km, 2),
            "total_calories": total_kcal,
            "by_sport": by_sport,
        }

    def build_tools(self) -> list[ToolSpec]:
        """Return Garmin Connect ToolSpec definitions for Ian's «entreno» package."""
        return [
            ToolSpec(
                name="get_garmin_activities",
                description=(
                    "Lista entrenamientos sincronizados en Garmin Connect (running, fuerza/gimnasio, bici, natación, Hyrox), "
                    "con la `description` (notas que escribió Javi en la sesión). Para un periodo pasa `days`."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "limit": {"type": "integer", "description": "Máximo de actividades (por defecto 10; con `days` por defecto 50, máx. 200)."},
                        "sport_type": {"type": "string", "description": "Filtro opcional (ej. running, gimnasio, cycling, hiit)."},
                        "days": {
                            "type": "integer",
                            "description": (
                                "Solo actividades de los últimos N días contando hoy: «esta semana» → 7, «este mes» → días desde "
                                "el día 1, «este año» → días desde el 1 de enero. Máx. 366. Vacío = las últimas `limit`."
                            ),
                        },
                    },
                },
                func=self.get_garmin_activities,
            ),
            ToolSpec(
                name="get_garmin_activity_detail",
                description="Consulta métricas detalladas (pulso, ritmo, Training Effect, calorías) de una actividad de Garmin por ID.",
                parameters={
                    "type": "object",
                    "properties": {
                        "activity_id": {"type": "integer", "description": "ID numérico de la actividad en Garmin."}
                    },
                    "required": ["activity_id"],
                },
                func=self.get_garmin_activity_detail,
            ),
            ToolSpec(
                name="get_garmin_health_stats",
                description=(
                    "Obtiene estadísticas de salud y recuperación de Garmin (pasos, pulso en reposo, Body Battery, estrés, "
                    "sueño y VFC/HRV): de un día o, con `days`, día a día y medias de un periodo."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "target_date": {"type": "string", "description": "Fecha AAAA-MM-DD (vacío = hoy). Con `days`, último día del periodo."},
                        "days": {
                            "type": "integer",
                            "description": (
                                "Nº de días del periodo que termina en target_date (por defecto 1 = solo ese día). "
                                "«esta semana» → 7, «este mes» → días desde el día 1. Máximo 31 (si piden más, se usan 31 y se avisa)."
                            ),
                        },
                    },
                },
                func=self.get_garmin_health_stats,
            ),
            ToolSpec(
                name="get_garmin_training_summary",
                description="Resume volumen de entrenamientos de Garmin (sesiones, minutos, kilómetros y calorías por deporte) en los últimos N días.",
                parameters={
                    "type": "object",
                    "properties": {
                        "days": {
                            "type": "integer",
                            "description": (
                                "Ventana en días contando hoy (por defecto 7). «esta semana» → 7, «este mes» → días desde el día 1, "
                                "«este año» → días desde el 1 de enero (p. ej. el 15 de diciembre → 349). Máx. 366."
                            ),
                        }
                    },
                },
                func=self.get_garmin_training_summary,
            ),
        ]
