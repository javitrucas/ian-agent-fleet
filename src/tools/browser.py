"""Headless browser for Elias (Navegante): on-demand Chromium via Playwright with hard safety guards.

Design
------
* ONE shared Chromium browser + context, launched lazily on first use and closed by an idle reaper.
  All Playwright calls run on ONE dedicated worker thread (the sync API is thread-affine), so the
  service is thread-safe for SpecialistAgent tools that run in arbitrary worker threads.
* At most ``MAX_TABS_PER_SESSION`` tabs per agent session and ``MAX_TOTAL_PAGES`` overall.
* The LLM sees pages through :func:`format_snapshot`: title, url, readable text excerpt and a numbered
  list of interactive elements ``[e12]`` (refs injected as ``data-ian-ref`` attributes, stable while
  the DOM node lives). Elements inside iframes get prefixed refs (``f1e3``).
* Safety guards are pure functions over element dicts (unit-testable without Chromium) and are
  enforced in code before every action: no payment data, no final "pay/place order" clicks, no
  logins/passwords, personal data only from the traveler profile or the user's own words, no
  uploads/downloads and an SSRF guard (http/https public hosts only, also for every sub-request).
* ``use_mock_browser`` / ``use_mock_llm`` selects :class:`_MockEngine`, a tiny fake page engine over
  static HTML fixtures used by the tests.
"""

from __future__ import annotations

import atexit
import base64
import concurrent.futures
import html as html_lib
import importlib.util
import ipaddress
import json
import logging
import os
import re
import socket
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.parse
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo

from src.core.interfaces import ToolSpec, VisualArtifact

logger = logging.getLogger(__name__)

MAX_TABS_PER_SESSION = 2
MAX_TOTAL_PAGES = 4
NAV_TIMEOUT_MS = 30_000
ACTION_TIMEOUT_MS = 12_000
CALL_TIMEOUT_SEC = 75.0
DEFAULT_TEXT_CHARS = 6_000
COMPACT_TEXT_CHARS = 2_500
MAX_ELEMENTS = 120
COMPACT_ELEMENTS = 70
MAX_FRAMES = 6
SCREENSHOT_MAX_HEIGHT = 3_000
VIEWPORT = {"width": 1366, "height": 900}
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)
ALLOWED_KEYS = {
    "enter": "Enter", "tab": "Tab", "escape": "Escape", "esc": "Escape",
    "arrowdown": "ArrowDown", "arrowup": "ArrowUp", "arrowleft": "ArrowLeft", "arrowright": "ArrowRight",
    "pagedown": "PageDown", "pageup": "PageUp", "home": "Home", "end": "End",
    "backspace": "Backspace", "space": "Space", "shift+tab": "Shift+Tab",
}

PAYMENT_HANDOFF_MSG = "Paso de pago: entrégaselo al usuario con handoff_to_user"
LOGIN_MSG = (
    "Inicio de sesión / contraseña detectado: Elias no gestiona logins. Pide al usuario que inicie sesión "
    "él mismo o continúa como invitado si la web lo permite."
)
NOT_INSTALLED_MSG = (
    "El navegador no está disponible en este servidor: falta Playwright o Chromium. "
    "Instálalo con `pip install playwright` y `python -m playwright install --only-shell chromium`. "
    "Mientras tanto usa `web_search` / `read_web_page`."
)


# --------------------------------------------------------------------------------------
# Text helpers
# --------------------------------------------------------------------------------------


def _norm(text: Any) -> str:
    """Lowercase, strip accents and collapse whitespace for robust multilingual matching."""
    raw = unicodedata.normalize("NFKD", str(text or ""))
    raw = "".join(ch for ch in raw if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", raw).strip().lower()


def _truncate(text: Any, limit: int) -> str:
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    return s if len(s) <= limit else s[: max(0, limit - 1)] + "…"


def _host(url: str) -> str:
    try:
        return (urllib.parse.urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


# --------------------------------------------------------------------------------------
# URL / SSRF guard
# --------------------------------------------------------------------------------------


def _ip_disallowed(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        ip_obj = ip_obj.ipv4_mapped
    return not ip_obj.is_global or ip_obj.is_multicast


def validate_browser_url(url: str, *, resolve_dns: bool = True, allow_internal: bool = False) -> str:
    """Return a cleaned http(s) URL or raise ValueError (Spanish) for unsafe targets (SSRF guard)."""
    cleaned = (url or "").strip()
    if not cleaned:
        raise ValueError("La URL es obligatoria.")
    if allow_internal and cleaned.startswith(("data:", "file:", "about:")):
        return cleaned
    if "://" not in cleaned and re.match(r"^[\w.-]+\.[a-z]{2,}(/|$)", cleaned, re.I):
        cleaned = "https://" + cleaned
    try:
        parsed = urllib.parse.urlsplit(cleaned)
    except ValueError as exc:
        raise ValueError("URL mal formada.") from exc
    scheme = (parsed.scheme or "").lower()
    if scheme not in {"http", "https"}:
        raise ValueError("Solo se permiten URLs http:// o https:// (nada de file://, data:, javascript:, etc.).")
    if parsed.username or parsed.password:
        raise ValueError("No se permiten credenciales dentro de la URL.")
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        raise ValueError("La URL no contiene un dominio válido.")
    if allow_internal:
        return cleaned
    if host in {"localhost", "localhost.localdomain", "host.docker.internal", "metadata.google.internal"} or host.endswith(
        (".local", ".localhost", ".internal", ".lan", ".home.arpa")
    ):
        raise ValueError(f"Host interno no permitido: {host}")
    try:
        ip_obj = ipaddress.ip_address(host)
    except ValueError:
        ip_obj = None
    if ip_obj is not None:
        if _ip_disallowed(ip_obj):
            raise ValueError(f"Dirección IP privada o reservada no permitida: {host}")
        return cleaned
    if "." not in host:
        # Single-label names resolve to docker services / intranet hosts.
        raise ValueError(f"Host interno no permitido: {host}")
    if resolve_dns:
        try:
            infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
        except (socket.gaierror, UnicodeError):
            infos = []
        for info in infos:
            addr = str(info[4][0]).split("%", 1)[0]
            try:
                if _ip_disallowed(ipaddress.ip_address(addr)):
                    raise ValueError(f"El dominio '{host}' resuelve a una IP interna no permitida.")
            except ValueError as exc:
                if "no permitida" in str(exc):
                    raise
    return cleaned


class _HostVerdictCache:
    """Small TTL cache of per-host SSRF verdicts used by the request interceptor."""

    def __init__(self, ttl_sec: float = 600.0, max_size: int = 512) -> None:
        self._ttl = ttl_sec
        self._max = max_size
        self._data: dict[str, tuple[float, bool]] = {}

    def allowed(self, url: str, *, allow_internal: bool = False) -> bool:
        if url.startswith(("data:", "blob:", "about:")):
            return True
        if allow_internal:
            return True
        try:
            parsed = urllib.parse.urlsplit(url)
        except ValueError:
            return False
        if (parsed.scheme or "").lower() not in {"http", "https", "ws", "wss"}:
            return False
        host = (parsed.hostname or "").lower()
        now = time.monotonic()
        hit = self._data.get(host)
        if hit and now - hit[0] < self._ttl:
            return hit[1]
        try:
            validate_browser_url(f"https://{host}/")
            verdict = True
        except ValueError:
            verdict = False
        if len(self._data) >= self._max:
            self._data.clear()
        self._data[host] = (now, verdict)
        return verdict


# --------------------------------------------------------------------------------------
# Guards (pure functions over element dicts)
# --------------------------------------------------------------------------------------

PAYMENT_IFRAME_HOSTS = (
    "stripe.com", "stripe.network", "adyen.com", "adyenpayments.com", "braintreegateway.com", "braintree-api.com",
    "checkout.com", "paypal.com", "paypalobjects.com", "redsys.es", "sis.redsys.es", "worldpay.com",
    "klarna.com", "cybersource.com", "authorize.net", "squareup.com", "mollie.com", "payu.com", "ecom.sabadell",
    "pay.google.com", "apple.com/apple-pay", "globalpay", "realexpayments.com", "monei.com", "paycomet.com",
)
_CC_AUTOCOMPLETE = re.compile(r"\bcc-(number|csc|exp|exp-month|exp-year|name|given-name|family-name|type)\b")
_CARD_ATTR_RE = re.compile(
    r"(card.?number|cardnum|cc.?num|ccnumber|credit.?card|debit.?card|\bpan\b|cvv|cvc|csc|cvn|security.?code|"
    r"codigo.?de.?seguridad|cod.?seguridad|expir|expiry|exp.?date|exp.?month|exp.?year|caducidad|vencimiento|"
    r"fecha.?de.?caducidad|\biban\b|swift|\bbic\b|numero.?de.?tarjeta|num.?tarjeta|tarjeta.?de.?credito|"
    r"titular.?de.?la.?tarjeta|cardholder|card.?holder|numero.?de.?cuenta|account.?number|routing.?number|"
    r"numero.?de.?carte|cryptogramme|date.?d.?expiration|sort.?code|\bpin\b)"
)
_PASSWORD_AUTOCOMPLETE = {"current-password", "new-password", "one-time-code"}
_PASSWORD_ATTR_RE = re.compile(r"(password|passwd|contrasena|contrasenya|mot.?de.?passe|\bpin\b|\botp\b|codigo.?de.?verificacion|2fa)")

# Always-final purchase buttons (es / en / fr / pt / it).
_FINAL_PAY_PATTERNS = [
    r"\bpagar\b", r"\bpague\b", r"pagar ahora", r"confirmar y pagar", r"finalizar (la )?compra", r"finalizar pedido",
    r"realizar (el )?pedido", r"tramitar pago", r"comprar ahora", r"comprar ya", r"confirmar (el )?pago",
    r"confirmar (la )?compra", r"confirmar (el )?pedido", r"reservar y pagar", r"pagar y reservar", r"completar (la )?compra",
    r"\bpay\b", r"pay now", r"place (your )?order", r"complete (your )?(purchase|order|payment|booking and pay)",
    r"buy now", r"book now and pay", r"confirm and pay", r"confirm (your )?(purchase|payment|order)", r"submit (payment|order)",
    r"purchase now", r"checkout now", r"\bpayer\b", r"payer maintenant", r"\bcommander\b", r"passer (la )?commande",
    r"valider (la |ma )?commande", r"confirmer (et payer|le paiement|la commande)", r"acheter maintenant",
    r"finalizar compra", r"concluir compra", r"\bpagare\b", r"paga ora", r"acquista ora", r"conferma (e paga|ordine)",
    r"\bjetzt kaufen\b", r"zahlungspflichtig bestellen",
]
# Commit a booking/purchase even without card data (pay-at-hotel etc.): final on checkout-like pages.
_CHECKOUT_COMMIT_PATTERNS = [
    r"confirmar (la )?reserva", r"completar (la )?reserva", r"finalizar (la )?reserva", r"reservar ahora", r"comprar\b",
    r"confirm (your |the )?booking", r"complete (your |the )?booking", r"book now", r"complete booking", r"\bpurchase\b",
    r"confirmer (la )?reservation", r"reserver maintenant", r"terminer (la )?reservation",
]
# Generic "continue/confirm" buttons: only final when the page already shows card fields / payment iframes.
_PAYMENT_PAGE_ONLY_PATTERNS = [
    r"\breservar\b", r"\bbook\b", r"\bconfirm\b", r"\bconfirmar\b", r"\breserver\b", r"\bconfirmer\b", r"\bterminer\b",
    r"\bsubmit\b", r"\benviar\b", r"\bcontinuar\b", r"\bcontinue\b", r"\bsiguiente\b", r"\bnext\b", r"\bvalider\b",
    r"\bfinalizar\b", r"\bfinish\b", r"\bdone\b", r"\baceptar\b", r"\baccept\b",
]
_FINAL_PAY_RE = re.compile("|".join(_FINAL_PAY_PATTERNS))
_CHECKOUT_COMMIT_RE = re.compile("|".join(_CHECKOUT_COMMIT_PATTERNS))
_PAYMENT_PAGE_ONLY_RE = re.compile("|".join(_PAYMENT_PAGE_ONLY_PATTERNS))
_CHECKOUT_URL_RE = re.compile(r"(checkout|payment|/pay\b|/pago|pasarela|/paiement|/cart/confirm|order-review|place-?order|purchase|/tpv)")
_LOGIN_BUTTON_RE = re.compile(
    r"(iniciar sesion|inicia sesion|acceder|entrar|log ?in|sign ?in|se connecter|connexion|identificarse|identificate)"
)


def element_text_blob(el: dict[str, Any]) -> str:
    """Normalized concatenation of an element's identifying attributes."""
    parts = [el.get(k) for k in ("name", "label", "placeholder", "id", "name_attr", "aria", "autocomplete", "title")]
    return _norm(" ".join(str(p) for p in parts if p))


def is_payment_frame_url(url: str) -> bool:
    low = (url or "").lower()
    host = _host(low)
    return any(h in host or (("/" in h) and h in low) for h in PAYMENT_IFRAME_HOSTS)


def is_payment_field(el: dict[str, Any]) -> bool:
    """True when typing into this element could enter card / bank data."""
    if is_payment_frame_url(str(el.get("frame_url") or "")):
        return True
    autocomplete = _norm(el.get("autocomplete"))
    if _CC_AUTOCOMPLETE.search(autocomplete):
        return True
    blob = element_text_blob(el)
    blob_compact = blob.replace("_", " ").replace("-", " ")
    return bool(_CARD_ATTR_RE.search(blob) or _CARD_ATTR_RE.search(blob_compact))


def is_password_field(el: dict[str, Any]) -> bool:
    if _norm(el.get("type")) == "password":
        return True
    if _norm(el.get("autocomplete")) in _PASSWORD_AUTOCOMPLETE:
        return True
    tag = _norm(el.get("tag"))
    if tag in {"input", "textarea"} or _norm(el.get("role")) in {"textbox", "searchbox"}:
        blob = element_text_blob(el).replace("_", " ").replace("-", " ")
        return bool(_PASSWORD_ATTR_RE.search(blob))
    return False


def page_has_password_field(elements: list[dict[str, Any]]) -> bool:
    return any(_norm(e.get("type")) == "password" for e in elements)


def page_has_payment_inputs(elements: list[dict[str, Any]], frames: list[dict[str, Any]] | None = None) -> bool:
    """True when the page shows card/bank inputs or embeds a payment-provider iframe."""
    if any(is_payment_field(e) for e in elements if _norm(e.get("tag")) in {"input", "select", "textarea"}):
        return True
    return any(is_payment_frame_url(str(f.get("url") or "")) for f in (frames or []))


def page_looks_like_checkout(url: str, elements: list[dict[str, Any]], frames: list[dict[str, Any]] | None = None) -> bool:
    """Heuristic: checkout/payment-ish URL, visible card fields or embedded payment iframes."""
    if _CHECKOUT_URL_RE.search((url or "").lower()):
        return True
    return page_has_payment_inputs(elements, frames)


def is_final_payment_button(el: dict[str, Any], *, checkout_page: bool, payment_inputs: bool = False) -> bool:
    """True for buttons/links that would commit a purchase or payment."""
    role = _norm(el.get("role"))
    tag = _norm(el.get("tag"))
    typ = _norm(el.get("type"))
    if tag == "input" and typ not in {"submit", "button", "image"}:
        return False
    if tag in {"select", "textarea"}:
        return False
    if role in {"checkbox", "radio", "option", "tab", "combobox", "textbox"}:
        return False
    text = _norm(" ".join(str(el.get(k) or "") for k in ("name", "label", "value", "title", "aria")))
    if not text:
        return False
    if _FINAL_PAY_RE.search(text):
        # "pagar" inside long descriptive links (e.g. "Formas de pagar") is noise outside checkout.
        if not checkout_page and len(text) > 40:
            return False
        if not checkout_page and re.search(r"(formas|metodos|como|opciones) de pag", text):
            return False
        return True
    if len(text) > 60:
        return False
    if (checkout_page or payment_inputs) and _CHECKOUT_COMMIT_RE.search(text):
        return True
    if payment_inputs and _PAYMENT_PAGE_ONLY_RE.search(text):
        return True
    return False


def is_login_button(el: dict[str, Any]) -> bool:
    text = _norm(" ".join(str(el.get(k) or "") for k in ("name", "value", "title")))
    return bool(text) and len(text) <= 40 and bool(_LOGIN_BUTTON_RE.search(text))


_PERSONAL_AUTOCOMPLETE = re.compile(
    r"\b(name|given-name|family-name|additional-name|honorific-prefix|nickname|email|tel|tel-national|tel-local|bday|"
    r"bday-day|bday-month|bday-year|street-address|address-line\d|postal-code|sex)\b"
)
_PERSONAL_LABEL_RE = re.compile(
    r"(apellido|first name|last name|given name|family name|surname|nombre y apellidos|nombre completo|full name|"
    r"^nombre$|^name$|^nom$|e-?mail|correo|telefono|phone|movil|mobile|fecha de nacimiento|date of birth|birth ?date|"
    r"nacionalidad|nationality|prenom|nom de famille|naissance|courriel|direccion|address|codigo postal|postal code|zip)"
)
_PERSONAL_ATTR_RE = re.compile(
    r"(first ?name|last ?name|surname|given|family|full ?name|\bname\b|nombre|apellido|e ?mail|phone|\btel\b|mobile|movil|"
    r"birth|\bdob\b|nationality|nacionalidad|address|direccion|postal|\bzip\b|prenom)"
)
_DOCUMENT_ATTR_RE = re.compile(
    r"(passport|pasaporte|passeport|\bdni\b|\bnie\b|\bnif\b|document|documento|id.?number|national.?id|identity|"
    r"identidad|carte d.?identite|social security|\bssn\b|seguridad social|tax.?id)"
)


def is_personal_field(el: dict[str, Any]) -> bool:
    if _norm(el.get("type")) in {"email", "tel"}:
        return True
    if _PERSONAL_AUTOCOMPLETE.search(_norm(el.get("autocomplete"))):
        return True
    label = _norm(" ".join(str(el.get(k) or "") for k in ("name", "placeholder", "aria")))
    if label and _PERSONAL_LABEL_RE.search(label):
        return True
    attrs = _norm(" ".join(str(el.get(k) or "") for k in ("id", "name_attr"))).replace("_", " ").replace("-", " ")
    return bool(attrs and _PERSONAL_ATTR_RE.search(attrs))


def is_document_field(el: dict[str, Any]) -> bool:
    blob = element_text_blob(el).replace("_", " ").replace("-", " ")
    return bool(_DOCUMENT_ATTR_RE.search(blob))


_DIGITS_RE = re.compile(r"\d")


def looks_like_card_number(text: str) -> bool:
    digits = "".join(_DIGITS_RE.findall(text or ""))
    if not 13 <= len(digits) <= 19:
        return False
    if re.sub(r"[\d\s-]", "", text or "").strip():
        return False
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def looks_like_iban(text: str) -> bool:
    compact = re.sub(r"\s", "", text or "").upper()
    return bool(re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{10,30}", compact))


_CARD_RUN_RE = re.compile(r"\d[\d \-]{11,22}\d")
_IBAN_RUN_RE = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]){10,30}\b")


def contains_payment_data(text: str) -> bool:
    """True if free text embeds something that looks like a card number (Luhn) or an IBAN."""
    if any(looks_like_card_number(m.group(0)) for m in _CARD_RUN_RE.finditer(text or "")):
        return True
    return any(looks_like_iban(m.group(0)) for m in _IBAN_RUN_RE.finditer((text or "").upper()))


def check_type_guard(
    el: dict[str, Any],
    text: str,
    *,
    allowed_values: list[str],
    user_text: str,
) -> dict[str, Any] | None:
    """Return a blocked-result dict if typing ``text`` into ``el`` is not allowed, else None."""
    if is_payment_field(el) or contains_payment_data(text):
        return {"status": "blocked_payment_step", "message": PAYMENT_HANDOFF_MSG}
    if is_password_field(el):
        return {"status": "blocked_login", "message": LOGIN_MSG}
    if _norm(el.get("type")) == "file":
        return {"status": "blocked_upload", "message": "Elias no sube archivos. Pídeselo al usuario."}
    if is_document_field(el):
        return {
            "status": "blocked_personal_data",
            "message": "Los datos de documentos (DNI/pasaporte) nunca los rellena Elias: los introduce el usuario.",
        }
    if is_personal_field(el):
        candidate = _norm(text)
        if not candidate:
            return None
        pool = [_norm(v) for v in allowed_values if str(v or "").strip()]
        user_norm = _norm(user_text)
        compact = re.sub(r"[\s\-./()]", "", candidate)
        if any(candidate == v or (len(candidate) >= 3 and candidate in v) for v in pool):
            return None
        if any(compact and compact == re.sub(r"[\s\-./()]", "", v) for v in pool):
            return None
        if len(candidate) >= 2 and (candidate in user_norm or (len(compact) >= 6 and compact in re.sub(r"[\s\-./()]", "", user_norm))):
            return None
        return {
            "status": "blocked_personal_data",
            "message": (
                "Ese dato personal no está en el perfil de viajero ni lo ha dicho el usuario. "
                "Usa get_traveler_profile o pregúntaselo al usuario; no inventes datos."
            ),
        }
    return None


def check_click_guard(
    el: dict[str, Any], *, page_url: str, elements: list[dict[str, Any]], frames: list[dict[str, Any]] | None = None
) -> dict[str, Any] | None:
    """Return a blocked-result dict when clicking ``el`` would pay, log in, upload or download."""
    if _norm(el.get("type")) == "file":
        return {"status": "blocked_upload", "message": "Elias no sube archivos. Pídeselo al usuario."}
    if el.get("download"):
        return {"status": "blocked_download", "message": "Las descargas están desactivadas en el navegador de Elias."}
    payment_inputs = page_has_payment_inputs(elements, frames) or is_payment_frame_url(str(el.get("frame_url") or ""))
    checkout = payment_inputs or page_looks_like_checkout(page_url, elements, frames)
    if is_final_payment_button(el, checkout_page=checkout, payment_inputs=payment_inputs):
        return {"status": "blocked_payment_step", "message": PAYMENT_HANDOFF_MSG}
    if page_has_password_field(elements) and is_login_button(el):
        return {"status": "blocked_login", "message": LOGIN_MSG}
    return None


_BOT_WALL_RE = re.compile(
    r"(captcha|are you a robot|no soy un robot|unusual traffic|trafico inusual|verify you are human|verifica que eres|"
    r"access denied|acceso denegado|request blocked|perimeterx|px-captcha|datadome|cf-challenge|just a moment|"
    r"un momento\.\.\.|checking your browser|press (and|&) hold|pulsa y mant)"
)


def detect_bot_wall(title: str, url: str, text: str, frames: list[dict[str, Any]] | None = None) -> bool:
    blob = _norm(f"{title} {url} {text[:3000]}")
    if _BOT_WALL_RE.search(blob):
        return True
    return any(re.search(r"(captcha|challenges\.cloudflare|datadome|px-cdn)", str(f.get("url") or "").lower()) for f in frames or [])


# --------------------------------------------------------------------------------------
# Snapshot formatting
# --------------------------------------------------------------------------------------


def _element_line(el: dict[str, Any]) -> str:
    ref = el.get("ref", "?")
    role = el.get("role") or el.get("tag") or "element"
    name = _truncate(el.get("name") or "", 90)
    bits = [f"[{ref}] {role}"]
    if name:
        bits.append(json.dumps(name, ensure_ascii=False))
    typ = str(el.get("type") or "")
    if typ and typ not in {"text", "submit", "button"} and typ != role:
        bits.append(f"type={typ}")
    placeholder = str(el.get("placeholder") or "")
    if placeholder and _norm(placeholder) not in _norm(name):
        bits.append(f"placeholder={json.dumps(_truncate(placeholder, 50), ensure_ascii=False)}")
    sensitive = is_payment_field(el) or is_password_field(el)
    value = str(el.get("value") or "")
    if value and _norm(el.get("tag")) in {"input", "textarea", "select"}:
        bits.append("value=«oculto»" if sensitive else f"value={json.dumps(_truncate(value, 60), ensure_ascii=False)}")
    if el.get("checked"):
        bits.append("✓marcado")
    if el.get("disabled"):
        bits.append("(deshabilitado)")
    if el.get("options"):
        opts = ", ".join(_truncate(o, 30) for o in list(el["options"])[:12])
        more = len(el["options"]) - 12
        bits.append(f"opciones: {opts}{f' (+{more})' if more > 0 else ''}")
    href = str(el.get("href") or "")
    if href and _norm(el.get("tag")) == "a":
        bits.append(f"→ {_truncate(href, 90)}")
    if sensitive:
        bits.append("[PAGO/LOGIN: prohibido escribir]")
    return " ".join(bits)


def format_snapshot(
    *,
    title: str,
    url: str,
    text: str,
    elements: list[dict[str, Any]],
    frames: list[dict[str, Any]] | None = None,
    max_text_chars: int = DEFAULT_TEXT_CHARS,
    max_elements: int = MAX_ELEMENTS,
    notes: list[str] | None = None,
) -> str:
    """Render a compact, LLM-friendly page model."""
    frames = frames or []
    lines = [f"Título: {_truncate(title, 160) or '(sin título)'}", f"URL: {url}"]
    warnings = list(notes or [])
    if detect_bot_wall(title, url, text, frames):
        warnings.append(
            "Posible muro anti-bot/captcha: no intentes resolverlo. Prueba otra web o da al usuario el enlace directo."
        )
    if page_looks_like_checkout(url, elements, frames):
        warnings.append("Página de checkout/pago: NO pulses botones finales; usa handoff_to_user cuando esté listo.")
    if page_has_password_field(elements):
        warnings.append("Hay un formulario de login: Elias no inicia sesión (pídeselo al usuario).")
    for w in warnings:
        lines.append(f"⚠️ {w}")
    clean_text = re.sub(r"\n{3,}", "\n\n", (text or "").strip())
    if len(clean_text) > max_text_chars:
        clean_text = clean_text[:max_text_chars].rstrip() + "\n…[texto recortado; usa browser_scroll o browser_find]"
    lines.append("--- Texto ---")
    lines.append(clean_text or "(sin texto visible)")
    ordered = sorted(elements, key=lambda e: (0 if e.get("in_viewport", True) else 1))
    shown = ordered[:max_elements]
    shown_refs = {id(e) for e in shown}
    shown = [e for e in elements if id(e) in shown_refs]
    lines.append(f"--- Elementos interactivos ({len(shown)}/{len(elements)}) ---")
    lines.extend(_element_line(e) for e in shown)
    if len(elements) > len(shown):
        lines.append(f"… +{len(elements) - len(shown)} elementos fuera de vista (usa browser_scroll o browser_find).")
    if frames:
        lines.append("--- Iframes ---")
        for f in frames:
            tag = " [PAGO]" if is_payment_frame_url(str(f.get("url") or "")) else ""
            lines.append(f"{f.get('prefix', '?')}: {_truncate(_host(str(f.get('url') or '')) or f.get('url'), 80)}{tag}")
    return "\n".join(lines)


# --------------------------------------------------------------------------------------
# Traveler profile
# --------------------------------------------------------------------------------------

PROFILE_KEYS = (
    "first_name", "last_name", "email", "phone", "birth_date", "nationality",
    "home_airport", "preferred_currency", "notes",
)
_FORBIDDEN_PROFILE_KEY_RE = re.compile(
    r"(passport|pasaporte|dni|nie|nif|document|id_?number|card|tarjeta|cvv|cvc|iban|account|cuenta|bank|banco|"
    r"expiry|caducidad|pin|password|contrasena|ssn|social)"
)


def validate_traveler_profile(data: dict[str, Any]) -> dict[str, str]:
    """Validate and normalize a traveler profile. Raises ValueError (Spanish) on forbidden content."""
    if not isinstance(data, dict):
        raise ValueError("El perfil debe ser un objeto JSON.")
    clean: dict[str, str] = {}
    for raw_key, raw_val in data.items():
        key = str(raw_key or "").strip().lower()
        if _FORBIDDEN_PROFILE_KEY_RE.search(_norm(key)):
            raise ValueError(
                f"Campo no permitido '{key}': el perfil nunca guarda documentos de identidad ni datos de pago."
            )
        if key not in PROFILE_KEYS:
            raise ValueError(f"Campo desconocido '{key}'. Permitidos: {', '.join(PROFILE_KEYS)}.")
        value = "" if raw_val is None else str(raw_val).strip()
        limit = 600 if key == "notes" else 120
        if len(value) > limit:
            raise ValueError(f"El campo '{key}' es demasiado largo (máx. {limit}).")
        if contains_payment_data(value):
            raise ValueError(f"El campo '{key}' parece contener una tarjeta o IBAN: no se guardan datos de pago.")
        if key == "notes" and _DOCUMENT_ATTR_RE.search(_norm(value)) and re.search(r"\d{6,}|[a-z]\d{5,}", _norm(value)):
            raise ValueError("Las notas parecen contener un número de documento: no se guardan.")
        if key == "email" and value and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
            raise ValueError("Email no válido.")
        if key == "birth_date" and value and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError("birth_date debe ir en formato AAAA-MM-DD.")
        if key == "home_airport" and value:
            value = value.upper()
        if key == "preferred_currency" and value:
            value = value.upper()
        clean[key] = value
    return clean


# --------------------------------------------------------------------------------------
# JS injected in real pages
# --------------------------------------------------------------------------------------

_COLLECT_JS = r"""
(args) => {
  const prefix = args.prefix || '';
  const maxEls = args.maxEls || 150;
  const maxText = args.maxText || 6000;
  const SEL = 'a[href],button,input,select,textarea,summary,[role=button],[role=link],[role=option],[role=tab],' +
    '[role=checkbox],[role=radio],[role=combobox],[role=menuitem],[role=switch],[role=searchbox],[role=textbox],' +
    '[contenteditable=""],[contenteditable=true]';
  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const nodes = [];
  const seen = new Set();
  const walk = (root) => {
    root.querySelectorAll(SEL).forEach((e) => { if (!seen.has(e)) { seen.add(e); nodes.push(e); } });
    root.querySelectorAll('*').forEach((e) => { if (e.shadowRoot) walk(e.shadowRoot); });
  };
  walk(document);
  if (window.__ianRefSeq === undefined) window.__ianRefSeq = 0;
  const vw = window.innerWidth, vh = window.innerHeight;
  const visible = (e) => {
    if ((e.getAttribute('type') || '').toLowerCase() === 'hidden') return false;
    const r = e.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) return false;
    const s = getComputedStyle(e);
    if (s.visibility === 'hidden' || s.display === 'none') return false;
    if (e.closest('[aria-hidden="true"]') && !e.closest('dialog,[role=dialog]')) return false;
    return true;
  };
  const labelOf = (e) => {
    const a = e.getAttribute('aria-label'); if (clean(a)) return clean(a);
    const lb = e.getAttribute('aria-labelledby');
    if (lb) {
      const t = lb.split(/\s+/).map((id) => { const n = document.getElementById(id); return n ? n.innerText || n.textContent : ''; }).join(' ');
      if (clean(t)) return clean(t);
    }
    if (e.labels && e.labels.length) { const t = Array.from(e.labels).map((l) => l.innerText || l.textContent).join(' '); if (clean(t)) return clean(t); }
    return '';
  };
  const implicitRole = (e, tag, type) => {
    if (tag === 'a') return 'link';
    if (tag === 'button' || tag === 'summary') return 'button';
    if (tag === 'select') return 'combobox';
    if (tag === 'textarea') return 'textbox';
    if (tag === 'input') {
      if (['submit', 'button', 'reset', 'image'].includes(type)) return 'button';
      if (type === 'checkbox') return 'checkbox';
      if (type === 'radio') return 'radio';
      if (type === 'search') return 'searchbox';
      if (type === 'range') return 'slider';
      return 'textbox';
    }
    if (e.isContentEditable) return 'textbox';
    return tag;
  };
  const out = [];
  for (const e of nodes) {
    if (out.length >= maxEls) break;
    if (!visible(e)) continue;
    const tag = e.tagName.toLowerCase();
    const type = (e.getAttribute('type') || (tag === 'input' ? 'text' : '')).toLowerCase();
    const role = (e.getAttribute('role') || implicitRole(e, tag, type)).toLowerCase();
    let ref = e.getAttribute('data-ian-ref');
    if (!ref || !ref.startsWith(prefix + 'e')) { window.__ianRefSeq += 1; ref = prefix + 'e' + window.__ianRefSeq; e.setAttribute('data-ian-ref', ref); }
    const isField = ['input', 'select', 'textarea'].includes(tag);
    let name = labelOf(e);
    if (!name && !isField) name = clean(e.innerText || e.textContent).slice(0, 120);
    if (!name) name = clean(e.getAttribute('placeholder') || e.getAttribute('title') || '');
    if (!name) { const img = e.querySelector && e.querySelector('img[alt]'); if (img) name = clean(img.getAttribute('alt')); }
    if (!name && tag === 'input' && ['submit', 'button'].includes(type)) name = clean(e.value);
    const r = e.getBoundingClientRect();
    const item = {
      ref, tag, role, type, name: name.slice(0, 160),
      placeholder: clean(e.getAttribute('placeholder')).slice(0, 80),
      id: (e.id || '').slice(0, 60), name_attr: (e.getAttribute('name') || '').slice(0, 60),
      autocomplete: (e.getAttribute('autocomplete') || '').slice(0, 40),
      title: clean(e.getAttribute('title')).slice(0, 80),
      in_viewport: r.bottom > 0 && r.top < vh && r.right > 0 && r.left < vw,
      disabled: !!(e.disabled || e.getAttribute('aria-disabled') === 'true'),
    };
    if (tag === 'a') { item.href = (e.getAttribute('href') || '').slice(0, 300); if (e.hasAttribute('download')) item.download = true; }
    if (isField) {
      if (tag === 'select') {
        item.options = Array.from(e.options).slice(0, 40).map((o) => clean(o.label || o.text));
        item.value = e.selectedIndex >= 0 ? clean(e.options[e.selectedIndex].label || e.options[e.selectedIndex].text) : '';
      } else if (type === 'checkbox' || type === 'radio') {
        item.checked = !!e.checked;
      } else if (type !== 'password') {
        item.value = (e.value || '').slice(0, 120);
      }
    } else if (['checkbox', 'radio', 'switch', 'tab', 'option'].includes(role)) {
      item.checked = e.getAttribute('aria-checked') === 'true' || e.getAttribute('aria-selected') === 'true';
    }
    out.push(item);
  }
  let text = '';
  if (args.withText) {
    const root = document.querySelector('main,[role=main],article') || document.body;
    text = root ? (root.innerText || '') : '';
    if (text.length < 400 && document.body) text = document.body.innerText || '';
    text = text.replace(/[ \t]+/g, ' ').replace(/\n\s*\n\s*\n+/g, '\n\n').slice(0, maxText);
  }
  return { title: document.title || '', url: location.href, elements: out, text, total: nodes.length };
}
"""

_DESCRIBE_JS = r"""
(e) => {
  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const tag = e.tagName.toLowerCase();
  const type = (e.getAttribute('type') || (tag === 'input' ? 'text' : '')).toLowerCase();
  let name = clean(e.getAttribute('aria-label'));
  if (!name && e.labels && e.labels.length) name = clean(Array.from(e.labels).map((l) => l.innerText).join(' '));
  if (!name && !['input', 'select', 'textarea'].includes(tag)) name = clean(e.innerText || e.textContent).slice(0, 160);
  if (!name && tag === 'input') name = clean(e.value);
  return {
    tag, type, role: (e.getAttribute('role') || '').toLowerCase(), name,
    placeholder: clean(e.getAttribute('placeholder')), id: e.id || '', name_attr: e.getAttribute('name') || '',
    autocomplete: e.getAttribute('autocomplete') || '', title: clean(e.getAttribute('title')),
    href: tag === 'a' ? (e.getAttribute('href') || '') : '', download: tag === 'a' && e.hasAttribute('download'),
    aria_autocomplete: e.getAttribute('aria-autocomplete') || '',
  };
}
"""

_COOKIE_JS = r"""
() => {
  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim().toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '');
  const ids = ['#onetrust-reject-all-handler', '#didomi-notice-disagree-button', '#CybotCookiebotDialogBodyButtonDecline',
    '.cmpboxbtnno', '#onetrust-accept-btn-handler', '#didomi-notice-agree-button',
    '#CybotCookiebotDialogBodyLevelButtonLevelOptinAllowAll', '#L2AGLb', '.fc-cta-consent'];
  const reject = [/^rechazar( todo| todas| todas las cookies| cookies)?$/, /^(reject|decline)( all| all cookies| cookies)?$/,
    /^solo (las )?(necesarias|esenciales)/, /^(only|use) (necessary|essential)/, /^necessary only$/, /^tout refuser$/,
    /^refuser( tout)?$/, /^continuar sin aceptar/, /^continue without accepting/, /^continuer sans accepter/, /^denegar/, /^no,? gracias$/];
  const accept = [/^aceptar( todo| todas| todas las cookies| cookies| y cerrar| y continuar)?$/, /^(accept|allow)( all| all cookies| cookies)?$/,
    /^(i )?agree$/, /^acepto$/, /^tout accepter$/, /^j.accepte$/, /^accepter( et fermer)?$/, /^entendido$/, /^de acuerdo$/, /^ok$/, /^got it$/];
  const vis = (e) => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  for (const sel of ids) { const e = document.querySelector(sel); if (e && vis(e)) { e.click(); return 'id:' + sel; } }
  const cands = Array.from(document.querySelectorAll('button,[role=button],a,input[type=submit],input[type=button]')).filter(vis);
  const inBanner = (e) => !!e.closest('[id*=cookie i],[class*=cookie i],[id*=consent i],[class*=consent i],[id*=gdpr i],[class*=gdpr i],[class*=cmp i],[id*=cmp i],[aria-label*=cookie i],[role=dialog],dialog');
  for (const group of [reject, accept]) {
    for (const e of cands) {
      const t = clean(e.innerText || e.value || e.getAttribute('aria-label'));
      if (!t || t.length > 40) continue;
      if (group.some((re) => re.test(t)) && (inBanner(e) || group === reject || /cookie/.test(t))) { e.click(); return 'text:' + t; }
    }
  }
  return '';
}
"""


# --------------------------------------------------------------------------------------
# Engines
# --------------------------------------------------------------------------------------


class BrowserUnavailableError(RuntimeError):
    """Raised when Playwright / Chromium are not installed or fail to launch."""


class _PlaywrightEngine:
    """Real Chromium engine. Every method MUST run on the service's dedicated worker thread."""

    name = "playwright"

    def __init__(self, *, timezone: str, block_heavy: bool = True, allow_internal: bool = False) -> None:
        self._timezone = timezone
        self._block_heavy = block_heavy
        self._allow_internal = allow_internal
        self._pw: Any = None
        self._browser: Any = None
        self._context: Any = None
        self._frame_maps: dict[int, dict[str, Any]] = {}
        self._host_cache = _HostVerdictCache()

    @staticmethod
    def available() -> bool:
        return importlib.util.find_spec("playwright") is not None

    def is_running(self) -> bool:
        try:
            return self._browser is not None and self._browser.is_connected()
        except Exception:
            return False

    def launch(self) -> None:
        if self.is_running() and self._context is not None:
            return
        self.shutdown()
        if not self.available():
            raise BrowserUnavailableError(NOT_INSTALLED_MSG)
        from playwright.sync_api import sync_playwright

        args = [
            "--disable-dev-shm-usage",
            "--disable-gpu",
            "--renderer-process-limit=2",
            "--disable-extensions",
            "--disable-background-networking",
            "--disable-component-update",
            "--disable-default-apps",
            "--disable-sync",
            "--mute-audio",
            "--no-first-run",
            "--disable-features=Translate,MediaRouter,OptimizationHints,AutofillServerCommunication",
            "--disable-blink-features=AutomationControlled",
            "--js-flags=--max-old-space-size=256",
        ]
        if sys.platform.startswith("linux"):
            # Playwright already runs without the sandbox when root (Docker); --no-zygote then saves a process.
            args.append("--no-zygote")
        try:
            self._pw = sync_playwright().start()
            self._browser = self._pw.chromium.launch(headless=True, args=args)
            self._context = self._browser.new_context(
                locale="es-ES",
                timezone_id=self._timezone or "Europe/Madrid",
                user_agent=USER_AGENT,
                viewport=dict(VIEWPORT),
                accept_downloads=False,
                java_script_enabled=True,
                extra_http_headers={"Accept-Language": "es-ES,es;q=0.9,en;q=0.8"},
            )
            self._context.set_default_timeout(ACTION_TIMEOUT_MS)
            self._context.set_default_navigation_timeout(NAV_TIMEOUT_MS)
            self._context.route("**/*", self._route)
            self._context.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
            )
        except Exception as exc:
            self.shutdown()
            msg = str(exc)
            if "Executable doesn't exist" in msg or "playwright install" in msg:
                raise BrowserUnavailableError(NOT_INSTALLED_MSG) from exc
            raise BrowserUnavailableError(f"No se pudo arrancar Chromium: {msg.splitlines()[0][:200]}") from exc

    def _route(self, route: Any, request: Any) -> None:
        try:
            if self._block_heavy and request.resource_type in {"media", "font"}:
                route.abort()
                return
            if not self._host_cache.allowed(request.url, allow_internal=self._allow_internal):
                logger.warning("Elias: bloqueada petición a destino interno %s", _host(request.url))
                route.abort("blockedbyclient")
                return
            route.continue_()
        except Exception:  # page closed mid-request, etc.
            pass

    def shutdown(self) -> None:
        for obj, method in ((self._context, "close"), (self._browser, "close"), (self._pw, "stop")):
            if obj is not None:
                try:
                    getattr(obj, method)()
                except Exception:
                    pass
        self._pw = self._browser = self._context = None
        self._frame_maps.clear()

    def all_pages(self) -> list[Any]:
        return list(self._context.pages) if self._context is not None else []

    def new_page(self) -> Any:
        self.launch()
        page = self._context.new_page()
        page.on("filechooser", lambda fc: None)
        return page

    def close_page(self, page: Any) -> None:
        self._frame_maps.pop(id(page), None)
        try:
            page.close()
        except Exception:
            pass

    def page_alive(self, page: Any) -> bool:
        try:
            return self.is_running() and not page.is_closed()
        except Exception:
            return False

    def goto(self, page: Any, url: str) -> None:
        page.goto(url, wait_until="domcontentloaded", timeout=NAV_TIMEOUT_MS)
        self._settle(page)

    def _settle(self, page: Any, ms: int = 1500) -> None:
        try:
            page.wait_for_load_state("load", timeout=ms * 3)
        except Exception:
            pass
        try:
            page.wait_for_timeout(min(ms, 800))
        except Exception:
            pass

    def dismiss_cookies(self, page: Any) -> str:
        for frame in [page.main_frame, *page.main_frame.child_frames][: MAX_FRAMES + 1]:
            try:
                res = frame.evaluate(_COOKIE_JS)
                if res:
                    page.wait_for_timeout(500)
                    return str(res)
            except Exception:
                continue
        return ""

    def collect(self, page: Any, *, max_elements: int, max_text: int) -> dict[str, Any]:
        data = page.main_frame.evaluate(
            _COLLECT_JS, {"prefix": "", "maxEls": max_elements, "maxText": max_text, "withText": True}
        )
        elements = list(data.get("elements") or [])
        frames: list[dict[str, Any]] = []
        fmap: dict[str, Any] = {"": page.main_frame}
        idx = 0
        for frame in page.frames[1:]:
            if idx >= MAX_FRAMES:
                break
            try:
                furl = frame.url or ""
                if not furl or furl == "about:blank" or frame.is_detached():
                    continue
                idx += 1
                prefix = f"f{idx}"
                fmap[prefix] = frame
                frames.append({"prefix": prefix, "url": furl, "name": frame.name or ""})
                fdata = frame.evaluate(_COLLECT_JS, {"prefix": prefix, "maxEls": 40, "maxText": 0, "withText": False})
                for el in fdata.get("elements") or []:
                    el["frame_url"] = furl
                    el["in_viewport"] = True
                    elements.append(el)
            except Exception:
                continue
        self._frame_maps[id(page)] = fmap
        return {
            "title": data.get("title") or "",
            "url": data.get("url") or page.url,
            "text": data.get("text") or "",
            "elements": elements,
            "frames": frames,
        }

    def _locator(self, page: Any, ref: str) -> Any:
        m = re.fullmatch(r"(f\d+)?e\d+", ref or "")
        if not m:
            raise ValueError(f"Referencia no válida: {ref!r} (usa las [eN] de browser_snapshot).")
        prefix = m.group(1) or ""
        frame = self._frame_maps.get(id(page), {}).get(prefix) if prefix else page.main_frame
        if frame is None:
            raise ValueError(f"El iframe de la referencia {ref} ya no existe. Haz browser_snapshot de nuevo.")
        loc = frame.locator(f'[data-ian-ref="{ref}"]')
        if loc.count() == 0:
            raise ValueError(f"La referencia {ref} ya no está en la página (cambió). Haz browser_snapshot de nuevo.")
        return loc.first

    def describe(self, page: Any, ref: str) -> dict[str, Any]:
        loc = self._locator(page, ref)
        info = dict(loc.evaluate(_DESCRIBE_JS))
        prefix = (re.match(r"(f\d+)", ref) or [None])[0]
        if prefix:
            frame = self._frame_maps.get(id(page), {}).get(prefix)
            info["frame_url"] = getattr(frame, "url", "") if frame is not None else ""
        return info

    def click(self, page: Any, ref: str) -> list[Any]:
        before = set(id(p) for p in self.all_pages())
        loc = self._locator(page, ref)
        loc.scroll_into_view_if_needed(timeout=ACTION_TIMEOUT_MS)
        loc.click(timeout=ACTION_TIMEOUT_MS)
        self._settle(page, 1200)
        return [p for p in self.all_pages() if id(p) not in before]

    def fill(self, page: Any, ref: str, text: str, *, sequential: bool) -> None:
        loc = self._locator(page, ref)
        loc.scroll_into_view_if_needed(timeout=ACTION_TIMEOUT_MS)
        if sequential:
            loc.click(timeout=ACTION_TIMEOUT_MS)
            loc.fill("", timeout=ACTION_TIMEOUT_MS)
            loc.press_sequentially(text, delay=40, timeout=ACTION_TIMEOUT_MS)
        else:
            loc.fill(text, timeout=ACTION_TIMEOUT_MS)
        page.wait_for_timeout(400)

    def press(self, page: Any, key: str, ref: str | None = None) -> None:
        if ref:
            self._locator(page, ref).press(key, timeout=ACTION_TIMEOUT_MS)
        else:
            page.keyboard.press(key)
        self._settle(page, 1000)

    def select(self, page: Any, ref: str, value: str) -> str:
        loc = self._locator(page, ref)
        try:
            chosen = loc.select_option(label=value, timeout=4000)
        except Exception:
            chosen = loc.select_option(value=value, timeout=4000)
        self._settle(page, 600)
        return ", ".join(chosen or [])

    def scroll(self, page: Any, direction: str, amount: int) -> None:
        dy = 650 * amount * (-1 if direction == "up" else 1)
        page.mouse.move(VIEWPORT["width"] / 2, VIEWPORT["height"] / 2)
        page.mouse.wheel(0, dy)
        page.wait_for_timeout(500)

    def back(self, page: Any) -> None:
        page.go_back(wait_until="domcontentloaded", timeout=NAV_TIMEOUT_MS)
        self._settle(page, 800)

    def wait(self, page: Any, seconds: float, text: str) -> bool:
        if text:
            try:
                page.get_by_text(text).first.wait_for(state="visible", timeout=int(seconds * 1000))
                return True
            except Exception:
                return False
        page.wait_for_timeout(int(seconds * 1000))
        return True

    def screenshot(self, page: Any, full_page: bool) -> bytes:
        if full_page:
            height = int(page.evaluate("() => document.documentElement.scrollHeight") or VIEWPORT["height"])
            clip = {"x": 0, "y": 0, "width": VIEWPORT["width"], "height": min(height, SCREENSHOT_MAX_HEIGHT)}
            return page.screenshot(type="png", full_page=True, clip=clip, timeout=20_000)
        return page.screenshot(type="png", timeout=20_000)

    def start_screencast(self, page: Any, on_frame: Callable[[bytes], None]) -> Any:
        """Stream JPEG frames of `page`. They only arrive while Playwright runs on this thread."""
        cdp = self._context.new_cdp_session(page)

        def handle(event: dict[str, Any]) -> None:
            on_frame(base64.b64decode(event["data"]))
            try:
                cdp.send("Page.screencastFrameAck", {"sessionId": event["sessionId"]})
            except Exception:  # page closed between the frame and its ack
                pass

        cdp.on("Page.screencastFrame", handle)
        cdp.send("Page.startScreencast", {
            "format": "jpeg", "quality": 55, "maxWidth": 1024, "maxHeight": 768, "everyNthFrame": 2,
        })
        return cdp

    def stop_screencast(self, cdp: Any) -> None:
        try:
            cdp.detach()
        except Exception:
            pass

    def element_center(self, page: Any, ref: str) -> tuple[float, float] | None:
        """Centre of an element as a 0-1 fraction of the viewport."""
        loc = self._locator(page, ref)
        loc.scroll_into_view_if_needed(timeout=ACTION_TIMEOUT_MS)
        box = loc.bounding_box(timeout=ACTION_TIMEOUT_MS)
        if not box:
            return None
        return (
            (box["x"] + box["width"] / 2) / VIEWPORT["width"],
            (box["y"] + box["height"] / 2) / VIEWPORT["height"],
        )

    def page_info(self, page: Any) -> tuple[str, str]:
        try:
            return page.url, page.title()
        except Exception:
            return getattr(page, "url", ""), ""


# ---- Mock engine ------------------------------------------------------------------------


class _FixtureParser(HTMLParser):
    """Parses fixture HTML into element dicts mirroring what _COLLECT_JS returns."""

    _INTERACTIVE_ROLES = {"button", "link", "option", "tab", "checkbox", "radio", "combobox", "menuitem", "switch"}

    def __init__(self, prefix: str = "") -> None:
        super().__init__(convert_charrefs=True)
        self.prefix = prefix
        self.elements: list[dict[str, Any]] = []
        self.iframes: list[str] = []
        self.labels: dict[str, str] = {}
        self._stack: list[dict[str, Any]] = []
        self._label_for: str | None = None
        self._label_buf: list[str] = []
        self._select: dict[str, Any] | None = None
        self._option_buf: list[str] | None = None
        self._option_value: str = ""
        self._option_selected = False
        self._form_action: str = ""

    def handle_starttag(self, tag: str, attrs_list: list[tuple[str, str | None]]) -> None:
        attrs = {k.lower(): (v if v is not None else "") for k, v in attrs_list}
        if tag == "form":
            self._form_action = attrs.get("action", "")
        if tag == "label":
            self._label_for = attrs.get("for", "")
            self._label_buf = []
        if tag == "iframe" and attrs.get("src"):
            self.iframes.append(attrs["src"])
        if tag == "option" and self._select is not None:
            self._option_buf = []
            self._option_value = attrs.get("value", "")
            self._option_selected = "selected" in attrs
            return
        role = attrs.get("role", "").lower()
        interactive = (
            (tag == "a" and "href" in attrs)
            or tag in {"button", "select", "textarea"}
            or (tag == "input" and attrs.get("type", "text").lower() != "hidden")
            or role in self._INTERACTIVE_ROLES
        )
        if not interactive or "hidden" in attrs or "display:none" in attrs.get("style", "").replace(" ", ""):
            return
        typ = attrs.get("type", "text" if tag == "input" else "").lower()
        implicit = {"a": "link", "button": "button", "select": "combobox", "textarea": "textbox"}.get(tag, "")
        if tag == "input":
            implicit = (
                "button" if typ in {"submit", "button", "image"} else typ if typ in {"checkbox", "radio"} else "textbox"
            )
        el: dict[str, Any] = {
            "ref": f"{self.prefix}e{len(self.elements) + 1}",
            "tag": tag,
            "role": role or implicit,
            "type": typ,
            "name": attrs.get("aria-label", ""),
            "placeholder": attrs.get("placeholder", ""),
            "id": attrs.get("id", ""),
            "name_attr": attrs.get("name", ""),
            "autocomplete": attrs.get("autocomplete", ""),
            "title": attrs.get("title", ""),
            "in_viewport": True,
            "disabled": "disabled" in attrs,
            "_text": [],
            "_form_action": self._form_action,
        }
        if tag == "a":
            el["href"] = attrs.get("href", "")
            if "download" in attrs:
                el["download"] = True
        if tag == "input":
            if typ in {"checkbox", "radio"}:
                el["checked"] = "checked" in attrs
            elif typ in {"submit", "button"}:
                el["name"] = el["name"] or attrs.get("value", "")
            elif typ != "password":
                el["value"] = attrs.get("value", "")
        if tag == "select":
            el["options"] = []
            el["_option_values"] = []
            el["value"] = ""
            self._select = el
        self.elements.append(el)
        if tag not in {"input"}:
            self._stack.append(el)

    def handle_endtag(self, tag: str) -> None:
        if tag == "form":
            self._form_action = ""
        if tag == "label":
            if self._label_for:
                self.labels[self._label_for] = " ".join(self._label_buf).strip()
            self._label_for = None
        if tag == "option" and self._select is not None and self._option_buf is not None:
            label = " ".join(self._option_buf).strip()
            self._select["options"].append(label)
            self._select["_option_values"].append(self._option_value or label)
            if self._option_selected or not self._select["value"]:
                self._select["value"] = label
            self._option_buf = None
            return
        if tag == "select":
            self._select = None
        if self._stack and self._stack[-1]["tag"] == tag:
            self._stack.pop()

    def handle_data(self, data: str) -> None:
        if self._label_for is not None:
            self._label_buf.append(data.strip())
        if self._option_buf is not None:
            self._option_buf.append(data.strip())
            return
        for el in self._stack:
            el["_text"].append(data.strip())

    def finish(self) -> list[dict[str, Any]]:
        for el in self.elements:
            text = " ".join(t for t in el.pop("_text", []) if t).strip()
            if not el.get("name"):
                el["name"] = self.labels.get(el.get("id") or "\0", "") or (
                    text if el["tag"] not in {"input", "select", "textarea"} else ""
                ) or el.get("placeholder") or el.get("title") or ""
        return self.elements


@dataclass
class _MockPage:
    url: str = "about:blank"
    title: str = ""
    text: str = ""
    elements: list[dict[str, Any]] = field(default_factory=list)
    frames: list[dict[str, Any]] = field(default_factory=list)
    history: list[str] = field(default_factory=list)
    closed: bool = False
    scroll_y: int = 0


DEFAULT_MOCK_PAGES: dict[str, str] = {
    "https://example.com/": (
        "<html><head><title>Example Domain</title></head><body><main><h1>Example Domain</h1>"
        "<p>This domain is for use in illustrative examples.</p>"
        "<a href='https://www.iana.org/domains/example'>More information...</a></main></body></html>"
    ),
    "https://vuelos.mock.test/": (
        "<html><head><title>Vuelos Mock</title></head><body>"
        "<div id='cookie-banner'><button>Rechazar todo</button><button>Aceptar todo</button></div><main>"
        "<form action='/resultados'><label for='o'>Origen</label><input id='o' name='origin' placeholder='Desde'>"
        "<label for='d'>Destino</label><input id='d' name='destination' placeholder='Hasta'>"
        "<select name='pax' aria-label='Pasajeros'><option value='1'>1 adulto</option><option value='2'>2 adultos</option></select>"
        "<button type='submit'>Buscar vuelos</button></form></main></body></html>"
    ),
    "https://vuelos.mock.test/resultados": (
        "<html><head><title>Resultados</title></head><body><main><h1>3 vuelos</h1>"
        "<p>MAD → LIS Iberia 08:10 directo 89 € (tasas incluidas)</p>"
        "<a href='/checkout'>Seleccionar Iberia 89 €</a></main></body></html>"
    ),
    "https://vuelos.mock.test/checkout": (
        "<html><head><title>Checkout</title></head><body><main><h1>Datos del pasajero</h1>"
        "<label for='fn'>Nombre</label><input id='fn' name='first_name' autocomplete='given-name'>"
        "<label for='em'>Email</label><input id='em' type='email' name='email'>"
        "<label for='pp'>Número de pasaporte</label><input id='pp' name='passport_number'>"
        "<label for='cc'>Número de tarjeta</label><input id='cc' name='cardnumber' autocomplete='cc-number'>"
        "<iframe src='https://js.stripe.com/v3/elements-inner-card.html'></iframe>"
        "<button type='submit'>Confirmar y pagar 89 €</button>"
        "<button type='button'>Volver</button></main></body></html>"
    ),
    "https://js.stripe.com/v3/elements-inner-card.html": (
        "<html><body><input name='cardnumber' placeholder='1234 1234 1234 1234'><input name='cvc' placeholder='CVC'></body></html>"
    ),
    "https://cuenta.mock.test/login": (
        "<html><head><title>Iniciar sesión</title></head><body><main>"
        "<label for='u'>Usuario</label><input id='u' name='username' type='email'>"
        "<label for='p'>Contraseña</label><input id='p' name='password' type='password'>"
        "<button type='submit'>Iniciar sesión</button></main></body></html>"
    ),
}

# 1×1 transparent PNG used for mock screenshots.
_MOCK_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
)


class _MockEngine:
    """Fake engine over static HTML fixtures (no Chromium) for tests and mock mode."""

    name = "mock"

    def __init__(self, pages: dict[str, str] | None = None) -> None:
        self.pages_html = dict(DEFAULT_MOCK_PAGES)
        if pages:
            self.pages_html.update(pages)
        self._running = False
        self._pages: list[_MockPage] = []

    @staticmethod
    def available() -> bool:
        return True

    def is_running(self) -> bool:
        return self._running

    def launch(self) -> None:
        self._running = True

    def shutdown(self) -> None:
        self._running = False
        for p in self._pages:
            p.closed = True
        self._pages.clear()

    def all_pages(self) -> list[_MockPage]:
        return [p for p in self._pages if not p.closed]

    def new_page(self) -> _MockPage:
        self.launch()
        page = _MockPage()
        self._pages.append(page)
        return page

    def close_page(self, page: _MockPage) -> None:
        page.closed = True

    def page_alive(self, page: _MockPage) -> bool:
        return self._running and not page.closed

    def _lookup(self, url: str) -> str | None:
        for cand in (url, url.rstrip("/"), url.rstrip("/") + "/", url.split("?", 1)[0], url.split("?", 1)[0].rstrip("/") + "/"):
            if cand in self.pages_html:
                return self.pages_html[cand]
        return None

    def _load(self, page: _MockPage, url: str, *, push: bool = True) -> None:
        html_doc = self._lookup(url)
        if html_doc is None:
            html_doc = f"<html><head><title>404</title></head><body><main>No encontrado: {html_lib.escape(url)}</main></body></html>"
        if push and page.url != "about:blank":
            page.history.append(page.url)
        page.url = url
        parser = _FixtureParser()
        parser.feed(html_doc)
        page.elements = parser.finish()
        from src.tools.web_search import _SimpleHTMLTextExtractor

        ext = _SimpleHTMLTextExtractor()
        ext.feed(html_doc)
        page.title, page.text = ext.get_text()
        page.frames = []
        for i, src in enumerate(parser.iframes[:MAX_FRAMES], start=1):
            furl = urllib.parse.urljoin(url, src)
            page.frames.append({"prefix": f"f{i}", "url": furl, "name": ""})
            sub = self._lookup(furl)
            if sub:
                fp = _FixtureParser(prefix=f"f{i}")
                fp.feed(sub)
                for el in fp.finish():
                    el["frame_url"] = furl
                    page.elements.append(el)

    def goto(self, page: _MockPage, url: str) -> None:
        self._load(page, url)

    def dismiss_cookies(self, page: _MockPage) -> str:
        for patterns in (("rechazar todo", "reject all"), ("aceptar todo", "accept all")):
            for el in page.elements:
                if _norm(el.get("name")) in patterns:
                    page.elements = [e for e in page.elements if e is not el and not _norm(e.get("name")).startswith(("rechazar", "aceptar"))]
                    return f"text:{_norm(el.get('name'))}"
        return ""

    def collect(self, page: _MockPage, *, max_elements: int, max_text: int) -> dict[str, Any]:
        visible = [{k: v for k, v in e.items() if not k.startswith("_")} for e in page.elements]
        return {"title": page.title, "url": page.url, "text": page.text[:max_text], "elements": visible, "frames": list(page.frames)}

    def _find(self, page: _MockPage, ref: str) -> dict[str, Any]:
        for el in page.elements:
            if el.get("ref") == ref:
                return el
        raise ValueError(f"La referencia {ref} ya no está en la página (cambió). Haz browser_snapshot de nuevo.")

    def describe(self, page: _MockPage, ref: str) -> dict[str, Any]:
        return {k: v for k, v in self._find(page, ref).items() if not k.startswith("_")}

    def click(self, page: _MockPage, ref: str) -> list[Any]:
        el = self._find(page, ref)
        if el.get("tag") == "a" and el.get("href"):
            self._load(page, urllib.parse.urljoin(page.url, el["href"]))
        elif el.get("type") in {"checkbox", "radio"}:
            el["checked"] = not el.get("checked")
        elif el.get("tag") == "button" and el.get("type", "submit") in {"submit", ""} and el.get("_form_action"):
            self._submit(page, el)
        return []

    def _submit(self, page: _MockPage, el: dict[str, Any]) -> None:
        action = el.get("_form_action") or ""
        params = {
            e.get("name_attr"): e.get("value", "")
            for e in page.elements
            if e.get("_form_action") == action and e.get("name_attr") and e.get("tag") in {"input", "select", "textarea"}
        }
        target = urllib.parse.urljoin(page.url, action)
        if params:
            target += "?" + urllib.parse.urlencode(params)
        self._load(page, target)

    def fill(self, page: _MockPage, ref: str, text: str, *, sequential: bool) -> None:
        self._find(page, ref)["value"] = text

    def press(self, page: _MockPage, key: str, ref: str | None = None) -> None:
        if key == "Enter" and ref:
            el = self._find(page, ref)
            if el.get("_form_action"):
                self._submit(page, el)

    def select(self, page: _MockPage, ref: str, value: str) -> str:
        el = self._find(page, ref)
        options = list(el.get("options") or [])
        values = list(el.get("_option_values") or options)
        for label, val in zip(options, values):
            if _norm(label) == _norm(value) or _norm(val) == _norm(value):
                el["value"] = label
                return label
        raise ValueError(f"Opción '{value}' no encontrada. Opciones: {', '.join(options[:15])}")

    def scroll(self, page: _MockPage, direction: str, amount: int) -> None:
        page.scroll_y = max(0, page.scroll_y + (650 * amount * (-1 if direction == "up" else 1)))

    def back(self, page: _MockPage) -> None:
        if page.history:
            self._load(page, page.history.pop(), push=False)

    def wait(self, page: _MockPage, seconds: float, text: str) -> bool:
        return not text or _norm(text) in _norm(page.text)

    def screenshot(self, page: _MockPage, full_page: bool) -> bytes:
        return _MOCK_PNG

    def page_info(self, page: _MockPage) -> tuple[str, str]:
        return page.url, page.title


# --------------------------------------------------------------------------------------
# Session state
# --------------------------------------------------------------------------------------


@dataclass
class _Session:
    session_id: str
    pages: list[Any] = field(default_factory=list)
    active: int = 0
    elements: list[dict[str, Any]] = field(default_factory=list)
    frames: list[dict[str, Any]] = field(default_factory=list)
    snapshot_url: str = ""
    awaiting_user: bool = False
    handoff_summary: str = ""
    handoff_at: str = ""
    last_screenshot: bytes | None = None
    last_screenshot_at: str = ""
    last_activity: float = field(default_factory=time.monotonic)
    user_text: str = ""

    def page(self) -> Any | None:
        if not self.pages:
            return None
        self.active = max(0, min(self.active, len(self.pages) - 1))
        return self.pages[self.active]


class _LiveView:
    """What someone watching a session sees: the last frame, the last action and the current page."""

    def __init__(self) -> None:
        self.viewers = 0
        self.frame: bytes | None = None
        self.frame_seq = 0
        self.action: dict[str, Any] = {}
        self.action_seq = 0
        self.url = ""
        self.page: Any = None
        self.cast: Any = None

    def push_frame(self, frame: bytes) -> None:
        self.frame = frame
        self.frame_seq += 1


def _current_session_id() -> str:
    try:
        from src.tools.calendar_api import current_session_var

        return current_session_var.get() or "default"
    except Exception:
        return "default"


def _current_artifacts_bucket() -> list[VisualArtifact] | None:
    try:
        from src.tools.graphics import current_artifacts_var

        return current_artifacts_var.get()
    except Exception:
        return None


# --------------------------------------------------------------------------------------
# Service
# --------------------------------------------------------------------------------------


class BrowserService:
    """On-demand headless browser with per-session tabs, safety guards and a traveler profile."""

    PROFILE_SETTINGS_KEY = "traveler_profile"

    def __init__(
        self,
        settings: Any,
        data_dir: Path | str | None = None,
        *,
        db: Any = None,
        mock_pages: dict[str, str] | None = None,
        allow_internal_urls: bool = False,
        block_heavy_resources: bool = True,
    ) -> None:
        self.settings = settings
        self.db = db
        self.data_dir = Path(data_dir) if data_dir else None
        self.enabled = bool(getattr(settings, "browser_enabled", True))
        self.idle_timeout_sec = int(getattr(settings, "browser_idle_timeout_sec", 120) or 120)
        self.timezone = str(getattr(settings, "timezone", "Europe/Madrid") or "Europe/Madrid")
        self.use_mock = bool(getattr(settings, "use_mock_browser", False) or getattr(settings, "use_mock_llm", False))
        # Internal test hook only (never exposed via settings or tools): allow data:/file:/localhost URLs.
        self._allow_internal = bool(allow_internal_urls)
        self.engine: Any = (
            _MockEngine(mock_pages)
            if self.use_mock
            else _PlaywrightEngine(
                timezone=self.timezone, block_heavy=block_heavy_resources, allow_internal=self._allow_internal
            )
        )
        self._executor: concurrent.futures.ThreadPoolExecutor | None = None
        self._executor_lock = threading.Lock()
        self._lock = threading.RLock()
        self._sessions: dict[str, _Session] = {}
        self._last_session_id: str = ""
        self._reaper: threading.Thread | None = None
        self._reaper_stop = threading.Event()
        self._last_error: str = ""
        self._profile_cache: dict[str, str] | None = None
        self._closed = False
        self._live: dict[str, _LiveView] = {}
        self._inflight = 0
        atexit.register(self._atexit)

    # ---- threading ---------------------------------------------------------------

    def _call(self, fn: Callable[..., Any], *args: Any, timeout: float = CALL_TIMEOUT_SEC, **kwargs: Any) -> Any:
        """Run ``fn`` on the dedicated browser thread (Playwright sync API is thread-affine)."""
        if self.use_mock:
            with self._lock:
                return fn(*args, **kwargs)
        with self._executor_lock:
            if self._executor is None:
                self._executor = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="elias-browser")
            executor = self._executor
        fut = executor.submit(fn, *args, **kwargs)
        try:
            return fut.result(timeout=timeout)
        except concurrent.futures.TimeoutError as exc:
            raise TimeoutError("El navegador tardó demasiado en responder.") from exc

    def _ensure_reaper(self) -> None:
        if self._reaper is not None and self._reaper.is_alive():
            return
        self._reaper_stop.clear()
        self._reaper = threading.Thread(target=self._reaper_loop, name="elias-browser-reaper", daemon=True)
        self._reaper.start()

    def _reaper_loop(self) -> None:
        interval = max(2.0, min(15.0, self.idle_timeout_sec / 4))
        while not self._reaper_stop.wait(interval):
            try:
                self.reap_idle()
            except Exception:
                logger.exception("Elias: error en el cierre por inactividad")
            if not self.engine.is_running():
                return

    def reap_idle(self, now: float | None = None) -> bool:
        """Close the browser if every session has been idle longer than the timeout. Returns True if closed."""
        now = time.monotonic() if now is None else now
        with self._lock:
            if not self._sessions and not self.engine.is_running():
                return False
            last = max((s.last_activity for s in self._sessions.values()), default=0.0)
            if self._sessions and now - last < self.idle_timeout_sec:
                return False
        logger.info("Elias: cerrando navegador tras %ss de inactividad", self.idle_timeout_sec)
        self.close_all()
        return True

    def _atexit(self) -> None:
        if self._closed or not self.engine.is_running():
            return
        try:
            self.shutdown()
        except Exception:
            pass

    def shutdown(self) -> None:
        self._closed = True
        self._reaper_stop.set()
        try:
            self.close_all()
        except Exception:
            pass
        with self._executor_lock:
            if self._executor is not None:
                self._executor.shutdown(wait=False, cancel_futures=True)
                self._executor = None

    def close_all(self) -> None:
        with self._lock:
            self._sessions.clear()
        if not self.engine.is_running():
            return
        try:
            self._call(self.engine.shutdown, timeout=30)
        except RuntimeError as exc:  # interpreter shutting down: the driver dies with the process anyway
            logger.debug("Elias: cierre omitido (%s)", exc)
        except Exception:
            logger.warning("Elias: fallo cerrando el navegador", exc_info=True)

    # ---- session helpers -------------------------------------------------------------

    def _session(self, session_id: str | None = None) -> _Session:
        sid = session_id or _current_session_id()
        with self._lock:
            sess = self._sessions.get(sid)
            if sess is None:
                sess = _Session(session_id=sid)
                self._sessions[sid] = sess
            sess.last_activity = time.monotonic()
            self._last_session_id = sid
            return sess

    def note_user_text(self, session_id: str, text: str) -> None:
        """Record what the user said (task text) so personal data typed later can be checked against it."""
        if not text:
            return
        sess = self._session(session_id)
        sess.user_text = (sess.user_text + "\n" + str(text))[-20_000:]

    def _prune_pages(self, sess: _Session) -> None:
        sess.pages = [p for p in sess.pages if self.engine.page_alive(p)]
        while len(sess.pages) > MAX_TABS_PER_SESSION:
            victim_idx = 0 if sess.active != 0 else 1
            self.engine.close_page(sess.pages.pop(victim_idx))
            if sess.active > victim_idx:
                sess.active -= 1
        sess.active = max(0, min(sess.active, len(sess.pages) - 1))

    def _ensure_page_impl(self, sess: _Session, *, new_tab: bool = False) -> Any:
        self.engine.launch()
        self._prune_pages(sess)
        if sess.pages and not new_tab:
            return sess.page()
        # Global cap: evict least-recently-used sessions' pages.
        with self._lock:
            others = sorted((s for s in self._sessions.values() if s is not sess), key=lambda s: s.last_activity)
        total = sum(len(s.pages) for s in others) + len(sess.pages)
        for other in others:
            if total < MAX_TOTAL_PAGES:
                break
            for p in other.pages:
                self.engine.close_page(p)
                total -= 1
            other.pages = []
        page = self.engine.new_page()
        sess.pages.append(page)
        sess.active = len(sess.pages) - 1
        self._prune_pages(sess)
        self._follow_live(sess)
        return page

    def _require_page(self, sess: _Session) -> Any:
        self._prune_pages(sess)
        page = sess.page()
        if page is None:
            raise ValueError("No hay ninguna página abierta. Usa primero browser_open(url).")
        return page

    def _refresh_snapshot(self, sess: _Session, page: Any, *, max_text: int, max_elements: int) -> dict[str, Any]:
        data = self.engine.collect(page, max_elements=max_elements, max_text=max_text)
        sess.elements = list(data.get("elements") or [])
        sess.frames = list(data.get("frames") or [])
        sess.snapshot_url = str(data.get("url") or "")
        return data

    def _snapshot_impl(self, sess: _Session, *, compact: bool, notes: list[str] | None = None) -> dict[str, Any]:
        page = self._require_page(sess)
        max_text = COMPACT_TEXT_CHARS if compact else DEFAULT_TEXT_CHARS
        max_els = COMPACT_ELEMENTS if compact else MAX_ELEMENTS
        data = self._refresh_snapshot(sess, page, max_text=max_text + 200, max_elements=max_els + 30)
        text = format_snapshot(
            title=data["title"],
            url=data["url"],
            text=data["text"],
            elements=sess.elements,
            frames=sess.frames,
            max_text_chars=max_text,
            max_elements=max_els,
            notes=notes,
        )
        return {
            "title": data["title"],
            "url": data["url"],
            "snapshot": text,
            "bot_wall": detect_bot_wall(data["title"], data["url"], data["text"], sess.frames),
        }

    def _guard_or_unavailable(self) -> dict[str, Any] | None:
        if not self.enabled:
            return {"status": "error", "message": "El navegador de Elias está desactivado (BROWSER_ENABLED=false)."}
        if not self.engine.available():
            return {"status": "error", "message": NOT_INSTALLED_MSG}
        return None

    def _run(self, impl: Callable[[_Session], dict[str, Any]], *, timeout: float = CALL_TIMEOUT_SEC) -> dict[str, Any]:
        blocked = self._guard_or_unavailable()
        if blocked:
            return blocked
        sess = self._session()

        def watched(active: _Session) -> dict[str, Any]:
            self._follow_live(active)
            try:
                return impl(active)
            finally:
                self._follow_live(active)

        with self._lock:
            self._inflight += 1
        try:
            result = self._call(watched, sess, timeout=timeout)
            self._last_error = ""
        except BrowserUnavailableError as exc:
            self._last_error = str(exc)
            return {"status": "error", "message": str(exc)}
        except ValueError as exc:
            return {"status": "error", "message": str(exc)}
        except Exception as exc:  # Playwright TimeoutError / target closed / crashes
            msg = str(exc).splitlines()[0][:300] if str(exc) else exc.__class__.__name__
            if "Timeout" in exc.__class__.__name__ or "Timeout" in msg:
                msg = f"Tiempo agotado: {msg}"
            self._last_error = msg
            logger.warning("Elias: acción de navegador fallida: %s", msg)
            if not self.engine.is_running():
                with self._lock:
                    self._sessions.clear()
            return {"status": "error", "message": msg}
        finally:
            with self._lock:
                self._inflight -= 1
            sess.last_activity = time.monotonic()
            self._ensure_reaper_if_running()
        return result

    def _ensure_reaper_if_running(self) -> None:
        if not self.use_mock and self.engine.is_running():
            self._ensure_reaper()

    # ---- live view ---------------------------------------------------------------------

    def live_attach(self, session_id: str) -> None:
        """Start watching a session. Frames are only captured while somebody watches."""
        with self._lock:
            self._live.setdefault(session_id, _LiveView()).viewers += 1

    def live_detach(self, session_id: str) -> None:
        with self._lock:
            view = self._live.get(session_id)
            if view is None:
                return
            view.viewers -= 1
            if view.viewers > 0:
                return
            del self._live[session_id]
        if view.cast is not None and self.engine.is_running():
            try:
                self._call(self.engine.stop_screencast, view.cast, timeout=10)
            except Exception:
                logger.debug("Elias: no se pudo parar la vista en directo", exc_info=True)

    def _follow_live(self, sess: _Session) -> None:
        """Keep the stream on the session's active tab. Never breaks the action being watched."""
        view = self._live.get(sess.session_id)
        page = sess.page()
        if view is None or page is None or not self.engine.page_alive(page):
            return
        try:
            view.url = self.engine.page_info(page)[0]
            if view.page is page:
                return
            if self.use_mock:
                view.page = page
                view.push_frame(self.engine.screenshot(page, False))
                return
            if view.cast is not None:
                self.engine.stop_screencast(view.cast)
            view.page = page
            view.cast = self.engine.start_screencast(page, view.push_frame)
        except Exception:
            logger.debug("Elias: vista en directo no disponible", exc_info=True)

    def _show_action(self, sess: _Session, page: Any, kind: str, target: str = "", ref: str = "") -> None:
        """Tell viewers what is about to happen and where the pointer is."""
        view = self._live.get(sess.session_id)
        if view is None:
            return
        center = None
        if ref and not self.use_mock:
            try:
                center = self.engine.element_center(page, ref)
            except Exception:
                center = None
        view.action = {"kind": kind, "target": _truncate(target, 60), "x": center[0] if center else None,
                       "y": center[1] if center else None}
        view.action_seq += 1

    def live_state(self, session_id: str) -> dict[str, Any] | None:
        view = self._live.get(session_id)
        if view is None:
            return None
        with self._lock:
            sess = self._sessions.get(session_id)
            open_now = bool(sess and sess.pages) and self.engine.is_running()
        return {
            "open": open_now, "url": view.url, "frame": view.frame, "frame_seq": view.frame_seq,
            "action": view.action, "action_seq": view.action_seq,
        }

    def live_tick(self, session_id: str) -> None:
        """Let pending frames through while the agent is thinking (no Playwright call in progress)."""
        with self._lock:
            sess = self._sessions.get(session_id)
            if self.use_mock or self._inflight or sess is None or not sess.pages:
                return
        if not self.engine.is_running():
            return

        def impl() -> None:
            page = sess.page()
            if page is not None and self.engine.page_alive(page):
                self._follow_live(sess)
                page.wait_for_timeout(40)

        try:
            self._call(impl, timeout=15)
        except Exception:
            logger.debug("Elias: refresco en directo omitido", exc_info=True)

    # ---- tools -------------------------------------------------------------------------

    def browser_open(self, url: str, new_tab: bool = False) -> dict[str, Any]:
        try:
            clean = validate_browser_url(url, allow_internal=self._allow_internal, resolve_dns=not self.use_mock)
        except ValueError as exc:
            return {"status": "blocked_url", "message": str(exc)}

        def impl(sess: _Session) -> dict[str, Any]:
            page = self._ensure_page_impl(sess, new_tab=bool(new_tab))
            sess.awaiting_user = False
            self._show_action(sess, page, "open", _host(clean))
            self.engine.goto(page, clean)
            notes = []
            cookie = self.engine.dismiss_cookies(page)
            if cookie:
                notes.append(f"Banner de cookies cerrado automáticamente ({cookie}).")
            snap = self._snapshot_impl(sess, compact=False, notes=notes)
            return {"status": "ok", **snap}

        return self._run(impl)

    def browser_snapshot(self) -> dict[str, Any]:
        return self._run(lambda sess: {"status": "ok", **self._snapshot_impl(sess, compact=False)})

    def _element_for(self, sess: _Session, page: Any, ref: str) -> dict[str, Any]:
        live = self.engine.describe(page, ref)
        cached = next((e for e in sess.elements if e.get("ref") == ref), {})
        merged = {**cached, **{k: v for k, v in live.items() if v not in (None, "")}}
        merged["ref"] = ref
        return merged

    def browser_click(self, ref: str) -> dict[str, Any]:
        def impl(sess: _Session) -> dict[str, Any]:
            page = self._require_page(sess)
            el = self._element_for(sess, page, str(ref))
            url, _ = self.engine.page_info(page)
            blocked = check_click_guard(el, page_url=url, elements=sess.elements, frames=sess.frames)
            if blocked:
                return {**blocked, "ref": ref, "element": _truncate(el.get("name"), 80)}
            self._show_action(sess, page, "click", str(el.get("name") or ""), str(ref))
            new_pages = self.engine.click(page, str(ref))
            notes = []
            if new_pages:
                sess.pages.extend(new_pages)
                sess.active = len(sess.pages) - 1
                self._prune_pages(sess)
                notes.append("El clic abrió una pestaña nueva; ahora es la activa (browser_tabs para cambiar).")
            snap = self._snapshot_impl(sess, compact=True, notes=notes)
            return {"status": "ok", "clicked": _truncate(el.get("name"), 80), **snap}

        return self._run(impl)

    def browser_type(self, ref: str, text: str, submit: bool = False) -> dict[str, Any]:
        text = str(text or "")
        profile_values = _profile_value_variants(self.get_profile())

        def impl(sess: _Session) -> dict[str, Any]:
            page = self._require_page(sess)
            el = self._element_for(sess, page, str(ref))
            blocked = check_type_guard(el, text, allowed_values=profile_values, user_text=sess.user_text)
            if blocked:
                return {**blocked, "ref": ref, "field": _truncate(el.get("name") or el.get("placeholder"), 80)}
            url, _ = self.engine.page_info(page)
            if submit and page_has_payment_inputs(sess.elements, sess.frames):
                return {"status": "blocked_payment_step", "message": PAYMENT_HANDOFF_MSG}
            sequential = _norm(el.get("role")) == "combobox" or (bool(el.get("aria_autocomplete")) and el.get("tag") == "input")
            self._show_action(sess, page, "type", str(el.get("name") or el.get("placeholder") or ""), str(ref))
            self.engine.fill(page, str(ref), text, sequential=sequential)
            if submit:
                self.engine.press(page, "Enter", str(ref))
                snap = self._snapshot_impl(sess, compact=True)
                return {"status": "ok", "typed_into": _truncate(el.get("name"), 60), "submitted": True, **snap}
            return {
                "status": "ok",
                "typed_into": _truncate(el.get("name") or el.get("placeholder"), 60),
                "hint": "Si es un campo con autocompletado, haz browser_snapshot para ver las sugerencias.",
            }

        return self._run(impl)

    def browser_select(self, ref: str, value_or_label: str) -> dict[str, Any]:
        def impl(sess: _Session) -> dict[str, Any]:
            page = self._require_page(sess)
            el = self._element_for(sess, page, str(ref))
            if _norm(el.get("tag")) != "select":
                return {
                    "status": "error",
                    "message": "No es un <select> nativo: ábrelo con browser_click y elige la opción con otro clic.",
                }
            if is_payment_field(el):
                return {"status": "blocked_payment_step", "message": PAYMENT_HANDOFF_MSG}
            if is_document_field(el):
                return {
                    "status": "blocked_personal_data",
                    "message": "Los datos de documentos (DNI/pasaporte) los introduce el usuario, no Elias.",
                }
            self._show_action(sess, page, "select", str(el.get("name") or ""), str(ref))
            chosen = self.engine.select(page, str(ref), str(value_or_label))
            return {"status": "ok", "selected": chosen}

        return self._run(impl)

    def browser_press(self, key: str) -> dict[str, Any]:
        canonical = ALLOWED_KEYS.get(_norm(key).replace(" ", ""))
        if not canonical:
            return {"status": "error", "message": f"Tecla no permitida. Usa una de: {', '.join(sorted(set(ALLOWED_KEYS.values())))}"}

        def impl(sess: _Session) -> dict[str, Any]:
            page = self._require_page(sess)
            url, _ = self.engine.page_info(page)
            if canonical == "Enter" and page_has_payment_inputs(sess.elements, sess.frames):
                return {"status": "blocked_payment_step", "message": PAYMENT_HANDOFF_MSG}
            self.engine.press(page, canonical)
            if canonical == "Enter":
                return {"status": "ok", "key": canonical, **self._snapshot_impl(sess, compact=True)}
            return {"status": "ok", "key": canonical}

        return self._run(impl)

    def browser_scroll(self, direction: str = "down", amount: int = 1) -> dict[str, Any]:
        direction = "up" if _norm(direction) in {"up", "arriba"} else "down"
        amount = max(1, min(10, int(amount or 1)))

        def impl(sess: _Session) -> dict[str, Any]:
            page = self._require_page(sess)
            self._show_action(sess, page, "scroll")
            self.engine.scroll(page, direction, amount)
            return {"status": "ok", **self._snapshot_impl(sess, compact=True)}

        return self._run(impl)

    def browser_back(self) -> dict[str, Any]:
        def impl(sess: _Session) -> dict[str, Any]:
            page = self._require_page(sess)
            self._show_action(sess, page, "back")
            self.engine.back(page)
            return {"status": "ok", **self._snapshot_impl(sess, compact=True)}

        return self._run(impl)

    def browser_wait(self, seconds: float = 2, text: str = "") -> dict[str, Any]:
        secs = max(0.2, min(10.0, float(seconds or 2)))

        def impl(sess: _Session) -> dict[str, Any]:
            page = self._require_page(sess)
            found = self.engine.wait(page, secs, str(text or ""))
            url, title = self.engine.page_info(page)
            return {"status": "ok", "found": found, "url": url, "title": title}

        return self._run(impl, timeout=CALL_TIMEOUT_SEC + 10)

    def browser_find(self, text: str) -> dict[str, Any]:
        needle = _norm(text)
        if not needle:
            return {"status": "error", "message": "Indica el texto a buscar."}

        def impl(sess: _Session) -> dict[str, Any]:
            page = self._require_page(sess)
            data = self._refresh_snapshot(sess, page, max_text=60_000, max_elements=400)
            matches = [
                _element_line(e)
                for e in sess.elements
                if needle in _norm(" ".join(str(e.get(k) or "") for k in ("name", "placeholder", "value", "href", "title")))
            ][:25]
            lines = [ln.strip() for ln in str(data.get("text") or "").splitlines() if needle in _norm(ln)]
            snippets = [_truncate(ln, 220) for ln in lines[:15]]
            return {
                "status": "ok",
                "url": data.get("url"),
                "element_matches": matches,
                "text_matches": snippets,
                "count": len(matches) + len(lines),
            }

        return self._run(impl)

    def _attach_screenshot(self, png: bytes, *, title: str, caption: str, url: str) -> str:
        artifact_id = f"shot_{uuid.uuid4().hex[:10]}"
        b64 = base64.b64encode(png).decode("ascii")
        safe_caption = html_lib.escape(caption or "")
        safe_url = html_lib.escape(url or "")
        html_doc = (
            "<!doctype html><html><head><meta charset='utf-8'><style>"
            "body{margin:0;background:transparent;font-family:system-ui,sans-serif;color:#cbd5e1}"
            "img{display:block;width:100%;height:auto;border-radius:10px;border:1px solid rgba(148,163,184,.25)}"
            "p{font-size:12px;margin:6px 2px;word-break:break-all;opacity:.8}</style></head><body>"
            f"<img alt='{safe_caption or 'Captura del navegador'}' src='data:image/png;base64,{b64}'>"
            f"<p>{safe_caption}{' · ' if safe_caption and safe_url else ''}{safe_url}</p>"
            "<script>const s=()=>parent.postMessage({type:'ian-visual-height',height:document.body.scrollHeight},'*');"
            "window.addEventListener('load',s);setTimeout(s,300);</script></body></html>"
        )
        artifact = VisualArtifact(
            artifact_id=artifact_id,
            title=title,
            kind="screenshot",
            summary=_truncate(f"{caption} {url}".strip(), 300),
            html=html_doc,
            svg="",
            png_b64=b64,
            spec=None,
        )
        bucket = _current_artifacts_bucket()
        if bucket is not None:
            bucket.append(artifact)
        return artifact_id

    def _now_label(self) -> str:
        try:
            return datetime.now(ZoneInfo(self.timezone)).strftime("%d/%m/%Y %H:%M")
        except Exception:
            return datetime.now().strftime("%d/%m/%Y %H:%M")

    def browser_screenshot(self, full_page: bool = False, caption: str = "") -> dict[str, Any]:
        def impl(sess: _Session) -> dict[str, Any]:
            page = self._require_page(sess)
            png = self.engine.screenshot(page, bool(full_page))
            url, title = self.engine.page_info(page)
            sess.last_screenshot = png
            sess.last_screenshot_at = self._now_label()
            return {"png": png, "url": url, "title": title}

        res = self._run(impl, timeout=60)
        if "png" not in res:
            return res
        art_id = self._attach_screenshot(
            res["png"], title=f"Elias · {_truncate(res['title'] or _host(res['url']), 60)}", caption=caption, url=res["url"]
        )
        return {"status": "ok", "artifact_id": art_id, "url": res["url"], "title": res["title"], "attached": True}

    def browser_tabs(self, switch_to: int | None = None) -> dict[str, Any]:
        def impl(sess: _Session) -> dict[str, Any]:
            self._prune_pages(sess)
            if switch_to is not None and str(switch_to).strip() != "":
                idx = int(switch_to)
                if not 0 <= idx < len(sess.pages):
                    return {"status": "error", "message": f"Pestaña {idx} inexistente."}
                sess.active = idx
            tabs = []
            for i, p in enumerate(sess.pages):
                url, title = self.engine.page_info(p)
                tabs.append({"index": i, "url": url, "title": _truncate(title, 80), "active": i == sess.active})
            return {"status": "ok", "tabs": tabs, "max_tabs": MAX_TABS_PER_SESSION}

        return self._run(impl)

    def browser_close(self) -> dict[str, Any]:
        sid = _current_session_id()
        return self.close_session(sid)

    def close_session(self, session_id: str) -> dict[str, Any]:
        with self._lock:
            sess = self._sessions.pop(session_id, None)
            remaining = len(self._sessions)
        if sess is not None and sess.pages:

            def impl() -> None:
                for p in sess.pages:
                    self.engine.close_page(p)

            try:
                self._call(impl, timeout=30)
            except Exception:
                pass
        if remaining == 0 and self.engine.is_running():
            self.close_all()
        return {"status": "closed", "message": "Navegador cerrado para esta conversación."}

    def handoff_to_user(self, summary: str, url: str = "") -> dict[str, Any]:
        sess_holder: dict[str, Any] = {}

        def impl(sess: _Session) -> dict[str, Any]:
            sess_holder["sess"] = sess
            page = self._require_page(sess)
            png = self.engine.screenshot(page, False)
            cur_url, title = self.engine.page_info(page)
            sess.last_screenshot = png
            sess.last_screenshot_at = self._now_label()
            sess.awaiting_user = True
            sess.handoff_summary = str(summary or "")[:2000]
            sess.handoff_at = sess.last_screenshot_at
            return {"png": png, "url": cur_url, "title": title}

        res = self._run(impl, timeout=60)
        if "png" not in res:
            # Even without a page we can still hand off a link + summary.
            sess = sess_holder.get("sess") or self._session()
            sess.awaiting_user = True
            sess.handoff_summary = str(summary or "")[:2000]
            sess.handoff_at = self._now_label()
            if url:
                try:
                    validate_browser_url(url, resolve_dns=False)
                except ValueError:
                    url = ""
            return {
                "status": "awaiting_user",
                "url": url,
                "summary": summary,
                "screenshot": False,
                "message": res.get("message", ""),
            }
        link = res["url"]
        if url:
            try:
                link = validate_browser_url(url, resolve_dns=False)
            except ValueError:
                pass
        art_id = self._attach_screenshot(
            res["png"], title="Elias · listo para que pagues tú", caption=_truncate(summary, 200), url=link
        )
        return {
            "status": "awaiting_user",
            "url": link,
            "current_url": res["url"],
            "summary": summary,
            "artifact_id": art_id,
            "seen_at": self._now_label(),
            "message": (
                "Entregado al usuario: él completa el pago en su dispositivo. Ojo: el carrito/sesión vive en el navegador "
                "del servidor; si el enlace no conserva la selección, deberá repetir la selección con los datos indicados. "
                f"La página se mantiene abierta hasta {self.idle_timeout_sec}s de inactividad."
            ),
        }

    # ---- profile ---------------------------------------------------------------------

    def _profile_file(self) -> Path | None:
        return self.data_dir / "traveler_profile.json" if self.data_dir else None

    def get_profile(self) -> dict[str, str]:
        raw: Any = None
        if self.db is not None:
            try:
                raw = self.db.get_runtime_settings().get(self.PROFILE_SETTINGS_KEY)
            except Exception:
                raw = None
        elif self._profile_file() is not None and self._profile_file().exists():  # type: ignore[union-attr]
            try:
                raw = json.loads(self._profile_file().read_text(encoding="utf-8"))  # type: ignore[union-attr]
            except Exception:
                raw = None
        else:
            raw = self._profile_cache
        if not isinstance(raw, dict):
            return {k: "" for k in PROFILE_KEYS}
        out = {k: "" for k in PROFILE_KEYS}
        for k in PROFILE_KEYS:
            if raw.get(k) is not None:
                out[k] = str(raw.get(k))
        return out

    def set_profile(self, data: dict[str, Any]) -> dict[str, str]:
        clean = validate_traveler_profile(data)
        merged = {**self.get_profile(), **clean}
        if self.db is not None:
            self.db.set_runtime_settings({self.PROFILE_SETTINGS_KEY: merged})
        elif self._profile_file() is not None:
            path = self._profile_file()
            path.parent.mkdir(parents=True, exist_ok=True)  # type: ignore[union-attr]
            path.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")  # type: ignore[union-attr]
        else:
            self._profile_cache = merged
        return merged

    def get_traveler_profile(self) -> dict[str, Any]:
        profile = self.get_profile()
        filled = {k: v for k, v in profile.items() if v}
        return {
            "status": "ok",
            "profile": filled,
            "missing": [k for k in PROFILE_KEYS if not profile.get(k) and k != "notes"],
            "note": (
                "Solo puedes rellenar formularios con estos datos o con lo que el usuario te diga. "
                "Documentos de identidad y datos de pago NUNCA: los introduce el usuario."
            ),
        }

    # ---- status (API) --------------------------------------------------------------------

    def _browser_rss_mb(self) -> float | None:
        if self.use_mock or not self.engine.is_running():
            return None
        try:
            return _descendant_rss_mb(os.getpid())
        except Exception:
            return None

    def status(self) -> dict[str, Any]:
        running = self.engine.is_running()
        with self._lock:
            sessions = list(self._sessions.values())
            last_sid = self._last_session_id
        sess_out = []
        for s in sessions:
            urls = []
            for p in list(s.pages):
                try:
                    urls.append(self.engine.page_info(p)[0] if self.use_mock else str(getattr(p, "url", "")))
                except Exception:
                    continue
            sess_out.append(
                {
                    "session_id": s.session_id,
                    "tabs": len(urls),
                    "urls": urls,
                    "current_url": urls[s.active] if 0 <= s.active < len(urls) else "",
                    "awaiting_user": s.awaiting_user,
                    "handoff_summary": s.handoff_summary,
                    "handoff_at": s.handoff_at,
                    "idle_sec": int(time.monotonic() - s.last_activity),
                    "has_screenshot": s.last_screenshot is not None,
                }
            )
        active = next((s for s in sess_out if s["session_id"] == last_sid), sess_out[0] if sess_out else None)
        rss = self._browser_rss_mb()
        current_url = active["current_url"] if active else ""
        return {
            "enabled": self.enabled,
            "mode": self.engine.name if self.engine.available() else "unavailable",
            "installed": self.engine.available(),
            "running": running,
            "tabs": sum(s["tabs"] for s in sess_out),
            "current_url": current_url,
            "current_host": _host(current_url),
            "awaiting_user": bool(active and active["awaiting_user"]),
            "active_session_id": active["session_id"] if active else "",
            "sessions": sess_out,
            "idle_timeout_sec": self.idle_timeout_sec,
            "memory_mb": rss,
            "memory_note": (
                f"Chromium usa ~{rss:.0f} MB ahora mismo." if rss else
                "Chromium headless se arranca solo al usarlo (~150-300 MB) y se cierra tras "
                f"{self.idle_timeout_sec}s sin uso."
            ),
            "last_error": self._last_error,
        }

    def latest_screenshot(self, session_id: str | None = None, *, fresh: bool = True) -> bytes | None:
        """PNG of the given/most-recent session (fresh capture if the page is alive, else the stored one)."""
        with self._lock:
            sid = session_id or self._last_session_id
            sess = self._sessions.get(sid) if sid else None
        if sess is None:
            return None
        if fresh and self.engine.is_running():
            def impl() -> bytes | None:
                page = sess.page()
                if page is None or not self.engine.page_alive(page):
                    return None
                return self.engine.screenshot(page, False)

            try:
                png = self._call(impl, timeout=30)
                if png:
                    sess.last_screenshot = png
                    sess.last_screenshot_at = self._now_label()
            except Exception:
                pass
        return sess.last_screenshot

    # ---- ToolSpecs ---------------------------------------------------------------------

    def build_tools(self) -> list[ToolSpec]:
        """Return Elias's browser ToolSpecs (Spanish descriptions)."""
        ref_prop = {"type": "string", "description": "Referencia del elemento tal como sale en el snapshot, p. ej. 'e12' o 'f1e3'."}
        return [
            ToolSpec(
                name="browser_open",
                description=(
                    "Abre una URL pública (http/https) en el navegador headless de Elias y devuelve un snapshot: título, URL, "
                    "texto principal y elementos interactivos numerados [eN]. Cierra banners de cookies automáticamente."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "url": {"type": "string", "description": "URL completa a abrir."},
                        "new_tab": {"type": "boolean", "description": "Abrir en otra pestaña (máx. 2). Defecto false."},
                    },
                    "required": ["url"],
                },
                func=self.browser_open,
            ),
            ToolSpec(
                name="browser_snapshot",
                description="Vuelve a leer la página actual (texto + elementos interactivos con refs). Úsalo solo cuando lo necesites.",
                parameters={"type": "object", "properties": {}},
                func=self.browser_snapshot,
            ),
            ToolSpec(
                name="browser_click",
                description=(
                    "Hace clic en un elemento por su ref. Bloquea automáticamente botones de pago final, logins y subidas. "
                    "Devuelve un snapshot compacto de la página resultante."
                ),
                parameters={"type": "object", "properties": {"ref": ref_prop}, "required": ["ref"]},
                func=self.browser_click,
            ),
            ToolSpec(
                name="browser_type",
                description=(
                    "Escribe texto en un campo (buscadores, origen/destino, fechas, datos del perfil de viajero). Prohibido en "
                    "campos de tarjeta/pago, contraseñas y documentos. Datos personales solo del perfil o dichos por el usuario."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "ref": ref_prop,
                        "text": {"type": "string", "description": "Texto a escribir (sustituye el contenido actual)."},
                        "submit": {"type": "boolean", "description": "Pulsar Enter al terminar. Defecto false."},
                    },
                    "required": ["ref", "text"],
                },
                func=self.browser_type,
            ),
            ToolSpec(
                name="browser_select",
                description="Elige una opción de un desplegable <select> nativo por etiqueta o valor.",
                parameters={
                    "type": "object",
                    "properties": {
                        "ref": ref_prop,
                        "value_or_label": {"type": "string", "description": "Texto visible o valor de la opción."},
                    },
                    "required": ["ref", "value_or_label"],
                },
                func=self.browser_select,
            ),
            ToolSpec(
                name="browser_press",
                description="Pulsa una tecla en la página (Enter, Tab, Escape, ArrowDown/Up, PageDown/Up, Home, End, Backspace, Space).",
                parameters={
                    "type": "object",
                    "properties": {"key": {"type": "string", "description": "Nombre de la tecla."}},
                    "required": ["key"],
                },
                func=self.browser_press,
            ),
            ToolSpec(
                name="browser_scroll",
                description="Desplaza la página arriba o abajo (amount = nº de pantallas, 1-10) y devuelve un snapshot compacto.",
                parameters={
                    "type": "object",
                    "properties": {
                        "direction": {"type": "string", "description": "'down' (defecto) o 'up'."},
                        "amount": {"type": "integer", "description": "Pantallas a desplazar (defecto 1)."},
                    },
                },
                func=self.browser_scroll,
            ),
            ToolSpec(
                name="browser_back",
                description="Vuelve a la página anterior del historial.",
                parameters={"type": "object", "properties": {}},
                func=self.browser_back,
            ),
            ToolSpec(
                name="browser_wait",
                description="Espera hasta 10 s, o hasta que aparezca un texto (útil mientras cargan resultados de vuelos/hoteles).",
                parameters={
                    "type": "object",
                    "properties": {
                        "seconds": {"type": "number", "description": "Segundos máximos (≤10, defecto 2)."},
                        "text": {"type": "string", "description": "Texto a esperar (opcional)."},
                    },
                },
                func=self.browser_wait,
            ),
            ToolSpec(
                name="browser_find",
                description="Busca un texto en toda la página (no solo lo visible en el snapshot) y devuelve coincidencias y refs.",
                parameters={
                    "type": "object",
                    "properties": {"text": {"type": "string", "description": "Texto a buscar (sin distinguir mayúsculas/acentos)."}},
                    "required": ["text"],
                },
                func=self.browser_find,
            ),
            ToolSpec(
                name="browser_screenshot",
                description="Hace una captura de la pestaña y la adjunta al chat (web y Telegram). Úsala para mostrar opciones o pruebas.",
                parameters={
                    "type": "object",
                    "properties": {
                        "full_page": {"type": "boolean", "description": "Captura de página completa (recortada a 3000 px). Defecto false."},
                        "caption": {"type": "string", "description": "Pie de foto breve."},
                    },
                },
                func=self.browser_screenshot,
            ),
            ToolSpec(
                name="browser_tabs",
                description="Lista las pestañas de esta conversación (máx. 2) y opcionalmente cambia a otra.",
                parameters={
                    "type": "object",
                    "properties": {"switch_to": {"type": "integer", "description": "Índice de pestaña a activar (opcional)."}},
                },
                func=self.browser_tabs,
            ),
            ToolSpec(
                name="browser_close",
                description="Cierra las pestañas de esta conversación (y el navegador si nadie más lo usa) para liberar memoria.",
                parameters={"type": "object", "properties": {}},
                func=self.browser_close,
            ),
            ToolSpec(
                name="get_traveler_profile",
                description="Devuelve el perfil de viajero del usuario (nombre, email, teléfono, aeropuerto base, moneda...). Sin documentos ni pagos.",
                parameters={"type": "object", "properties": {}},
                func=self.get_traveler_profile,
            ),
            ToolSpec(
                name="handoff_to_user",
                description=(
                    "Entrega el proceso al usuario justo antes del pago (o ante login/captcha): hace captura, devuelve el "
                    "enlace actual y el resumen, y deja la sesión 'esperando al usuario'. El usuario paga, Elias nunca."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "summary": {"type": "string", "description": "Resumen de lo preparado: opción elegida, precio visto, datos rellenados, qué falta."},
                        "url": {"type": "string", "description": "Enlace directo alternativo (opcional; defecto la URL actual)."},
                    },
                    "required": ["summary"],
                },
                func=self.handoff_to_user,
            ),
        ]


def _profile_value_variants(profile: dict[str, str]) -> list[str]:
    """Profile values plus common reformattings (full name, DD/MM/YYYY birth date, phone w/o prefix)."""
    values = [v for k, v in profile.items() if v and k != "notes"]
    first, last = profile.get("first_name", ""), profile.get("last_name", "")
    if first and last:
        values += [f"{first} {last}", f"{last} {first}", f"{last}, {first}"]
    bd = profile.get("birth_date", "")
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", bd)
    if m:
        y, mo, d = m.groups()
        values += [f"{d}/{mo}/{y}", f"{d}-{mo}-{y}", f"{mo}/{d}/{y}", f"{d}.{mo}.{y}", d, mo, y, str(int(d)), str(int(mo))]
    phone = re.sub(r"[\s\-()]", "", profile.get("phone", ""))
    if phone:
        values.append(phone)
        if phone.startswith("+") and len(phone) > 9:
            values += [phone[-9:], phone[1:]]
    return values


def _descendant_rss_mb(root_pid: int) -> float:
    """Sum RSS (MB) of all descendant processes of ``root_pid`` (Chromium tree). Linux /proc, else `ps`."""
    procs: dict[int, tuple[int, int]] = {}
    proc = Path("/proc")
    if proc.exists() and sys.platform.startswith("linux"):
        page_kb = os.sysconf("SC_PAGE_SIZE") // 1024
        for entry in proc.iterdir():
            if not entry.name.isdigit():
                continue
            try:
                stat = (entry / "stat").read_text().rsplit(")", 1)[1].split()
                ppid = int(stat[1])
                rss_kb = int((entry / "statm").read_text().split()[1]) * page_kb
                procs[int(entry.name)] = (ppid, rss_kb)
            except Exception:
                continue
    else:
        out = subprocess.run(["ps", "-A", "-o", "pid=,ppid=,rss="], capture_output=True, text=True, timeout=5).stdout
        for line in out.splitlines():
            parts = line.split()
            if len(parts) == 3:
                procs[int(parts[0])] = (int(parts[1]), int(parts[2]))
    children: dict[int, list[int]] = {}
    for pid, (ppid, _) in procs.items():
        children.setdefault(ppid, []).append(pid)
    total = 0
    stack = list(children.get(root_pid, []))
    while stack:
        pid = stack.pop()
        total += procs.get(pid, (0, 0))[1]
        stack.extend(children.get(pid, []))
    return total / 1024.0
