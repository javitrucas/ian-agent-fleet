"""Gmail API tools for Claudia (Secretaria) using user OAuth2 credentials and offline mock mode."""

from __future__ import annotations

import base64
import html as html_lib
import re
import threading
import time
from email.message import EmailMessage
from pathlib import Path
from typing import Any

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from src.core.database import Database
from src.core.interfaces import ToolSpec
from src.tools.google_auth import load_oauth_user_credentials

GMAIL_SCOPES = (
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
)
_TAG_RE = re.compile(r"<[^>]+>")
_SPACE_RE = re.compile(r"[ \t\r\f\v]+")
_BLANK_LINES_RE = re.compile(r"\n{3,}")


def _decode_b64url(raw: str) -> str:
    if not raw:
        return ""
    padded = raw + "=" * (-len(raw) % 4)
    try:
        return base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8", errors="replace")
    except Exception:
        return ""


def _strip_html(raw_html: str) -> str:
    text = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", raw_html)
    text = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</li>", "\n", text)
    text = _TAG_RE.sub(" ", text)
    text = html_lib.unescape(text)
    lines = [_SPACE_RE.sub(" ", line).strip() for line in text.splitlines()]
    return _BLANK_LINES_RE.sub("\n\n", "\n".join(lines)).strip()


def _extract_body_text(payload: dict[str, Any]) -> str:
    """Walk MIME parts cleanly preferring text/plain and falling back to text/html."""
    plain_parts: list[str] = []
    html_parts: list[str] = []

    def _walk(node: dict[str, Any]) -> None:
        mime = str(node.get("mimeType") or "").lower()
        body = node.get("body") or {}
        data = str(body.get("data") or "")
        if data:
            decoded = _decode_b64url(data)
            if mime == "text/plain":
                plain_parts.append(decoded)
            elif mime == "text/html":
                html_parts.append(decoded)
        for child in node.get("parts") or []:
            if isinstance(child, dict):
                _walk(child)

    _walk(payload)
    if plain_parts:
        return "\n\n".join(p.strip() for p in plain_parts if p.strip()).strip()
    if html_parts:
        return _strip_html("\n\n".join(html_parts))
    return ""


# Gmail search operators the mock evaluator understands but cannot evaluate (no real dates or
# categories in the fixtures): they always match so queries stay usable in mock mode.
_MOCK_IGNORED_OPERATORS = ("newer_than", "older_than", "after", "before", "category", "in", "label", "has", "larger", "smaller")


def _mock_term_matches(term: str, msg: dict[str, Any]) -> bool:
    negate = term.startswith("-") and len(term) > 1
    if negate:
        term = term[1:]
    term = term.strip('"').lower()
    if ":" in term:
        op, _, value = term.partition(":")
        value = value.strip('"')
        if op in _MOCK_IGNORED_OPERATORS:
            return True
        if op == "is":
            hit = bool(msg.get("unread")) if value == "unread" else (not msg.get("unread")) if value == "read" else True
        elif op == "from":
            hit = value in str(msg.get("from") or "").lower()
        elif op == "subject":
            hit = value in str(msg.get("subject") or "").lower()
        else:
            hit = True
    else:
        hay = f"{msg.get('from', '')} {msg.get('subject', '')} {msg.get('snippet', '')} {msg.get('body', '')}".lower()
        hit = term in hay
    return (not hit) if negate else hit


def _mock_query_matches(query: str, msg: dict[str, Any]) -> bool:
    """Tiny evaluator of Gmail query syntax for mock mode: AND of terms, `{a b}` / `a OR b` any-of."""
    spaced = re.sub(r"([{}()])", r" \1 ", query or "")
    tokens = re.findall(r'-?\w+:"[^"]*"|"[^"]*"|\S+', spaced)
    groups: list[list[str]] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok in {"{", "("}:
            closing = "}" if tok == "{" else ")"
            j = i + 1
            inner: list[str] = []
            while j < len(tokens) and tokens[j] != closing:
                if tokens[j] != "OR":
                    inner.append(tokens[j])
                j += 1
            if inner:
                # `{a b}` is any-of in Gmail; `(a b)` is all-of unless it uses OR.
                is_any = tok == "{" or "OR" in tokens[i + 1 : j]
                groups.extend([inner] if is_any else [[t] for t in inner])
            i = j + 1
            continue
        if tok == "OR" and groups and i + 1 < len(tokens):
            groups[-1].append(tokens[i + 1])
            i += 2
            continue
        if tok not in {"}", ")"}:
            groups.append([tok])
        i += 1
    return all(any(_mock_term_matches(t, msg) for t in group) for group in groups)


def _header_map(headers: list[dict[str, Any]] | None) -> dict[str, str]:
    out: dict[str, str] = {}
    for h in headers or []:
        name = str(h.get("name") or "").strip().lower()
        val = str(h.get("value") or "").strip()
        if name and name not in out:
            out[name] = val
    return out


class GmailService:
    """Lightweight Gmail client for reading/searching inbox and sending confirmed emails."""

    def __init__(
        self,
        *,
        use_mock: bool = True,
        db: Database | None = None,
        oauth_client_path: Path | str = Path("credentials/client_secret.json"),
        token_path: Path | str = Path("data/google_token.json"),
        cache_ttl_sec: float = 60.0,
    ) -> None:
        self.use_mock = bool(use_mock)
        self.db = db
        self.oauth_client_path = Path(oauth_client_path)
        self.token_path = Path(token_path)
        self._cache_ttl_sec = max(0.0, float(cache_ttl_sec))
        self._cache_lock = threading.Lock()
        self._search_cache: dict[tuple[str, int, bool], tuple[float, dict[str, Any]]] = {}

        self._mock_messages: list[dict[str, Any]] = [
            {
                "id": "msg_mock_001",
                "thread_id": "thr_mock_001",
                "from": "Vuelos Iberia <info@iberia.com>",
                "to": "javitrucas@gmail.com",
                "subject": "Confirmación vuelo Madrid - Londres (IB3166)",
                "date": "Thu, 10 Dec 2026 09:15:00 +0100",
                "unread": True,
                "labels": ["INBOX", "UNREAD", "IMPORTANT", "CATEGORY_UPDATES"],
                "snippet": "Tu vuelo IB3166 sale el 15 de diciembre a las 10:30 desde la T4.",
                "body": (
                    "Hola Javi,\n\n"
                    "Confirmación de tu reserva IB3166:\n"
                    "- Salida: 15 de diciembre de 2026, 10:30 (Madrid T4)\n"
                    "- Llegada: 12:05 (London Heathrow T5)\n"
                    "- Localizador: IBER88X"
                ),
            },
            {
                "id": "msg_mock_002",
                "thread_id": "thr_mock_002",
                "from": "Hyrox Spain <athletes@hyrox.es>",
                "to": "javitrucas@gmail.com",
                "subject": "Horarios de salida Hyrox Bilbao",
                "date": "Wed, 09 Dec 2026 18:40:00 +0100",
                "unread": False,
                "labels": ["INBOX", "CATEGORY_UPDATES"],
                "list_unsubscribe": True,
                "snippet": "Ya puedes consultar tu ola asignada y normativa de check-in.",
                "body": (
                    "Hola atleta,\n\n"
                    "Tu tanda Men Open comenzará a las 11:20. "
                    "Recuerda llevar DNI y llegar 75 minutos antes al recinto BEC."
                ),
            },
            {
                "id": "msg_mock_003",
                "thread_id": "thr_mock_003",
                "from": "Facturación Hetzner <billing@hetzner.com>",
                "to": "javitrucas@gmail.com",
                "subject": "Invoice R0029182 — CAX11 Cloud Server",
                "date": "Tue, 08 Dec 2026 08:02:00 +0100",
                "unread": False,
                "labels": ["INBOX", "IMPORTANT", "CATEGORY_UPDATES"],
                "snippet": "Tu factura mensual de diciembre de 4.51 EUR está disponible.",
                "body": "Gracias por usar Hetzner Cloud. Importe total: 4.51 EUR (IVA incluido).",
            },
        ]

    def get_oauth_status(self) -> dict[str, Any]:
        return {
            "mode": "mock" if self.use_mock else "real",
            "token_present": self.token_path.exists(),
            "oauth_client_present": self.oauth_client_path.exists(),
            "connected": bool(self.use_mock or self.token_path.exists()),
            "hint": (
                "Ejecuta `python scripts/generate_google_oauth_token.py` en local y sube data/google_token.json a la VPS."
                if not self.use_mock and not self.token_path.exists()
                else ""
            ),
        }

    def _invalidate_cache(self) -> None:
        with self._cache_lock:
            self._search_cache.clear()

    def _get_service(self):
        creds = load_oauth_user_credentials(
            client_secret_path=self.oauth_client_path,
            token_path=self.token_path,
            scopes=GMAIL_SCOPES,
        )
        return build("gmail", "v1", credentials=creds, cache_discovery=False)

    def _auth_required_payload(self, exc: Exception) -> dict[str, Any]:
        return {
            "status": "auth_required",
            "source": "gmail",
            "message": (
                f"Gmail aún no está autorizado en este servidor ({exc}). "
                "Ejecuta `python scripts/generate_google_oauth_token.py` en tu ordenador "
                "y sube `data/google_token.json` a la VPS."
            ),
        }

    def search_emails(
        self,
        *,
        query: str = "",
        max_results: int = 10,
        unread_only: bool = False,
    ) -> dict[str, Any]:
        """Search Gmail messages using standard Gmail query filters."""
        q_parts = [query.strip()] if (query or "").strip() else []
        if unread_only and "is:unread" not in (query or "").lower():
            q_parts.append("is:unread")
        final_query = " ".join(q_parts).strip()
        limit = max(1, min(20, int(max_results or 10)))

        if self.use_mock:
            matched: list[dict[str, Any]] = []
            for m in self._mock_messages:
                if unread_only and not m.get("unread"):
                    continue
                if (query or "").strip() and not _mock_query_matches(query, m):
                    continue
                labels = list(m.get("labels") or (["INBOX", "UNREAD"] if m.get("unread") else ["INBOX"]))
                matched.append(
                    {
                        "id": m["id"],
                        "thread_id": m["thread_id"],
                        "from": m["from"],
                        "subject": m["subject"],
                        "date": m["date"],
                        "unread": bool(m.get("unread")),
                        "snippet": m["snippet"],
                        "labels": labels,
                        "list_unsubscribe": bool(m.get("list_unsubscribe")),
                        "precedence": str(m.get("precedence") or ""),
                    }
                )
            return {
                "status": "ok",
                "source": "mock_gmail",
                "query": final_query,
                "count": len(matched[:limit]),
                "messages": matched[:limit],
            }

        cache_key = (final_query, limit, bool(unread_only))
        now_m = time.monotonic()
        with self._cache_lock:
            hit = self._search_cache.get(cache_key)
            if hit is not None and (now_m - hit[0]) < self._cache_ttl_sec:
                return dict(hit[1])

        try:
            service = self._get_service()
            listed = (
                service.users()
                .messages()
                .list(userId="me", q=final_query or None, maxResults=limit)
                .execute()
            )
            refs = listed.get("messages") or []
            out_msgs: list[dict[str, Any]] = []
            for ref in refs:
                mid = ref.get("id", "")
                if not mid:
                    continue
                meta = (
                    service.users()
                    .messages()
                    .get(
                        userId="me",
                        id=mid,
                        format="metadata",
                        metadataHeaders=["From", "Subject", "Date", "List-Unsubscribe", "Precedence"],
                    )
                    .execute()
                )
                hdrs = _header_map((meta.get("payload") or {}).get("headers"))
                labels = [str(lbl) for lbl in (meta.get("labelIds") or [])]
                out_msgs.append(
                    {
                        "id": mid,
                        "thread_id": meta.get("threadId", ""),
                        "from": hdrs.get("from", ""),
                        "subject": hdrs.get("subject", "(Sin asunto)"),
                        "date": hdrs.get("date", ""),
                        "unread": "UNREAD" in labels,
                        "snippet": html_lib.unescape(str(meta.get("snippet") or "")),
                        # Gmail label IDs (IMPORTANT, CATEGORY_PROMOTIONS…) and bulk-mail headers,
                        # used by the autonomy triage to drop newsletters and marketing.
                        "labels": labels,
                        "list_unsubscribe": bool(hdrs.get("list-unsubscribe")),
                        "precedence": hdrs.get("precedence", "").lower(),
                    }
                )
            result = {
                "status": "ok",
                "source": "gmail",
                "query": final_query,
                "count": len(out_msgs),
                "messages": out_msgs,
            }
            if self._cache_ttl_sec > 0:
                with self._cache_lock:
                    self._search_cache[cache_key] = (now_m, dict(result))
            return result
        except (FileNotFoundError, RuntimeError) as exc:
            return self._auth_required_payload(exc)
        except HttpError as exc:
            return {"status": "error", "source": "gmail", "message": f"Error HTTP Gmail ({exc.resp.status}): {exc}"}

    def read_email(self, *, message_id: str) -> dict[str, Any]:
        """Read full headers and clean text body of a specific Gmail message."""
        mid = (message_id or "").strip()
        if not mid:
            return {"status": "error", "message": "message_id es obligatorio."}

        if self.use_mock:
            for m in self._mock_messages:
                if m["id"] == mid:
                    return {
                        "status": "ok",
                        "source": "mock_gmail",
                        "message": dict(m),
                    }
            return {"status": "not_found", "source": "mock_gmail", "message": f"No existe el correo '{mid}'."}

        try:
            service = self._get_service()
            raw = service.users().messages().get(userId="me", id=mid, format="full").execute()
            payload = raw.get("payload") or {}
            hdrs = _header_map(payload.get("headers"))
            body_text = _extract_body_text(payload) or html_lib.unescape(str(raw.get("snippet") or ""))
            if len(body_text) > 4500:
                body_text = body_text[:4500] + "\n...[recortado]"
            return {
                "status": "ok",
                "source": "gmail",
                "message": {
                    "id": raw.get("id", mid),
                    "thread_id": raw.get("threadId", ""),
                    "from": hdrs.get("from", ""),
                    "to": hdrs.get("to", ""),
                    "subject": hdrs.get("subject", "(Sin asunto)"),
                    "date": hdrs.get("date", ""),
                    "message_id_header": hdrs.get("message-id", ""),
                    "unread": "UNREAD" in (raw.get("labelIds") or []),
                    "body": body_text,
                },
            }
        except (FileNotFoundError, RuntimeError) as exc:
            return self._auth_required_payload(exc)
        except HttpError as exc:
            if exc.resp.status == 404:
                return {"status": "not_found", "source": "gmail", "message": f"No existe el correo '{mid}'."}
            return {"status": "error", "source": "gmail", "message": f"Error HTTP Gmail ({exc.resp.status}): {exc}"}

    def send_email(
        self,
        *,
        to: str,
        subject: str,
        body: str,
        reply_to_message_id: str = "",
        confirmed: bool = False,
    ) -> dict[str, Any]:
        """Send an email via Gmail ONLY after explicit user confirmation (`confirmed=true`)."""
        clean_to = (to or "").strip()
        clean_subj = (subject or "").strip()
        clean_body = (body or "").strip()
        reply_mid = (reply_to_message_id or "").strip()

        if not clean_to or "@" not in clean_to:
            return {"status": "error", "message": "Destinatario `to` inválido."}
        if not clean_subj or not clean_body:
            return {"status": "error", "message": "`subject` y `body` son obligatorios."}

        if not confirmed:
            proposal = {
                "to": clean_to,
                "subject": clean_subj,
                "body_preview": clean_body[:500],
                "reply_to_message_id": reply_mid,
            }
            # The pending confirmation row (with the full body) is created by the
            # central gate in src/core/confirmations.py; only the user can approve it.
            out: dict[str, Any] = {
                "status": "confirmation_required",
                "proposed_email": proposal,
                "message": (
                    "Se requiere confirmación explícita del usuario antes de enviar este correo. "
                    "Muestra destinatario, asunto y borrador y espera su visto bueno."
                ),
            }
            return out

        if self.use_mock:
            new_id = f"msg_mock_{len(self._mock_messages) + 1:03d}"
            item = {
                "id": new_id,
                "thread_id": f"thr_mock_{len(self._mock_messages) + 1:03d}",
                "from": "javitrucas@gmail.com",
                "to": clean_to,
                "subject": clean_subj,
                "date": "now",
                "unread": False,
                "snippet": clean_body[:120],
                "body": clean_body,
            }
            self._mock_messages.insert(0, item)
            return {"status": "sent", "source": "mock_gmail", "sent_message": item}

        try:
            service = self._get_service()
            msg = EmailMessage()
            msg["To"] = clean_to
            msg["Subject"] = clean_subj
            msg.set_content(clean_body)

            send_body: dict[str, Any] = {}
            if reply_mid:
                orig = (
                    service.users()
                    .messages()
                    .get(userId="me", id=reply_mid, format="metadata", metadataHeaders=["Message-ID", "Subject"])
                    .execute()
                )
                orig_hdrs = _header_map((orig.get("payload") or {}).get("headers"))
                if orig_hdrs.get("message-id"):
                    msg["In-Reply-To"] = orig_hdrs["message-id"]
                    msg["References"] = orig_hdrs["message-id"]
                if orig.get("threadId"):
                    send_body["threadId"] = orig["threadId"]

            encoded = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")
            send_body["raw"] = encoded
            sent = service.users().messages().send(userId="me", body=send_body).execute()
            self._invalidate_cache()
            return {
                "status": "sent",
                "source": "gmail",
                "message_id": sent.get("id", ""),
                "thread_id": sent.get("threadId", ""),
                "to": clean_to,
                "subject": clean_subj,
            }
        except (FileNotFoundError, RuntimeError) as exc:
            return self._auth_required_payload(exc)
        except HttpError as exc:
            return {"status": "error", "source": "gmail", "message": f"Error enviando Gmail ({exc.resp.status}): {exc}"}

    def build_tools(self) -> list[ToolSpec]:
        """Return ToolSpec definitions exposed to Claudia (Secretaria)."""
        return [
            ToolSpec(
                name="search_emails",
                description=(
                    "Busca correos electrónicos en Gmail usando filtros estándar (ej. 'from:iberia', 'is:unread', 'factura', etc.)."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Consulta o filtro estilo Gmail (puede quedar vacío para recientes)."},
                        "max_results": {"type": "integer", "description": "Máximo de correos a devolver (1-20, por defecto 10)."},
                        "unread_only": {"type": "boolean", "description": "Si true, filtra solo no leídos."},
                    },
                },
                func=self.search_emails,
            ),
            ToolSpec(
                name="read_email",
                description="Lee el contenido completo y cabeceras de un correo concreto por su message_id.",
                parameters={
                    "type": "object",
                    "properties": {
                        "message_id": {"type": "string", "description": "ID del mensaje devuelto por search_emails."}
                    },
                    "required": ["message_id"],
                },
                func=self.read_email,
            ),
            ToolSpec(
                name="send_email",
                description=(
                    "Envía o responde un correo electrónico desde Gmail. OBLIGATORIO pedir confirmación primero: "
                    "llama la primera vez con confirmed=false para generar vista previa y solo con confirmed=true tras el visto bueno del usuario."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "to": {"type": "string", "description": "Dirección de correo destinataria."},
                        "subject": {"type": "string", "description": "Asunto del correo."},
                        "body": {"type": "string", "description": "Cuerpo del mensaje en texto claro."},
                        "reply_to_message_id": {
                            "type": "string",
                            "description": "Opcional: message_id al que responde para mantener el hilo en Gmail.",
                        },
                        "confirmed": {
                            "type": "boolean",
                            "description": "Debe ser true únicamente cuando el usuario haya aprobado el envío.",
                        },
                    },
                    "required": ["to", "subject", "body"],
                },
                func=self.send_email,
            ),
        ]
