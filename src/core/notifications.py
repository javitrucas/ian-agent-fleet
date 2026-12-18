"""Unified reminders, personal calendar sync, Web Inbox notifications, and proactive monitor."""

from __future__ import annotations

import asyncio
import inspect
import logging
import re
from datetime import date, datetime, timedelta
from typing import Any, Awaitable, Callable
from zoneinfo import ZoneInfo

from src.core.database import Database
from src.core.interfaces import ToolSpec
from src.core.vault_provenance import ORIGIN_REQUESTED, append_list_items, stamp_new_note
from src.tools.obsidian import _parse_frontmatter, _render_markdown
from src.core.user_location import DynamicTimezone

logger = logging.getLogger(__name__)

REMINDERS_NOTE_PATH = "Recordatorios/Recordatorios.md"
# Same title + due time within this window = the same reminder (models retry / double-call).
DUPLICATE_WINDOW = timedelta(minutes=5)
# A due time this far in the past is still accepted ("recuérdame ahora").
PAST_GRACE = timedelta(minutes=2)


def _parse_due_at(raw_due: str, tz_name: str) -> tuple[datetime | None, bool]:
    """Parse `YYYY-MM-DD` or ISO datetime string into an aware local datetime."""
    cleaned = (raw_due or "").strip()
    if not cleaned:
        return None, False

    tz = ZoneInfo(tz_name)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", cleaned):
        d = date.fromisoformat(cleaned)
        return datetime(d.year, d.month, d.day, 9, 0, tzinfo=tz), True

    normalized = cleaned.replace(" ", "T")
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=tz), False
    return dt.astimezone(tz), False


class ReminderNotificationService:
    """Bridges Aitor's Obsidian reminders, Claudia's Personal calendar, Web Inbox, and Telegram alerts."""

    # Follows Javi's current location (Cork, Granada…); the constructor value is only the fallback.
    timezone_name = DynamicTimezone()

    # Optional collaborators bound after construction (None = legacy behaviour, unchanged).
    attention: Any | None = None  # src.core.attention.AttentionPolicy
    commitments: Any | None = None  # src.core.commitments.CommitmentService

    def __init__(
        self,
        *,
        db: Database,
        vault_service: Any,
        calendar_service: Any | None = None,
        timezone_name: str = "Europe/Madrid",
    ) -> None:
        self.db = db
        self.vault_service = vault_service
        self.calendar_service = calendar_service
        self.timezone_name = timezone_name

    def set_attention(self, policy: Any | None) -> None:
        """Route reminders/calendar alerts through the attention policy and flush its queue every tick."""
        self.attention = policy

    def set_commitments(self, service: Any | None) -> None:
        """Run the commitments lifecycle (overdue / weekly nudge alerts) on every monitor tick."""
        self.commitments = service

    def _emit(
        self,
        *,
        topic: str,
        urgency: int,
        title: str,
        body: str,
        kind: str,
        source_agent: str,
        telegram_text: str,
        event_uid: str = "",
        reminder_id: int | None = None,
        link_path: str = "",
    ) -> tuple[dict[str, Any] | None, bool]:
        """Create the inbox row (via the attention policy when attached). Returns (notification, send_telegram_now)."""
        if self.attention is None:
            notif = self.db.create_notification(
                title=title, body=body, kind=kind, source_agent=source_agent,
                reminder_id=reminder_id, event_uid=event_uid, link_path=link_path,
            )
            return notif, True
        res = self.attention.notify(
            topic=topic, urgency=urgency, title=title, body=body, kind=kind, source_agent=source_agent,
            link_path=link_path, reminder_id=reminder_id, event_uid=event_uid,
            dedupe_key=event_uid or (f"reminder:{reminder_id}" if reminder_id is not None else ""),
            telegram=True, telegram_text=telegram_text, caller_delivers_telegram=True,
        )
        if res.get("status") in {"duplicate", "muted"}:
            return None, False
        return res.get("notification") or self.db.get_notification(int(res["notification_id"])), bool(res.get("telegram_due"))

    def _ensure_reminders_note(self) -> str:
        target = self.vault_service._resolve_safe_path(REMINDERS_NOTE_PATH)
        if not target.exists():
            today = date.today().isoformat()
            target.parent.mkdir(parents=True, exist_ok=True)
            pre_commit = self.vault_service._git_backup_before_write(f"init {REMINDERS_NOTE_PATH}")
            _ = pre_commit
            meta = {
                "title": "Recordatorios",
                "created": today,
                "tags": ["recordatorios", "agenda"],
                "updated": today,
                "summary": "Lista maestra de recordatorios y avisos sincronizados con la agenda.",
            }
            stamp_new_note(meta, origin=ORIGIN_REQUESTED, author="librarian")
            body = "# Recordatorios\n\n## Pendientes\n"
            target.write_text(_render_markdown(meta, body), encoding="utf-8")
            self.vault_service._git_commit_if_dirty(f"librarian: init {REMINDERS_NOTE_PATH}")
        return REMINDERS_NOTE_PATH

    def _append_reminder_to_obsidian(
        self,
        reminder_id: int,
        title: str,
        due_str: str,
        notes: str,
    ) -> str:
        rel = self._ensure_reminders_note()
        target = self.vault_service._resolve_safe_path(rel)
        self.vault_service._git_backup_before_write(f"add reminder #{reminder_id}")
        raw = target.read_text(encoding="utf-8", errors="replace")
        meta, body = _parse_frontmatter(raw)
        meta["updated"] = date.today().isoformat()

        details = [f"(#{reminder_id})"]
        if due_str:
            details.append(f"📅 {due_str}")
        if notes.strip():
            details.append(notes.strip())
        line = f"- [ ] **{title.strip()}** — {' · '.join(details)}"
        new_body, _added = append_list_items(body, "Pendientes", [line])
        target.write_text(_render_markdown(meta, new_body), encoding="utf-8")
        self.vault_service._git_commit_if_dirty(f"librarian: add reminder #{reminder_id}")
        return rel

    def _mark_obsidian_reminder_done(self, reminder_id: int, title: str) -> None:
        target = self.vault_service._resolve_safe_path(REMINDERS_NOTE_PATH)
        if not target.exists():
            return
        raw = target.read_text(encoding="utf-8", errors="replace")
        meta, body = _parse_frontmatter(raw)
        lines = body.splitlines()
        changed = False
        # Match by id only: matching by title substring ticked unrelated reminders
        # ("Llamar" also completed "Llamar al banco").
        id_marker = f"(#{reminder_id})"
        updated_lines: list[str] = []
        for line in lines:
            if line.lstrip().startswith("- [ ]") and id_marker in line:
                updated_lines.append(line.replace("- [ ]", "- [x]", 1))
                changed = True
            else:
                updated_lines.append(line)

        if changed:
            self.vault_service._git_backup_before_write(f"complete reminder #{reminder_id}")
            meta["updated"] = date.today().isoformat()
            target.write_text(_render_markdown(meta, "\n".join(updated_lines)), encoding="utf-8")
            self.vault_service._git_commit_if_dirty(f"librarian: complete reminder #{reminder_id}")

    def create_reminder(
        self,
        title: str,
        due_at: str = "",
        notes: str = "",
        sync_to_personal_calendar: bool = True,
        notify_before_minutes: int = 0,
    ) -> dict[str, Any]:
        """Create a reminder in SQLite + Obsidian and optionally sync it to Javi's personal calendar.

        Rejects due dates in the past, returns the existing reminder instead of a duplicate
        (same title, due within ±5 min) and notifies at the exact time unless
        `notify_before_minutes` asks for advance notice.
        """
        clean_title = title.strip()
        if not clean_title:
            return {"status": "error", "message": "El título del recordatorio no puede estar vacío."}

        due_dt: datetime | None = None
        is_date_only = False
        if due_at.strip():
            try:
                due_dt, is_date_only = _parse_due_at(due_at, self.timezone_name)
            except ValueError:
                return {
                    "status": "error",
                    "message": "Formato de fecha inválido en due_at. Usa ISO 'AAAA-MM-DDTHH:MM:SS' o 'AAAA-MM-DD'.",
                }

        if due_dt is not None:
            now = datetime.now(ZoneInfo(self.timezone_name))
            in_past = due_dt.date() < now.date() if is_date_only else due_dt < now - PAST_GRACE
            if in_past:
                return {
                    "status": "error",
                    "error": "due_in_past",
                    "due_at": due_dt.isoformat(),
                    "now": now.isoformat(timespec="minutes"),
                    "message": (
                        f"La fecha {due_dt.strftime('%Y-%m-%d %H:%M')} ya ha pasado (ahora es "
                        f"{now.strftime('%Y-%m-%d %H:%M')}). No he creado el recordatorio: recalcula la fecha a partir de "
                        "la fecha de hoy (año incluido) y vuelve a llamar; si no está claro qué día quiere, pregúntaselo."
                    ),
                }

        duplicate = self._find_duplicate(clean_title, due_dt)
        if duplicate is not None:
            return {
                "status": "already_exists",
                "reminder": duplicate,
                "message": (
                    "Ya existía un recordatorio pendiente igual (mismo título y hora); no he creado otro. "
                    "Díselo al usuario."
                ),
            }

        due_iso = due_dt.isoformat() if due_dt else ""
        calendar_event_id = ""
        calendar_result: dict[str, Any] | None = None

        if due_dt is not None and sync_to_personal_calendar and self.calendar_service is not None:
            # Reminders ALWAYS go to Javi's personal calendar (never the one shared with María).
            picker = getattr(self.calendar_service, "personal_calendar", None)
            if callable(picker):
                personal_cal = picker()["id"]
            else:
                personal_cal = self.calendar_service.calendars[0]["name"] if getattr(self.calendar_service, "calendars", None) else ""
            end_dt = due_dt + timedelta(minutes=30)
            try:
                cal_res = self.calendar_service.create_event(
                    title=f"🔔 {clean_title}",
                    start_iso=due_dt.isoformat(),
                    end_iso=end_dt.isoformat(),
                    description=notes.strip() or "Recordatorio creado desde Aitor (Bibliotecario).",
                    calendar_name=personal_cal,
                    allow_overlap=True,
                    # Popup on the phone at the exact time: never the calendar's default e-mail.
                    avisos=[{"method": "popup", "minutes": max(0, int(notify_before_minutes))}],
                )
                calendar_result = cal_res
                if cal_res.get("status") == "created":
                    calendar_event_id = str(cal_res.get("event", {}).get("id", ""))
            except Exception as exc:
                logger.warning("Failed syncing reminder to personal calendar: %s", exc)
                calendar_result = {"status": "error", "message": str(exc)}

        reminder = self.db.create_reminder(
            title=clean_title,
            notes=notes.strip(),
            due_at=due_iso,
            notify_before_minutes=max(0, int(notify_before_minutes)),
            obsidian_path=REMINDERS_NOTE_PATH,
            calendar_event_id=calendar_event_id,
        )
        human_due = (
            due_dt.strftime("%Y-%m-%d" if is_date_only else "%Y-%m-%d %H:%M")
            if due_dt
            else "sin fecha"
        )
        obs_path = self._append_reminder_to_obsidian(reminder["id"], clean_title, human_due, notes)

        return {
            "status": "created",
            "reminder": reminder,
            "obsidian_path": obs_path,
            "calendar_synced": bool(calendar_event_id),
            "calendar_result": calendar_result,
        }

    def _find_duplicate(self, title: str, due_dt: datetime | None) -> dict[str, Any] | None:
        key = title.strip().casefold()
        for rem in self.db.list_reminders(status="pending"):
            if str(rem.get("title") or "").strip().casefold() != key:
                continue
            raw_due = str(rem.get("due_at") or "").strip()
            if due_dt is None or not raw_due:
                if due_dt is None and not raw_due:
                    return rem
                continue
            try:
                other, _ = _parse_due_at(raw_due, self.timezone_name)
            except ValueError:
                continue
            if other is not None and abs(other - due_dt) <= DUPLICATE_WINDOW:
                return rem
        return None

    def list_reminders(self, status: str = "pending") -> dict[str, Any]:
        """List reminders filtered by status ('pending', 'notified', 'done', or '' for all)."""
        clean_status = status.strip().lower()
        if clean_status == "all":
            clean_status = ""
        items = self.db.list_reminders(status=clean_status)
        return {"status": "ok", "filter": clean_status or "all", "count": len(items), "reminders": items}

    def complete_reminder(self, reminder_id_or_title: str) -> dict[str, Any]:
        """Mark a reminder done in SQLite and tick its checkbox in Obsidian."""
        updated = self.db.complete_reminder(reminder_id_or_title)
        if not updated:
            return {"status": "not_found", "query": reminder_id_or_title}
        self._mark_obsidian_reminder_done(int(updated["id"]), str(updated["title"]))
        return {"status": "completed", "reminder": updated}

    async def check_and_dispatch_due_items(
        self,
        telegram_send_fn: Callable[[str], Awaitable[Any] | Any] | None = None,
    ) -> dict[str, Any]:
        """Check due reminders + upcoming personal calendar events and emit Web Inbox + Telegram alerts."""
        tz = ZoneInfo(self.timezone_name)
        now = datetime.now(tz)
        dispatched: list[dict[str, Any]] = []

        # 1. Check due pending reminders
        for rem in self.db.list_reminders(status="pending"):
            raw_due = str(rem.get("due_at") or "").strip()
            if not raw_due:
                continue
            try:
                due_dt, _ = _parse_due_at(raw_due, self.timezone_name)
            except ValueError:
                continue
            if due_dt is None:
                continue

            lead_min = max(0, int(rem.get("notify_before_minutes") or 0))
            trigger_at = due_dt - timedelta(minutes=lead_min)
            if now < trigger_at:
                continue

            self.db.mark_reminder_notified(int(rem["id"]))
            when_label = due_dt.strftime("%d/%m %H:%M")
            title = f"Recordatorio: {rem['title']}"
            body_parts = [f"Programado para las {when_label}."]
            if rem.get("notes"):
                body_parts.append(str(rem["notes"]))
            body = " ".join(body_parts)

            msg = f"🔔 *{title}*\n{body}"
            notif, tg_now = self._emit(
                topic="recordatorios", urgency=1, title=title, body=body, kind="reminder",
                source_agent="librarian", telegram_text=msg, reminder_id=int(rem["id"]),
                link_path=str(rem.get("obsidian_path") or REMINDERS_NOTE_PATH),
            )
            if notif is not None:
                dispatched.append(notif)
            if telegram_send_fn is not None and tg_now:
                await self._deliver_telegram(telegram_send_fn, msg)

        # 2. Check upcoming events in Javi's personal calendar (Principal)
        if self.calendar_service is not None and getattr(self.calendar_service, "calendars", None):
            personal_cal_id = self.calendar_service.calendars[0]["id"]
            try:
                # Google Calendar is a blocking HTTP call: run it off the event loop so a slow
                # API doesn't freeze Telegram polling and the web server every 45 s.
                list_kwargs = {
                    "start_iso": (now - timedelta(minutes=2)).isoformat(),
                    "end_iso": (now + timedelta(minutes=20)).isoformat(),
                    "max_results": 20,
                    "calendar_id": personal_cal_id,
                }
                try:
                    upcoming = await asyncio.to_thread(self.calendar_service.list_events, **list_kwargs)
                except Exception as first_exc:
                    if not _is_stale_connection_error(first_exc):
                        raise
                    # httplib2 reused a connection the server already closed (Broken pipe /
                    # SSL EOF): drop the cached client and retry once with a fresh one.
                    logger.info("Calendar proactive check: conexión caducada (%s); reconectando.", first_exc)
                    cal_svc = self.calendar_service

                    def _fresh_list() -> dict[str, Any]:
                        # Reset inside the worker thread: the cached client is thread-local.
                        _reset_google_client(cal_svc)
                        return cal_svc.list_events(**list_kwargs)

                    upcoming = await asyncio.to_thread(_fresh_list)
                for ev in upcoming.get("events", []):
                    start_raw = str(ev.get("start") or "").strip()
                    if not start_raw or re.fullmatch(r"\d{4}-\d{2}-\d{2}", start_raw):
                        continue
                    try:
                        ev_start, _ = _parse_due_at(start_raw, self.timezone_name)
                    except ValueError:
                        continue
                    if ev_start is None:
                        continue
                    delta_min = (ev_start - now).total_seconds() / 60.0
                    if delta_min < -2 or delta_min > 15:
                        continue

                    ev_title = str(ev.get("title") or "(Sin título)")
                    if ev_title.startswith("🔔 "):
                        # Skip calendar duplicates created by reminders already tracked above
                        continue

                    uid = f"cal:{ev.get('id')}:{start_raw}"
                    if self.db.has_event_notification(uid):
                        continue

                    mins_rounded = max(0, round(delta_min))
                    when_label = ev_start.strftime("%H:%M")
                    body = (
                        f"Empieza en {mins_rounded} min ({when_label})"
                        if mins_rounded > 0
                        else f"Empieza ahora ({when_label})"
                    )
                    if ev.get("location"):
                        body += f" · 📍 {ev['location']}"

                    tg_msg = f"📅 *Agenda próxima: {ev_title}*\n{body}"
                    notif, tg_now = self._emit(
                        topic="agenda", urgency=1, title=f"Agenda: {ev_title}", body=body, kind="calendar",
                        source_agent="calendar", telegram_text=tg_msg, event_uid=uid,
                    )
                    if notif is not None:
                        dispatched.append(notif)
                    if telegram_send_fn is not None and tg_now:
                        await self._deliver_telegram(telegram_send_fn, tg_msg)
            except Exception as exc:
                logger.warning("Calendar proactive check skipped: %s", exc)

        self._run_attention_tick()
        return {"checked_at": now.isoformat(), "dispatched_count": len(dispatched), "notifications": dispatched}

    def _run_attention_tick(self) -> None:
        """Commitments lifecycle first (it may queue alerts), then release whatever is due. Never raises."""
        if self.commitments is not None:
            try:
                self.commitments.due_alerts()
            except Exception:  # noqa: BLE001
                logger.exception("Commitments lifecycle tick failed")
        if self.attention is not None:
            try:
                self.attention.flush_due()
            except Exception:  # noqa: BLE001
                logger.exception("Attention flush tick failed")

    async def _deliver_telegram(
        self,
        telegram_send_fn: Callable[[str], Awaitable[Any] | Any],
        text: str,
    ) -> None:
        try:
            res = telegram_send_fn(text)
            if inspect.isawaitable(res):
                await res
        except Exception as exc:
            logger.warning("Proactive Telegram send failed: %s", exc)

    async def run_loop(
        self,
        telegram_send_fn: Callable[[str], Awaitable[Any] | Any] | None = None,
        interval_seconds: float = 45.0,
        on_tick: Callable[[], Awaitable[Any] | Any] | None = None,
    ) -> None:
        """Background monitor running inside the asyncio loop alongside Telegram + Web."""
        logger.info("Proactive Reminder & Notification monitor started (every %ss).", interval_seconds)
        while True:
            try:
                result = await self.check_and_dispatch_due_items(telegram_send_fn=telegram_send_fn)
                if result["dispatched_count"]:
                    logger.info("Dispatched %s proactive notifications.", result["dispatched_count"])
                if on_tick is not None:
                    tick_res = on_tick()
                    if inspect.isawaitable(tick_res):
                        await tick_res
            except asyncio.CancelledError:
                logger.info("Proactive Reminder monitor stopping.")
                raise
            except Exception:
                logger.exception("Error inside Proactive Reminder monitor iteration.")
            await asyncio.sleep(interval_seconds)

    def build_tools(self) -> list[ToolSpec]:
        """Expose reminder management tools to Aitor (and optionally orchestrator)."""
        return [
            ToolSpec(
                name="create_reminder",
                description=(
                    "Crea un recordatorio unificado: lo guarda en Obsidian (Recordatorios/Recordatorios.md), "
                    "lo programa en la base de avisos proactivos (Telegram + Buzón Web) y, si tiene fecha/hora "
                    "y sync_to_personal_calendar=true, lo añade al calendario personal (solo con notificación, sin correo). "
                    "Si ya hay uno pendiente igual (mismo título y hora ±5 min) devuelve `already_exists` y no duplica."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "title": {"type": "string", "description": "Texto del recordatorio (ej: 'Llamar al dentista')."},
                        "due_at": {
                            "type": "string",
                            "description": (
                                "Fecha u hora opcional en ISO ('2026-12-10T18:30:00' o '2026-12-10'). Vacío = sin fecha fija. "
                                "Debe ser futura: calcúlala desde la fecha de hoy (año incluido); una fecha pasada se rechaza."
                            ),
                        },
                        "notes": {"type": "string", "description": "Detalles adicionales opcionales."},
                        "sync_to_personal_calendar": {
                            "type": "boolean",
                            "description": "Si true (por defecto) y hay due_at, crea además el aviso en el calendario personal.",
                        },
                        "notify_before_minutes": {
                            "type": "integer",
                            "description": (
                                "Minutos de antelación del aviso (Telegram, Buzón Web y notificación del calendario). "
                                "Por defecto 0 = avisa a la hora exacta; pon otro valor SOLO si el usuario pide que le avises antes."
                            ),
                        },
                    },
                    "required": ["title"],
                },
                func=self.create_reminder,
            ),
            ToolSpec(
                name="list_reminders",
                description="Lista los recordatorios guardados ('pending', 'notified', 'done' o 'all').",
                parameters={
                    "type": "object",
                    "properties": {
                        "status": {
                            "type": "string",
                            "description": "Filtro de estado: 'pending' (por defecto), 'notified', 'done' o 'all'.",
                        }
                    },
                },
                func=self.list_reminders,
            ),
            ToolSpec(
                name="complete_reminder",
                description="Marca un recordatorio como completado en SQLite y tacha su casilla en Obsidian.",
                parameters={
                    "type": "object",
                    "properties": {
                        "reminder_id_or_title": {
                            "type": "string",
                            "description": "ID numérico (ej: '3') o parte del título del recordatorio.",
                        }
                    },
                    "required": ["reminder_id_or_title"],
                },
                func=self.complete_reminder,
            ),
        ]


_STALE_CONNECTION_MARKERS = (
    "broken pipe",
    "unexpected_eof",
    "unexpected eof",
    "eof occurred",
    "connection reset",
    "connection aborted",
    "remote end closed",
    "record_layer_failure",
)


def _is_stale_connection_error(exc: BaseException) -> bool:
    """True for errors caused by a reused HTTP connection that the server already closed."""
    import ssl

    if isinstance(exc, (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, ssl.SSLError)):
        return True
    low = str(exc).lower()
    return any(m in low for m in _STALE_CONNECTION_MARKERS)


def _reset_google_client(service: Any) -> None:
    """Drop a Google API service's cached client so the next call opens a fresh connection."""
    reset = getattr(service, "reset_api_client", None)
    if callable(reset):
        try:
            reset()
            return
        except Exception:  # noqa: BLE001
            logger.debug("reset_api_client falló; limpiando atributos a mano", exc_info=True)
    if hasattr(service, "_service"):
        try:
            service._service = None
        except Exception:  # noqa: BLE001
            pass
    tl = getattr(service, "_thread_local", None)
    if tl is not None and hasattr(tl, "service"):
        try:
            del tl.service
        except AttributeError:
            pass
