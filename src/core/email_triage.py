"""Cheap rules (+ user feedback) that decide which unread emails deserve a «📩 Correo importante» alert.

Order of the checks: muted senders → Gmail categories → junk domains → marketing senders →
travel emails (owned by the travel workflow) → notification chatter → high-signal patterns →
real humans / Gmail's own IMPORTANT label. Anything left over is ambiguous and only an
optional LLM tiebreaker in the autonomy engine can promote it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parseaddr
from typing import Any

from src.core.database import Database
from src.core.travel_email import is_travel_booking_candidate

# Gmail categories that are never worth a push (also excluded in the search query).
_NOISY_CATEGORY_LABELS = {"CATEGORY_PROMOTIONS", "CATEGORY_SOCIAL", "CATEGORY_FORUMS"}

# Senders whose mail is always noise for Javi (LinkedIn, marketplaces, social networks).
_JUNK_DOMAIN_RE = re.compile(
    r"(^|\.)(linkedin\.com|aliexpress\.[a-z.]+|temu\.com|shein\.com|facebookmail\.com|instagram\.com|"
    r"pinterest\.com|tiktok\.com|quora\.com|medium\.com|x\.com|twitter\.com|wish\.com)$"
)

# Words in the local part or sub-domain that mark a bulk/marketing sender
# (marketing@marketing.ryanairemail.com, aeug-new-item-alert29@newarrival.aliexpress.com…).
_MARKETING_TOKENS = {
    "marketing", "newsletter", "newsletters", "news", "promo", "promos", "promotion", "promotions",
    "offer", "offers", "oferta", "ofertas", "deals", "newarrival", "newarrivals", "mailing", "campaign",
    "campaigns", "noticias", "novedades", "digest", "publicidad", "comunicaciones", "inspiration",
}
_ADDRESS_TOKEN_RE = re.compile(r"[a-z]+")

# Local parts of automated (non-human) senders.
_AUTOMATED_LOCAL_RE = re.compile(
    r"^(no-?reply|do-?not-?reply|donotreply|noreply|notifications?|notificaciones|notify|alerts?|avisos?|"
    r"mailer(-daemon)?|bounces?|info|hello|hola|team|equipo|support|soporte|service|servicio|"
    r"accounts?|billing|facturacion|system|auto|robot|updates?|contact|contacto|customer|clientes?)\b",
    re.IGNORECASE,
)

# Automated chatter that is never actionable even when it slips past the sender rules
# (Vinted offers, "price drop", discounts, "sin aranceles"…).
_CHATTER_RE = re.compile(
    r"\b(new offer|nueva oferta|offer was (declined|accepted)|oferta (rechazada|aceptada)|declined|rechazad[oa]|"
    r"liked|le ha gustado|favorit[oe]s?|new items?|nuevos art[ií]culos|price drop|bajada de precio|"
    r"descuentos?|discount|% off|rebajas|black friday|cyber monday|cup[oó]n|coupon|"
    r"sin aranceles|sin cargos|free shipping|env[ií]o gratis|recomendaciones|recommended for you|"
    r"webinar|encuesta|survey|valora tu|rate your|review your)\b",
    re.IGNORECASE,
)

# High-signal patterns: the reason a mail is worth interrupting Javi.
_HIGH_SIGNAL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "money",
        re.compile(
            r"\b(has enviado|has recibido|te han (enviado|pagado|transferido|devuelto)|transferencia|bizum|"
            r"you sent|you('ve| have) (received|been paid)|money (sent|received)|payment (received|sent|failed|declined)|"
            r"pago (recibido|realizado|rechazado|fallido|pendiente)|cargo (en tu cuenta|rechazado|no autorizado)|"
            r"reembolso|refund|domiciliaci[oó]n|recibo devuelto|factura (vencida|pendiente|impagada)|"
            r"saldo insuficiente|direct debit|n[oó]mina|payslip)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "official",
        re.compile(
            r"\b(hacienda|agencia tributaria|aeat|seguridad social|dgt|multa|sanci[oó]n|"
            r"notificaci[oó]n electr[oó]nica|deh[uú]|revenue commissioners|tax return|declaraci[oó]n de la renta|"
            r"juzgado|ayuntamiento|empadronamiento|garda|pps number)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "contract",
        re.compile(
            r"\b(contrato|contract|firma (pendiente|electr[oó]nica)|docusign|pending signature|"
            r"alquiler|fianza|lease|tenancy|hipoteca|mortgage)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "appointment",
        re.compile(
            r"\b(cita|appointment|entrevista|interview|consulta m[eé]dica|vacuna|resultados? (de|del) an[aá]lisis)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "delivery",
        re.compile(
            r"\b(en reparto|out for delivery|ha sido entregado|has been delivered|listo para recoger|"
            r"ready for (pick ?up|collection)|aduana|customs (charge|fee|clearance)|intento de entrega|"
            r"delivery attempt)\b",
            re.IGNORECASE,
        ),
    ),
    ("urgent", re.compile(r"\b(urgente|urgent|asap|lo antes posible)\b", re.IGNORECASE)),
)
# These matter even when the sender looks like a bulk mailer (Revolut, the bank, Hacienda).
_ALWAYS_HIGH = {"money", "official"}


@dataclass(frozen=True)
class SenderInfo:
    name: str
    address: str
    local: str
    domain: str


def parse_sender(raw_from: str) -> SenderInfo:
    name, address = parseaddr(raw_from or "")
    address = (address or "").strip().lower()
    local, _, domain = address.partition("@")
    return SenderInfo(name=(name or "").strip(), address=address, local=local, domain=domain)


def is_marketing_sender(sender: SenderInfo) -> bool:
    tokens = set(_ADDRESS_TOKEN_RE.findall(sender.local)) | set(
        _ADDRESS_TOKEN_RE.findall(sender.domain.rsplit(".", 2)[0] if sender.domain.count(".") >= 2 else "")
    )
    if "new" in tokens and "item" in tokens:  # aeug-new-item-alert29@…
        return True
    return bool(tokens & _MARKETING_TOKENS)


def is_junk_domain(sender: SenderInfo) -> bool:
    return bool(sender.domain and _JUNK_DOMAIN_RE.search(sender.domain))


def is_automated_sender(sender: SenderInfo) -> bool:
    return bool(_AUTOMATED_LOCAL_RE.match(sender.local or ""))


def high_signal_kind(text: str) -> str:
    for kind, pattern in _HIGH_SIGNAL_PATTERNS:
        if pattern.search(text):
            return kind
    return ""


@dataclass(frozen=True)
class TriageVerdict:
    decision: str  # "important" | "skip" | "ambiguous"
    reason: str


def classify_email(
    msg: dict[str, Any],
    *,
    is_muted: Any = None,
    travel_workflow_enabled: bool = True,
) -> TriageVerdict:
    """Decide (zero tokens) whether an email deserves a push alert."""
    sender = parse_sender(str(msg.get("from") or ""))
    subject = str(msg.get("subject") or "")
    snippet = str(msg.get("snippet") or "")
    labels = {str(lbl).upper() for lbl in (msg.get("labels") or [])}
    has_label_data = bool(labels)

    if callable(is_muted) and sender.address and is_muted(sender.address):
        return TriageVerdict("skip", "muted_sender")
    if labels & _NOISY_CATEGORY_LABELS:
        return TriageVerdict("skip", "gmail_category")
    if is_junk_domain(sender):
        return TriageVerdict("skip", "junk_domain")
    if is_marketing_sender(sender):
        return TriageVerdict("skip", "marketing_sender")
    if travel_workflow_enabled and is_travel_booking_candidate(msg):
        return TriageVerdict("skip", "travel_workflow")

    automated = is_automated_sender(sender)
    bulk = bool(msg.get("list_unsubscribe")) or str(msg.get("precedence") or "").lower() in {"bulk", "list", "junk"}
    if (automated or bulk) and _CHATTER_RE.search(subject):
        return TriageVerdict("skip", "notification_chatter")

    kind = high_signal_kind(f"{subject}\n{snippet}")
    gmail_important = "IMPORTANT" in labels
    if kind and (kind in _ALWAYS_HIGH or not bulk or gmail_important):
        return TriageVerdict("important", f"high_signal:{kind}")

    if not automated and not bulk:
        # A real person writing to Javi. Gmail filing it under Updates without IMPORTANT is a hint
        # that it is an automated mail with a human-looking address: let the tiebreaker decide.
        if not has_label_data or gmail_important or "CATEGORY_UPDATES" not in labels:
            return TriageVerdict("important", "personal_sender")
        return TriageVerdict("ambiguous", "personal_low_priority")
    if gmail_important and not bulk:
        return TriageVerdict("ambiguous", "gmail_important_automated")
    return TriageVerdict("skip", "low_signal")


# ---------------------------------------------------------------------------
# Learning loop: senders Javi muted from a notification
# ---------------------------------------------------------------------------

_MUTED_DDL = """
CREATE TABLE IF NOT EXISTS muted_email_senders (
    pattern TEXT PRIMARY KEY,
    kind TEXT NOT NULL DEFAULT 'address' CHECK(kind IN ('address', 'domain')),
    display TEXT NOT NULL DEFAULT '',
    source_notification_id INTEGER,
    created_at TEXT NOT NULL
);
"""


class MutedSenderStore:
    """Small SQLite table of muted senders (full address by default, or a whole domain)."""

    def __init__(self, db: Database) -> None:
        self.db = db
        db.ensure_schema(_MUTED_DDL)

    def mute(
        self,
        raw_from: str,
        *,
        scope: str = "address",
        source_notification_id: int | None = None,
    ) -> dict[str, Any]:
        sender = parse_sender(raw_from)
        if not sender.address or "@" not in sender.address:
            raise ValueError("No se pudo identificar la dirección del remitente.")
        kind = "domain" if scope == "domain" else "address"
        pattern = sender.domain if kind == "domain" else sender.address
        display = sender.name or sender.address
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO muted_email_senders (pattern, kind, display, source_notification_id, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(pattern) DO UPDATE SET display = excluded.display
                """,
                (pattern, kind, display, source_notification_id, datetime.now(timezone.utc).isoformat()),
            )
        return {"pattern": pattern, "kind": kind, "display": display}

    def unmute(self, pattern: str) -> bool:
        with self.db.transaction() as conn:
            cur = conn.execute("DELETE FROM muted_email_senders WHERE pattern = ?", ((pattern or "").strip().lower(),))
            return cur.rowcount > 0

    def list(self) -> list[dict[str, Any]]:
        with self.db.transaction() as conn:
            rows = conn.execute("SELECT * FROM muted_email_senders ORDER BY created_at DESC").fetchall()
        return [dict(r) for r in rows]

    def is_muted(self, address: str) -> bool:
        clean = (address or "").strip().lower()
        if not clean:
            return False
        domain = clean.partition("@")[2]
        with self.db.transaction() as conn:
            rows = conn.execute(
                "SELECT pattern, kind FROM muted_email_senders WHERE pattern = ? OR kind = 'domain'",
                (clean,),
            ).fetchall()
        for row in rows:
            if row["kind"] == "address" and row["pattern"] == clean:
                return True
            if row["kind"] == "domain" and (domain == row["pattern"] or domain.endswith("." + row["pattern"])):
                return True
        return False
