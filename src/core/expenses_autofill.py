"""Apple Pay → expenses sheet autofill.

Flow:

1. An iOS Shortcuts "Transaction" automation POSTs every Apple Pay payment to
   ``POST /api/shortcuts/payment``; :meth:`ExpenseAutofillService.ingest_payment` stores it in
   ``apple_pay_payments`` (status ``pending``), deduplicating repeats of the same payment.
2. Once a day (21:30 local time by default, ``EXPENSES_CHECK_TIME`` or the runtime setting
   ``expenses_check_time``; ``off`` disables it) :meth:`run_due` compares today's sheet rows with
   today's payments. A payment counts as logged when a row of the same day has the same amount
   (±0.01). Unlogged payments become ONE pending confirmation in the web chat listing every
   proposed row, plus an inbox notification (pushed to the iPhone). If there are neither payments
   nor rows, a gentle reminder is sent instead.
3. Approving the confirmation appends the rows (``tool:finance_append_expenses`` executor,
   registered at import so it survives restarts) and marks the payments ``logged``; cancelling
   marks them ``ignored``.
"""

from __future__ import annotations

import json
import logging
import re
import threading
from datetime import datetime, time as dtime, timedelta, timezone
from typing import Any, Callable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from src.core.confirmations import GENERIC_ACTION_PREFIX, register_cancel_hook, register_executor
from src.core.database import Database
from src.core.user_location import DynamicTimezone
from src.tools.expense_inference import clean_merchant, describe_row, fold, format_eur, parse_amount_text

logger = logging.getLogger(__name__)

ACTION_TYPE = f"{GENERIC_ACTION_PREFIX}finance_append_expenses"
DEFAULT_CHECK_TIME = "21:30"
DEFAULT_SESSION_ID = "web:local"
DEDUP_WINDOW = timedelta(minutes=3)
AMOUNT_TOLERANCE = 0.01
_FLAG_PREFIX = "expenses_daily_check:"
_RETRY_AFTER = timedelta(minutes=15)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS apple_pay_payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    merchant TEXT NOT NULL,
    merchant_raw TEXT NOT NULL DEFAULT '',
    amount REAL NOT NULL,
    card TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL DEFAULT '',
    paid_at TEXT NOT NULL,
    local_date TEXT NOT NULL,
    local_time TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    confirmation_id INTEGER,
    raw_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_apple_pay_payments_day ON apple_pay_payments(local_date, status);
CREATE INDEX IF NOT EXISTS idx_apple_pay_payments_created ON apple_pay_payments(created_at);
"""

_STATUSES = ("pending", "logged", "ignored")
_DATE_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d",
    "%d/%m/%Y, %H:%M",
    "%d/%m/%Y %H:%M",
    "%d/%m/%Y",
    "%d/%m/%y, %H:%M",
    "%d/%m/%y",
    "%d %b %Y at %H:%M",
    "%d %b %Y, %H:%M",
    "%d %B %Y at %H:%M",
    "%b %d, %Y at %I:%M %p",
    "%B %d, %Y at %I:%M %p",
    "%d %b %Y",
)
_SPANISH_MONTHS = {
    "ene": "Jan", "feb": "Feb", "mar": "Mar", "abr": "Apr", "may": "May", "jun": "Jun",
    "jul": "Jul", "ago": "Aug", "sept": "Sep", "sep": "Sep", "oct": "Oct", "nov": "Nov", "dic": "Dec",
}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def _safe_tz(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name or "Europe/Madrid")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def parse_check_time(raw: Any) -> dtime | None:
    """"21:30" → time(21, 30); "off"/"no"/"" (disabled) → None."""
    text = str(raw or "").strip().lower()
    if text in {"off", "no", "false", "0", "disabled", "desactivado"}:
        return None
    m = re.fullmatch(r"(\d{1,2})[:.h](\d{2})", text) or re.fullmatch(r"(\d{1,2})()", text)
    if not m:
        return None
    hour, minute = int(m.group(1)), int(m.group(2) or 0)
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return dtime(hour, minute)


def parse_payment_datetime(raw: Any, tz: ZoneInfo) -> datetime | None:
    """Parse the Shortcut's date (ISO 8601 recommended; common iOS formats tolerated) as aware datetime."""
    text = re.sub(r"\s+", " ", str(raw or "").replace(" ", " ")).strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=tz)
    except ValueError:
        pass
    english = re.sub(r" a las ", " at ", text, flags=re.IGNORECASE)
    english = re.sub(r"\b(?:de )", "", english, flags=re.IGNORECASE)
    for es, en in _SPANISH_MONTHS.items():
        english = re.sub(rf"\b{es}\w*\.?", en, english, flags=re.IGNORECASE)
    for candidate in (text, english):
        for fmt in _DATE_FORMATS:
            try:
                return datetime.strptime(candidate, fmt).replace(tzinfo=tz)
            except ValueError:
                continue
    return None


class ExpenseAutofillService:
    """Stores Apple Pay payments and runs the once-a-day "¿apunto lo de hoy?" check."""

    timezone_name = DynamicTimezone()

    # Optional src.core.attention.AttentionPolicy (None = notify the inbox directly, as before).
    attention: Any | None = None

    def set_attention(self, policy: Any | None) -> None:
        self.attention = policy

    def _notify(self, title: str, body: str, urgency: int) -> None:
        if self.attention is not None:
            self.attention.notify(
                topic="gastos", urgency=urgency, title=title, body=body, kind="finance",
                source_agent="finance", telegram=False,
            )
        else:
            self.db.create_notification(title=title, body=body, kind="finance", source_agent="finance")

    def __init__(
        self,
        db: Database,
        finance_service: Any,
        *,
        timezone_name: str = "Europe/Madrid",
        check_time: str = DEFAULT_CHECK_TIME,
        session_id: str = DEFAULT_SESSION_ID,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        self.db = db
        self.finance_service = finance_service
        self.timezone_name = timezone_name or "Europe/Madrid"
        self.default_check_time = check_time or DEFAULT_CHECK_TIME
        self.session_id = session_id
        self.now_fn = now_fn or _utc_now
        self._run_lock = threading.Lock()
        self._retry_not_before: datetime | None = None
        db.ensure_schema(_SCHEMA)
        bind_service(self)

    # -- helpers ------------------------------------------------------------
    @property
    def tz(self) -> ZoneInfo:
        return _safe_tz(self.timezone_name)

    def local_now(self) -> datetime:
        return self.now_fn().astimezone(self.tz)

    def check_time(self) -> dtime | None:
        try:
            saved = self.db.get_runtime_settings().get("expenses_check_time")
        except Exception:  # noqa: BLE001
            saved = None
        raw = saved if isinstance(saved, str) and saved.strip() else self.default_check_time
        return parse_check_time(raw)

    def _row(self, row: Any) -> dict[str, Any]:
        out = dict(row)
        try:
            out["raw"] = json.loads(out.pop("raw_json", "") or "{}")
        except (TypeError, ValueError):
            out["raw"] = {}
        return out

    def get_payment(self, payment_id: int) -> dict[str, Any] | None:
        with self.db.transaction() as conn:
            row = conn.execute("SELECT * FROM apple_pay_payments WHERE id = ?", (int(payment_id),)).fetchone()
        return self._row(row) if row else None

    def list_payments(self, *, local_date: str = "", status: str = "") -> list[dict[str, Any]]:
        sql = "SELECT * FROM apple_pay_payments WHERE 1=1"
        params: list[Any] = []
        if local_date:
            sql += " AND local_date = ?"
            params.append(local_date)
        if status:
            sql += " AND status = ?"
            params.append(status)
        sql += " ORDER BY paid_at, id"
        with self.db.transaction() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._row(r) for r in rows]

    def set_status(self, payment_ids: list[int], status: str, *, confirmation_id: int | None = None) -> int:
        if status not in _STATUSES or not payment_ids:
            return 0
        ids = [int(i) for i in payment_ids]
        marks = ",".join("?" for _ in ids)
        now = _iso(self.now_fn())
        with self.db.transaction() as conn:
            if confirmation_id is None:
                cur = conn.execute(
                    f"UPDATE apple_pay_payments SET status = ?, updated_at = ? WHERE id IN ({marks})",
                    (status, now, *ids),
                )
            else:
                cur = conn.execute(
                    f"UPDATE apple_pay_payments SET status = ?, confirmation_id = ?, updated_at = ? WHERE id IN ({marks})",
                    (status, int(confirmation_id), now, *ids),
                )
            return int(cur.rowcount or 0)

    # -- 1. ingestion ---------------------------------------------------------
    def ingest_payment(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Store one Apple Pay payment from the Shortcut. Returns a short Spanish confirmation."""
        payload = payload if isinstance(payload, dict) else {}
        amount = parse_amount_text(payload.get("amount"))
        if amount is None:
            return {"ok": False, "message": f"No entiendo el importe {payload.get('amount')!r}."}
        merchant_raw = str(payload.get("merchant") or "").strip()
        name = str(payload.get("name") or "").strip()
        merchant = clean_merchant(merchant_raw or name)
        if not merchant:
            return {"ok": False, "message": "Falta el comercio (merchant)."}
        card = re.sub(r"\s+", " ", str(payload.get("card") or "")).strip()[:80]

        now = self.now_fn()
        tz = self.tz
        paid = parse_payment_datetime(payload.get("date"), tz) or now
        local = paid.astimezone(tz)

        cutoff = _iso(now - DEDUP_WINDOW)
        with self.db.transaction() as conn:
            recent = conn.execute(
                "SELECT * FROM apple_pay_payments WHERE created_at >= ? ORDER BY id DESC",
                (cutoff,),
            ).fetchall()
            for row in recent:
                if fold(row["merchant"]) == fold(merchant) and abs(float(row["amount"]) - amount) < 0.005:
                    return {
                        "ok": True,
                        "duplicate": True,
                        "payment_id": int(row["id"]),
                        "message": f"Ya lo tenía: {row['merchant']} {format_eur(amount)}.",
                    }
            cur = conn.execute(
                """
                INSERT INTO apple_pay_payments
                    (merchant, merchant_raw, amount, card, name, paid_at, local_date, local_time, status,
                     raw_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?)
                """,
                (
                    merchant,
                    merchant_raw,
                    amount,
                    card,
                    name,
                    _iso(paid),
                    local.date().isoformat(),
                    local.strftime("%H:%M"),
                    json.dumps(payload, ensure_ascii=False, default=str)[:2000],
                    _iso(now),
                    _iso(now),
                ),
            )
            payment_id = int(cur.lastrowid)
        via = f" ({card})" if card else ""
        return {
            "ok": True,
            "duplicate": False,
            "payment_id": payment_id,
            "message": f"💳 Anotado: {merchant} {format_eur(amount)}{via}.",
        }

    # -- 2. proposals ---------------------------------------------------------
    def propose_rows(self, payments: list[dict[str, Any]]) -> list[dict[str, Any]]:
        inference = self.finance_service.inference()
        rows = []
        for p in payments:
            row = inference.propose_row(
                concepto=str(p["merchant"]),
                importe=float(p["amount"]),
                fecha=str(p["local_date"]),
                card=str(p.get("card") or ""),
            )
            row["hora"] = str(p.get("local_time") or "")
            row["payment_id"] = int(p["id"])
            rows.append(row)
        return rows

    @staticmethod
    def summary_text(rows: list[dict[str, Any]]) -> str:
        total = sum(float(r.get("importe") or 0) for r in rows)
        noun = "gasto" if len(rows) == 1 else "gastos"
        lines = [f"Apuntar {len(rows)} {noun} de Apple Pay en la hoja (total {format_eur(total)}):"]
        lines += [f"• {describe_row(r)}" for r in rows]
        return "\n".join(lines)

    # -- 3. daily check -------------------------------------------------------
    @staticmethod
    def _flag_key(day: str) -> str:
        return f"{_FLAG_PREFIX}{day}"

    def run_due(self) -> dict[str, Any] | None:
        """Called from the ~45 s monitor tick. Runs the daily check once per local day after the set time."""
        at = self.check_time()
        if at is None:
            return None
        now_local = self.local_now()
        if now_local.time() < at:
            return None
        if self._retry_not_before is not None and self.now_fn() < self._retry_not_before:
            return None
        day = now_local.date().isoformat()
        if self.db.is_external_event_processed(self._flag_key(day)):
            return None
        if not self._run_lock.acquire(blocking=False):
            return None
        try:
            if self.db.is_external_event_processed(self._flag_key(day)):
                return None
            try:
                result = self.daily_check(day)
            except Exception:  # noqa: BLE001 - Sheets down: retry later, never every tick
                logger.exception("Fallo en la revisión diaria de gastos")
                self._retry_not_before = self.now_fn() + _RETRY_AFTER
                return {"status": "error", "day": day}
            self._retry_not_before = None
            self.db.mark_external_event_processed(
                self._flag_key(day), "expenses", summary=str(result.get("outcome", "")), metadata=result
            )
            return result
        finally:
            self._run_lock.release()

    def daily_check(self, day: str) -> dict[str, Any]:
        rows_today = [r for r in self.finance_service.all_rows() if str(r.get("fecha", "")) == day]
        payments = self.list_payments(local_date=day)
        pending = [p for p in payments if p["status"] == "pending"]

        # Match each pending payment with a sheet row of the same amount (each row used once).
        available = [float(r.get("importe") or 0) for r in rows_today]
        already: list[int] = []
        unlogged: list[dict[str, Any]] = []
        for p in pending:
            hit = next((i for i, amt in enumerate(available) if abs(amt - float(p["amount"])) <= AMOUNT_TOLERANCE + 1e-9), None)
            if hit is None:
                unlogged.append(p)
            else:
                available.pop(hit)
                already.append(int(p["id"]))
        if already:
            self.set_status(already, "logged")

        if unlogged:
            rows = self.propose_rows(unlogged)
            total = sum(float(p["amount"]) for p in unlogged)
            conf_id = self.db.create_pending_confirmation(
                session_id=self.session_id,
                action_type=ACTION_TYPE,
                payload={"day": day, "payment_ids": [int(p["id"]) for p in unlogged], "rows": rows},
                summary_text=self.summary_text(rows),
            )
            self.set_status([int(p["id"]) for p in unlogged], "pending", confirmation_id=conf_id)
            n = len(unlogged)
            body = (
                f"💸 Tienes {n} {'pago' if n == 1 else 'pagos'} sin apuntar hoy ({format_eur(total)}). "
                f"Toca para {'revisarlo y lo apunto' if n == 1 else 'revisarlos y los apunto'} yo."
            )
            self._notify("Gastos sin apuntar", body, 2)
            return {
                "status": "ok",
                "outcome": "proposed",
                "day": day,
                "confirmation_id": conf_id,
                "unlogged": n,
                "already_logged": len(already),
                "total_eur": round(total, 2),
            }

        if not payments and not rows_today:
            self._notify(
                "¿Gastos de hoy?",
                "Hoy no has apuntado ningún gasto. ¿Gastaste algo? Cuéntamelo en el chat y lo apunto.",
                3,
            )
            return {"status": "ok", "outcome": "nudged", "day": day}

        return {"status": "ok", "outcome": "nothing", "day": day, "already_logged": len(already)}

    # -- 4. confirmation outcome ---------------------------------------------
    def execute_append(self, payload: dict[str, Any]) -> dict[str, Any]:
        ids = {int(i) for i in payload.get("payment_ids") or []}
        still_pending = {p["id"] for p in self.list_payments(status="pending") if p["id"] in ids}
        rows = [
            r for r in (payload.get("rows") or [])
            if r.get("payment_id") is None or int(r["payment_id"]) in still_pending
        ]
        if not rows:
            return {"status": "ok", "appended": 0, "reply": "✅ No había nada pendiente: esos pagos ya estaban apuntados."}
        res = self.finance_service.append_expense_rows(rows)
        if res.get("status") != "ok":
            return {"status": "error", "message": res.get("message") or "No pude escribir en la hoja."}
        logged = [int(r["payment_id"]) for r in rows if r.get("payment_id") is not None]
        self.set_status(logged, "logged")
        total = sum(float(r.get("importe") or 0) for r in rows)
        n = len(rows)
        lines = [f"✅ {'Apuntado' if n == 1 else f'Apuntados {n} gastos'} en la hoja ({format_eur(total)}):"]
        lines += [f"• {describe_row(r)}" for r in rows]
        return {"status": "ok", "appended": n, "payment_ids": logged, "reply": "\n".join(lines)}

    def on_cancel(self, payload: dict[str, Any]) -> None:
        ids = [int(i) for i in payload.get("payment_ids") or []]
        pending = [p["id"] for p in self.list_payments(status="pending") if p["id"] in set(ids)]
        self.set_status(pending, "ignored")


# ---------------------------------------------------------------------------
# Executor registry (module level, so approvals survive restarts)
# ---------------------------------------------------------------------------

_active: ExpenseAutofillService | None = None


def bind_service(service: ExpenseAutofillService | None) -> None:
    global _active
    _active = service


def _execute(payload: dict[str, Any]) -> dict[str, Any]:
    if _active is None:
        return {"status": "error", "message": "El servicio de gastos no está disponible ahora mismo."}
    return _active.execute_append(payload)


def _cancel(payload: dict[str, Any]) -> None:
    if _active is not None:
        _active.on_cancel(payload)


register_executor(ACTION_TYPE, _execute)
register_cancel_hook(ACTION_TYPE, _cancel)
