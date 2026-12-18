"""Attention policy: one gate for everything Ian pushes at the user (inbox, web push, Telegram, digests).

Deterministic code only (no LLM). Every proactive emitter calls :meth:`AttentionPolicy.notify` with a
topic and an urgency; the policy decides whether it goes out now, waits for the end of quiet hours,
joins the next digest, or stays inbox-only:

* **P1 critical** - immediate, always (ignores quiet hours, the daily push cap and conversation holds).
* **P2 important** - immediate outside quiet hours; queued until quiet hours end otherwise.
* **P3 normal** - joins the next digest (``digest_times``).
* **P4 info** - inbox only, no push and no Telegram.

On top of that: ``dedupe_key`` (same key within 24 h = duplicate), ``coalesce_key`` (queued items with
the same key become one line), a daily cap of non-critical pushes (``max_push_per_day``), a short hold
while the user is mid-conversation, snooze, and per-topic useful/noise feedback that demotes a noisy
topic one level on its own (and promotes it back when the user starts marking items useful).

Every item gets an inbox row immediately (``notifications``) so the web inbox always shows it; queued
items just skip the push listener until they are released by :meth:`AttentionPolicy.flush_due`
(called from the 45 s monitor tick).
"""

from __future__ import annotations

import asyncio
import inspect
import logging
import re
import threading
from datetime import datetime, time as dtime, timedelta, timezone
from enum import IntEnum
from typing import Any, Callable
from zoneinfo import ZoneInfo

from src.core.database import Database

logger = logging.getLogger(__name__)

DEDUPE_WINDOW = timedelta(hours=24)
# A user message this recent means "we are talking right now": non-critical pushes wait a moment.
CONVERSATION_WINDOW = timedelta(minutes=2)
# ...but never longer than this past their due time (the user may chat for an hour).
MAX_CONVERSATION_HOLD = timedelta(minutes=10)
# Feedback loop: look at the last N votes of a topic; >= MIN votes and >= ratio noise demotes it.
FEEDBACK_WINDOW = 10
FEEDBACK_MIN_VOTES = 5
FEEDBACK_NOISE_RATIO = 0.7

DEFAULT_QUIET_HOURS = "23:00-07:30"
DEFAULT_DIGEST_TIMES = "09:00,18:00"
DEFAULT_MAX_PUSH_PER_DAY = 10

SETTING_TOPIC_LEVELS = "attention_topic_levels"
SETTING_MUTED_TOPICS = "attention_muted_topics"
SETTING_PUSH_COUNT = "attention_push_count"

TOPIC_LABELS = {
    "correo": "Correo",
    "viajes": "Viajes",
    "clima": "Clima",
    "entrenos": "Entrenos",
    "recordatorios": "Recordatorios",
    "agenda": "Agenda",
    "gastos": "Gastos",
    "ubicacion": "Ubicación",
    "diario": "Diario",
    "jardineria": "Jardinería",
    "tareas": "Tareas programadas",
    "schedule": "Tareas programadas",
    "compromisos": "Compromisos",
}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS attention_queue (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    notification_id INTEGER,
    topic TEXT NOT NULL DEFAULT '',
    urgency INTEGER NOT NULL DEFAULT 3,
    title TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    coalesce_key TEXT NOT NULL DEFAULT '',
    telegram INTEGER NOT NULL DEFAULT 0,
    telegram_text TEXT NOT NULL DEFAULT '',
    link_path TEXT NOT NULL DEFAULT '',
    mode TEXT NOT NULL DEFAULT 'digest',
    deliver_after TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'queued',
    created_at TEXT NOT NULL,
    released_at TEXT NOT NULL DEFAULT '',
    digest_notification_id INTEGER
);
CREATE INDEX IF NOT EXISTS idx_attention_queue_state ON attention_queue(state, deliver_after);

CREATE TABLE IF NOT EXISTS attention_feedback (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    notification_id INTEGER NOT NULL,
    topic TEXT NOT NULL DEFAULT '',
    useful INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_attention_feedback_topic ON attention_feedback(topic, id);
"""


class Urgency(IntEnum):
    """P1 critical .. P4 info."""

    P1 = 1
    P2 = 2
    P3 = 3
    P4 = 4


def coerce_urgency(value: Any) -> int:
    """Accept 1-4, ``Urgency`` or 'P1'..'P4' (anything else -> P3)."""
    if isinstance(value, str):
        match = re.fullmatch(r"\s*[pP]?([1-4])\s*", value)
        value = int(match.group(1)) if match else 3
    try:
        return max(1, min(4, int(value)))
    except (TypeError, ValueError):
        return 3


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def _parse_iso(raw: str) -> datetime | None:
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _parse_hhmm(raw: str) -> dtime | None:
    match = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", raw or "")
    if not match:
        return None
    h, m = int(match.group(1)), int(match.group(2))
    return dtime(h, m) if 0 <= h <= 23 and 0 <= m <= 59 else None


def parse_quiet_hours(spec: str) -> tuple[dtime, dtime] | None:
    """'23:00-07:30' -> (start, end); 'off'/''/garbage -> None (no quiet hours)."""
    raw = (spec or "").strip().lower()
    if not raw or raw in {"off", "none", "no", "0"}:
        return None
    parts = re.split(r"\s*[-–]\s*", raw)
    if len(parts) != 2:
        return None
    start, end = _parse_hhmm(parts[0]), _parse_hhmm(parts[1])
    if start is None or end is None or start == end:
        return None
    return start, end


def parse_digest_times(spec: str) -> list[dtime]:
    out = sorted({t for t in (_parse_hhmm(p) for p in (spec or "").split(",")) if t is not None})
    return out


def in_quiet_hours(local: datetime, quiet: tuple[dtime, dtime] | None) -> bool:
    """True when ``local`` falls inside the quiet window (the window may cross midnight)."""
    if quiet is None:
        return False
    start, end = quiet
    t = local.timetz().replace(tzinfo=None)
    if start < end:
        return start <= t < end
    return t >= start or t < end


def quiet_hours_end(local: datetime, quiet: tuple[dtime, dtime] | None) -> datetime:
    """First local instant at/after ``local`` that is outside quiet hours."""
    if quiet is None or not in_quiet_hours(local, quiet):
        return local
    _start, end = quiet
    candidate = datetime.combine(local.date(), end, tzinfo=local.tzinfo)
    if candidate <= local:
        candidate += timedelta(days=1)
    return candidate


def _topic_label(topic: str) -> str:
    head = (topic or "").split(":", 1)[0].strip().lower()
    if not head:
        return "Otros"
    return TOPIC_LABELS.get(head, head[:1].upper() + head[1:])


def _short(text: str, limit: int) -> str:
    one = " ".join((text or "").split())
    return one if len(one) <= limit else one[: limit - 1].rstrip() + "…"


class AttentionPolicy:
    """Decides if/when/how each proactive item reaches the user. Thread-safe."""

    def __init__(
        self,
        db: Database,
        *,
        settings: Any | None = None,
        telegram_send: Callable[[str], Any] | None = None,
        clock: Callable[[], datetime] | None = None,
        tz: Any | None = None,
    ) -> None:
        self.db = db
        self.settings = settings
        self._telegram_send = telegram_send
        self._telegram_loop: asyncio.AbstractEventLoop | None = None
        self._clock = clock
        self._tz_arg = tz
        self._lock = threading.RLock()
        db.ensure_schema(_SCHEMA)

    # ------------------------------------------------------------------ wiring / config

    def set_telegram_sender(
        self, fn: Callable[[str], Any] | None, loop: asyncio.AbstractEventLoop | None = None
    ) -> None:
        """Late binding (main.py): ``fn(text)`` may be sync or async; ``loop`` is the bot's event loop."""
        self._telegram_send = fn
        self._telegram_loop = loop

    def _now(self) -> datetime:
        now = self._clock() if self._clock is not None else datetime.now(timezone.utc)
        return now if now.tzinfo else now.replace(tzinfo=timezone.utc)

    def _tz(self) -> Any:
        arg = self._tz_arg() if callable(self._tz_arg) else self._tz_arg
        if arg is not None:
            return ZoneInfo(arg) if isinstance(arg, str) else arg
        from src.core.user_location import effective_timezone

        fallback = str(getattr(self.settings, "timezone", "") or "Europe/Madrid")
        try:
            return ZoneInfo(effective_timezone(fallback))
        except Exception:  # noqa: BLE001
            return timezone.utc

    def _config(self, rs: dict[str, Any]) -> dict[str, Any]:
        """Quiet hours / digest times / push cap: runtime overrides win over Settings, then defaults."""
        def pick(key: str, default: Any) -> Any:
            if rs.get(key) not in (None, ""):
                return rs[key]
            val = getattr(self.settings, key, None) if self.settings is not None else None
            return default if val in (None, "") else val

        try:
            cap = int(pick("max_push_per_day", DEFAULT_MAX_PUSH_PER_DAY))
        except (TypeError, ValueError):
            cap = DEFAULT_MAX_PUSH_PER_DAY
        digest = parse_digest_times(str(pick("digest_times", DEFAULT_DIGEST_TIMES))) or parse_digest_times(
            DEFAULT_DIGEST_TIMES
        )
        return {
            "quiet": parse_quiet_hours(str(pick("quiet_hours", DEFAULT_QUIET_HOURS))),
            "digest": digest,
            "cap": max(1, cap),
        }

    # ------------------------------------------------------------------ time helpers

    def _next_digest(self, local_now: datetime, cfg: dict[str, Any]) -> datetime:
        """Next digest instant after ``local_now`` that is not inside quiet hours (local aware)."""
        for offset in range(0, 4):
            day = local_now.date() + timedelta(days=offset)
            for slot in cfg["digest"]:
                cand = datetime.combine(day, slot, tzinfo=local_now.tzinfo)
                if cand <= local_now:
                    continue
                return quiet_hours_end(cand, cfg["quiet"])
        return quiet_hours_end(local_now + timedelta(hours=1), cfg["quiet"])

    def _last_user_message_at(self) -> datetime | None:
        try:
            with self.db.transaction() as conn:
                row = conn.execute(
                    "SELECT created_at FROM messages WHERE role = 'user' AND session_id NOT LIKE 'schedule:%' "
                    "ORDER BY id DESC LIMIT 1"
                ).fetchone()
        except Exception:  # noqa: BLE001 - never block a notification on a lookup
            logger.debug("No se pudo leer el último mensaje del usuario", exc_info=True)
            return None
        return _parse_iso(str(row["created_at"])) if row else None

    def conversation_active(self, now: datetime | None = None) -> bool:
        """True if the user wrote in any session within the last 2 minutes."""
        now = now or self._now()
        last = self._last_user_message_at()
        return last is not None and timedelta(0) <= now - last < CONVERSATION_WINDOW

    # ------------------------------------------------------------------ topic levels / mute

    @staticmethod
    def _levels(rs: dict[str, Any]) -> dict[str, int]:
        raw = rs.get(SETTING_TOPIC_LEVELS)
        return {str(k): int(v) for k, v in raw.items()} if isinstance(raw, dict) else {}

    def effective_urgency(self, topic: str, urgency: Any, rs: dict[str, Any] | None = None) -> int:
        """Base urgency after feedback demotion (P1 is never demoted)."""
        base = coerce_urgency(urgency)
        if base == 1:
            return 1
        rs = rs if rs is not None else self.db.get_runtime_settings()
        return min(4, base + max(0, self._levels(rs).get((topic or "").strip(), 0)))

    def mute_topic(self, topic: str) -> None:
        with self._lock:
            muted = {str(t) for t in (self.db.get_runtime_settings().get(SETTING_MUTED_TOPICS) or [])}
            muted.add(topic.strip())
            self.db.set_runtime_settings({SETTING_MUTED_TOPICS: sorted(muted)})

    def unmute_topic(self, topic: str) -> None:
        with self._lock:
            muted = {str(t) for t in (self.db.get_runtime_settings().get(SETTING_MUTED_TOPICS) or [])}
            muted.discard(topic.strip())
            self.db.set_runtime_settings({SETTING_MUTED_TOPICS: sorted(muted)})

    # ------------------------------------------------------------------ push cap

    @staticmethod
    def _push_count(rs: dict[str, Any], local_day: str) -> int:
        raw = rs.get(SETTING_PUSH_COUNT)
        if isinstance(raw, dict) and raw.get("day") == local_day:
            try:
                return int(raw.get("n") or 0)
            except (TypeError, ValueError):
                return 0
        return 0

    def _bump_push(self, local_day: str) -> None:
        count = self._push_count(self.db.get_runtime_settings(), local_day) + 1
        self.db.set_runtime_settings({SETTING_PUSH_COUNT: {"day": local_day, "n": count}})

    def pushes_today(self, now: datetime | None = None) -> int:
        local_day = (now or self._now()).astimezone(self._tz()).date().isoformat()
        return self._push_count(self.db.get_runtime_settings(), local_day)

    # ------------------------------------------------------------------ telegram

    def _send_telegram(self, text: str) -> bool:
        fn = self._telegram_send
        if fn is None or not (text or "").strip():
            return False
        try:
            res = fn(text)
            if inspect.isawaitable(res):
                self._run_awaitable(res)
            return True
        except Exception as exc:  # noqa: BLE001
            logger.warning("Attention Telegram delivery failed: %s", exc)
            return False

    def _run_awaitable(self, aw: Any) -> None:
        async def _await() -> None:
            try:
                await aw
            except Exception as exc:  # noqa: BLE001
                logger.warning("Attention Telegram delivery failed: %s", exc)

        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is not None:
            running.create_task(_await())
            return
        loop = self._telegram_loop
        if loop is not None and loop.is_running():
            asyncio.run_coroutine_threadsafe(_await(), loop)
            return
        asyncio.run(_await())

    # ------------------------------------------------------------------ notify

    def _find_recent_dedupe(self, key: str, now: datetime) -> int | None:
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT id, created_at FROM notifications WHERE dedupe_key = ? ORDER BY id DESC LIMIT 1", (key,)
            ).fetchone()
        if not row:
            return None
        created = _parse_iso(str(row["created_at"]))
        return int(row["id"]) if created is not None and created >= now - DEDUPE_WINDOW else None

    def _enqueue(
        self,
        *,
        notification_id: int,
        topic: str,
        urgency: int,
        title: str,
        body: str,
        coalesce_key: str,
        telegram: bool,
        telegram_text: str,
        link_path: str,
        mode: str,
        deliver_after: datetime,
        now: datetime,
    ) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO attention_queue (notification_id, topic, urgency, title, body, coalesce_key, telegram, "
                "telegram_text, link_path, mode, deliver_after, state, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'queued', ?)",
                (
                    notification_id, topic, urgency, title.strip(), body.strip(), coalesce_key, int(bool(telegram)),
                    telegram_text, link_path, mode, _iso(deliver_after), _iso(now),
                ),
            )

    def notify(
        self,
        *,
        topic: str,
        urgency: Any,
        title: str,
        body: str,
        kind: str = "system",
        source_agent: str = "",
        link_path: str = "",
        reminder_id: int | None = None,
        event_uid: str = "",
        dedupe_key: str = "",
        coalesce_key: str = "",
        telegram: bool = True,
        telegram_text: str | None = None,
        caller_delivers_telegram: bool = False,
    ) -> dict[str, Any]:
        """Route one proactive item. Returns ``{"status", "notification_id", "deliver_after", ...}``.

        ``status``: ``delivered`` (inbox row now; pushed unless inbox-only), ``queued`` (inbox row now,
        push/Telegram later via :meth:`flush_due`), ``duplicate`` (same ``dedupe_key`` within 24 h) or
        ``muted`` (topic muted by the user; nothing stored). Extra keys: ``urgency`` (effective),
        ``channel`` (``push``/``inbox``/``queue``), ``notification`` (the inbox row), ``telegram_sent``
        and ``telegram_due`` (True when the caller asked to deliver Telegram itself with
        ``caller_delivers_telegram=True`` and the item went out now).
        """
        topic = (topic or "").strip()
        title = (title or "").strip()
        body = (body or "").strip()
        tg_text = (telegram_text if telegram_text is not None else f"{title}\n\n{body}").strip()
        with self._lock:
            now = self._now()
            rs = self.db.get_runtime_settings()
            base = coerce_urgency(urgency)
            eff = self.effective_urgency(topic, base, rs)
            result: dict[str, Any] = {
                "status": "delivered", "notification_id": None, "deliver_after": None, "urgency": eff,
                "channel": "inbox", "notification": None, "telegram_sent": False, "telegram_due": False,
            }

            if dedupe_key:
                existing = self._find_recent_dedupe(dedupe_key, now)
                if existing is not None:
                    return {**result, "status": "duplicate", "notification_id": existing}
            if base != 1 and topic and topic in {str(t) for t in (rs.get(SETTING_MUTED_TOPICS) or [])}:
                return {**result, "status": "muted"}

            cfg = self._config(rs)
            tz = self._tz()
            local = now.astimezone(tz)
            local_day = local.date().isoformat()

            queue_mode = ""
            deliver_after: datetime | None = None
            push_now = False
            if eff == 1:
                push_now = True
            elif eff == 4:
                result["channel"] = "inbox"
            elif eff == 3:
                queue_mode, deliver_after = "digest", self._next_digest(local, cfg)
            else:  # P2
                if in_quiet_hours(local, cfg["quiet"]):
                    queue_mode, deliver_after = "individual", quiet_hours_end(local, cfg["quiet"])
                elif self._push_count(rs, local_day) >= cfg["cap"]:
                    # Cap reached: the excess becomes digest material instead of another buzz.
                    queue_mode, deliver_after = "digest", self._next_digest(local, cfg)
                else:
                    last = self._last_user_message_at()
                    if last is not None and timedelta(0) <= now - last < CONVERSATION_WINDOW:
                        queue_mode, deliver_after = "individual", last + CONVERSATION_WINDOW
                    else:
                        push_now = True

            notification = self.db.create_notification(
                title=title,
                body=body,
                kind=kind,
                source_agent=source_agent or "attention",
                reminder_id=reminder_id,
                event_uid=event_uid,
                link_path=link_path,
                push=push_now,
                urgency=eff,
                topic=topic,
                dedupe_key=dedupe_key,
            )
            nid = int(notification["id"])
            result["notification_id"] = nid
            result["notification"] = notification

            if queue_mode and deliver_after is not None:
                self._enqueue(
                    notification_id=nid, topic=topic, urgency=eff, title=title, body=body,
                    coalesce_key=coalesce_key, telegram=telegram,telegram_text=tg_text,
                    link_path=link_path, mode=queue_mode, deliver_after=deliver_after, now=now,
                )
                result.update(status="queued", channel="queue", deliver_after=_iso(deliver_after))
                return result

            if push_now:
                result["channel"] = "push"
                if eff != 1:
                    self._bump_push(local_day)
                if telegram:
                    if caller_delivers_telegram:
                        result["telegram_due"] = True
                    else:
                        result["telegram_sent"] = self._send_telegram(tg_text)
            return result

    # ------------------------------------------------------------------ flush

    def _queued_rows(self, now: datetime) -> list[dict[str, Any]]:
        with self.db.transaction() as conn:
            rows = conn.execute("SELECT * FROM attention_queue WHERE state = 'queued' ORDER BY id").fetchall()
        out = []
        for r in rows:
            due = _parse_iso(str(r["deliver_after"]))
            if due is not None and due <= now:
                out.append(dict(r))
        return out

    def pending(self) -> list[dict[str, Any]]:
        """All queued (not yet released) items, oldest first."""
        with self.db.transaction() as conn:
            return [dict(r) for r in conn.execute("SELECT * FROM attention_queue WHERE state = 'queued' ORDER BY id")]

    def _set_state(self, ids: list[int], state: str, now: datetime, digest_id: int | None = None) -> None:
        if not ids:
            return
        marks = ",".join("?" for _ in ids)
        with self.db.transaction() as conn:
            conn.execute(
                f"UPDATE attention_queue SET state = ?, released_at = ?, digest_notification_id = ? "
                f"WHERE id IN ({marks})",
                (state, _iso(now), digest_id, *ids),
            )

    def _retarget(self, row_id: int, mode: str, deliver_after: datetime) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE attention_queue SET mode = ?, deliver_after = ? WHERE id = ?",
                (mode, _iso(deliver_after), row_id),
            )

    @staticmethod
    def _group_by_coalesce(rows: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
        """Rows sharing a non-empty coalesce_key form one group (order of first appearance)."""
        groups: list[list[dict[str, Any]]] = []
        index: dict[str, int] = {}
        for r in rows:
            key = str(r.get("coalesce_key") or "")
            if key and key in index:
                groups[index[key]].append(r)
                continue
            if key:
                index[key] = len(groups)
            groups.append([r])
        return groups

    def flush_due(self, now: datetime | None = None) -> list[dict[str, Any]]:
        """Release what is due. Idempotent: released items never come out twice.

        Individual items (P2 held by quiet hours or a conversation, snoozes) are pushed one by one; items
        due for a digest become ONE ``digest`` notification grouped by topic. While the user is chatting
        (or inside quiet hours, for digests) releases wait, at most 10 minutes past their due time.
        """
        released: list[dict[str, Any]] = []
        with self._lock:
            now = now or self._now()
            if now.tzinfo is None:
                now = now.replace(tzinfo=timezone.utc)
            rs = self.db.get_runtime_settings()
            cfg = self._config(rs)
            local = now.astimezone(self._tz())
            local_day = local.date().isoformat()
            active = self.conversation_active(now)

            def hold(row: dict[str, Any]) -> bool:
                if not active:
                    return False
                due = _parse_iso(str(row["deliver_after"])) or now
                return now - due < MAX_CONVERSATION_HOLD

            due_rows = self._queued_rows(now)

            # --- individual pushes -------------------------------------------------------
            individual = [r for r in due_rows if r["mode"] in {"individual", "snooze"} and not hold(r)]
            if in_quiet_hours(local, cfg["quiet"]):
                # Still quiet (clock moved, or a snooze landed inside it): only snoozes the user asked for.
                individual = [r for r in individual if r["mode"] == "snooze"]
            pushes_used = self._push_count(rs, local_day)
            for group in self._group_by_coalesce(individual):
                head = group[-1]
                is_snooze = head["mode"] == "snooze"
                if not is_snooze and pushes_used >= cfg["cap"]:
                    for r in group:
                        self._retarget(int(r["id"]), "digest", self._next_digest(local, cfg))
                    continue
                notif = self.db.get_notification(int(head["notification_id"])) if head["notification_id"] else None
                self._set_state([int(r["id"]) for r in group], "released", now)
                if notif is None:
                    continue
                shown = dict(notif)
                if len(group) > 1:
                    shown["title"] = f"{shown.get('title', '')} (+{len(group) - 1} más)"
                self.db.push_notification(shown)
                if not is_snooze:
                    self._bump_push(local_day)
                    pushes_used += 1
                if head["telegram"]:
                    self._send_telegram(str(head["telegram_text"] or f"{head['title']}\n\n{head['body']}"))
                released.append(
                    {"type": "push", "notification_id": int(head["notification_id"] or 0), "count": len(group),
                     "mode": head["mode"], "topic": head["topic"]}
                )

            # --- digest ------------------------------------------------------------------
            digest_rows = [
                r for r in due_rows
                if r["mode"] == "digest" and not hold(r) and not in_quiet_hours(local, cfg["quiet"])
            ]
            if digest_rows:
                released.append(self._release_digest(digest_rows, now))
        return released

    def _release_digest(self, rows: list[dict[str, Any]], now: datetime) -> dict[str, Any]:
        by_topic: dict[str, list[list[dict[str, Any]]]] = {}
        for group in self._group_by_coalesce(rows):
            by_topic.setdefault(str(group[0]["topic"] or ""), []).append(group)

        def render(groups_by_topic: dict[str, list[list[dict[str, Any]]]]) -> str:
            blocks: list[str] = []
            for topic, groups in groups_by_topic.items():
                items = sum(len(g) for g in groups)
                lines = [f"{_topic_label(topic)} ({items})"]
                for g in groups:
                    first = g[-1]
                    text = _short(str(first["title"]), 110)
                    if len(g) > 1:
                        text += f" (+{len(g) - 1} más)"
                    elif first["body"]:
                        text += f" — {_short(str(first['body']), 90)}"
                    lines.append(f"• {text}")
                blocks.append("\n".join(lines))
            return "\n\n".join(blocks)

        body = render(by_topic)
        total = len(rows)
        digest = self.db.create_notification(
            title=f"📋 Resumen: {total} aviso{'s' if total != 1 else ''}",
            body=body,
            kind="digest",
            source_agent="attention",
            push=True,
            urgency=3,
            topic="digest",
        )
        self._set_state([int(r["id"]) for r in rows], "released", now, int(digest["id"]))
        tg_by_topic: dict[str, list[list[dict[str, Any]]]] = {}
        for topic, groups in by_topic.items():
            kept = [g for g in groups if any(r["telegram"] for r in g)]
            if kept:
                tg_by_topic[topic] = kept
        if tg_by_topic:
            self._send_telegram(f"📋 Resumen\n\n{render(tg_by_topic)}")
        return {
            "type": "digest", "notification_id": int(digest["id"]), "count": total,
            "topics": [t for t in by_topic], "members": [int(r["notification_id"] or 0) for r in rows],
        }

    # ------------------------------------------------------------------ snooze

    def snooze(self, notification_id: int, until: datetime | str) -> dict[str, Any]:
        """Hide-and-remind: the item comes back (push + Telegram if it had it) at ``until``."""
        when = _parse_iso(until) if isinstance(until, str) else until
        if when is None:
            return {"status": "error", "message": "Hora de snooze no válida."}
        if when.tzinfo is None:
            when = when.replace(tzinfo=self._tz())
        with self._lock:
            notif = self.db.get_notification(int(notification_id))
            if notif is None:
                return {"status": "not_found", "notification_id": notification_id}
            now = self._now()
            with self.db.transaction() as conn:
                conn.execute("UPDATE notifications SET snoozed_until = ? WHERE id = ?", (_iso(when), int(notification_id)))
                cur = conn.execute(
                    "UPDATE attention_queue SET mode = 'snooze', deliver_after = ? "
                    "WHERE notification_id = ? AND state = 'queued'",
                    (_iso(when), int(notification_id)),
                )
                requeued = cur.rowcount
            if not requeued:
                self._enqueue(
                    notification_id=int(notification_id), topic=str(notif.get("topic") or ""),
                    urgency=int(notif.get("urgency") or 3), title=str(notif.get("title") or ""),
                    body=str(notif.get("body") or ""), coalesce_key="", telegram=False, telegram_text="",
                    link_path=str(notif.get("link_path") or ""), mode="snooze", deliver_after=when, now=now,
                )
        return {"status": "snoozed", "notification_id": int(notification_id), "until": _iso(when)}

    # ------------------------------------------------------------------ feedback

    def feedback(self, notification_id: int, useful: bool) -> dict[str, Any]:
        """Record 'útil' / 'ruido' for an item and re-evaluate its topic's level."""
        with self._lock:
            notif = self.db.get_notification(int(notification_id))
            if notif is None:
                return {"status": "not_found", "notification_id": notification_id}
            topic = str(notif.get("topic") or "")
            with self.db.transaction() as conn:
                conn.execute("UPDATE notifications SET feedback = ? WHERE id = ?",
                             ("useful" if useful else "noise", int(notification_id)))
                conn.execute("DELETE FROM attention_feedback WHERE notification_id = ?", (int(notification_id),))
                conn.execute(
                    "INSERT INTO attention_feedback (notification_id, topic, useful, created_at) VALUES (?, ?, ?, ?)",
                    (int(notification_id), topic, int(bool(useful)), _iso(self._now())),
                )
            demoted = self._recompute_topic_level(topic) if topic else False
        return {"status": "ok", "notification_id": int(notification_id), "topic": topic,
                "useful": bool(useful), "topic_demoted": demoted}

    def _recompute_topic_level(self, topic: str) -> bool:
        with self.db.transaction() as conn:
            votes = [int(r["useful"]) for r in conn.execute(
                "SELECT useful FROM attention_feedback WHERE topic = ? ORDER BY id DESC LIMIT ?",
                (topic, FEEDBACK_WINDOW),
            ).fetchall()]
        noisy = len(votes) >= FEEDBACK_MIN_VOTES and (votes.count(0) / len(votes)) >= FEEDBACK_NOISE_RATIO
        levels = self._levels(self.db.get_runtime_settings())
        if noisy and levels.get(topic, 0) < 1:
            levels[topic] = 1
            logger.info("Atención: el tema «%s» baja un nivel por exceso de ruido.", topic)
        elif not noisy and levels.get(topic, 0) > 0:
            levels.pop(topic, None)
            logger.info("Atención: el tema «%s» recupera su nivel.", topic)
        else:
            return bool(levels.get(topic, 0))
        self.db.set_runtime_settings({SETTING_TOPIC_LEVELS: levels})
        return bool(levels.get(topic, 0))

    def topic_stats(self) -> dict[str, dict[str, Any]]:
        """Per topic: items sent, useful/noise votes, noise ratio and whether it is currently demoted."""
        with self.db.transaction() as conn:
            sent = {str(r["topic"]): int(r["n"]) for r in conn.execute(
                "SELECT topic, COUNT(*) AS n FROM notifications WHERE topic != '' GROUP BY topic").fetchall()}
            votes = conn.execute(
                "SELECT topic, SUM(useful) AS u, COUNT(*) - SUM(useful) AS z FROM attention_feedback "
                "WHERE topic != '' GROUP BY topic").fetchall()
        levels = self._levels(self.db.get_runtime_settings())
        stats: dict[str, dict[str, Any]] = {
            t: {"sent": n, "useful": 0, "noise": 0, "noise_ratio": 0.0, "demoted": bool(levels.get(t))}
            for t, n in sent.items()
        }
        for r in votes:
            t = str(r["topic"])
            u, z = int(r["u"] or 0), int(r["z"] or 0)
            entry = stats.setdefault(t, {"sent": 0, "demoted": bool(levels.get(t))})
            entry.update(useful=u, noise=z, noise_ratio=round(z / (u + z), 2) if (u + z) else 0.0)
        return stats
