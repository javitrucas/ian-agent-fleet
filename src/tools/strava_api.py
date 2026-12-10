"""Strava REST API v3 service with OAuth2 token refresh and zero-cost local mock mode."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from src.core.interfaces import ToolSpec

STRAVA_API_BASE = "https://www.strava.com/api/v3"
STRAVA_AUTH_URL = "https://www.strava.com/oauth/authorize"
STRAVA_TOKEN_URL = "https://www.strava.com/oauth/token"
STRAVA_SCOPES = "read,activity:read_all,activity:write"

_SPORT_TYPE_ALIASES: dict[str, str] = {
    "run": "Run",
    "running": "Run",
    "correr": "Run",
    "carrera": "Run",
    "ride": "Ride",
    "cycling": "Ride",
    "bici": "Ride",
    "ciclismo": "Ride",
    "weighttraining": "WeightTraining",
    "strength": "WeightTraining",
    "gym": "WeightTraining",
    "fuerza": "WeightTraining",
    "pesas": "WeightTraining",
    "swim": "Swim",
    "natacion": "Swim",
    "natación": "Swim",
    "walk": "Walk",
    "caminar": "Walk",
    "hike": "Hike",
    "senderismo": "Hike",
    "trailrun": "TrailRun",
    "workout": "Workout",
    "yoga": "Yoga",
}


def _normalize_sport_type(raw: str) -> str:
    clean = (raw or "").strip()
    if not clean:
        return "Workout"
    return _SPORT_TYPE_ALIASES.get(clean.lower().replace(" ", ""), clean)


def _parse_iso_datetime(raw: str) -> datetime:
    cleaned = (raw or "").strip()
    if not cleaned:
        raise ValueError("start_date_iso es obligatorio (ej. 2026-12-10T07:30:00Z).")
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    dt = datetime.fromisoformat(cleaned)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


class StravaService:
    """Client for Strava REST API v3 (OAuth2) with full local mock mode and write confirmation."""

    def __init__(
        self,
        *,
        use_mock: bool = True,
        client_id: str = "",
        client_secret: str = "",
        redirect_uri: str = "http://localhost:8000/callback/strava",
        token_path: Path | str = Path("data/strava_token.json"),
        timeout_sec: float = 15.0,
    ) -> None:
        self.use_mock = bool(use_mock)
        self.client_id = (client_id or "").strip()
        self.client_secret = (client_secret or "").strip()
        self.redirect_uri = (redirect_uri or "http://localhost:8000/callback/strava").strip()
        self.token_path = Path(token_path)
        self.timeout_sec = float(timeout_sec)

        now = datetime.now(timezone.utc).replace(microsecond=0)
        self._mock_activities: list[dict[str, Any]] = [
            {
                "id": 9001,
                "name": "Rodaje suave matutino",
                "sport_type": "Run",
                "start_date": (now - timedelta(days=1)).isoformat().replace("+00:00", "Z"),
                "elapsed_time": 2760,
                "moving_time": 2700,
                "distance": 8500.0,
                "total_elevation_gain": 72.0,
                "average_heartrate": 148.0,
                "description": "Sensaciones cómodas en zona 2.",
            },
            {
                "id": 9002,
                "name": "Fuerza tren inferior + core",
                "sport_type": "WeightTraining",
                "start_date": (now - timedelta(days=3)).isoformat().replace("+00:00", "Z"),
                "elapsed_time": 3300,
                "moving_time": 3000,
                "distance": 0.0,
                "total_elevation_gain": 0.0,
                "average_heartrate": 124.0,
                "description": "Sentadilla 4x6, peso muerto rumano 4x8 y planchas.",
            },
            {
                "id": 9003,
                "name": "Salida en bici por carretera",
                "sport_type": "Ride",
                "start_date": (now - timedelta(days=5)).isoformat().replace("+00:00", "Z"),
                "elapsed_time": 5400,
                "moving_time": 5100,
                "distance": 38200.0,
                "total_elevation_gain": 410.0,
                "average_heartrate": 152.0,
                "description": "Ritmo alegre con viento a favor en la vuelta.",
            },
        ]

    # ------------------------------------------------------------------
    # OAuth2 helpers
    # ------------------------------------------------------------------
    def get_authorization_url(self, state: str = "") -> str:
        """Build the Strava OAuth2 authorization URL."""
        params = {
            "client_id": self.client_id,
            "response_type": "code",
            "redirect_uri": self.redirect_uri,
            "approval_prompt": "auto",
            "scope": STRAVA_SCOPES,
        }
        if state:
            params["state"] = state
        return f"{STRAVA_AUTH_URL}?{urllib.parse.urlencode(params)}"

    def _load_token(self) -> dict[str, Any]:
        if not self.token_path.exists():
            raise RuntimeError(
                f"No existe el token de Strava en {self.token_path}. "
                "Completa primero el flujo OAuth2 o activa USE_MOCK_STRAVA=true."
            )
        return json.loads(self.token_path.read_text(encoding="utf-8"))

    def _save_token(self, token_data: dict[str, Any]) -> None:
        self.token_path.parent.mkdir(parents=True, exist_ok=True)
        self.token_path.write_text(json.dumps(token_data, ensure_ascii=False, indent=2), encoding="utf-8")

    def exchange_code(self, code: str) -> dict[str, Any]:
        """Exchange a Strava OAuth2 code for tokens and persist them."""
        body = urllib.parse.urlencode(
            {
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "code": code.strip(),
                "grant_type": "authorization_code",
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            STRAVA_TOKEN_URL,
            data=body,
            method="POST",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        with urllib.request.urlopen(req, timeout=self.timeout_sec) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        self._save_token(data)
        return data

    def _refresh_access_token(self, token_data: dict[str, Any]) -> dict[str, Any]:
        refresh_token = str(token_data.get("refresh_token") or "").strip()
        if not refresh_token:
            raise RuntimeError("El token de Strava no contiene refresh_token para renovar la sesión.")
        body = urllib.parse.urlencode(
            {
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            STRAVA_TOKEN_URL,
            data=body,
            method="POST",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        with urllib.request.urlopen(req, timeout=self.timeout_sec) as resp:
            refreshed = json.loads(resp.read().decode("utf-8"))
        updated = {
            **token_data,
            **refreshed,
            "refresh_token": refreshed.get("refresh_token") or refresh_token,
        }
        self._save_token(updated)
        return updated

    def _get_valid_access_token(self) -> str:
        token_data = self._load_token()
        expires_at = int(token_data.get("expires_at") or 0)
        if not token_data.get("access_token") or expires_at <= int(time.time()) + 30:
            token_data = self._refresh_access_token(token_data)
        return str(token_data["access_token"])

    def _api_request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        form_data: dict[str, Any] | None = None,
    ) -> Any:
        access_token = self._get_valid_access_token()
        url = f"{STRAVA_API_BASE}{path}"
        if params:
            url = f"{url}?{urllib.parse.urlencode(params)}"
        data_bytes = urllib.parse.urlencode(form_data).encode("utf-8") if form_data is not None else None
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Accept": "application/json",
        }
        if data_bytes is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        req = urllib.request.Request(url, data=data_bytes, method=method.upper(), headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_sec) as resp:
                raw = resp.read().decode("utf-8").strip()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
            raise RuntimeError(f"Error Strava API ({exc.code}): {detail}") from exc

    @staticmethod
    def _format_activity(act: dict[str, Any]) -> dict[str, Any]:
        distance_m = float(act.get("distance") or 0.0)
        elapsed_sec = int(act.get("elapsed_time") or 0)
        return {
            "id": int(act.get("id") or 0),
            "name": str(act.get("name") or ""),
            "sport_type": str(act.get("sport_type") or act.get("type") or "Workout"),
            "start_date": str(act.get("start_date") or act.get("start_date_local") or ""),
            "elapsed_time_sec": elapsed_sec,
            "elapsed_time_min": round(elapsed_sec / 60.0, 1),
            "distance_m": round(distance_m, 1),
            "distance_km": round(distance_m / 1000.0, 2),
            "total_elevation_gain_m": float(act.get("total_elevation_gain") or 0.0),
            "description": str(act.get("description") or ""),
        }

    # ------------------------------------------------------------------
    # Public domain methods
    # ------------------------------------------------------------------
    def list_activities(self, limit: int = 10, sport_type: str = "") -> dict[str, Any]:
        """List recent Strava activities, optionally filtered by sport type."""
        safe_limit = max(1, min(int(limit or 10), 50))
        target_sport = _normalize_sport_type(sport_type).lower() if (sport_type or "").strip() else ""

        if self.use_mock:
            items = [self._format_activity(a) for a in self._mock_activities]
            if target_sport:
                items = [a for a in items if a["sport_type"].lower() == target_sport]
            items.sort(key=lambda a: a["start_date"], reverse=True)
            return {"status": "ok", "source": "mock", "count": len(items[:safe_limit]), "activities": items[:safe_limit]}

        raw = self._api_request("GET", "/athlete/activities", params={"per_page": safe_limit})
        items = [self._format_activity(a) for a in (raw or []) if isinstance(a, dict)]
        if target_sport:
            items = [a for a in items if a["sport_type"].lower() == target_sport]
        return {"status": "ok", "source": "strava", "count": len(items), "activities": items}

    def get_activity_detail(self, activity_id: int) -> dict[str, Any]:
        """Get full details for a single Strava activity by ID."""
        aid = int(activity_id)
        if self.use_mock:
            for act in self._mock_activities:
                if int(act["id"]) == aid:
                    detail = self._format_activity(act)
                    detail["average_heartrate"] = act.get("average_heartrate")
                    return {"status": "ok", "source": "mock", "activity": detail}
            return {"status": "error", "message": f"No se encontró la actividad {aid}."}

        raw = self._api_request("GET", f"/activities/{aid}")
        detail = self._format_activity(raw)
        detail["average_heartrate"] = raw.get("average_heartrate")
        return {"status": "ok", "source": "strava", "activity": detail}

    def get_training_summary(self, days: int = 7) -> dict[str, Any]:
        """Compute aggregate training volume (sessions, duration, distance) for the last N days."""
        safe_days = max(1, min(int(days or 7), 365))
        cutoff = datetime.now(timezone.utc) - timedelta(days=safe_days)

        if self.use_mock:
            raw_list = list(self._mock_activities)
            source = "mock"
        else:
            raw_list = self._api_request(
                "GET",
                "/athlete/activities",
                params={"after": int(cutoff.timestamp()), "per_page": 100},
            )
            source = "strava"

        by_sport: dict[str, dict[str, Any]] = {}
        total_sessions = 0
        total_elapsed_sec = 0
        total_distance_m = 0.0

        for act in raw_list:
            if not isinstance(act, dict):
                continue
            start_raw = str(act.get("start_date") or act.get("start_date_local") or "")
            try:
                act_dt = _parse_iso_datetime(start_raw)
            except ValueError:
                continue
            if act_dt < cutoff:
                continue
            sport = str(act.get("sport_type") or act.get("type") or "Workout")
            elapsed = int(act.get("elapsed_time") or 0)
            dist = float(act.get("distance") or 0.0)
            total_sessions += 1
            total_elapsed_sec += elapsed
            total_distance_m += dist
            bucket = by_sport.setdefault(sport, {"sessions": 0, "elapsed_time_min": 0.0, "distance_km": 0.0})
            bucket["sessions"] += 1
            bucket["elapsed_time_min"] = round(bucket["elapsed_time_min"] + elapsed / 60.0, 1)
            bucket["distance_km"] = round(bucket["distance_km"] + dist / 1000.0, 2)

        return {
            "status": "ok",
            "source": source,
            "days": safe_days,
            "total_sessions": total_sessions,
            "total_elapsed_time_min": round(total_elapsed_sec / 60.0, 1),
            "total_distance_km": round(total_distance_m / 1000.0, 2),
            "by_sport": by_sport,
        }

    def create_activity(
        self,
        name: str,
        sport_type: str,
        start_date_iso: str,
        elapsed_time_sec: int,
        distance_m: float = 0.0,
        description: str = "",
        confirmed: bool = False,
    ) -> dict[str, Any]:
        """Record a manual workout in Strava (requires explicit confirmed=True)."""
        clean_name = (name or "").strip()
        if not clean_name:
            return {"status": "error", "message": "El nombre del entreno es obligatorio."}
        norm_sport = _normalize_sport_type(sport_type)
        try:
            dt = _parse_iso_datetime(start_date_iso)
        except ValueError as exc:
            return {"status": "error", "message": f"Fecha ISO inválida: {exc}"}
        elapsed = int(elapsed_time_sec or 0)
        if elapsed <= 0:
            return {"status": "error", "message": "elapsed_time_sec debe ser mayor que 0."}
        dist = float(distance_m or 0.0)
        if dist < 0:
            return {"status": "error", "message": "distance_m no puede ser negativo."}

        iso_utc = dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        proposed = {
            "name": clean_name,
            "sport_type": norm_sport,
            "start_date_iso": iso_utc,
            "elapsed_time_sec": elapsed,
            "elapsed_time_min": round(elapsed / 60.0, 1),
            "distance_m": round(dist, 1),
            "distance_km": round(dist / 1000.0, 2),
            "description": (description or "").strip(),
        }

        if confirmed is not True:
            return {
                "status": "confirmation_required",
                "message": (
                    "Confirmación obligatoria antes de guardar el entreno en Strava. "
                    "Muestra estos datos al usuario y vuelve a llamar con confirmed=true tras su aprobación."
                ),
                "proposed_activity": proposed,
            }

        if self.use_mock:
            next_id = max((int(a["id"]) for a in self._mock_activities), default=9000) + 1
            record = {
                "id": next_id,
                "name": clean_name,
                "sport_type": norm_sport,
                "start_date": iso_utc,
                "elapsed_time": elapsed,
                "moving_time": elapsed,
                "distance": dist,
                "total_elevation_gain": 0.0,
                "description": (description or "").strip(),
            }
            self._mock_activities.insert(0, record)
            return {
                "status": "created",
                "source": "mock",
                "activity": self._format_activity(record),
            }

        form_payload: dict[str, Any] = {
            "name": clean_name,
            "sport_type": norm_sport,
            "start_date_local": iso_utc,
            "elapsed_time": elapsed,
        }
        if dist > 0:
            form_payload["distance"] = dist
        if (description or "").strip():
            form_payload["description"] = description.strip()

        created = self._api_request("POST", "/activities", form_data=form_payload)
        return {
            "status": "created",
            "source": "strava",
            "activity": self._format_activity(created),
        }

    def build_tools(self) -> list[ToolSpec]:
        """Return ToolSpec definitions exposed to Matías (trainer specialist)."""
        return [
            ToolSpec(
                name="list_activities",
                description="Lista los entrenamientos recientes registrados en Strava (opcionalmente filtrados por deporte).",
                parameters={
                    "type": "object",
                    "properties": {
                        "limit": {"type": "integer", "description": "Máximo de actividades a devolver (por defecto 10)."},
                        "sport_type": {
                            "type": "string",
                            "description": "Filtro opcional de deporte (ej. Run, Ride, WeightTraining, Swim, Walk).",
                        },
                    },
                },
                func=self.list_activities,
            ),
            ToolSpec(
                name="get_activity_detail",
                description="Obtiene el detalle completo de un entrenamiento concreto de Strava por su ID.",
                parameters={
                    "type": "object",
                    "properties": {
                        "activity_id": {"type": "integer", "description": "ID numérico de la actividad en Strava."}
                    },
                    "required": ["activity_id"],
                },
                func=self.get_activity_detail,
            ),
            ToolSpec(
                name="get_training_summary",
                description="Calcula un resumen de volumen de entrenamiento (sesiones, minutos y kilómetros por deporte) en los últimos N días.",
                parameters={
                    "type": "object",
                    "properties": {
                        "days": {"type": "integer", "description": "Ventana en días (ej. 7 para última semana, 30 para último mes)."}
                    },
                },
                func=self.get_training_summary,
            ),
            ToolSpec(
                name="create_activity",
                description=(
                    "Registra un entrenamiento manual en Strava. Requiere confirmación explícita del usuario: "
                    "llama primero con confirmed=false para previsualizar y solo con confirmed=true tras su visto bueno."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "description": "Título del entreno (ej. 'Rodaje 10K' o 'Fuerza tren superior')."},
                        "sport_type": {
                            "type": "string",
                            "description": "Tipo de deporte: Run, Ride, WeightTraining, Swim, Walk, Hike, TrailRun, Workout, Yoga.",
                        },
                        "start_date_iso": {
                            "type": "string",
                            "description": "Fecha y hora ISO-8601 de inicio (ej. '2026-12-10T07:30:00Z').",
                        },
                        "elapsed_time_sec": {"type": "integer", "description": "Duración total en segundos (> 0)."},
                        "distance_m": {"type": "number", "description": "Distancia opcional en metros (0 si no aplica)."},
                        "description": {"type": "string", "description": "Notas o sensaciones opcionales del entreno."},
                        "confirmed": {
                            "type": "boolean",
                            "description": "Debe ser true solo después de que el usuario confirme los datos del entreno.",
                        },
                    },
                    "required": ["name", "sport_type", "start_date_iso", "elapsed_time_sec"],
                },
                func=self.create_activity,
            ),
        ]
