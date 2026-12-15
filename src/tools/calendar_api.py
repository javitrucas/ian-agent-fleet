"""Google Calendar tools with multi-calendar support, mock mode, overlap check, and explicit confirmation."""

from __future__ import annotations

import contextvars
import json
import re
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from src.core.database import Database
from src.core.interfaces import ToolSpec
from src.tools.google_auth import load_google_credentials
from src.core.user_location import DynamicTimezone

CALENDAR_SCOPES = ("https://www.googleapis.com/auth/calendar",)
_DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# Bound per-turn so tools can store pending confirmations for the active session
current_session_var: contextvars.ContextVar[str] = contextvars.ContextVar("calendar_session_id", default="default")


def _get_tz(tz_name: str):
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        return timezone.utc


def _is_date_only(dt_str: str) -> bool:
    return bool(_DATE_ONLY_RE.match(dt_str.strip()))


def _parse_iso(dt_str: str, tz_name: str) -> datetime:
    cleaned = dt_str.strip()
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    dt = datetime.fromisoformat(cleaned)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_get_tz(tz_name))
    return dt


def _build_google_time(dt_str: str, tz_name: str, *, is_patch: bool = False) -> dict[str, Any]:
    """Build Google Calendar start/end dict preserving all-day vs dateTime events."""
    cleaned = dt_str.strip()
    if _is_date_only(cleaned):
        payload: dict[str, Any] = {"date": cleaned}
        if is_patch:
            payload["dateTime"] = None
        return payload
    payload = {"dateTime": _parse_iso(cleaned, tz_name).isoformat(), "timeZone": tz_name}
    if is_patch:
        payload["date"] = None
    return payload


# ---------------------------------------------------------------------------
# Notificaciones (avisos) de los eventos
# ---------------------------------------------------------------------------
_REMINDER_METHODS = {"popup", "email"}
_METHOD_ALIASES = {
    "popup": "popup", "notificacion": "popup", "notificación": "popup", "push": "popup", "movil": "popup",
    "móvil": "popup", "aviso": "popup", "alerta": "popup", "email": "email", "correo": "email", "mail": "email",
}
# Recordatorios de Javi (🔔): un aviso en el móvil a la hora exacta, nunca un correo.
REMINDER_DEFAULT_AVISOS: list[dict[str, Any]] = [{"method": "popup", "minutes": 0}]


def _normalize_avisos(
    avisos: Any = None,
    solo_notificacion: bool | None = None,
) -> list[dict[str, Any]] | None:
    """Normalize the model's `avisos` into Google `reminders.overrides`.

    Returns ``None`` when nothing was requested (keep the calendar's default), ``[]`` for
    "sin avisos", or a list of ``{"method": "popup"|"email", "minutes": int}``.
    Accepts a list of dicts, a list of ints (minutes, popup), a single int, or a JSON string.
    Raises ValueError with a Spanish message on invalid input.
    """
    if isinstance(avisos, str):
        text = avisos.strip()
        if not text:
            avisos = None
        else:
            try:
                avisos = json.loads(text)
            except json.JSONDecodeError as exc:
                raise ValueError("`avisos` debe ser una lista como [{\"method\": \"popup\", \"minutes\": 10}].") from exc
    if isinstance(avisos, (int, float)) and not isinstance(avisos, bool):
        avisos = [{"method": "popup", "minutes": int(avisos)}]
    if isinstance(avisos, dict):
        avisos = [avisos]

    if avisos is None:
        if solo_notificacion:
            return [{"method": "popup", "minutes": 0}]
        return None
    if not isinstance(avisos, list):
        raise ValueError("`avisos` debe ser una lista de {method: popup|email, minutes}.")

    out: list[dict[str, Any]] = []
    for item in avisos:
        if isinstance(item, (int, float)) and not isinstance(item, bool):
            method, minutes = "popup", int(item)
        elif isinstance(item, dict):
            raw_method = str(item.get("method") or item.get("metodo") or item.get("tipo") or "popup").strip().lower()
            method = _METHOD_ALIASES.get(raw_method, raw_method)
            try:
                minutes = int(item.get("minutes", item.get("minutos", 0)) or 0)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"Minutos de aviso no válidos: {item!r}") from exc
        else:
            raise ValueError(f"Aviso no válido: {item!r}")
        if method not in _REMINDER_METHODS:
            raise ValueError(f"Método de aviso '{method}' no válido: usa 'popup' (notificación) o 'email'.")
        if solo_notificacion and method == "email":
            continue
        # Google Calendar admite 0..40320 minutos (4 semanas) y como mucho 5 avisos.
        out.append({"method": method, "minutes": max(0, min(40320, minutes))})
    if len(out) > 5:
        raise ValueError("Google Calendar admite como máximo 5 avisos por evento.")
    return out


def _google_reminders(overrides: list[dict[str, Any]] | None) -> dict[str, Any] | None:
    if overrides is None:
        return None
    return {"useDefault": False, "overrides": [dict(o) for o in overrides]}


def _describe_avisos(overrides: list[dict[str, Any]] | None) -> str:
    if overrides is None:
        return "avisos por defecto del calendario"
    if not overrides:
        return "sin avisos"
    parts = []
    for o in overrides:
        kind = "notificación" if o["method"] == "popup" else "correo"
        parts.append(f"{kind} {'a la hora' if not o['minutes'] else str(o['minutes']) + ' min antes'}")
    return ", ".join(parts)


_WEEKDAYS_ES = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")


def _overlaps(a_start: datetime, a_end: datetime, b_start: datetime, b_end: datetime) -> bool:
    return a_start < b_end and b_start < a_end


# Calendarios reales de Javi, fijados en código a propósito (decisión del usuario, 14/12/2026):
# - Recordatorios (🔔) → su calendario PERSONAL.
# - Todo lo demás (planes, entrenos, viajes…) → "Nuestro Calendario", el que comparte con María.
# Antes se elegía "el primero de la lista" y los recordatorios acababan en el compartido.
PERSONAL_CALENDAR_ID = "javitrucas@gmail.com"
PERSONAL_CALENDAR_NAME = "Personal"
SHARED_CALENDAR_ID = "8d68680eae0507ba053c423c32465279a6aa7544d314425903a5968e15b9a785@group.calendar.google.com"
SHARED_CALENDAR_NAME = "Nuestro Calendario"
REMINDER_PREFIX = "🔔"

_PERSONAL_ALIASES = ("personal", "mío", "mio", "mi calendario", "principal", "javi", "javitrucas", "privado")
_SHARED_ALIASES = ("nuestr", "compart", "maria", "maría", "meri", "pareja", "común", "comun")


def _hardcoded_calendars(extra_raw: str) -> list[dict[str, str]]:
    calendars = [
        {"name": SHARED_CALENDAR_NAME, "id": SHARED_CALENDAR_ID},
        {"name": PERSONAL_CALENDAR_NAME, "id": PERSONAL_CALENDAR_ID},
    ]
    seen = {SHARED_CALENDAR_ID, PERSONAL_CALENDAR_ID}
    for cal in _parse_calendars("", extra_raw)[1:]:
        if cal["id"] not in seen:
            calendars.append(cal)
            seen.add(cal["id"])
    return calendars


def _parse_calendars(primary_id: str, extra_raw: str) -> list[dict[str, str]]:
    calendars: list[dict[str, str]] = [{"name": "Principal", "id": primary_id}]
    seen = {primary_id}
    for entry in (extra_raw or "").split(","):
        item = entry.strip()
        if not item:
            continue
        if "=" in item:
            name, cal_id = item.split("=", 1)
            name = name.strip() or cal_id.strip()
            cal_id = cal_id.strip()
        else:
            cal_id = item
            name = item
        if cal_id and cal_id not in seen:
            calendars.append({"name": name, "id": cal_id})
            seen.add(cal_id)
    return calendars


class CalendarService:
    """Google Calendar API v3 (single or multi-calendar) + realistic simulator (`USE_MOCK_GOOGLE=true`)."""

    # Follows Javi's current location (Cork, Granada…); the constructor value is only the fallback.
    timezone_name = DynamicTimezone()

    def __init__(
        self,
        *,
        use_mock: bool,
        db: Database,
        data_dir: Path,
        credentials_path: Path,
        token_path: Path,
        calendar_id: str = "primary",
        extra_calendars: str = "",
        timezone_name: str = "Europe/Madrid",
    ) -> None:
        self.use_mock = use_mock
        self.db = db
        self.mock_file = Path(data_dir) / "mock_calendar.json"
        self.credentials_path = credentials_path
        self.token_path = token_path
        if use_mock:
            self.calendar_id = calendar_id
            self.calendars = _parse_calendars(calendar_id, extra_calendars)
        else:
            # Real Google account: fixed calendars, whatever GOOGLE_CALENDAR_ID says.
            self.calendars = _hardcoded_calendars(extra_calendars)
            self.calendar_id = SHARED_CALENDAR_ID
        self.timezone_name = timezone_name
        self._service: Any = None
        self._thread_local = threading.local()
        self._cache_lock = threading.Lock()
        self._list_cache: dict[tuple[str, str, int, str], tuple[float, dict[str, Any]]] = {}
        self._cache_ttl_sec: float = 15.0

        if self.use_mock:
            self._ensure_mock_seed()

    def _invalidate_cache(self) -> None:
        with self._cache_lock:
            self._list_cache.clear()

    def reset_api_client(self) -> None:
        """Drop cached Google clients (stale keep-alive sockets → Broken pipe / SSL EOF)."""
        self._service = None
        self._thread_local = threading.local()

    def personal_calendar(self) -> dict[str, str]:
        """Javi's personal calendar: where reminders live."""
        for cal in self.calendars:
            if cal["id"] == PERSONAL_CALENDAR_ID:
                return cal
        for cal in self.calendars:
            if any(a in cal["name"].lower() for a in ("personal", "principal")):
                return cal
        return self.calendars[0]

    def shared_calendar(self) -> dict[str, str]:
        """"Nuestro Calendario" (shared with María): default for every non-reminder event."""
        for cal in self.calendars:
            if cal["id"] == SHARED_CALENDAR_ID:
                return cal
        for cal in self.calendars:
            if any(a in cal["name"].lower() for a in ("nuestr", "compart")):
                return cal
        return self.calendars[0]

    def default_calendar_for(self, title: str) -> dict[str, str]:
        return self.personal_calendar() if (title or "").strip().startswith(REMINDER_PREFIX) else self.shared_calendar()

    def _get_api_service(self) -> Any:
        if self._service is not None:
            return self._service
        svc = getattr(self._thread_local, "service", None)
        if svc is None:
            creds = load_google_credentials(self.credentials_path, self.token_path, CALENDAR_SCOPES)
            svc = build("calendar", "v3", credentials=creds, cache_discovery=False)
            self._thread_local.service = svc
        return svc

    def _resolve_target_calendar(self, calendar_name_or_id: str = "") -> dict[str, str]:
        q = calendar_name_or_id.strip().lower()
        if not q:
            return self.shared_calendar()
        for cal in self.calendars:
            if q == cal["id"].lower() or q == cal["name"].lower():
                return cal
        if any(a in q for a in _SHARED_ALIASES):
            return self.shared_calendar()
        if any(a in q for a in _PERSONAL_ALIASES):
            return self.personal_calendar()
        for cal in self.calendars:
            if q in cal["name"].lower():
                return cal
        return self.shared_calendar()

    def _ensure_mock_seed(self) -> None:
        self.mock_file.parent.mkdir(parents=True, exist_ok=True)
        if self.mock_file.exists():
            return
        tz = _get_tz(self.timezone_name)
        now = datetime.now(tz).replace(minute=0, second=0, microsecond=0)
        today = now.replace(hour=9)
        tomorrow = today + timedelta(days=1)
        day_after = today + timedelta(days=2)

        seed_events = [
            {
                "id": "evt_demo_001",
                "title": "Daily arquitectura flota de agentes",
                "start": today.replace(hour=10, minute=0).isoformat(),
                "end": today.replace(hour=10, minute=30).isoformat(),
                "description": "Revisión de avances de la iteración 1.",
                "location": "Videollamada",
                "calendar_name": "Principal",
                "calendar_id": self.calendar_id,
            },
            {
                "id": "evt_demo_002",
                "title": "Comida con Marta",
                "start": today.replace(hour=14, minute=0).isoformat(),
                "end": today.replace(hour=15, minute=15).isoformat(),
                "description": "Restaurante La Plaza.",
                "location": "Centro",
                "calendar_name": "Principal",
                "calendar_id": self.calendar_id,
            },
            {
                "id": "evt_demo_003",
                "title": "Entrenamiento fuerza",
                "start": tomorrow.replace(hour=18, minute=30).isoformat(),
                "end": tomorrow.replace(hour=19, minute=45).isoformat(),
                "description": "Rutina torso-pierna.",
                "location": "Gimnasio",
                "calendar_name": "Principal",
                "calendar_id": self.calendar_id,
            },
            {
                "id": "evt_demo_004",
                "title": "Revisión mensual de finanzas personales",
                "start": day_after.replace(hour=11, minute=0).isoformat(),
                "end": day_after.replace(hour=12, minute=0).isoformat(),
                "description": "Revisar hoja de gastos y objetivos de ahorro.",
                "location": "Casa",
                "calendar_name": "Principal",
                "calendar_id": self.calendar_id,
            },
        ]
        self.mock_file.write_text(json.dumps(seed_events, ensure_ascii=False, indent=2), encoding="utf-8")

    def _load_mock_events(self) -> list[dict[str, Any]]:
        self._ensure_mock_seed()
        return json.loads(self.mock_file.read_text(encoding="utf-8"))

    def _save_mock_events(self, events: list[dict[str, Any]]) -> None:
        self.mock_file.write_text(json.dumps(events, ensure_ascii=False, indent=2), encoding="utf-8")

    def _when_label(self, start: str) -> str:
        """Human weekday label in the user's CURRENT time zone (models mis-derive weekdays)."""
        try:
            if _is_date_only(start):
                d = datetime.fromisoformat(start).date()
                return f"{_WEEKDAYS_ES[d.weekday()]} {d.day:02d}/{d.month:02d} (todo el día)"
            dt = _parse_iso(start, self.timezone_name).astimezone(_get_tz(self.timezone_name))
            return f"{_WEEKDAYS_ES[dt.weekday()]} {dt.day:02d}/{dt.month:02d} {dt.strftime('%H:%M')}"
        except Exception:  # noqa: BLE001
            return ""

    def _normalize_google_event(self, item: dict[str, Any], cal: dict[str, str]) -> dict[str, Any]:
        start = item.get("start", {}).get("dateTime") or item.get("start", {}).get("date", "")
        end = item.get("end", {}).get("dateTime") or item.get("end", {}).get("date", "")
        return {
            "id": item.get("id", ""),
            "title": item.get("summary", "(Sin título)"),
            "start": start,
            "end": end,
            "when": self._when_label(start),
            "description": item.get("description", ""),
            "location": item.get("location", ""),
            "calendar_name": cal["name"],
            "calendar_id": cal["id"],
            **self._avisos_field(item),
        }

    @staticmethod
    def _avisos_field(item: dict[str, Any]) -> dict[str, Any]:
        rem = item.get("reminders")
        if not isinstance(rem, dict):
            return {}
        if rem.get("useDefault"):
            return {"avisos": "por_defecto"}
        return {"avisos": [dict(o) for o in rem.get("overrides") or []]}

    def list_events(
        self,
        start_iso: str = "",
        end_iso: str = "",
        max_results: int = 20,
        calendar_id: str = "",
    ) -> dict[str, Any]:
        """List calendar events across all configured calendars (or a specific calendar_id)."""
        tz = _get_tz(self.timezone_name)
        now = datetime.now(tz)
        window_start = (
            _parse_iso(start_iso, self.timezone_name)
            if start_iso.strip()
            else now.replace(hour=0, minute=0, second=0, microsecond=0)
        )
        window_end = _parse_iso(end_iso, self.timezone_name) if end_iso.strip() else now + timedelta(days=7)

        if self.use_mock:
            events = self._load_mock_events()
            filtered = []
            for ev in events:
                if calendar_id.strip() and ev.get("calendar_id") != calendar_id.strip():
                    continue
                ev_start = _parse_iso(ev["start"], self.timezone_name)
                ev_end = _parse_iso(ev["end"], self.timezone_name)
                if _overlaps(ev_start, ev_end, window_start, window_end):
                    filtered.append({**ev, "when": self._when_label(ev["start"])})
            filtered.sort(key=lambda e: e["start"])
            return {
                "mode": "mock",
                "timezone": self.timezone_name,
                "calendars": self.calendars,
                "count": len(filtered[:max_results]),
                "events": filtered[:max_results],
            }

        cache_key = (
            window_start.isoformat(),
            window_end.isoformat(),
            int(max_results),
            calendar_id.strip(),
        )
        now_mono = time.monotonic()
        with self._cache_lock:
            cached = self._list_cache.get(cache_key)
            if cached is not None and (now_mono - cached[0]) < self._cache_ttl_sec:
                return dict(cached[1])

        merged: list[dict[str, Any]] = []
        warnings: list[str] = []
        target_cals = (
            [c for c in self.calendars if calendar_id.strip() in {c["id"], c["name"]}]
            if calendar_id.strip()
            else self.calendars
        ) or self.calendars

        def _fetch_cal(cal: dict[str, str]) -> tuple[list[dict[str, Any]], str | None]:
            try:
                service = self._get_api_service()
                resp = (
                    service.events()
                    .list(
                        calendarId=cal["id"],
                        timeMin=window_start.isoformat(),
                        timeMax=window_end.isoformat(),
                        maxResults=max_results,
                        singleEvents=True,
                        orderBy="startTime",
                    )
                    .execute()
                )
                return [self._normalize_google_event(i, cal) for i in resp.get("items", [])], None
            except HttpError as exc:
                if exc.resp.status in {403, 404}:
                    return [], (
                        f"Sin acceso a '{cal['name']}' ({cal['id']}): HTTP {exc.resp.status}. "
                        "Comparte el calendario con el client_email de la Service Account."
                    )
                raise

        if len(target_cals) > 1:
            with ThreadPoolExecutor(max_workers=min(4, len(target_cals))) as pool:
                cal_results = list(pool.map(_fetch_cal, target_cals))
        else:
            cal_results = [_fetch_cal(target_cals[0])]

        for evs, warn in cal_results:
            merged.extend(evs)
            if warn:
                warnings.append(warn)

        merged.sort(key=lambda e: e["start"])
        result: dict[str, Any] = {
            "mode": "google_calendar",
            "timezone": self.timezone_name,
            "calendars": self.calendars,
            "count": len(merged[:max_results]),
            "events": merged[:max_results],
        }
        if warnings:
            result["warnings"] = warnings
        with self._cache_lock:
            self._list_cache[cache_key] = (time.monotonic(), dict(result))
        return result

    def check_availability(self, start_iso: str, end_iso: str, ignore_event_id: str = "") -> dict[str, Any]:
        """Check whether `[start_iso, end_iso]` has any overlapping events across all calendars."""
        req_start = _parse_iso(start_iso, self.timezone_name)
        req_end = _parse_iso(end_iso, self.timezone_name)
        if req_end <= req_start:
            return {"available": False, "error": "La hora de fin debe ser posterior a la hora de inicio.", "conflicts": []}

        listed = self.list_events(
            start_iso=(req_start - timedelta(days=1)).isoformat(),
            end_iso=(req_end + timedelta(days=1)).isoformat(),
            max_results=100,
        )
        conflicts = []
        timed_conflicts = []
        multiday_conflicts = []
        for ev in listed["events"]:
            if ignore_event_id and ev["id"] == ignore_event_id:
                continue
            ev_start = _parse_iso(ev["start"], self.timezone_name)
            ev_end = _parse_iso(ev["end"], self.timezone_name)
            if _overlaps(req_start, req_end, ev_start, ev_end):
                conflicts.append(ev)
                if _is_date_only(ev["start"]) or (ev_end - ev_start) >= timedelta(hours=24):
                    multiday_conflicts.append(ev)
                else:
                    timed_conflicts.append(ev)

        return {
            "available": len(conflicts) == 0,
            "requested_start": req_start.isoformat(),
            "requested_end": req_end.isoformat(),
            "conflicts": conflicts,
            "timed_conflicts": timed_conflicts,
            "multiday_or_allday_conflicts": multiday_conflicts,
        }

    def find_free_slots(
        self,
        date_from: str = "",
        date_to: str = "",
        duration_minutes: int = 60,
        start_hour: int = 9,
        end_hour: int = 21,
        ignore_allday: bool = False,
    ) -> dict[str, Any]:
        """Find available free time blocks >= duration_minutes across all calendars for each day in range."""
        tz = _get_tz(self.timezone_name)
        now_local = datetime.now(tz)
        try:
            d_start = (
                _parse_iso(date_from, self.timezone_name).date()
                if date_from.strip()
                else now_local.date()
            )
            d_end = (
                _parse_iso(date_to, self.timezone_name).date()
                if date_to.strip()
                else d_start
            )
        except Exception as exc:
            return {"status": "error", "message": f"Formato de fecha inválido: {exc}", "slots": []}

        if d_end < d_start:
            d_end = d_start
        # Cap scan at 14 days so tool calls stay fast and readable
        if (d_end - d_start).days > 14:
            d_end = d_start + timedelta(days=14)

        dur_min = max(15, int(duration_minutes or 60))
        h_start = max(0, min(23, int(start_hour)))
        h_end = max(h_start + 1, min(24, int(end_hour)))

        win_start = datetime(d_start.year, d_start.month, d_start.day, 0, 0, tzinfo=tz)
        win_end = datetime(d_end.year, d_end.month, d_end.day, 23, 59, 59, tzinfo=tz)
        listed = self.list_events(start_iso=win_start.isoformat(), end_iso=win_end.isoformat(), max_results=200)

        busy_raw: list[tuple[datetime, datetime]] = []
        for ev in listed.get("events", []):
            ev_s = _parse_iso(ev["start"], self.timezone_name).astimezone(tz)
            ev_e = _parse_iso(ev["end"], self.timezone_name).astimezone(tz)
            if ignore_allday and (_is_date_only(ev["start"]) or (ev_e - ev_s) >= timedelta(hours=24)):
                continue
            busy_raw.append((ev_s, ev_e))

        slots: list[dict[str, Any]] = []
        cur_day = d_start
        while cur_day <= d_end:
            day_open = datetime(cur_day.year, cur_day.month, cur_day.day, h_start, 0, tzinfo=tz)
            if cur_day == now_local.date() and now_local > day_open:
                # Round up to next quarter hour for today
                q_min = ((now_local.minute // 15) + 1) * 15
                day_open = now_local.replace(minute=0, second=0, microsecond=0) + timedelta(minutes=q_min)
            if h_end == 24:
                day_close = datetime(cur_day.year, cur_day.month, cur_day.day, 0, 0, tzinfo=tz) + timedelta(days=1)
            else:
                day_close = datetime(cur_day.year, cur_day.month, cur_day.day, h_end, 0, tzinfo=tz)

            if day_open < day_close:
                intervals = sorted(
                    (
                        (max(day_open, s), min(day_close, e))
                        for s, e in busy_raw
                        if _overlaps(day_open, day_close, s, e)
                    ),
                    key=lambda x: x[0],
                )
                merged_busy: list[tuple[datetime, datetime]] = []
                for s, e in intervals:
                    if not merged_busy or s > merged_busy[-1][1]:
                        merged_busy.append((s, e))
                    else:
                        merged_busy[-1] = (merged_busy[-1][0], max(merged_busy[-1][1], e))

                cursor = day_open
                for bs, be in merged_busy:
                    gap_min = int((bs - cursor).total_seconds() // 60)
                    if gap_min >= dur_min:
                        slots.append(
                            {
                                "date": cur_day.isoformat(),
                                "start": cursor.isoformat(),
                                "end": bs.isoformat(),
                                "duration_minutes": gap_min,
                                "label": f"{cursor.strftime('%H:%M')} - {bs.strftime('%H:%M')}",
                            }
                        )
                    cursor = max(cursor, be)
                tail_min = int((day_close - cursor).total_seconds() // 60)
                if tail_min >= dur_min:
                    slots.append(
                        {
                            "date": cur_day.isoformat(),
                            "start": cursor.isoformat(),
                            "end": day_close.isoformat(),
                            "duration_minutes": tail_min,
                            "label": f"{cursor.strftime('%H:%M')} - {day_close.strftime('%H:%M')}",
                        }
                    )
            cur_day += timedelta(days=1)

        return {
            "status": "ok",
            "date_from": d_start.isoformat(),
            "date_to": d_end.isoformat(),
            "min_duration_minutes": dur_min,
            "ignore_allday": ignore_allday,
            "count": len(slots),
            "slots": slots,
        }

    def quick_reschedule(
        self,
        event_query: str,
        new_start_iso: str,
        new_end_iso: str = "",
        target_calendar: str = "",
        confirmed: bool = False,
        allow_overlap: bool = False,
    ) -> dict[str, Any]:
        """Find an event by title fragment and delegate to update_event (preserving duration & confirmation guard)."""
        query = (event_query or "").strip().lower()
        if not query:
            return {"status": "error", "message": "Indica parte del título del evento a reprogramar."}

        tz = _get_tz(self.timezone_name)
        now_local = datetime.now(tz)
        listed = self.list_events(
            start_iso=(now_local - timedelta(days=7)).isoformat(),
            end_iso=(now_local + timedelta(days=60)).isoformat(),
            max_results=200,
        )
        matches = [ev for ev in listed.get("events", []) if query in ev.get("title", "").lower()]
        if not matches:
            return {
                "status": "not_found",
                "query": event_query,
                "message": f"No encontré ningún evento próximo cuyo título incluya '{event_query}'.",
            }
        if len(matches) > 1:
            exact = [ev for ev in matches if ev.get("title", "").strip().lower() == query]
            if len(exact) == 1:
                matches = exact
            else:
                return {
                    "status": "ambiguous",
                    "query": event_query,
                    "matches": [
                        {
                            "id": ev["id"],
                            "title": ev["title"],
                            "start": ev["start"],
                            "end": ev["end"],
                            "calendar_name": ev.get("calendar_name", ""),
                        }
                        for ev in matches[:6]
                    ],
                    "message": "Hay varios eventos que coinciden. Indica cuál exacto o su ID.",
                }

        ev = matches[0]
        resolved_end = new_end_iso.strip()
        if not resolved_end:
            old_s = _parse_iso(ev["start"], self.timezone_name)
            old_e = _parse_iso(ev["end"], self.timezone_name)
            orig_delta = old_e - old_s if old_e > old_s else timedelta(hours=1)
            if _is_date_only(new_start_iso):
                resolved_end = new_start_iso.strip()
            else:
                new_s_dt = _parse_iso(new_start_iso, self.timezone_name)
                resolved_end = (new_s_dt + orig_delta).isoformat()

        return self.update_event(
            event_id=ev["id"],
            start_iso=new_start_iso,
            end_iso=resolved_end,
            calendar_id=ev.get("calendar_id", ""),
            target_calendar=target_calendar,
            confirmed=confirmed,
            allow_overlap=allow_overlap,
        )

    def create_event(
        self,
        title: str,
        start_iso: str,
        end_iso: str,
        description: str = "",
        location: str = "",
        calendar_name: str = "",
        allow_overlap: bool = False,
        avisos: list[dict[str, Any]] | None = None,
        solo_notificacion: bool | None = None,
        reminders: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Create a new calendar event after checking overlaps (unless `allow_overlap=True`).

        `avisos` (alias `reminders`): list of ``{"method": "popup"|"email", "minutes": int}``;
        ``[]`` = sin avisos; omitted = calendar default, except reminders (🔔) which get a
        single popup at the exact time (never an e-mail). `solo_notificacion=True` drops e-mails.
        """
        req_start = _parse_iso(start_iso, self.timezone_name)
        req_end = _parse_iso(end_iso, self.timezone_name)
        if req_end <= req_start:
            return {"status": "error", "message": "La hora de fin debe ser posterior a la hora de inicio."}
        try:
            overrides = _normalize_avisos(avisos if avisos is not None else reminders, solo_notificacion)
        except ValueError as exc:
            return {"status": "error", "message": str(exc)}
        if overrides is None and (title or "").strip().startswith(REMINDER_PREFIX):
            overrides = [dict(o) for o in REMINDER_DEFAULT_AVISOS]

        if not allow_overlap:
            availability = self.check_availability(start_iso, end_iso)
            if availability.get("error"):
                return {"status": "error", "message": availability["error"]}
            if not availability["available"]:
                return {
                    "status": "conflict_detected",
                    "message": (
                        "Hay solapamientos en esa franja horaria. Pregunta al usuario si quiere crearlo igual "
                        "o si ya confirmó ignorar el solapamiento vuelve a llamar con allow_overlap=true."
                    ),
                    "conflicts": availability["conflicts"],
                }

        target_cal = (
            self._resolve_target_calendar(calendar_name) if calendar_name.strip() else self.default_calendar_for(title)
        )

        if self.use_mock:
            events = self._load_mock_events()
            new_event = {
                "id": f"evt_{uuid.uuid4().hex[:8]}",
                "title": title.strip(),
                "start": start_iso.strip() if _is_date_only(start_iso) else req_start.isoformat(),
                "end": end_iso.strip() if _is_date_only(end_iso) else req_end.isoformat(),
                "description": description.strip(),
                "location": location.strip(),
                "calendar_name": target_cal["name"],
                "calendar_id": target_cal["id"],
            }
            if overrides is not None:
                new_event["avisos"] = overrides
            events.append(new_event)
            self._save_mock_events(events)
            return {"status": "created", "mode": "mock", "event": new_event}

        service = self._get_api_service()
        body = {
            "summary": title.strip(),
            "description": description.strip(),
            "location": location.strip(),
            "start": _build_google_time(start_iso, self.timezone_name, is_patch=False),
            "end": _build_google_time(end_iso, self.timezone_name, is_patch=False),
        }
        if overrides is not None:
            body["reminders"] = _google_reminders(overrides)
        created = service.events().insert(calendarId=target_cal["id"], body=body).execute()
        self._invalidate_cache()
        return {
            "status": "created",
            "mode": "google_calendar",
            "event": self._normalize_google_event(created, target_cal),
        }

    def _get_event_by_id(self, event_id: str, calendar_id: str = "") -> tuple[dict[str, Any] | None, dict[str, str] | None]:
        if self.use_mock:
            for ev in self._load_mock_events():
                if ev["id"] == event_id:
                    return ev, {"name": ev.get("calendar_name", "Principal"), "id": ev.get("calendar_id", self.calendar_id)}
            return None, None

        service = self._get_api_service()
        candidates = [c for c in self.calendars if not calendar_id or c["id"] == calendar_id]
        for cal in candidates:
            try:
                item = service.events().get(calendarId=cal["id"], eventId=event_id).execute()
                return self._normalize_google_event(item, cal), cal
            except HttpError as exc:
                # The event lives in another calendar (or doesn't exist): keep looking.
                # Auth/quota/server errors must surface instead of looking like "not found".
                if getattr(exc.resp, "status", None) in (404, 410):
                    continue
                raise
        return None, None

    def update_event(
        self,
        event_id: str,
        title: str = "",
        start_iso: str = "",
        end_iso: str = "",
        description: str = "",
        location: str = "",
        calendar_id: str = "",
        target_calendar: str = "",
        confirmed: bool = False,
        allow_overlap: bool = False,
        avisos: list[dict[str, Any]] | None = None,
        solo_notificacion: bool | None = None,
        reminders: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Update an existing event (including moving across calendars). Requires explicit confirmation first.

        `avisos` / `reminders` / `solo_notificacion` change the event's notifications
        (``[]`` = sin avisos). Omitted = keep the current ones.
        """
        try:
            overrides = _normalize_avisos(avisos if avisos is not None else reminders, solo_notificacion)
        except ValueError as exc:
            return {"status": "error", "message": str(exc)}
        existing, cal = self._get_event_by_id(event_id, calendar_id=calendar_id)
        if not existing or not cal:
            return {"status": "not_found", "event_id": event_id}

        dest_cal = self._resolve_target_calendar(target_calendar) if target_calendar.strip() else cal

        proposed = {
            "event_id": event_id,
            "calendar_id": cal["id"],
            "target_calendar": dest_cal["id"] if dest_cal["id"] != cal["id"] else "",
            "title": title.strip() or existing["title"],
            "start_iso": start_iso.strip() or existing["start"],
            "end_iso": end_iso.strip() or existing["end"],
            "description": description.strip() if description else existing.get("description", ""),
            "location": location.strip() if location else existing.get("location", ""),
            "allow_overlap": allow_overlap,
        }
        if overrides is not None:
            # Stored already normalized so the approved confirmation replays exactly this.
            proposed["avisos"] = overrides

        if not confirmed:
            session_id = current_session_var.get()
            move_note = f", mover a '{dest_cal['name']}'" if dest_cal["id"] != cal["id"] else ""
            avisos_note = f", avisos: {_describe_avisos(overrides)}" if overrides is not None else ""
            summary = (
                f"Modificar evento '{existing['title']}' ({cal['name']} / {existing['id']}): "
                f"nuevo título='{proposed['title']}', "
                f"{proposed['start_iso']} -> {proposed['end_iso']}{move_note}{avisos_note}"
            )
            conf_id = self.db.create_pending_confirmation(
                session_id=session_id,
                action_type="update_event",
                payload=proposed,
                summary_text=summary,
            )
            return {
                "status": "confirmation_required",
                "confirmation_id": conf_id,
                "existing_event": existing,
                "proposed_changes": proposed,
                "message": (
                    "Se requiere confirmación explícita del usuario en Telegram antes de modificar este evento. "
                    "Muestra los detalles y pide confirmación."
                ),
            }

        time_changed = (
            proposed["start_iso"] != existing["start"] or proposed["end_iso"] != existing["end"]
        )
        if not allow_overlap and time_changed:
            availability = self.check_availability(
                proposed["start_iso"], proposed["end_iso"], ignore_event_id=event_id
            )
            if availability.get("error"):
                return {"status": "error", "message": availability["error"]}
            if not availability["available"]:
                return {
                    "status": "conflict_detected",
                    "message": (
                        "El nuevo horario solapa con otro evento existente. "
                        "Si el usuario quiere moverlo igual, llama con allow_overlap=true."
                    ),
                    "conflicts": availability["conflicts"],
                }

        if self.use_mock:
            events = self._load_mock_events()
            updated_ev = None
            for ev in events:
                if ev["id"] == event_id:
                    ev["title"] = proposed["title"]
                    ev["start"] = (
                        proposed["start_iso"]
                        if _is_date_only(proposed["start_iso"])
                        else _parse_iso(proposed["start_iso"], self.timezone_name).isoformat()
                    )
                    ev["end"] = (
                        proposed["end_iso"]
                        if _is_date_only(proposed["end_iso"])
                        else _parse_iso(proposed["end_iso"], self.timezone_name).isoformat()
                    )
                    ev["description"] = proposed["description"]
                    ev["location"] = proposed["location"]
                    ev["calendar_id"] = dest_cal["id"]
                    ev["calendar_name"] = dest_cal["name"]
                    if overrides is not None:
                        ev["avisos"] = overrides
                    updated_ev = ev
                    break
            self._save_mock_events(events)
            return {"status": "updated", "mode": "mock", "event": updated_ev}

        service = self._get_api_service()
        active_cal = cal
        if dest_cal["id"] != cal["id"]:
            moved = (
                service.events()
                .move(calendarId=cal["id"], eventId=event_id, destination=dest_cal["id"])
                .execute()
            )
            event_id = moved.get("id", event_id)
            active_cal = dest_cal

        body = {
            "summary": proposed["title"],
            "description": proposed["description"],
            "location": proposed["location"],
            "start": _build_google_time(proposed["start_iso"], self.timezone_name, is_patch=True),
            "end": _build_google_time(proposed["end_iso"], self.timezone_name, is_patch=True),
        }
        if overrides is not None:
            body["reminders"] = _google_reminders(overrides)
        updated = service.events().patch(calendarId=active_cal["id"], eventId=event_id, body=body).execute()
        self._invalidate_cache()
        return {
            "status": "updated",
            "mode": "google_calendar",
            "event": self._normalize_google_event(updated, active_cal),
        }

    def delete_event(self, event_id: str, calendar_id: str = "", confirmed: bool = False) -> dict[str, Any]:
        """Delete an existing event. Requires explicit user confirmation first."""
        existing, cal = self._get_event_by_id(event_id, calendar_id=calendar_id)
        if not existing or not cal:
            return {"status": "not_found", "event_id": event_id}

        if not confirmed:
            session_id = current_session_var.get()
            summary = (
                f"Eliminar evento '{existing['title']}' ({cal['name']}, "
                f"{existing['start']} - {existing['end']}, ID: {event_id})"
            )
            conf_id = self.db.create_pending_confirmation(
                session_id=session_id,
                action_type="delete_event",
                payload={"event_id": event_id, "calendar_id": cal["id"]},
                summary_text=summary,
            )
            return {
                "status": "confirmation_required",
                "confirmation_id": conf_id,
                "existing_event": existing,
                "message": (
                    "Se requiere confirmación explícita del usuario en Telegram antes de eliminar este evento. "
                    "Muestra los detalles y pide confirmación."
                ),
            }

        if self.use_mock:
            events = self._load_mock_events()
            remaining = [ev for ev in events if ev["id"] != event_id]
            self._save_mock_events(remaining)
            return {"status": "deleted", "mode": "mock", "deleted_event": existing}

        service = self._get_api_service()
        service.events().delete(calendarId=cal["id"], eventId=event_id).execute()
        self._invalidate_cache()
        return {"status": "deleted", "mode": "google_calendar", "deleted_event": existing}

    def execute_pending_confirmation(
        self,
        confirmation_id: int,
        session_id: str,
        *,
        allow_overlap: bool = False,
    ) -> dict[str, Any]:
        """Execute a stored confirmation request once explicitly approved by the user."""
        row = self.db.get_pending_confirmation(confirmation_id, session_id=session_id)
        if not row:
            return {"status": "not_found", "message": "No existe esa solicitud de confirmación."}
        if row["status"] != "pending":
            return {"status": "already_resolved", "message": f"La solicitud ya estaba en estado '{row['status']}'."}

        payload = dict(row["payload"])
        if row["action_type"] == "delete_event":
            result = self.delete_event(
                event_id=payload["event_id"],
                calendar_id=payload.get("calendar_id", ""),
                confirmed=True,
            )
        elif row["action_type"] == "update_event":
            if allow_overlap:
                payload["allow_overlap"] = True
            result = self.update_event(**payload, confirmed=True)
        else:
            return {"status": "error", "message": f"Acción desconocida: {row['action_type']}"}

        if result.get("status") in {"deleted", "updated"}:
            self.db.resolve_pending_confirmation(confirmation_id, "confirmed")
        return result

    def cancel_pending_confirmation(self, confirmation_id: int, session_id: str) -> dict[str, Any]:
        """Cancel a stored confirmation request."""
        row = self.db.get_pending_confirmation(confirmation_id, session_id=session_id)
        if not row:
            return {"status": "not_found", "message": "No existe esa solicitud de confirmación."}
        if row["status"] != "pending":
            return {"status": "already_resolved", "message": f"La solicitud ya estaba en estado '{row['status']}'."}
        self.db.resolve_pending_confirmation(confirmation_id, "cancelled")
        return {"status": "cancelled", "summary_text": row["summary_text"]}

    def move_events_to_calendar(
        self,
        target_calendar: str,
        event_ids: list[str] | None = None,
        title_query: str = "",
        start_iso: str = "",
        end_iso: str = "",
        only_reminders: bool = False,
    ) -> dict[str, Any]:
        """Move events between calendars (Personal ↔ Nuestro Calendario) WITHOUT changing their time.

        Reversible and time-neutral, so it runs directly (no approval, no overlap check). Pick events
        by `event_ids`, or by `title_query` / `only_reminders` inside [start_iso, end_iso]
        (default: next 60 days). Recurring instances move their whole series.
        """
        dest = self._resolve_target_calendar(target_calendar)
        ids = [str(i).strip() for i in (event_ids or []) if str(i).strip()]
        if not ids and not title_query.strip() and not only_reminders:
            return {
                "status": "error",
                "message": "Indica event_ids, title_query u only_reminders=true para saber qué eventos mover.",
            }
        if not ids:
            now = datetime.now(_get_tz(self.timezone_name))
            s_iso = start_iso.strip() or now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
            e_iso = end_iso.strip() or (now + timedelta(days=60)).isoformat()
            listed = self.list_events(start_iso=s_iso, end_iso=e_iso, max_results=250)
            if listed.get("error"):
                return {"status": "error", "message": listed["error"]}
            q = title_query.strip().lower()
            for ev in listed.get("events", []):
                title = str(ev.get("title") or "")
                if ev.get("calendar_id") == dest["id"]:
                    continue
                if only_reminders and not title.startswith(REMINDER_PREFIX):
                    continue
                if q and q not in title.lower():
                    continue
                ids.append(str(ev["id"]))

        moved: list[dict[str, Any]] = []
        skipped: list[dict[str, Any]] = []
        errors: list[dict[str, Any]] = []
        done_series: set[str] = set()
        for ev_id in ids:
            try:
                existing, cal = self._get_event_by_id(ev_id)
                if not existing or not cal:
                    errors.append({"event_id": ev_id, "error": "no encontrado"})
                    continue
                if cal["id"] == dest["id"]:
                    skipped.append({"event_id": ev_id, "title": existing["title"], "reason": f"ya está en {dest['name']}"})
                    continue
                if self.use_mock:
                    events = self._load_mock_events()
                    for ev in events:
                        if ev["id"] == ev_id:
                            ev["calendar_id"] = dest["id"]
                            ev["calendar_name"] = dest["name"]
                    self._save_mock_events(events)
                    moved.append({"event_id": ev_id, "title": existing["title"], "from": cal["name"], "to": dest["name"]})
                    continue
                service = self._get_api_service()
                raw = service.events().get(calendarId=cal["id"], eventId=ev_id).execute()
                move_id = str(raw.get("recurringEventId") or ev_id)
                if move_id in done_series:
                    skipped.append({"event_id": ev_id, "title": existing["title"], "reason": "serie ya movida"})
                    continue
                service.events().move(calendarId=cal["id"], eventId=move_id, destination=dest["id"]).execute()
                done_series.add(move_id)
                moved.append(
                    {
                        "event_id": move_id,
                        "title": existing["title"],
                        "from": cal["name"],
                        "to": dest["name"],
                        "whole_series": move_id != ev_id,
                    }
                )
            except HttpError as exc:
                errors.append({"event_id": ev_id, "error": f"Google {getattr(exc.resp, 'status', '?')}: {exc}"[:300]})
            except Exception as exc:  # noqa: BLE001
                errors.append({"event_id": ev_id, "error": str(exc)[:300]})
        if moved:
            self._invalidate_cache()
        status = "moved" if moved and not errors else ("partial" if moved else ("error" if errors else "nothing_to_move"))
        return {
            "status": status,
            "target_calendar": dest["name"],
            "moved_count": len(moved),
            "moved": moved,
            "skipped": skipped,
            "errors": errors,
            "message": (
                f"Movidos {len(moved)} evento(s) a {dest['name']}"
                + (f"; {len(errors)} con error (NO movidos)" if errors else "")
                + ". Informa al usuario exactamente de estas cifras."
            ),
        }

    def build_tools(self) -> list[ToolSpec]:
        """Expose Calendar tools as provider-agnostic ToolSpecs."""
        return [
            ToolSpec(
                name="list_events",
                description="Lista eventos de todos los calendarios configurados en un rango ISO (por defecto los próximos 7 días).",
                parameters={
                    "type": "object",
                    "properties": {
                        "start_iso": {"type": "string", "description": "Fecha/hora inicio ISO-8601 local (sin 'Z')."},
                        "end_iso": {"type": "string", "description": "Fecha/hora fin ISO-8601 local (sin 'Z')."},
                        "max_results": {"type": "integer", "description": "Máximo de eventos a devolver (por defecto 20)."},
                        "calendar_id": {"type": "string", "description": "ID o nombre de calendario opcional para filtrar."},
                    },
                },
                func=self.list_events,
            ),
            ToolSpec(
                name="check_availability",
                description="Comprueba en todos los calendarios si una franja horaria [start_iso, end_iso] está libre o tiene solapamientos.",
                parameters={
                    "type": "object",
                    "properties": {
                        "start_iso": {"type": "string", "description": "Inicio en formato ISO-8601 local (sin 'Z')."},
                        "end_iso": {"type": "string", "description": "Fin en formato ISO-8601 local (sin 'Z')."},
                    },
                    "required": ["start_iso", "end_iso"],
                },
                func=self.check_availability,
            ),
            ToolSpec(
                name="find_free_slots",
                description=(
                    "Busca bloques horarios libres en uno o varios días (por defecto hoy, horario 09:00-21:00) "
                    "para recomendar huecos disponibles de al menos `duration_minutes`."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "date_from": {"type": "string", "description": "Fecha inicio AAAA-MM-DD (por defecto hoy)."},
                        "date_to": {"type": "string", "description": "Fecha fin AAAA-MM-DD (por defecto igual a date_from)."},
                        "duration_minutes": {"type": "integer", "description": "Duración mínima del hueco en minutos (por defecto 60)."},
                        "start_hour": {"type": "integer", "description": "Hora inicio del tramo diario (0-23, defecto 9)."},
                        "end_hour": {"type": "integer", "description": "Hora fin del tramo diario (1-24, defecto 21)."},
                        "ignore_allday": {"type": "boolean", "description": "Si true, ignora eventos de todo el día/varios días al calcular huecos por horas."},
                    },
                },
                func=self.find_free_slots,
            ),
            ToolSpec(
                name="create_event",
                description=(
                    "Crea un nuevo evento tras comprobar solapamientos en todos los calendarios. "
                    "Si el usuario pide explícitamente ignorar un solapamiento, pasa allow_overlap=true. "
                    "Puedes fijar sus avisos con `avisos` (notificación 'popup' o 'email' y minutos de antelación; [] = sin avisos) "
                    "o `solo_notificacion=true` para que nunca mande correo."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "title": {"type": "string", "description": "Título del evento."},
                        "start_iso": {"type": "string", "description": "Inicio ISO-8601 local (sin 'Z') o AAAA-MM-DD si es todo el día."},
                        "end_iso": {"type": "string", "description": "Fin ISO-8601 local (sin 'Z') o AAAA-MM-DD si es todo el día."},
                        "description": {"type": "string", "description": "Descripción opcional."},
                        "location": {"type": "string", "description": "Ubicación opcional."},
                        "calendar_name": {"type": "string", "description": "Calendario destino opcional: 'Personal' o 'Nuestro Calendario'. Si lo omites: recordatorios (🔔) → Personal; el resto → Nuestro Calendario."},
                        "allow_overlap": {
                            "type": "boolean",
                            "description": "True solo si el usuario confirmó explícitamente crear el evento aunque haya solapamiento.",
                        },
                        "avisos": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "method": {"type": "string", "enum": ["popup", "email"]},
                                    "minutes": {"type": "integer"},
                                },
                                "required": ["method", "minutes"],
                            },
                            "description": (
                                "Avisos del evento: lista de {method: 'popup' (notificación del móvil) | 'email', "
                                "minutes: minutos de antelación}. [] = sin ningún aviso. Si lo omites se usan los "
                                "avisos por defecto del calendario (los recordatorios 🔔 llevan solo notificación a la hora)."
                            ),
                        },
                        "solo_notificacion": {
                            "type": "boolean",
                            "description": "True = solo notificación del móvil, nunca correo (si no pasas avisos: una notificación a la hora).",
                        },
                    },
                    "required": ["title", "start_iso", "end_iso"],
                },
                func=self.create_event,
            ),
            ToolSpec(
                name="move_events_to_calendar",
                description=(
                    "Mueve uno o varios eventos a otro calendario SIN cambiar su hora (no pide confirmación: es "
                    "reversible). Calendarios: 'Personal' (de Javi; ahí van los recordatorios 🔔) y "
                    "'Nuestro Calendario' (compartido con María; ahí va todo lo demás). Elige eventos por "
                    "event_ids, o por title_query/only_reminders en un rango (por defecto los próximos 60 días). "
                    "Reporta exactamente moved_count y errors: nunca digas que se movió algo que no está en `moved`."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "target_calendar": {"type": "string", "description": "'Personal' o 'Nuestro Calendario'."},
                        "event_ids": {"type": "array", "items": {"type": "string"}, "description": "IDs de eventos (de list_events)."},
                        "title_query": {"type": "string", "description": "Fragmento del título para elegir eventos."},
                        "start_iso": {"type": "string", "description": "Inicio del rango de búsqueda (ISO local)."},
                        "end_iso": {"type": "string", "description": "Fin del rango de búsqueda (ISO local)."},
                        "only_reminders": {"type": "boolean", "description": "True para mover solo recordatorios (título con 🔔)."},
                    },
                    "required": ["target_calendar"],
                },
                func=self.move_events_to_calendar,
            ),
            ToolSpec(
                name="update_event",
                description=(
                    "Modifica un evento existente (título, horas, descripción, ubicación, calendario y también sus AVISOS/"
                    "notificaciones: pasa `avisos` —p. ej. [{method:'popup', minutes:0}] para quitar el correo y dejar solo "
                    "la notificación, o [] para quitar todos— o `solo_notificacion=true`). Sí se pueden cambiar las "
                    "notificaciones de un evento: nunca digas que es imposible. OBLIGATORIO: deja confirmed=false salvo que el usuario "
                    "ya haya confirmado explícitamente la modificación. Usa allow_overlap=true si el usuario dice que no importa el solapamiento."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "event_id": {"type": "string", "description": "ID del evento a modificar."},
                        "title": {"type": "string", "description": "Nuevo título opcional."},
                        "start_iso": {"type": "string", "description": "Nuevo inicio ISO-8601 local o AAAA-MM-DD."},
                        "end_iso": {"type": "string", "description": "Nuevo fin ISO-8601 local o AAAA-MM-DD."},
                        "description": {"type": "string", "description": "Nueva descripción opcional."},
                        "location": {"type": "string", "description": "Nueva ubicación opcional."},
                        "calendar_id": {"type": "string", "description": "ID del calendario actual al que pertenece el evento."},
                        "target_calendar": {
                            "type": "string",
                            "description": "Calendario destino si hay que moverlo ('Personal' o 'Nuestro Calendario'). Para solo cambiar de calendario usa mejor move_events_to_calendar.",
                        },
                        "confirmed": {
                            "type": "boolean",
                            "description": "False para generar confirmación; true solo si el usuario ya confirmó.",
                        },
                        "allow_overlap": {
                            "type": "boolean",
                            "description": "True solo si el usuario pidió ignorar solapamientos.",
                        },
                        "avisos": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "method": {"type": "string", "enum": ["popup", "email"]},
                                    "minutes": {"type": "integer"},
                                },
                                "required": ["method", "minutes"],
                            },
                            "description": (
                                "Avisos del evento: lista de {method: 'popup' (notificación del móvil) | 'email', "
                                "minutes: minutos de antelación}. [] = sin ningún aviso. Si lo omites se usan los "
                                "avisos por defecto del calendario (los recordatorios 🔔 llevan solo notificación a la hora)."
                            ),
                        },
                        "solo_notificacion": {
                            "type": "boolean",
                            "description": "True = solo notificación del móvil, nunca correo (si no pasas avisos: una notificación a la hora).",
                        },
                    },
                    "required": ["event_id"],
                },
                func=self.update_event,
            ),
            ToolSpec(
                name="quick_reschedule",
                description=(
                    "Reprograma o mueve un evento buscándolo por su título (sin necesitar el ID previo), "
                    "manteniendo la duración si no pasas `new_end_iso`. OBLIGATORIO: deja confirmed=false "
                    "salvo que el usuario ya haya confirmado explícitamente mover ese evento."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "event_query": {"type": "string", "description": "Título o fragmento del evento a mover."},
                        "new_start_iso": {"type": "string", "description": "Nuevo inicio ISO-8601 local o AAAA-MM-DD."},
                        "new_end_iso": {"type": "string", "description": "Nuevo fin opcional (si se omite conserva la duración original)."},
                        "target_calendar": {"type": "string", "description": "Calendario destino opcional: 'Personal' o 'Nuestro Calendario'. Si lo omites: recordatorios (🔔) → Personal; el resto → Nuestro Calendario."},
                        "confirmed": {"type": "boolean", "description": "False inicialmente; true solo si el usuario confirmó."},
                        "allow_overlap": {"type": "boolean", "description": "True solo si el usuario pidió ignorar solapamientos."},
                    },
                    "required": ["event_query", "new_start_iso"],
                },
                func=self.quick_reschedule,
            ),
            ToolSpec(
                name="delete_event",
                description=(
                    "Elimina un evento existente. OBLIGATORIO: deja confirmed=false salvo que el usuario "
                    "haya confirmado explícitamente en el chat su eliminación."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "event_id": {"type": "string", "description": "ID del evento a eliminar."},
                        "calendar_id": {"type": "string", "description": "ID del calendario actual al que pertenece el evento."},
                        "confirmed": {
                            "type": "boolean",
                            "description": "Debe ser false inicialmente para pedir confirmación al usuario.",
                        },
                    },
                    "required": ["event_id"],
                },
                func=self.delete_event,
            ),
        ]
