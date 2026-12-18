"""Agent schedules ("tareas programadas"): run an agent prompt once, daily, weekly, every N minutes or by cron.

Replaces the old hard-coded morning briefing of the autonomy engine.

Storage lives in two tables owned by this module (`agent_schedules`, `agent_schedule_runs`),
created through ``Database.ensure_schema``. All times are persisted in UTC ISO-8601; recurrence
rules (``time``, ``weekdays``, cron fields) are interpreted in the user's timezone (DST-correct).

Calling from the 45 s monitor loop (``src/main.py``)::

    async def _on_monitor_tick() -> None:
        ...
        await container.schedule_service.run_due(_send_proactive_tg)

``run_due`` is a coroutine: blocking DB work runs in ``asyncio.to_thread`` and each due schedule
executes in its own daemon thread, so the event loop is never blocked by an LLM turn. Telegram
delivery from those threads goes back to the event loop with ``run_coroutine_threadsafe`` when the
send function is async (same function used by the autonomy engine).
"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import re
import secrets
import threading
from dataclasses import dataclass
from datetime import date, datetime, time as dtime, timedelta, timezone
from typing import Any, Callable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from src.core.database import Database
from src.core.interfaces import ToolSpec
from src.core.schedule_gate import SILENT_SENTINEL, evaluate_gate, is_silent_reply
from src.core.user_location import DynamicTimezone, effective_timezone

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

SCHEDULE_KINDS: tuple[str, ...] = ("once", "daily", "weekly", "interval", "cron")
SCHEDULE_ACTIONS: tuple[str, ...] = ("prompt", "system")
# Built-in automations (mail triage, travel, expenses…) run as `action="system"`, `params={"task": key}`.
SystemTask = Callable[[], dict[str, Any]]
RUNS_KEPT_PER_SCHEDULE = 60
RUN_STATUSES: tuple[str, ...] = ("ok", "error", "confirmation_required", "skipped")

# Agent keys a schedule can target (Ian + specialists, incl. future ones).
AGENT_LABELS: dict[str, str] = {
    "orchestrator": "Ian",
    "graphics": "Natalia",
    "browser": "Elias",
    "engineer": "Valencia",
}
# Agents folded into Ian (now tool packages): old schedules targeting them run through Ian.
_RETIRED_PROMPT_FIXES: tuple[tuple[str, str], ...] = (
    ("(usa la memoria episódica de Maia)", "(memoria episódica)"),
    (" (Jaime)", ""),
    (" (Matías)", ""),
    (" (Claudia)", ""),
)
RETIRED_AGENTS: frozenset[str] = frozenset(
    {"calendar", "librarian", "finance", "memory", "music", "trainer", "teacher"}
)

RECURRING_MAX_LATE = timedelta(hours=2)
ONCE_MAX_LATE = timedelta(hours=12)
MIN_INTERVAL_MINUTES = 5
MAX_INTERVAL_MINUTES = 7 * 24 * 60
TELEGRAM_MAX_CHARS = 4000
RUN_REPLY_MAX_CHARS = 4000
BRIEFING_NAME = "Briefing matutino"
BRIEFING_PROMPT = (
    "Hazme el briefing de la mañana: tiempo de hoy en mi ciudad, agenda de hoy, recuperación y sueño "
    "de Garmin si hay datos, y correos importantes sin leer. Breve, en viñetas."
)
BRIEFING_MIGRATION_KEY = "schedules_briefing_migrated"

WEEKLY_REVIEW_NAME = "Revisión semanal"
WEEKLY_REVIEW_PROMPT = (
    "Hazme la revisión semanal en viñetas breves: 1) qué hicimos esta semana (memoria episódica), "
    "2) gastos de la semana frente a la media y cualquier cargo raro o suscripción nueva, "
    "3) entrenos, sueño y recuperación de la semana, 4) agenda y recordatorios importantes de la semana "
    "que viene con conflictos u horas libres, y 5) tres prioridades sugeridas para la próxima semana."
)
WEEKLY_REVIEW_SEED_KEY = "schedules_weekly_review_seeded"

_WEEKDAY_NAMES = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
_TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS agent_schedules (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    agent TEXT NOT NULL DEFAULT 'orchestrator',
    prompt TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL DEFAULT 'prompt',
    params_json TEXT NOT NULL DEFAULT '{}',
    kind TEXT NOT NULL,
    spec_json TEXT NOT NULL DEFAULT '{}',
    enabled INTEGER NOT NULL DEFAULT 1,
    deliver_telegram INTEGER NOT NULL DEFAULT 1,
    deliver_web INTEGER NOT NULL DEFAULT 1,
    next_run_at TEXT,
    last_run_at TEXT,
    last_status TEXT,
    last_summary TEXT,
    run_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    created_by TEXT NOT NULL DEFAULT 'user'
);
CREATE INDEX IF NOT EXISTS idx_agent_schedules_next ON agent_schedules(enabled, next_run_at);
CREATE TABLE IF NOT EXISTS agent_schedule_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    schedule_id TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    reply TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    trigger TEXT NOT NULL DEFAULT 'schedule'
);
CREATE INDEX IF NOT EXISTS idx_agent_schedule_runs_sched ON agent_schedule_runs(schedule_id, id);
"""


class ScheduleError(ValueError):
    """Validation / state error with a user-facing Spanish message."""


class ScheduleNotFound(ScheduleError):
    """The schedule id does not exist."""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def _parse_iso(raw: Any) -> datetime | None:
    if not raw:
        return None
    try:
        text = str(raw).strip().replace(" ", "T")
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _safe_tz(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name or "Europe/Madrid")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def _localize(day: date, at: dtime, tz: ZoneInfo) -> datetime:
    """Aware datetime for a local wall time.

    Non-existent times (DST spring-forward gap) resolve with the pre-transition offset, i.e. they
    shift forward by the gap (02:30 → 03:30 in Madrid). Ambiguous times (fall-back) take the first
    occurrence (fold=0), so they fire once.
    """
    return datetime(day.year, day.month, day.day, at.hour, at.minute, tzinfo=tz)


def _parse_hhmm(raw: Any, field: str = "hora") -> dtime:
    text = str(raw or "").strip()
    m = _TIME_RE.match(text)
    if not m:
        raise ScheduleError(f"La {field} '{text}' no es válida: usa el formato HH:MM (por ejemplo 08:30).")
    return dtime(int(m.group(1)), int(m.group(2)))


def _fmt_hhmm(t: dtime) -> str:
    return f"{t.hour:02d}:{t.minute:02d}"


def _a_las(t: dtime) -> str:
    return f"{'a la' if t.hour == 1 else 'a las'} {_fmt_hhmm(t)}"


def _trim(text: str, limit: int) -> str:
    text = text or ""
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


# ---------------------------------------------------------------------------
# Cron parser (5 fields: minute hour day-of-month month day-of-week)
# ---------------------------------------------------------------------------

_CRON_FIELDS: tuple[tuple[str, int, int], ...] = (
    ("minuto", 0, 59),
    ("hora", 0, 23),
    ("día del mes", 1, 31),
    ("mes", 1, 12),
    ("día de la semana", 0, 7),
)


@dataclass(frozen=True)
class CronExpr:
    """Parsed 5-field cron expression. Day of week: 0/7 = domingo, 1 = lunes … 6 = sábado."""

    expr: str
    minutes: frozenset[int]
    hours: frozenset[int]
    days: frozenset[int]
    months: frozenset[int]
    weekdays: frozenset[int]  # cron convention, 0 = Sunday (7 folded into 0)
    dom_any: bool
    dow_any: bool

    def matches_day(self, d: date) -> bool:
        if d.month not in self.months:
            return False
        cron_dow = (d.weekday() + 1) % 7  # Python Monday=0 → cron Monday=1, Sunday → 0
        dom_ok = d.day in self.days
        dow_ok = cron_dow in self.weekdays
        if self.dom_any and self.dow_any:
            return True
        if self.dom_any:
            return dow_ok
        if self.dow_any:
            return dom_ok
        return dom_ok or dow_ok  # classic Vixie cron: both restricted → either matches

    def matches(self, local_dt: datetime) -> bool:
        return (
            local_dt.minute in self.minutes
            and local_dt.hour in self.hours
            and self.matches_day(local_dt.date())
        )


def _parse_cron_field(raw: str, name: str, lo: int, hi: int) -> tuple[frozenset[int], bool]:
    values: set[int] = set()
    is_any = False
    if not raw:
        raise ScheduleError(f"Cron: falta el campo de {name}.")
    for part in raw.split(","):
        part = part.strip()
        if not part:
            raise ScheduleError(f"Cron: lista vacía en el campo de {name}.")
        step = 1
        if "/" in part:
            base, step_txt = part.split("/", 1)
            if not step_txt.isdigit() or int(step_txt) <= 0:
                raise ScheduleError(f"Cron: paso '/{step_txt}' no válido en el campo de {name}.")
            step = int(step_txt)
        else:
            base = part
        if base == "*":
            start, end = lo, hi
            if step == 1:
                is_any = True
        elif "-" in base:
            a, b = base.split("-", 1)
            if not (a.isdigit() and b.isdigit()):
                raise ScheduleError(f"Cron: rango '{base}' no válido en el campo de {name}.")
            start, end = int(a), int(b)
            if start > end:
                raise ScheduleError(f"Cron: el rango '{base}' del campo de {name} está al revés.")
        elif base.isdigit():
            start = int(base)
            end = hi if "/" in part else start
        else:
            raise ScheduleError(f"Cron: valor '{base}' no válido en el campo de {name} (solo números, *, -, / y ,).")
        if start < lo or end > hi:
            raise ScheduleError(f"Cron: '{part}' fuera de rango en el campo de {name} ({lo}-{hi}).")
        values.update(range(start, end + 1, step))
    return frozenset(values), is_any


def parse_cron(expr: str) -> CronExpr:
    """Parse a 5-field cron expression (`*`, lists, ranges, steps). Raises ScheduleError in Spanish."""
    clean = " ".join(str(expr or "").split())
    parts = clean.split(" ") if clean else []
    if len(parts) != 5:
        raise ScheduleError(
            "La expresión cron debe tener 5 campos: minuto hora día-del-mes mes día-de-la-semana "
            "(por ejemplo '30 8 * * 1-5')."
        )
    parsed = [_parse_cron_field(p, n, lo, hi) for p, (n, lo, hi) in zip(parts, _CRON_FIELDS)]
    weekdays = frozenset(0 if d == 7 else d for d in parsed[4][0])
    return CronExpr(
        expr=clean,
        minutes=parsed[0][0],
        hours=parsed[1][0],
        days=parsed[2][0],
        months=parsed[3][0],
        weekdays=weekdays,
        dom_any=parsed[2][1],
        dow_any=parsed[4][1],
    )


def cron_next(cron: CronExpr, after: datetime, tz: ZoneInfo, *, max_days: int = 366 * 5) -> datetime | None:
    """First occurrence strictly after ``after`` (aware), evaluated on local wall time in ``tz``."""
    after_utc = after.astimezone(timezone.utc)
    local_day = after.astimezone(tz).date()
    hours = sorted(cron.hours)
    minutes = sorted(cron.minutes)
    for offset in range(max_days + 1):
        day = local_day + timedelta(days=offset)
        if not cron.matches_day(day):
            continue
        for h in hours:
            for m in minutes:
                cand = _localize(day, dtime(h, m), tz)
                if cand.astimezone(timezone.utc) > after_utc:
                    return cand.astimezone(timezone.utc)
    return None


# ---------------------------------------------------------------------------
# Spec normalization + next-run computation
# ---------------------------------------------------------------------------

_FLAT_SPEC_KEYS: dict[str, str] = {
    "time": "time",
    "weekdays": "weekdays",
    "at": "at",
    "every_minutes": "every_minutes",
    "start": "start",
    "end": "end",
    "window_start": "start",
    "window_end": "end",
    "cron": "cron",
}


def _normalize_weekdays(raw: Any) -> list[int]:
    if raw is None or raw == "":
        return []
    if isinstance(raw, str):
        raw = [p for p in re.split(r"[,\s]+", raw) if p]
    if not isinstance(raw, (list, tuple, set)):
        raise ScheduleError("Los días de la semana deben ser una lista de números 0-6 (0 = lunes, 6 = domingo).")
    out: set[int] = set()
    for item in raw:
        try:
            val = int(item)
        except (TypeError, ValueError):
            raise ScheduleError(f"Día de la semana '{item}' no válido: usa números 0-6 (0 = lunes, 6 = domingo).") from None
        if not 0 <= val <= 6:
            raise ScheduleError(f"Día de la semana '{val}' fuera de rango: usa 0-6 (0 = lunes, 6 = domingo).")
        out.add(val)
    return sorted(out)


def normalize_spec(kind: str, spec: dict[str, Any] | None, tz: ZoneInfo) -> dict[str, Any]:
    """Validate and normalize a recurrence spec for ``kind`` (raises ScheduleError in Spanish)."""
    kind = str(kind or "").strip().lower()
    spec = dict(spec or {})
    if kind not in SCHEDULE_KINDS:
        raise ScheduleError(
            f"Tipo de programación '{kind}' no válido. Usa: once (una vez), daily (cada día), "
            "weekly (días concretos), interval (cada N minutos) o cron."
        )
    if kind == "once":
        raw = str(spec.get("at") or "").strip()
        if not raw:
            raise ScheduleError("Indica la fecha y hora de la ejecución única (campo 'at', p. ej. 2026-12-12T10:00).")
        try:
            dt = datetime.fromisoformat(raw.replace(" ", "T").replace("Z", "+00:00"))
        except ValueError:
            raise ScheduleError(f"La fecha '{raw}' no es válida: usa ISO local, p. ej. 2026-12-12T10:00.") from None
        dt = dt.replace(tzinfo=tz) if dt.tzinfo is None else dt.astimezone(tz)
        return {"at": dt.replace(second=0, microsecond=0).isoformat()}
    if kind == "daily":
        return {"time": _fmt_hhmm(_parse_hhmm(spec.get("time")))}
    if kind == "weekly":
        days = _normalize_weekdays(spec.get("weekdays"))
        if not days:
            raise ScheduleError("Elige al menos un día de la semana para la programación semanal.")
        return {"time": _fmt_hhmm(_parse_hhmm(spec.get("time"))), "weekdays": days}
    if kind == "interval":
        try:
            every = int(spec.get("every_minutes") or 0)
        except (TypeError, ValueError):
            every = 0
        if every < MIN_INTERVAL_MINUTES:
            raise ScheduleError(f"El intervalo mínimo es de {MIN_INTERVAL_MINUTES} minutos.")
        if every > MAX_INTERVAL_MINUTES:
            raise ScheduleError("El intervalo máximo es de 7 días (10080 minutos); para más usa semanal o cron.")
        out: dict[str, Any] = {"every_minutes": every}
        start_raw, end_raw = spec.get("start"), spec.get("end")
        if start_raw or end_raw:
            start = _parse_hhmm(start_raw or "00:00", "hora de inicio")
            end = _parse_hhmm(end_raw or "23:59", "hora de fin")
            if end <= start:
                raise ScheduleError("La hora de fin de la ventana debe ser posterior a la de inicio.")
            out["start"], out["end"] = _fmt_hhmm(start), _fmt_hhmm(end)
        if spec.get("anchor"):
            anchor = _parse_iso(spec.get("anchor"))
            if anchor is not None:
                out["anchor"] = _iso(anchor)
        return out
    # cron
    return {"cron": parse_cron(str(spec.get("cron") or "")).expr}


def next_occurrence(kind: str, spec: dict[str, Any], after: datetime, tz: ZoneInfo) -> datetime | None:
    """Next run (UTC aware) strictly after ``after`` for a normalized spec, or None if there is none."""
    after = after.astimezone(timezone.utc)
    if kind == "once":
        at = _parse_iso(spec.get("at"))
        if at is None:
            return None
        at = at.astimezone(timezone.utc)
        return at if at > after else None
    if kind in {"daily", "weekly"}:
        t = _parse_hhmm(spec.get("time"))
        days = set(spec.get("weekdays") or range(7)) if kind == "weekly" else set(range(7))
        local_day = after.astimezone(tz).date()
        for offset in range(0, 9):
            day = local_day + timedelta(days=offset)
            if day.weekday() not in days:
                continue
            cand = _localize(day, t, tz).astimezone(timezone.utc)
            if cand > after:
                return cand
        return None
    if kind == "interval":
        every = timedelta(minutes=int(spec["every_minutes"]))
        if spec.get("start"):
            start = _parse_hhmm(spec["start"])
            end = _parse_hhmm(spec["end"])
            local_day = after.astimezone(tz).date()
            for offset in range(0, 3):
                day = local_day + timedelta(days=offset)
                window_end = _localize(day, end, tz)
                slot = _localize(day, start, tz)
                while slot <= window_end:
                    if slot.astimezone(timezone.utc) > after:
                        return slot.astimezone(timezone.utc)
                    # Step in absolute time so "every 2 h" stays 2 real hours across DST.
                    slot = (slot.astimezone(timezone.utc) + every).astimezone(tz)
            return None
        anchor = _parse_iso(spec.get("anchor")) or after
        anchor = anchor.astimezone(timezone.utc).replace(second=0, microsecond=0)
        if anchor > after:
            return anchor
        steps = int((after - anchor) / every) + 1
        return anchor + steps * every
    if kind == "cron":
        return cron_next(parse_cron(str(spec.get("cron") or "")), after, tz)
    return None


def describe_spec(kind: str, spec: dict[str, Any], tz: ZoneInfo, *, now: datetime | None = None) -> str:
    """Human Spanish description of a recurrence rule."""
    try:
        if kind == "once":
            at = _parse_iso(spec.get("at"))
            if at is None:
                return "Una vez"
            local = at.astimezone(tz)
            year_now = (now or _utc_now()).astimezone(tz).year
            date_txt = local.strftime("%d/%m") if local.year == year_now else local.strftime("%d/%m/%Y")
            return f"Una vez el {date_txt} {_a_las(local.time())}"
        if kind == "daily":
            return f"Cada día {_a_las(_parse_hhmm(spec.get('time')))}"
        if kind == "weekly":
            t = _parse_hhmm(spec.get("time"))
            days = sorted(set(int(d) for d in spec.get("weekdays") or []))
            if days == list(range(7)):
                return f"Cada día {_a_las(t)}"
            if days == [0, 1, 2, 3, 4]:
                return f"Días laborables {_a_las(t)}"
            if days == [5, 6]:
                return f"Fines de semana {_a_las(t)}"
            names = [_WEEKDAY_NAMES[d] for d in days]
            if len(names) == 1:
                return f"Cada {names[0]} {_a_las(t)}"
            joined = ", ".join(names[:-1]) + " y " + names[-1]
            return f"{joined[0].upper()}{joined[1:]} {_a_las(t)}"
        if kind == "interval":
            every = int(spec.get("every_minutes") or 0)
            if every % 60 == 0:
                hours = every // 60
                base = "Cada hora" if hours == 1 else f"Cada {hours} h"
            else:
                base = f"Cada {every} min"
            if spec.get("start"):
                base += f" entre {spec['start']} y {spec['end']}"
            return base
        if kind == "cron":
            return f"Cron: {spec.get('cron', '')}"
    except (ScheduleError, ValueError, TypeError):
        pass
    return kind


def format_local(dt: datetime | None, tz: ZoneInfo) -> str:
    if dt is None:
        return ""
    return dt.astimezone(tz).strftime("%d/%m/%Y %H:%M")


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------

Runner = Callable[[dict[str, Any]], dict[str, Any]]


class ScheduleService:
    """CRUD + execution of agent schedules.

    ``runner(schedule) -> {"status", "reply", "summary", "pending_confirmations"}`` is injected
    (see :func:`make_orchestrator_runner`) so this module never imports the orchestrator.
    """

    # Follows Javi's current location (Cork, Granada…); the constructor value is only the fallback.
    timezone_name = DynamicTimezone()

    def __init__(
        self,
        db: Database,
        timezone_name: str = "Europe/Madrid",
        runner: Runner | None = None,
        *,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        self.db = db
        self.timezone_name = timezone_name or "Europe/Madrid"
        self.runner = runner
        self.system_tasks: dict[str, SystemTask] = {}
        self.now_fn = now_fn or _utc_now
        # Used by run_now() (web/tools) when no send fn is passed; set by the entrypoint.
        self.default_telegram_send_fn: Callable[[str], Any] | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._state_lock = threading.Lock()
        self._dispatch_lock = threading.Lock()
        self._running: set[str] = set()
        self._threads: dict[str, threading.Thread] = {}
        db.ensure_schema(_SCHEMA)
        self._mark_interrupted_runs()

    # -- wiring helpers -------------------------------------------------
    def set_runner(self, runner: Runner | None) -> None:
        self.runner = runner

    # Optional attention policy (src/core/attention.py): when absent, deliveries behave as before.
    attention: Any | None = None
    # Providers for the pre-LLM gates in params["gate"] (see src/core/schedule_gate.py).
    gate_providers: dict[str, Callable[[], Any]] = {}

    def set_attention(self, policy: Any | None) -> None:
        self.attention = policy

    def set_gate_providers(
        self,
        *,
        calendar_events_today: Callable[[], Any] | None = None,
        new_important_emails: Callable[[], Any] | None = None,
        open_commitments: Callable[[], Any] | None = None,
    ) -> None:
        """Bind the cheap callables the gates use (events today / new important emails / open commitments)."""
        self.gate_providers = {
            k: v
            for k, v in {
                "calendar_events_today": calendar_events_today,
                "new_important_emails": new_important_emails,
                "open_commitments": open_commitments,
            }.items()
            if v is not None
        }

    def register_system_task(self, key: str, task: SystemTask) -> None:
        self.system_tasks[key] = task

    # -- row helpers ----------------------------------------------------
    def _mark_interrupted_runs(self) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE agent_schedule_runs SET status = 'error', error = ?, finished_at = ? WHERE status = 'running'",
                ("Interrumpida por un reinicio del servidor.", _iso(_utc_now())),
            )

    @staticmethod
    def _row_to_dict(row: Any) -> dict[str, Any]:
        d = dict(row)
        for src, dst in (("params_json", "params"), ("spec_json", "spec")):
            try:
                d[dst] = json.loads(d.pop(src) or "{}")
            except (TypeError, json.JSONDecodeError):
                d[dst] = {}
        for key in ("enabled", "deliver_telegram", "deliver_web"):
            d[key] = bool(d.get(key))
        d["run_count"] = int(d.get("run_count") or 0)
        return d

    def get(self, schedule_id: str) -> dict[str, Any] | None:
        with self.db.transaction() as conn:
            row = conn.execute("SELECT * FROM agent_schedules WHERE id = ?", (str(schedule_id),)).fetchone()
        return self._row_to_dict(row) if row else None

    def _require(self, schedule_id: str) -> dict[str, Any]:
        sched = self.get(schedule_id)
        if sched is None:
            raise ScheduleNotFound(f"No existe ninguna programación con id '{schedule_id}'.")
        return sched

    def list(self) -> list[dict[str, Any]]:
        with self.db.transaction() as conn:
            rows = conn.execute("SELECT * FROM agent_schedules ORDER BY created_at ASC").fetchall()
        return [self._row_to_dict(r) for r in rows]

    def list_runs(self, schedule_id: str, limit: int = 20) -> list[dict[str, Any]]:
        with self.db.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM agent_schedule_runs WHERE schedule_id = ? ORDER BY id DESC LIMIT ?",
                (str(schedule_id), max(1, min(200, int(limit)))),
            ).fetchall()
        return [dict(r) for r in rows]

    def is_running(self, schedule_id: str) -> bool:
        with self._state_lock:
            return schedule_id in self._running

    # -- description / timing ------------------------------------------
    def describe(self, schedule: dict[str, Any]) -> str:
        return describe_spec(str(schedule.get("kind")), dict(schedule.get("spec") or {}), self.tz, now=self.now_fn())

    @property
    def tz(self):  # type: ignore[no-untyped-def]
        """Javi's current zone (Cork ↔ Granada): read on every use, never frozen at startup."""
        return _safe_tz(self.timezone_name)

    def realign_to_timezone(self) -> int:
        """After a location change, move pending calendar-style runs to the new local time.

        "Daily at 08:30" must mean 08:30 where Javi is now. Interval schedules are left alone.
        Returns how many schedules moved.
        """
        moved = 0
        now = self.now_fn()
        for sched in self.list():
            if not sched.get("enabled") or sched.get("kind") in {"interval", "once"}:
                continue
            nxt = self.compute_next_run(sched, after=now)
            new_iso = _iso(nxt) if nxt is not None else None
            if new_iso and new_iso != sched.get("next_run_at") and self._claim(sched, new_iso):
                moved += 1
        return moved

    def compute_next_run(self, schedule: dict[str, Any], after: datetime | None = None) -> datetime | None:
        return next_occurrence(
            str(schedule.get("kind")), dict(schedule.get("spec") or {}), after or self.now_fn(), self.tz
        )

    def preview(self, kind: str, spec: dict[str, Any], count: int = 5) -> dict[str, Any]:
        """Validate a draft rule and return its description and next ``count`` runs."""
        norm = normalize_spec(kind, spec, self.tz)
        if kind == "interval" and "anchor" not in norm:
            norm["anchor"] = _iso(self.now_fn())
        runs: list[dict[str, str]] = []
        cursor = self.now_fn()
        for _ in range(max(1, min(20, int(count)))):
            nxt = next_occurrence(kind, norm, cursor, self.tz)
            if nxt is None:
                break
            runs.append({"at": _iso(nxt) or "", "local": nxt.astimezone(self.tz).isoformat(), "label": format_local(nxt, self.tz)})
            cursor = nxt
        return {"kind": kind, "spec": norm, "description": describe_spec(kind, norm, self.tz, now=self.now_fn()), "next_runs": runs}

    def to_public(self, schedule: dict[str, Any]) -> dict[str, Any]:
        """Schedule enriched with description, local next run and running flag (API/tools view)."""
        out = dict(schedule)
        nxt = _parse_iso(schedule.get("next_run_at"))
        last = _parse_iso(schedule.get("last_run_at"))
        out["description"] = self.describe(schedule)
        out["next_run_local"] = format_local(nxt, self.tz)
        out["next_run_local_iso"] = nxt.astimezone(self.tz).isoformat() if nxt else None
        out["last_run_local"] = format_local(last, self.tz)
        out["agent_name"] = AGENT_LABELS.get(str(schedule.get("agent")), str(schedule.get("agent")))
        out["running"] = self.is_running(str(schedule.get("id")))
        out["timezone"] = self.timezone_name
        return out

    # -- validation -----------------------------------------------------
    def _validate_fields(self, data: dict[str, Any]) -> dict[str, Any]:
        name = str(data.get("name") or "").strip()
        if not name:
            raise ScheduleError("Ponle un nombre a la programación.")
        if len(name) > 80:
            raise ScheduleError("El nombre es demasiado largo (máximo 80 caracteres).")
        action = str(data.get("action") or "prompt").strip().lower()
        if action not in SCHEDULE_ACTIONS:
            raise ScheduleError(f"Acción '{action}' no válida. Usa 'prompt'.")
        if action == "system" and str((data.get("params") or {}).get("task") or "") not in self.system_tasks:
            raise ScheduleError("Automatización del sistema desconocida.")
        prompt = str(data.get("prompt") or "").strip()
        if action == "prompt" and not prompt:
            raise ScheduleError("Describe qué debe hacer el agente (el prompt no puede estar vacío).")
        if len(prompt) > 4000:
            raise ScheduleError("El prompt es demasiado largo (máximo 4000 caracteres).")
        agent = str(data.get("agent") or "orchestrator").strip().lower()
        if agent in {"ian", ""} or agent in RETIRED_AGENTS:
            agent = "orchestrator"
        if agent not in AGENT_LABELS:
            raise ScheduleError(f"Agente '{agent}' desconocido. Opciones: {', '.join(AGENT_LABELS)}.")
        params = data.get("params") or {}
        if not isinstance(params, dict):
            raise ScheduleError("Los parámetros deben ser un objeto JSON.")
        return {
            "name": name,
            "action": action,
            "prompt": prompt,
            "agent": agent,
            "params": params,
            "enabled": bool(data.get("enabled", True)),
            "deliver_telegram": bool(data.get("deliver_telegram", True)),
            "deliver_web": bool(data.get("deliver_web", True)),
        }

    @staticmethod
    def _collect_spec(data: dict[str, Any], base: dict[str, Any] | None = None) -> dict[str, Any]:
        spec = dict(base or {})
        if isinstance(data.get("spec"), dict):
            spec.update(data["spec"])
        for flat, key in _FLAT_SPEC_KEYS.items():
            val = data.get(flat)
            if val is None or val == "" or val == [] or (flat == "every_minutes" and not val):
                continue
            spec[key] = val
        return spec

    # -- CRUD -----------------------------------------------------------
    def create(self, data: dict[str, Any], *, created_by: str = "user") -> dict[str, Any]:
        """Create a schedule. Accepts ``spec`` or flat fields (time, weekdays, at, every_minutes, start, end, cron)."""
        fields = self._validate_fields(data)
        kind = str(data.get("kind") or "").strip().lower()
        now = self.now_fn()
        spec = normalize_spec(kind, self._collect_spec(data), self.tz)
        if kind == "interval" and "anchor" not in spec:
            spec["anchor"] = _iso(now)
        next_run = next_occurrence(kind, spec, now, self.tz) if fields["enabled"] else None
        if fields["enabled"] and next_run is None:
            if kind == "once":
                raise ScheduleError("La fecha indicada ya ha pasado: elige un momento futuro.")
            raise ScheduleError("Esta programación no tiene ninguna ejecución futura; revisa la regla.")
        sid = f"sch_{secrets.token_hex(4)}"
        now_iso = _iso(now)
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO agent_schedules
                    (id, name, agent, prompt, action, params_json, kind, spec_json, enabled, deliver_telegram,
                     deliver_web, next_run_at, run_count, created_at, updated_at, created_by)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
                """,
                (
                    sid, fields["name"], fields["agent"], fields["prompt"], fields["action"],
                    json.dumps(fields["params"], ensure_ascii=False), kind, json.dumps(spec, ensure_ascii=False),
                    int(fields["enabled"]), int(fields["deliver_telegram"]), int(fields["deliver_web"]),
                    _iso(next_run), now_iso, now_iso, str(created_by or "user")[:40],
                ),
            )
        return self._require(sid)

    def update(self, schedule_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        """Partial update. Recurrence fields merge into the current spec when the kind is unchanged."""
        current = self._require(schedule_id)
        patch = {k: v for k, v in (patch or {}).items() if v is not None}
        merged = {**current, **{k: v for k, v in patch.items() if k in {
            "name", "prompt", "agent", "action", "params", "enabled", "deliver_telegram", "deliver_web"}}}
        fields = self._validate_fields(merged)
        kind = str(patch.get("kind") or current["kind"]).strip().lower()
        if kind == current["kind"]:
            base = dict(current["spec"])
        else:
            base = {"time": current["spec"]["time"]} if current["spec"].get("time") else {}
        rule_changed = kind != current["kind"] or "spec" in patch or any(k in patch for k in _FLAT_SPEC_KEYS)
        spec = normalize_spec(kind, self._collect_spec(patch, base), self.tz)
        now = self.now_fn()
        if kind == "interval" and "anchor" not in spec:
            spec["anchor"] = _iso(now)
        next_run_iso = current.get("next_run_at")
        becoming_enabled = fields["enabled"] and not current["enabled"]
        if not fields["enabled"]:
            next_run_iso = None
        elif rule_changed or becoming_enabled or not next_run_iso:
            nxt = next_occurrence(kind, spec, now, self.tz)
            if nxt is None:
                if kind == "once":
                    raise ScheduleError("La fecha indicada ya ha pasado: elige un momento futuro.")
                raise ScheduleError("Esta programación no tiene ninguna ejecución futura; revisa la regla.")
            next_run_iso = _iso(nxt)
        with self.db.transaction() as conn:
            conn.execute(
                """
                UPDATE agent_schedules SET name = ?, agent = ?, prompt = ?, action = ?, params_json = ?, kind = ?,
                    spec_json = ?, enabled = ?, deliver_telegram = ?, deliver_web = ?, next_run_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    fields["name"], fields["agent"], fields["prompt"], fields["action"],
                    json.dumps(fields["params"], ensure_ascii=False), kind, json.dumps(spec, ensure_ascii=False),
                    int(fields["enabled"]), int(fields["deliver_telegram"]), int(fields["deliver_web"]),
                    next_run_iso, _iso(now), current["id"],
                ),
            )
        return self._require(current["id"])

    def pause(self, schedule_id: str) -> dict[str, Any]:
        return self.update(schedule_id, {"enabled": False})

    def resume(self, schedule_id: str) -> dict[str, Any]:
        return self.update(schedule_id, {"enabled": True})

    def delete(self, schedule_id: str) -> bool:
        current = self.get(schedule_id)
        if current and current.get("action") == "system":
            raise ScheduleError("Las automáticas de Ian no se borran: páusala si no la quieres.")
        with self.db.transaction() as conn:
            cur = conn.execute("DELETE FROM agent_schedules WHERE id = ?", (str(schedule_id),))
            conn.execute("DELETE FROM agent_schedule_runs WHERE schedule_id = ?", (str(schedule_id),))
        return cur.rowcount > 0

    def migrate_retired_agents(self) -> int:
        """Point schedules of retired agents at Ian and drop the removed flashcard reviews."""
        placeholders = ",".join("?" for _ in RETIRED_AGENTS)
        with self.db.transaction() as conn:
            old_ids = [
                r[0] for r in conn.execute("SELECT id FROM agent_schedules WHERE action = 'flashcards_review'").fetchall()
            ]
            for sid in old_ids:
                conn.execute("DELETE FROM agent_schedules WHERE id = ?", (sid,))
                conn.execute("DELETE FROM agent_schedule_runs WHERE schedule_id = ?", (sid,))
            cur = conn.execute(
                f"UPDATE agent_schedules SET agent = 'orchestrator' WHERE agent IN ({placeholders})",
                tuple(sorted(RETIRED_AGENTS)),
            )
            # Seeded prompts that named the retired agents (e.g. the weekly review).
            for old_txt, new_txt in _RETIRED_PROMPT_FIXES:
                conn.execute("UPDATE agent_schedules SET prompt = replace(prompt, ?, ?)", (old_txt, new_txt))
        return len(old_ids) + (cur.rowcount or 0)

    # -- due detection & dispatch --------------------------------------
    def due_schedules(self, now: datetime | None = None) -> list[dict[str, Any]]:
        now = now or self.now_fn()
        out = []
        for sched in self.list():
            nxt = _parse_iso(sched.get("next_run_at"))
            if sched["enabled"] and nxt is not None and nxt <= now:
                out.append(sched)
        return out

    def _claim(self, sched: dict[str, Any], new_next: str | None, *, disable: bool = False) -> bool:
        """Compare-and-set next_run_at so a due slot can only be taken once."""
        with self.db.transaction() as conn:
            cur = conn.execute(
                f"UPDATE agent_schedules SET next_run_at = ?, updated_at = ?{', enabled = 0' if disable else ''} "
                "WHERE id = ? AND next_run_at IS ?",
                (new_next, _iso(self.now_fn()), sched["id"], sched.get("next_run_at")),
            )
        return cur.rowcount == 1

    def _record_skip(self, sched: dict[str, Any], reason: str, trigger: str = "schedule") -> None:
        now_iso = _iso(self.now_fn())
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO agent_schedule_runs (schedule_id, started_at, finished_at, status, summary, trigger) "
                "VALUES (?, ?, ?, 'skipped', ?, ?)",
                (sched["id"], now_iso, now_iso, reason, trigger),
            )
            conn.execute(
                "UPDATE agent_schedules SET last_status = 'skipped', last_summary = ?, updated_at = ? WHERE id = ?",
                (reason, now_iso, sched["id"]),
            )

    def _start_run_row(self, schedule_id: str, trigger: str) -> int:
        with self.db.transaction() as conn:
            cur = conn.execute(
                "INSERT INTO agent_schedule_runs (schedule_id, started_at, status, trigger) VALUES (?, ?, 'running', ?)",
                (schedule_id, _iso(self.now_fn()), trigger),
            )
            return int(cur.lastrowid)

    def _dispatch_due(
        self,
        send_telegram_fn: Callable[[str], Any] | None,
        loop: asyncio.AbstractEventLoop | None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        now = now or self.now_fn()
        started: list[str] = []
        skipped: list[str] = []
        with self._dispatch_lock:
            for sched in self.due_schedules(now):
                scheduled_at = _parse_iso(sched["next_run_at"]) or now
                late = now - scheduled_at
                if sched["kind"] == "once":
                    if late > ONCE_MAX_LATE:
                        if self._claim(sched, None, disable=True):
                            self._record_skip(
                                sched, f"Omitida: llegó {_fmt_late(late)} tarde (el servidor estaba parado). Desactivada."
                            )
                            skipped.append(sched["id"])
                        continue
                    if not self._claim(sched, None):
                        continue
                else:
                    nxt = self.compute_next_run(sched, after=now)
                    if not self._claim(sched, _iso(nxt), disable=nxt is None):
                        continue
                    if late > RECURRING_MAX_LATE:
                        self._record_skip(
                            sched, f"Omitida: llegó {_fmt_late(late)} tarde (el servidor estaba parado). Reprogramada."
                        )
                        skipped.append(sched["id"])
                        continue
                if self.is_running(sched["id"]):
                    self._record_skip(sched, "Omitida: la ejecución anterior seguía en curso.")
                    skipped.append(sched["id"])
                    if sched["kind"] == "once":
                        self._finish_once(sched["id"])
                    continue
                self._launch(sched, trigger="schedule", send_telegram_fn=send_telegram_fn, loop=loop)
                started.append(sched["id"])
        return {"started": started, "skipped": skipped}

    def _finish_once(self, schedule_id: str) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE agent_schedules SET enabled = 0, next_run_at = NULL, updated_at = ? WHERE id = ?",
                (_iso(self.now_fn()), schedule_id),
            )

    async def run_due(self, send_telegram_fn: Callable[[str], Any] | None = None, now: datetime | None = None) -> dict[str, Any]:
        """Fire every due schedule. Safe to await from the asyncio monitor tick (non-blocking).

        ``next_run_at`` is advanced (compare-and-set) *before* launching, so overlapping ticks never
        double fire. Each run executes in its own daemon thread; returns ``{"started", "skipped"}``.
        """
        loop = asyncio.get_running_loop()
        self._loop = loop
        send_fn = send_telegram_fn or self.default_telegram_send_fn
        return await asyncio.to_thread(self._dispatch_due, send_fn, loop, now)

    def run_now(
        self,
        schedule_id: str,
        *,
        send_telegram_fn: Callable[[str], Any] | None = None,
        loop: asyncio.AbstractEventLoop | None = None,
        wait: bool = False,
    ) -> dict[str, Any]:
        """Execute a schedule immediately (does not move ``next_run_at`` nor disable 'once' schedules)."""
        sched = self._require(schedule_id)
        if loop is None:
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                loop = self._loop
        if self.is_running(sched["id"]):
            raise ScheduleError("Esta programación ya se está ejecutando; espera a que termine.")
        run_id = self._launch(
            sched,
            trigger="manual",
            send_telegram_fn=send_telegram_fn or self.default_telegram_send_fn,
            loop=loop,
        )
        if wait:
            self.wait_idle(schedule_id=sched["id"])
            runs = [r for r in self.list_runs(sched["id"], limit=5) if int(r["id"]) == run_id]
            return {"status": "finished", "schedule_id": sched["id"], "run_id": run_id, "run": runs[0] if runs else None}
        return {"status": "started", "schedule_id": sched["id"], "run_id": run_id}

    def _launch(
        self,
        sched: dict[str, Any],
        *,
        trigger: str,
        send_telegram_fn: Callable[[str], Any] | None,
        loop: asyncio.AbstractEventLoop | None,
    ) -> int:
        with self._state_lock:
            if sched["id"] in self._running:
                raise ScheduleError("Esta programación ya se está ejecutando; espera a que termine.")
            self._running.add(sched["id"])
        try:
            run_id = self._start_run_row(sched["id"], trigger)
            thread = threading.Thread(
                target=self._execute_safe,
                args=(sched, run_id, trigger, send_telegram_fn, loop),
                name=f"schedule-{sched['id']}",
                daemon=True,
            )
            with self._state_lock:
                self._threads[sched["id"]] = thread
            thread.start()
        except Exception:
            with self._state_lock:
                self._running.discard(sched["id"])
            raise
        return run_id

    def wait_idle(self, timeout: float = 30.0, schedule_id: str | None = None) -> None:
        """Join running schedule threads (tests / graceful shutdown)."""
        with self._state_lock:
            threads = [t for sid, t in self._threads.items() if schedule_id is None or sid == schedule_id]
        for t in threads:
            t.join(timeout)

    # -- execution ------------------------------------------------------
    def _execute_safe(self, sched, run_id, trigger, send_fn, loop) -> None:  # type: ignore[no-untyped-def]
        try:
            self._execute(sched, run_id, trigger, send_fn, loop)
        except Exception:
            logger.exception("Schedule %s failed unexpectedly", sched.get("id"))
        finally:
            with self._state_lock:
                self._running.discard(sched["id"])

    def _call_target(self, sched: dict[str, Any]) -> dict[str, Any]:
        if sched.get("action") == "system":
            task = self.system_tasks.get(str((sched.get("params") or {}).get("task") or ""))
            if task is None:
                return {"status": "error", "error": "Automatización no disponible en este proceso."}
            res = task() or {}
            return {
                "status": str(res.get("status") or "ok"),
                "summary": str(res.get("summary") or ""),
                "reply": str(res.get("summary") or ""),
                "error": str(res.get("error") or ""),
            }
        if self.runner is None:
            return {"status": "error", "error": "No hay ningún ejecutor de agentes configurado."}
        return dict(self.runner(sched) or {})

    def _gate_skip_reason(self, sched: dict[str, Any], trigger: str) -> str:
        """Reason to skip this scheduled run before calling the LLM ('' = run). Only timer-driven prompt runs."""
        params = sched.get("params") or {}
        gate = str(params.get("gate") or "").strip()
        if not gate or trigger != "schedule" or sched.get("action") == "system":
            return ""
        try:
            res = evaluate_gate(gate, **self.gate_providers)
        except Exception:  # noqa: BLE001 - never lose a run to a gate bug
            logger.exception("Schedule %s gate error", sched.get("id"))
            return ""
        return "" if res.run else (res.reason or "Puerta cerrada.")

    def _finish_skipped(self, sched: dict[str, Any], run_id: int, trigger: str, reason: str) -> None:
        now_iso = _iso(self.now_fn())
        summary = _trim(reason, 240)
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE agent_schedule_runs SET finished_at = ?, status = 'skipped', summary = ? WHERE id = ?",
                (now_iso, summary, run_id),
            )
            conn.execute(
                "UPDATE agent_schedules SET last_run_at = ?, last_status = 'skipped', last_summary = ?, updated_at = ? "
                "WHERE id = ?",
                (now_iso, summary, now_iso, sched["id"]),
            )
        if sched["kind"] == "once" and trigger == "schedule":
            self._finish_once(sched["id"])

    def _execute(self, sched, run_id, trigger, send_fn, loop) -> None:  # type: ignore[no-untyped-def]
        error = ""
        skip_reason = self._gate_skip_reason(sched, trigger)
        if skip_reason:
            self._finish_skipped(sched, run_id, trigger, skip_reason)
            return
        try:
            result = self._call_target(sched)
        except Exception as exc:  # noqa: BLE001 - recorded on the run row
            logger.exception("Schedule %s runner error", sched["id"])
            result = {"status": "error", "error": str(exc) or exc.__class__.__name__}
        pending = list(result.get("pending_confirmations") or [])
        status = str(result.get("status") or "ok")
        if pending:
            status = "confirmation_required"
        if status not in RUN_STATUSES:
            status = "ok" if status in {"success", "done"} else "error"
        reply = str(result.get("reply") or "").strip()
        error = str(result.get("error") or "")
        if status == "error" and not error:
            error = "Error desconocido."
        summary = str(result.get("summary") or "").strip()
        if not summary:
            first = next((ln.strip(" •-*#") for ln in reply.splitlines() if ln.strip(" •-*#")), "")
            summary = first or (f"Error: {error}" if status == "error" else "")
        summary = _trim(summary, 240)
        now_iso = _iso(self.now_fn())
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE agent_schedule_runs SET finished_at = ?, status = ?, summary = ?, reply = ?, error = ? WHERE id = ?",
                (now_iso, status, summary, _trim(reply, RUN_REPLY_MAX_CHARS), error, run_id),
            )
            conn.execute(
                "UPDATE agent_schedules SET last_run_at = ?, last_status = ?, last_summary = ?, "
                "run_count = run_count + 1, updated_at = ? WHERE id = ?",
                (now_iso, status, summary, now_iso, sched["id"]),
            )
            # Frequent automations (every 10-15 min) must not grow the history forever.
            conn.execute(
                "DELETE FROM agent_schedule_runs WHERE schedule_id = ? AND id NOT IN "
                "(SELECT id FROM agent_schedule_runs WHERE schedule_id = ? ORDER BY id DESC LIMIT ?)",
                (sched["id"], sched["id"], RUNS_KEPT_PER_SCHEDULE),
            )
        if sched["kind"] == "once" and trigger == "schedule":
            self._finish_once(sched["id"])

        if sched.get("action") == "system":
            return  # built-in automations already notify on their own (only the run history is recorded)
        if (
            (sched.get("params") or {}).get("silent_if_nothing")
            and status == "ok"
            and not pending
            and is_silent_reply(reply)
        ):
            if trigger == "schedule":
                # Recorded in the history, but nothing to tell the user.
                with self.db.transaction() as conn:
                    conn.execute("UPDATE agent_schedule_runs SET summary = ? WHERE id = ?", ("Sin novedad.", run_id))
                    conn.execute("UPDATE agent_schedules SET last_summary = ? WHERE id = ?", ("Sin novedad.", sched["id"]))
                return
            reply = "Sin novedad."
        body = reply or (f"No se pudo completar: {error}" if status == "error" else summary)
        if pending:
            lines = [f"• {p.get('summary_text') or p.get('action_type') or 'acción'}" for p in pending]
            body += "\n\n⚠️ Necesita tu confirmación:\n" + "\n".join(lines) + "\nPídemelo en el chat para ejecutarlo."
        if self.attention is not None and (sched.get("deliver_web") or (sched.get("deliver_telegram") and send_fn is None)):
            self._deliver_via_attention(sched, run_id, body, result, send_fn, loop)
            return
        # Telegram-only schedules still reach the app when proactive Telegram is off.
        if sched.get("deliver_web") or (sched.get("deliver_telegram") and send_fn is None):
            try:
                self.db.create_notification(
                    title=f"⏰ {sched['name']}",
                    body=_trim(body, 2000) or "(sin respuesta)",
                    kind="schedule",
                    source_agent=str(sched.get("agent") or "orchestrator"),
                    event_uid=f"schedule:{sched['id']}:{run_id}",
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Schedule web notification failed: %s", exc)
        if sched.get("deliver_telegram") and send_fn is not None:
            tg_text = str(result.get("telegram_text") or "").strip() or f"⏰ {sched['name']}\n\n{body}"
            self._send_telegram(send_fn, _trim(tg_text, TELEGRAM_MAX_CHARS), loop)

    def _deliver_via_attention(
        self,
        sched: dict[str, Any],
        run_id: int,
        body: str,
        result: dict[str, Any],
        send_fn: Callable[[str], Any] | None,
        loop: asyncio.AbstractEventLoop | None,
    ) -> None:
        """Schedule results go through the attention policy (P2 unless ``params["urgency"]`` says otherwise)."""
        params = sched.get("params") or {}
        wants_tg = bool(sched.get("deliver_telegram") and send_fn is not None)
        tg_text = ""
        if wants_tg:
            tg_text = _trim(
                str(result.get("telegram_text") or "").strip() or f"⏰ {sched['name']}\n\n{body}", TELEGRAM_MAX_CHARS
            )
        try:
            res = self.attention.notify(
                topic=f"schedule:{sched['id']}",
                urgency=params.get("urgency", 2),
                title=f"⏰ {sched['name']}",
                body=_trim(body, 2000) or "(sin respuesta)",
                kind="schedule",
                source_agent=str(sched.get("agent") or "orchestrator"),
                event_uid=f"schedule:{sched['id']}:{run_id}",
                dedupe_key=f"schedule:{sched['id']}:{run_id}",
                telegram=wants_tg,
                telegram_text=tg_text or None,
                caller_delivers_telegram=True,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Schedule attention delivery failed: %s", exc)
            return
        if wants_tg and res.get("telegram_due"):
            self._send_telegram(send_fn, tg_text, loop)  # type: ignore[arg-type]

    @staticmethod
    def _send_telegram(send_fn: Callable[[str], Any], text: str, loop: asyncio.AbstractEventLoop | None) -> None:
        """Call a sync or async send fn from a worker thread (async → scheduled on the bot's loop)."""
        try:
            res = send_fn(text)
            if inspect.isawaitable(res):
                if loop is not None and loop.is_running():
                    asyncio.run_coroutine_threadsafe(_await(res), loop).result(timeout=60)
                else:
                    asyncio.run(_await(res))
        except Exception as exc:  # noqa: BLE001
            logger.warning("Schedule Telegram delivery failed: %s", exc)

    # -- agent tools ----------------------------------------------------
    def _tool_view(self, sched: dict[str, Any]) -> dict[str, Any]:
        pub = self.to_public(sched)
        return {
            "id": pub["id"],
            "name": pub["name"],
            "agent": pub["agent_name"],
            "description": pub["description"],
            "enabled": pub["enabled"],
            "next_run_local": pub["next_run_local"] or "—",
            "last_status": pub.get("last_status") or "",
            "prompt": _trim(pub.get("prompt") or "", 200),
        }

    def tool_create_schedule(
        self,
        name: str,
        prompt: str,
        kind: str,
        time: str = "",
        weekdays: list[int] | None = None,
        at: str = "",
        every_minutes: int = 0,
        cron: str = "",
        agent: str = "orchestrator",
        deliver_telegram: bool = True,
        window_start: str = "",
        window_end: str = "",
    ) -> dict[str, Any]:
        data: dict[str, Any] = {
            "name": name, "prompt": prompt, "kind": kind, "time": time, "weekdays": weekdays or [],
            "at": at, "every_minutes": every_minutes, "cron": cron, "agent": agent,
            "deliver_telegram": deliver_telegram, "start": window_start, "end": window_end,
        }
        try:
            sched = self.create(
                data,
                created_by="ian",
            )
        except ScheduleError as exc:
            return {"status": "error", "error": str(exc)}
        view = self._tool_view(sched)
        return {
            "status": "ok",
            "schedule": view,
            "message": f"Programado «{view['name']}»: {view['description']}. Próxima ejecución: {view['next_run_local']} ({self.timezone_name}).",
        }

    def tool_list_schedules(self) -> dict[str, Any]:
        items = [self._tool_view(s) for s in self.list()]
        return {"status": "ok", "count": len(items), "schedules": items, "timezone": self.timezone_name}

    def tool_update_schedule(
        self,
        schedule_id: str,
        name: str | None = None,
        prompt: str | None = None,
        kind: str | None = None,
        time: str | None = None,
        weekdays: list[int] | None = None,
        at: str | None = None,
        every_minutes: int | None = None,
        cron: str | None = None,
        agent: str | None = None,
        deliver_telegram: bool | None = None,
        enabled: bool | None = None,
        window_start: str | None = None,
        window_end: str | None = None,
    ) -> dict[str, Any]:
        patch = {
            "name": name, "prompt": prompt, "kind": kind or None, "time": time or None,
            "weekdays": weekdays or None, "at": at or None, "every_minutes": every_minutes or None,
            "cron": cron or None, "agent": agent or None, "deliver_telegram": deliver_telegram,
            "enabled": enabled, "start": window_start or None, "end": window_end or None,
        }
        try:
            sched = self.update(schedule_id, patch)
        except ScheduleError as exc:
            return {"status": "error", "error": str(exc)}
        view = self._tool_view(sched)
        state = "activa" if view["enabled"] else "pausada"
        return {
            "status": "ok",
            "schedule": view,
            "message": f"Actualizada «{view['name']}» ({state}): {view['description']}. Próxima: {view['next_run_local']}.",
        }

    def tool_delete_schedule(self, schedule_id: str, confirmed: bool = False) -> dict[str, Any]:
        sched = self.get(schedule_id)
        if sched is None:
            return {"status": "error", "error": f"No existe ninguna programación con id '{schedule_id}'."}
        if not confirmed:
            return {
                "status": "confirmation_required",
                "preview": f"Borrar la programación «{sched['name']}» ({self.describe(sched)}) y su historial.",
            }
        self.delete(schedule_id)
        return {"status": "ok", "message": f"Programación «{sched['name']}» borrada."}

    def tool_run_schedule_now(self, schedule_id: str) -> dict[str, Any]:
        try:
            res = self.run_now(schedule_id)
        except ScheduleError as exc:
            return {"status": "error", "error": str(exc)}
        return {**res, "message": "Ejecución lanzada en segundo plano; el resultado llegará al Buzón / Telegram."}

    def build_tools(self) -> list[ToolSpec]:
        """Tools for Ian to manage schedules from the chat."""
        kind_help = (
            "Tipo: 'once' (una sola vez: 'mañana a las 10', 'el viernes a las 18:00' → usa `at`), "
            "'daily' (cada día: 'todos los días a las 8' → time='08:00'), "
            "'weekly' (días concretos: 'los lunes', 'de lunes a viernes', 'fines de semana' → time + weekdays), "
            "'interval' (cada N minutos/horas: 'cada 2 horas' → every_minutes=120, opcional ventana window_start/window_end), "
            "'cron' (expresión cron avanzada de 5 campos)."
        )
        schedule_fields: dict[str, Any] = {
            "time": {"type": "string", "description": "Hora local HH:MM para daily/weekly (ej. '08:30')."},
            "weekdays": {
                "type": "array",
                "items": {"type": "integer"},
                "description": "Para weekly: días 0-6 con 0=lunes … 6=domingo. Laborables=[0,1,2,3,4]; finde=[5,6].",
            },
            "at": {
                "type": "string",
                "description": (
                    "Para once: fecha y hora LOCAL de la zona horaria del usuario, ISO sin zona "
                    "(ej. '2026-12-12T10:00'). Calcula 'mañana', 'el lunes', etc. a partir de la fecha actual."
                ),
            },
            "every_minutes": {"type": "integer", "description": "Para interval: minutos entre ejecuciones (mín. 5). 'cada 2 horas' = 120."},
            "window_start": {"type": "string", "description": "Opcional (interval): inicio de la ventana diaria HH:MM, ej. '08:00'."},
            "window_end": {"type": "string", "description": "Opcional (interval): fin de la ventana diaria HH:MM, ej. '22:00'."},
            "cron": {
                "type": "string",
                "description": "Para cron: 5 campos 'min hora díaMes mes díaSemana' (lunes=1, domingo=0/7). Ej. '30 8 * * 1-5'.",
            },
            "agent": {
                "type": "string",
                "description": (
                    "Quién ejecuta la tarea: 'orchestrator' (Ian, por defecto; tiene agenda, correo, notas, finanzas, "
                    "memoria, música y entrenos) o un especialista para trabajos largos: "
                    + ", ".join(f"'{k}' ({v})" for k, v in AGENT_LABELS.items() if k != "orchestrator")
                    + "."
                ),
            },
            "deliver_telegram": {"type": "boolean", "description": "Enviar el resultado por Telegram (por defecto true). Siempre llega al Buzón web."},
        }
        return [
            ToolSpec(
                name="create_schedule",
                description=(
                    "Programa una tarea para que un agente la ejecute automáticamente (como un recordatorio "
                    "inteligente: briefing matinal, resumen semanal de gastos, vigilar vuelos…). "
                    "El agente recibirá `prompt` a la hora indicada y el resultado llegará al Buzón web y a Telegram. "
                    + kind_help
                    + " Todas las horas son locales en la zona horaria del usuario. Devuelve la descripción y la "
                    "próxima ejecución: confírmaselas al usuario. Para un simple aviso sin agente usa create_reminder."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "description": "Nombre corto (ej. 'Briefing matutino')."},
                        "prompt": {
                            "type": "string",
                            "description": "Instrucción completa que ejecutará el agente, autosuficiente (ej. 'Resume mis gastos de la semana por categoría').",
                        },
                        "kind": {"type": "string", "enum": list(SCHEDULE_KINDS), "description": kind_help},
                        **schedule_fields,
                    },
                    "required": ["name", "prompt", "kind"],
                },
                func=self.tool_create_schedule,
            ),
            ToolSpec(
                name="list_schedules",
                description="Lista las tareas programadas con su id, descripción, estado y próxima ejecución (hora local).",
                parameters={"type": "object", "properties": {}},
                func=self.tool_list_schedules,
            ),
            ToolSpec(
                name="update_schedule",
                description=(
                    "Modifica una tarea programada (usa list_schedules para obtener el id). Solo envía los campos "
                    "que cambian. enabled=false la pausa y enabled=true la reanuda. " + kind_help
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "schedule_id": {"type": "string", "description": "Id de la programación (ej. 'sch_1a2b3c4d')."},
                        "name": {"type": "string", "description": "Nuevo nombre."},
                        "prompt": {"type": "string", "description": "Nueva instrucción para el agente."},
                        "kind": {"type": "string", "enum": list(SCHEDULE_KINDS), "description": "Nuevo tipo (requiere los campos de ese tipo)."},
                        **schedule_fields,
                        "enabled": {"type": "boolean", "description": "false = pausar, true = reanudar."},
                    },
                    "required": ["schedule_id"],
                },
                func=self.tool_update_schedule,
            ),
            ToolSpec(
                name="delete_schedule",
                description="Borra una tarea programada y su historial (pide confirmación al usuario).",
                parameters={
                    "type": "object",
                    "properties": {"schedule_id": {"type": "string", "description": "Id de la programación."}},
                    "required": ["schedule_id"],
                },
                func=self.tool_delete_schedule,
            ),
            ToolSpec(
                name="run_schedule_now",
                description="Ejecuta ahora mismo una tarea programada (prueba); el resultado llega al Buzón/Telegram en segundo plano.",
                parameters={
                    "type": "object",
                    "properties": {"schedule_id": {"type": "string", "description": "Id de la programación."}},
                    "required": ["schedule_id"],
                },
                func=self.tool_run_schedule_now,
            ),
        ]


async def _await(awaitable: Any) -> Any:
    return await awaitable


def _fmt_late(delta: timedelta) -> str:
    hours = delta.total_seconds() / 3600
    if hours >= 48:
        return f"{hours / 24:.0f} días"
    if hours >= 1:
        return f"{hours:.1f} h".replace(".0 h", " h")
    return f"{int(delta.total_seconds() // 60)} min"


# ---------------------------------------------------------------------------
# Orchestrator runner
# ---------------------------------------------------------------------------


def build_scheduled_prompt(schedule: dict[str, Any], now_local: datetime, *, timezone_name: str = "") -> str:
    """Prompt sent to Ian for a scheduled run (Spanish header + user task).

    ``now_local`` must already be in Javi's CURRENT zone (see :func:`make_orchestrator_runner`).
    """
    agent = str(schedule.get("agent") or "orchestrator")
    tz_label = f" ({timezone_name})" if timezone_name else ""
    lines = [
        f"[Tarea programada «{schedule.get('name', '')}» · {now_local.strftime('%d/%m/%Y %H:%M')}{tz_label}]",
        "Esto es una ejecución automática programada por el usuario; no está delante para responder ahora.",
        "No ejecutes acciones destructivas, irreversibles ni envíos a terceros sin confirmación: si hacen falta, "
        "propónlas (las herramientas protegidas pedirán confirmación). Responde directamente con el resultado, "
        "breve y listo para leerse como notificación.",
        "Da las horas en la hora local actual de Javi: para eventos usa el campo `when` de las herramientas "
        "(ya convertido a su zona), no la hora que aparezca dentro de `start` con otro desfase.",
    ]
    if agent != "orchestrator" and agent in AGENT_LABELS:
        label = AGENT_LABELS[agent]
        lines.append(f"Delega esta tarea en {label} (`delegate_to_{agent}`) y entrégame su resultado.")
    if (schedule.get("params") or {}).get("silent_if_nothing"):
        lines.append(
            f"Si no hay nada nuevo o relevante que contar, responde únicamente `{SILENT_SENTINEL}` "
            "(no se le avisará al usuario)."
        )
    lines += ["", "Tarea:", str(schedule.get("prompt") or "").strip()]
    return "\n".join(lines)


def make_orchestrator_runner(orchestrator: Any, timezone_name: str = "Europe/Madrid") -> Runner:
    """Runner that executes a schedule through ``orchestrator.handle_user_message``.

    Uses session ``schedule:<id>`` so each schedule keeps its own short history.
    """
    fallback_tz = timezone_name or "Europe/Madrid"

    def _runner(schedule: dict[str, Any]) -> dict[str, Any]:
        session_id = f"schedule:{schedule['id']}"
        # Resolve the zone on EVERY run: Javi moves (Madrid → Cork). Freezing it when the runner was
        # built stamped Cork's 08:30 briefing as "09:30" (Madrid), contradicting the system prompt's
        # clock, and the model shifted the agenda one hour (Hyrox "20:00" instead of 19:00).
        tz_name = effective_timezone(fallback_tz)
        prompt = build_scheduled_prompt(schedule, datetime.now(_safe_tz(tz_name)), timezone_name=tz_name)
        result = orchestrator.handle_user_message(session_id, prompt)
        pending = [
            {
                "confirmation_id": getattr(p, "confirmation_id", None),
                "action_type": getattr(p, "action_type", ""),
                "summary_text": getattr(p, "summary_text", ""),
            }
            for p in (getattr(result, "pending_confirmations", None) or [])
        ]
        return {
            "status": "confirmation_required" if pending else "ok",
            "reply": str(getattr(result, "reply", "") or ""),
            "summary": "",
            "pending_confirmations": pending,
        }

    return _runner


# ---------------------------------------------------------------------------
# Migration of the old hard-coded morning briefing
# ---------------------------------------------------------------------------


def seed_weekly_review(db: Database, service: ScheduleService) -> dict[str, Any] | None:
    """One-shot: create a Sunday-evening weekly review (editable or deletable like any schedule).

    Runs once per install (marked in runtime settings) so deleting it is respected.
    """
    if db.get_runtime_settings().get(WEEKLY_REVIEW_SEED_KEY):
        return None
    created: dict[str, Any] | None = None
    if not any(s["name"].strip().lower() == WEEKLY_REVIEW_NAME.lower() for s in service.list()):
        try:
            created = service.create(
                {
                    "name": WEEKLY_REVIEW_NAME,
                    "prompt": WEEKLY_REVIEW_PROMPT,
                    "kind": "weekly",
                    "time": "20:00",
                    "weekdays": [6],
                    "agent": "orchestrator",
                    "deliver_telegram": True,
                    "deliver_web": True,
                },
                created_by="seed",
            )
        except ScheduleError:
            logger.exception("No se pudo crear la revisión semanal")
    db.set_runtime_settings({WEEKLY_REVIEW_SEED_KEY: True})
    return created


def migrate_morning_briefing(db: Database, service: ScheduleService) -> dict[str, Any] | None:
    """One-shot: turn the old autonomy `morning_briefing` setting into a daily schedule.

    The old default was ON, so a missing saved config counts as enabled. Returns the created
    schedule or None. Marks ``schedules_briefing_migrated`` in runtime settings either way.
    """
    raw = db.get_runtime_settings()
    if raw.get(BRIEFING_MIGRATION_KEY):
        return None
    cfg = raw.get("autonomy_config")
    cfg = cfg if isinstance(cfg, dict) else {}
    created: dict[str, Any] | None = None
    if bool(cfg.get("morning_briefing", True)):
        exists = any(s["name"].strip().lower() == BRIEFING_NAME.lower() for s in service.list())
        if not exists:
            try:
                hour = max(0, min(23, int(cfg.get("morning_briefing_hour", 8))))
                minute = max(0, min(59, int(cfg.get("morning_briefing_minute", 30))))
            except (TypeError, ValueError):
                hour, minute = 8, 30
            created = service.create(
                {
                    "name": BRIEFING_NAME,
                    "prompt": BRIEFING_PROMPT,
                    "kind": "daily",
                    "time": f"{hour:02d}:{minute:02d}",
                    "agent": "orchestrator",
                    "deliver_telegram": True,
                    "deliver_web": True,
                },
                created_by="migration",
            )
    db.set_runtime_settings({BRIEFING_MIGRATION_KEY: True})
    return created
