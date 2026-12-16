"""HTTP hardening for the local web UI / API.

Threat model: the API controls agents that can send email, edit the calendar and
touch the repo. Even when bound to 127.0.0.1, any website open in the user's
browser can (a) POST cross-site forms to it (CSRF) and (b) read it via DNS
rebinding. This module adds:

* Host allowlist (always on): blocks DNS rebinding. Defaults to localhost names;
  extend with ``WEB_ALLOWED_HOSTS`` (comma separated, ``*`` disables the check).
  An entry starting with a dot (``.tailxxxx.ts.net``) allows that domain and any
  subdomain, e.g. every machine of a Tailscale tailnet.
* Cross-site write protection (always on): state-changing requests whose
  ``Origin`` / ``Sec-Fetch-Site`` reveal another site are rejected.
* Optional token auth (``WEB_AUTH_TOKEN``): every ``/api/*`` call needs the token
  as ``Authorization: Bearer`` or the HttpOnly ``ian_session`` cookie, which the
  browser gets by opening ``/?token=<WEB_AUTH_TOKEN>`` once.
"""

from __future__ import annotations

import hmac
import logging
import secrets
from pathlib import Path
from typing import Awaitable, Callable
from urllib.parse import urlsplit

from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import JSONResponse, RedirectResponse, Response

logger = logging.getLogger(__name__)

SESSION_COOKIE = "ian_session"
DEFAULT_ALLOWED_HOSTS = ("localhost", "127.0.0.1", "::1", "host.docker.internal", "testserver")
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
# Paths reachable without the session token (they carry their own auth or are public).
_TOKEN_EXEMPT_PREFIXES = ("/api/health", "/api/webhooks/", "/callback/")


def _host_only(value: str) -> str:
    value = (value or "").strip().lower()
    if value.startswith("["):  # [::1]:8000
        return value[1 : value.find("]")] if "]" in value else value
    if value.count(":") == 1:
        return value.split(":", 1)[0]
    return value


def parse_allowed_hosts(raw: str) -> set[str] | None:
    """Return the allowed host set, or None when the check is disabled with ``*``.

    Entries starting with ``.`` are kept as-is and act as domain suffixes.
    """
    extra = [h.strip().lower() for h in (raw or "").split(",") if h.strip()]
    if "*" in extra:
        return None
    return {*DEFAULT_ALLOWED_HOSTS, *(h if h.startswith(".") else _host_only(h) for h in extra)}


def host_allowed(host: str, allowed: set[str] | None) -> bool:
    if allowed is None or host in allowed:
        return True
    return any(a.startswith(".") and (host == a[1:] or host.endswith(a)) for a in allowed)


def _json(detail: str, status_code: int) -> JSONResponse:
    # Explicit charset: without it some mobile browsers render the accents as mojibake.
    return JSONResponse({"detail": detail}, status_code=status_code, media_type="application/json; charset=utf-8")


def _token_ok(request: Request | WebSocket, token: str) -> bool:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer ") and hmac.compare_digest(auth[7:].strip(), token):
        return True
    cookie = request.cookies.get(SESSION_COOKIE, "")
    return bool(cookie) and hmac.compare_digest(cookie, token)


def websocket_authorized(socket: WebSocket, *, token: str, allowed_hosts_raw: str) -> bool:
    host = socket.headers.get("host", "").lower()
    try:
        origin = urlsplit(socket.headers.get("origin", ""))
    except ValueError:
        return False
    return (
        host_allowed(_host_only(host), parse_allowed_hosts(allowed_hosts_raw))
        and origin.scheme in {"http", "https"} and origin.netloc.lower() == host
        and (not token or _token_ok(socket, token))
    )


WEB_AUTH_DISABLED_VALUES = {"off", "disabled", "none", "false"}
TOKEN_FILE_NAME = "web_auth_token"


def resolve_web_auth_token(configured: str, data_dir: Path) -> tuple[str, bool]:
    """Return ``(token, generated)`` for the web UI.

    * An explicit ``WEB_AUTH_TOKEN`` wins.
    * ``WEB_AUTH_TOKEN=off`` keeps the API open on purpose (only for a trusted LAN).
    * Empty used to mean "open"; now a random token is generated once and persisted in
      ``data/web_auth_token`` so the API is never exposed by accident.
    """
    raw = (configured or "").strip()
    if raw.lower() in WEB_AUTH_DISABLED_VALUES:
        return "", False
    if raw:
        return raw, False
    token_file = Path(data_dir) / TOKEN_FILE_NAME
    try:
        existing = token_file.read_text(encoding="utf-8").strip()
    except OSError:
        existing = ""
    if existing:
        return existing, False
    token = secrets.token_urlsafe(32)
    token_file.parent.mkdir(parents=True, exist_ok=True)
    token_file.write_text(token + "\n", encoding="utf-8")
    try:
        token_file.chmod(0o600)
    except OSError:
        pass
    return token, True


def install_web_security(app: FastAPI, *, auth_token: str = "", allowed_hosts_raw: str = "") -> None:
    token = (auth_token or "").strip()
    allowed_hosts = parse_allowed_hosts(allowed_hosts_raw)
    if not token:
        logger.warning(
            "La API web NO exige token (WEB_AUTH_TOKEN=off). "
            "Úsalo solo en una red de confianza."
        )

    @app.middleware("http")
    async def _web_security(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        host = _host_only(request.headers.get("host", ""))
        if not host_allowed(host, allowed_hosts):
            return _json(f"Host '{host}' no permitido. Añádelo a WEB_ALLOWED_HOSTS si es legítimo.", 421)

        path = request.url.path
        if request.method not in _SAFE_METHODS:
            fetch_site = request.headers.get("sec-fetch-site", "").lower()
            origin = request.headers.get("origin", "")
            origin_host = _host_only(urlsplit(origin).netloc) if origin and origin != "null" else ""
            cross_site = fetch_site == "cross-site" or origin == "null" or (
                origin_host and origin_host != host
            )
            if cross_site and not path.startswith("/api/webhooks/"):
                return _json("Petición entre sitios bloqueada.", 403)

        if token:
            # One-time login link: /?token=... sets the HttpOnly cookie and strips the token from the URL.
            query_token = request.query_params.get("token", "")
            if query_token and not path.startswith("/api/"):
                if hmac.compare_digest(query_token, token):
                    resp: Response = RedirectResponse(url=path or "/", status_code=303)
                    resp.set_cookie(
                        SESSION_COOKIE,
                        token,
                        httponly=True,
                        samesite="strict",
                        secure=request.url.scheme == "https",
                        max_age=60 * 60 * 24 * 180,
                    )
                    return resp
                return _json("Token inválido.", 401)

            protected = path.startswith("/api/") or path == "/mcp" or path.startswith("/mcp/")
            if protected and not path.startswith(_TOKEN_EXEMPT_PREFIXES):
                if not _token_ok(request, token):
                    return _json("No autorizado. Abre la web con /?token=<WEB_AUTH_TOKEN> una vez.", 401)

        return await call_next(request)
