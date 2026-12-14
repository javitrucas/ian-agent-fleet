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
    }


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

    def get_garmin_activities(self, *, limit: int = 10, sport_type: str = "") -> dict[str, Any]:
        """List recent activities from Garmin Connect (runs, gym strength, cycling, swimming, etc.)."""
        safe_limit = max(1, min(30, int(limit or 10)))
        sport_filter = _normalize_sport(sport_type)

        if self.use_mock:
            items = [_format_activity(a) for a in self._mock_activities]
            if sport_filter:
                items = [a for a in items if sport_filter in str(a["sport_type"]).lower()]
            return {
                "status": "ok",
                "source": "mock_garmin",
                "count": len(items[:safe_limit]),
                "activities": items[:safe_limit],
            }

        cache_key = f"activities:{safe_limit}:{sport_filter}"
        hit, cached = self._cache.get(cache_key)
        if hit and cached is not None:
            return dict(cached)

        try:
            client = self._get_client()
            fetch_count = safe_limit * 2 if sport_filter else safe_limit
            raw_list = client.get_activities(0, fetch_count)
            rows = raw_list if isinstance(raw_list, list) else []
            formatted = [_format_activity(r) for r in rows if isinstance(r, dict)]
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

    def get_garmin_health_stats(self, *, target_date: str = "") -> dict[str, Any]:
        """Get daily Garmin health readiness stats (steps, resting HR, Body Battery, sleep, HRV)."""
        cdate = (target_date or "").strip() or _today_str(self.timezone_name)
        try:
            date.fromisoformat(cdate)
        except ValueError:
            return {"status": "error", "message": "target_date debe tener formato AAAA-MM-DD (o vacío para hoy)."}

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
        """Summarize training sessions, duration, distance, and calories over the last N days."""
        safe_days = max(1, min(90, int(days or 7)))
        acts_res = self.get_garmin_activities(limit=30)
        if acts_res.get("status") != "ok":
            return acts_res

        cutoff = (datetime.now() - timedelta(days=safe_days)).strftime("%Y-%m-%d")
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
                description="Lista entrenamientos recientes sincronizados en Garmin Connect (running, fuerza/gimnasio, bici, natación, Hyrox).",
                parameters={
                    "type": "object",
                    "properties": {
                        "limit": {"type": "integer", "description": "Máximo de actividades (1-30, por defecto 10)."},
                        "sport_type": {"type": "string", "description": "Filtro opcional (ej. running, gimnasio, cycling, hiit)."},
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
                description="Obtiene estadísticas diarias de salud y recuperación de Garmin (pasos, pulso en reposo, Body Battery, estrés, sueño y VFC/HRV).",
                parameters={
                    "type": "object",
                    "properties": {
                        "target_date": {"type": "string", "description": "Fecha opcional AAAA-MM-DD (vacío para hoy)."}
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
                        "days": {"type": "integer", "description": "Ventana en días (por defecto 7)."}
                    },
                },
                func=self.get_garmin_training_summary,
            ),
        ]
