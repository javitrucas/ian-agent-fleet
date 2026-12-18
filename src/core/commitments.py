"""Commitments ledger: what Ian promised, what Javi promised and what is awaited from someone else.

The lifecycle is plain code (no LLM): an open item whose due date passes becomes ``vencido`` and raises
one P2 alert; an open item without a due date older than a week gets one digest-level (P3) nudge per
week. The model only *extracts* and *phrases* commitments through the three tools below.
"""

from __future__ import annotations

import difflib
import logging
import re
import threading
import unicodedata
from datetime import date, datetime, time as dtime, timedelta, timezone
from typing import Any, Callable
from zoneinfo import ZoneInfo

from src.core.database import Database
from src.core.interfaces import ToolSpec

logger = logging.getLogger(__name__)

KINDS = ("promesa_ian", "promesa_usuario", "esperando")
STATUSES = ("abierto", "hecho", "descartado", "vencido")
OPEN_STATUSES = ("abierto", "vencido")
CLOSABLE = ("hecho", "descartado")
STALE_AFTER = timedelta(days=7)
NUDGE_EVERY = timedelta(days=7)
TOPIC = "compromisos"
DUPLICATE_RATIO = 0.85

_SCHEMA = """
CREATE TABLE IF NOT EXISTS commitments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL CHECK(kind IN ('promesa_ian', 'promesa_usuario', 'esperando')),
    text TEXT NOT NULL,
    quote TEXT NOT NULL DEFAULT '',
    counterparty TEXT NOT NULL DEFAULT '',
    due_at TEXT,
    status TEXT NOT NULL DEFAULT 'abierto' CHECK(status IN ('abierto', 'hecho', 'descartado', 'vencido')),
    source_session TEXT NOT NULL DEFAULT '',
    source_turn TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    closed_at TEXT,
    last_nudged_at TEXT,
    reminder_id INTEGER
);
CREATE INDEX IF NOT EXISTS idx_commitments_status_due ON commitments(status, due_at);
"""


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def _parse_iso(raw: Any) -> datetime | None:
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _norm(text: str) -> str:
    raw = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", raw).split())


def _similar(a: str, b: str) -> bool:
    na, nb = _norm(a), _norm(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    ta, tb = set(na.split()), set(nb.split())
    jaccard = len(ta & tb) / len(ta | tb)
    return jaccard >= DUPLICATE_RATIO or difflib.SequenceMatcher(None, na, nb).ratio() >= DUPLICATE_RATIO


def _short(text: str, limit: int) -> str:
    one = " ".join((text or "").split())
    return one if len(one) <= limit else one[: limit - 1].rstrip() + "…"


def kind_label(kind: str, counterparty: str = "") -> str:
    who = counterparty.strip()
    if kind == "promesa_ian":
        return f"Ian prometió{f' a {who}' if who else ''}"
    if kind == "promesa_usuario":
        return f"Javi prometió{f' a {who}' if who else ''}"
    return f"Esperando a {who}" if who else "Esperando respuesta"


class CommitmentService:
    """SQLite-backed ledger with a deterministic lifecycle."""

    def __init__(
        self,
        db: Database,
        *,
        attention: Any | None = None,
        clock: Callable[[], datetime] | None = None,
        timezone_name: str = "",
    ) -> None:
        self.db = db
        self.attention = attention
        self._clock = clock
        self._tz_name = timezone_name
        self._lock = threading.RLock()
        db.ensure_schema(_SCHEMA)

    def set_attention(self, policy: Any | None) -> None:
        self.attention = policy

    # -- helpers ------------------------------------------------------------
    def _now(self) -> datetime:
        now = self._clock() if self._clock is not None else datetime.now(timezone.utc)
        return now if now.tzinfo else now.replace(tzinfo=timezone.utc)

    def _tz(self) -> Any:
        try:
            from src.core.user_location import effective_timezone

            return ZoneInfo(self._tz_name or effective_timezone("Europe/Madrid"))
        except Exception:  # noqa: BLE001
            return timezone.utc

    def _parse_due(self, raw: Any) -> datetime | None:
        """ISO datetime or 'YYYY-MM-DD' (= end of that local day). Raises ValueError when unparseable."""
        if raw is None or raw == "":
            return None
        if isinstance(raw, datetime):
            return raw if raw.tzinfo else raw.replace(tzinfo=self._tz())
        text = str(raw).strip()
        if not text:
            return None
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            d = date.fromisoformat(text)
            return datetime.combine(d, dtime(23, 59, 59), tzinfo=self._tz())
        dt = datetime.fromisoformat(text.replace(" ", "T").replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=self._tz())

    @staticmethod
    def _row(row: Any) -> dict[str, Any]:
        return dict(row)

    def get(self, commitment_id: int) -> dict[str, Any] | None:
        with self.db.transaction() as conn:
            row = conn.execute("SELECT * FROM commitments WHERE id = ?", (int(commitment_id),)).fetchone()
        return self._row(row) if row else None

    # -- API ----------------------------------------------------------------
    def record(
        self,
        *,
        text: str,
        kind: str = "promesa_usuario",
        quote: str = "",
        counterparty: str = "",
        due_at: Any = None,
        source_session: str = "",
        source_turn: str = "",
        reminder_id: int | None = None,
    ) -> dict[str, Any]:
        """Store a commitment unless a near-identical open one (same kind) exists.

        Returns ``{"status": "created"|"duplicate"|"error", "commitment": {...}}``.
        """
        clean = " ".join((text or "").split())
        if not clean:
            return {"status": "error", "message": "El texto del compromiso no puede estar vacío."}
        if kind not in KINDS:
            return {"status": "error", "message": f"Tipo no válido: usa {', '.join(KINDS)}."}
        try:
            due = self._parse_due(due_at)
        except ValueError:
            return {
                "status": "error",
                "message": "Fecha no válida en para_cuando: usa ISO 'AAAA-MM-DD' o 'AAAA-MM-DDTHH:MM:SS' (o déjalo vacío).",
            }
        with self._lock:
            for other in self.list_open(limit=200):
                if other["kind"] == kind and _similar(other["text"], clean):
                    return {"status": "duplicate", "commitment": other}
            with self.db.transaction() as conn:
                cur = conn.execute(
                    "INSERT INTO commitments (kind, text, quote, counterparty, due_at, status, source_session, "
                    "source_turn, created_at, reminder_id) VALUES (?, ?, ?, ?, ?, 'abierto', ?, ?, ?, ?)",
                    (
                        kind, clean[:500], (quote or "").strip()[:500], (counterparty or "").strip()[:120],
                        _iso(due) if due else None, source_session, source_turn, _iso(self._now()), reminder_id,
                    ),
                )
                new_id = int(cur.lastrowid)
        return {"status": "created", "commitment": self.get(new_id)}

    def list_open(self, limit: int = 20) -> list[dict[str, Any]]:
        """Open + overdue items: overdue first, then by due date, then oldest first."""
        with self.db.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM commitments WHERE status IN ('abierto', 'vencido') "
                "ORDER BY (status = 'vencido') DESC, (due_at IS NULL) ASC, due_at ASC, id ASC LIMIT ?",
                (max(1, int(limit)),),
            ).fetchall()
        return [self._row(r) for r in rows]

    def close(self, commitment_id: int, status: str = "hecho") -> dict[str, Any]:
        status = (status or "hecho").strip().lower()
        if status not in CLOSABLE:
            return {"status": "error", "message": "Estado de cierre no válido: usa 'hecho' o 'descartado'."}
        with self._lock:
            current = self.get(commitment_id)
            if current is None:
                return {"status": "not_found", "id": commitment_id}
            if current["status"] not in OPEN_STATUSES:
                return {"status": "already_closed", "commitment": current}
            with self.db.transaction() as conn:
                conn.execute(
                    "UPDATE commitments SET status = ?, closed_at = ? WHERE id = ?",
                    (status, _iso(self._now()), int(commitment_id)),
                )
        return {"status": "ok", "commitment": self.get(commitment_id)}

    # -- lifecycle ----------------------------------------------------------
    def _alert(self, *, urgency: int, title: str, body: str, dedupe_key: str, coalesce_key: str = "") -> dict[str, Any]:
        if self.attention is not None:
            return self.attention.notify(
                topic=TOPIC, urgency=urgency, title=title, body=body, kind="commitment",
                source_agent="commitments", dedupe_key=dedupe_key, coalesce_key=coalesce_key,
            )
        notif = self.db.create_notification(
            title=title, body=body, kind="commitment", source_agent="commitments", push=urgency <= 2,
        )
        return {"status": "delivered", "notification_id": notif["id"]}

    def due_alerts(self, now: datetime | None = None) -> list[dict[str, Any]]:
        """Advance the lifecycle. Call from the monitor tick; every alert fires once.

        * ``abierto`` + ``due_at`` passed -> ``vencido`` and one P2 alert.
        * ``abierto`` without due date, older than 7 days -> one P3 (digest) nudge per week.
        """
        now = now or self._now()
        fired: list[dict[str, Any]] = []
        with self._lock:
            with self.db.transaction() as conn:
                rows = [self._row(r) for r in conn.execute("SELECT * FROM commitments WHERE status = 'abierto'")]
            tz = self._tz()
            for c in rows:
                due = _parse_iso(c["due_at"]) if c["due_at"] else None
                if due is not None:
                    if due > now:
                        continue
                    with self.db.transaction() as conn:
                        conn.execute(
                            "UPDATE commitments SET status = 'vencido', last_nudged_at = ? WHERE id = ? AND status = 'abierto'",
                            (_iso(now), c["id"]),
                        )
                    res = self._alert(
                        urgency=2,
                        title=f"⏰ Compromiso vencido: {_short(c['text'], 70)}",
                        body=(
                            f"{kind_label(c['kind'], c['counterparty'])}; vencía el {due.astimezone(tz).strftime('%d/%m %H:%M')}. "
                            "¿Lo damos por hecho, lo descartamos o lo reprogramamos?"
                        ),
                        dedupe_key=f"commitment:overdue:{c['id']}",
                    )
                    fired.append({"id": c["id"], "type": "vencido", "alert": res})
                    continue
                created = _parse_iso(c["created_at"])
                nudged = _parse_iso(c["last_nudged_at"]) if c["last_nudged_at"] else None
                if created is None or now - created < STALE_AFTER:
                    continue
                if nudged is not None and now - nudged < NUDGE_EVERY:
                    continue
                with self.db.transaction() as conn:
                    conn.execute("UPDATE commitments SET last_nudged_at = ? WHERE id = ?", (_iso(now), c["id"]))
                iso_year, iso_week, _ = now.isocalendar()
                res = self._alert(
                    urgency=3,
                    title=f"📌 Sigue abierto: {_short(c['text'], 70)}",
                    body=f"{kind_label(c['kind'], c['counterparty'])}; lleva más de una semana sin fecha ni cierre.",
                    dedupe_key=f"commitment:nudge:{c['id']}:{iso_year}-W{iso_week:02d}",
                    coalesce_key="compromisos:semanal",
                )
                fired.append({"id": c["id"], "type": "recordatorio_semanal", "alert": res})
        return fired

    # -- prompt -------------------------------------------------------------
    def prompt_block(self, limit: int = 5) -> str:
        """Short Spanish block for Ian's system prompt; empty string when nothing is open."""
        items = self.list_open(limit=max(1, int(limit)) + 50)
        if not items:
            return ""
        shown = items[: max(1, int(limit))]
        tz = self._tz()
        lines = ["Compromisos abiertos (ciérralos con `cerrar_compromiso` cuando se cumplan; no los repitas si ya están):"]
        for c in shown:
            tail = ""
            if c["status"] == "vencido":
                tail = " — VENCIDO"
            elif c["due_at"]:
                due = _parse_iso(c["due_at"])
                if due is not None:
                    tail = f" — para el {due.astimezone(tz).strftime('%d/%m')}"
            lines.append(f"- #{c['id']} {kind_label(c['kind'], c['counterparty'])}: {_short(c['text'], 120)}{tail}")
        if len(items) > len(shown):
            lines.append(f"(+{len(items) - len(shown)} más; usa `listar_compromisos`)")
        return "\n".join(lines)

    # -- tools --------------------------------------------------------------
    def _tool_register(self, texto: str, para_cuando: str = "", con: str = "", tipo: str = "promesa_usuario") -> dict[str, Any]:
        session = ""
        try:
            from src.tools.calendar_api import current_session_var

            session = current_session_var.get() or ""
        except Exception:  # noqa: BLE001
            pass
        res = self.record(
            text=texto, kind=(tipo or "promesa_usuario").strip(), counterparty=con,
            due_at=para_cuando, source_session=session,
        )
        if res["status"] == "duplicate":
            res["message"] = "Ya estaba anotado un compromiso casi idéntico; no he creado otro."
        return res

    def _tool_list(self) -> dict[str, Any]:
        items = self.list_open(limit=30)
        return {"status": "ok", "count": len(items), "commitments": items}

    def _tool_close(self, id: int, estado: str = "hecho") -> dict[str, Any]:  # noqa: A002 - tool schema name
        try:
            cid = int(id)
        except (TypeError, ValueError):
            return {"status": "error", "message": "El id del compromiso debe ser un número."}
        return self.close(cid, estado)

    def build_tools(self) -> list[ToolSpec]:
        return [
            ToolSpec(
                name="registrar_compromiso",
                description=(
                    "Anota un compromiso en el libro de compromisos: algo que Ian prometió, algo que el usuario "
                    "prometió o algo que se espera de otra persona. Úsala cuando se acuerde algo con fecha o "
                    "seguimiento («te lo mando mañana», «quedé en llamar a Ana el viernes»). Si ya hay uno casi "
                    "idéntico abierto, no duplica. Ian avisa solo cuando vence."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "texto": {"type": "string", "description": "El compromiso en una frase corta (ej: 'Enviar el resumen a María')."},
                        "para_cuando": {
                            "type": "string",
                            "description": "Fecha límite opcional en ISO ('2026-12-20' o '2026-12-20T18:00:00'). Vacío = sin fecha.",
                        },
                        "con": {"type": "string", "description": "Persona implicada (a quién se le promete o de quién se espera). Opcional."},
                        "tipo": {
                            "type": "string",
                            "description": (
                                "'promesa_ian' (lo prometió Ian), 'promesa_usuario' (lo prometió el usuario, por defecto) "
                                "o 'esperando' (se espera algo de otra persona)."
                            ),
                        },
                    },
                    "required": ["texto"],
                },
                func=self._tool_register,
            ),
            ToolSpec(
                name="listar_compromisos",
                description="Lista los compromisos abiertos y vencidos (promesas de Ian, del usuario y cosas que se esperan de otros).",
                parameters={"type": "object", "properties": {}},
                func=self._tool_list,
            ),
            ToolSpec(
                name="cerrar_compromiso",
                description="Cierra un compromiso del libro: 'hecho' si se cumplió o 'descartado' si ya no aplica.",
                parameters={
                    "type": "object",
                    "properties": {
                        "id": {"type": "integer", "description": "ID del compromiso (lo da listar_compromisos)."},
                        "estado": {"type": "string", "description": "'hecho' (por defecto) o 'descartado'."},
                    },
                    "required": ["id"],
                },
                func=self._tool_close,
            ),
        ]
