"""HTTP hardening for the local web UI / API.

Threat model: the API controls agents that can send email, edit the calendar and
touch the repo. Even when bound to 127.0.0.1, any website open in the user's
browser can (a) POST cross-site forms to it (CSRF) and (b) read it via DNS
rebinding. This module adds:

* Host allowlist (always on): blocks DNS rebinding. Defaults to localhost names;
  extend with ``WEB_ALLOWED_HOSTS`` (comma separated, ``*`` disables the check).
* Cross-site write protection (always on): state-changing requests whose
  ``Origin`` / ``Sec-Fetch-Site`` reveal another site are rejected.
* Optional token auth (``WEB_AUTH_TOKEN``): every ``/api/*`` call needs the token
  as ``Authorization: Bearer`` or the HttpOnly ``ian_session`` cookie, which the
  browser gets by opening ``/?token=<WEB_AUTH_TOKEN>`` once.
"""

from __future__ import annotations

import hmac
import logging
from typing import Awaitable, Callable
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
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
    """Return the allowed host set, or None when the check is disabled with ``*``."""
    extra = [h.strip().lower() for h in (raw or "").split(",") if h.strip()]
    if "*" in extra:
        return None
    return {*DEFAULT_ALLOWED_HOSTS, *(_host_only(h) for h in extra)}


def _token_ok(request: Request, token: str) -> bool:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer ") and hmac.compare_digest(auth[7:].strip(), token):
        return True
    cookie = request.cookies.get(SESSION_COOKIE, "")
    return bool(cookie) and hmac.compare_digest(cookie, token)


def install_web_security(app: FastAPI, *, auth_token: str = "", allowed_hosts_raw: str = "") -> None:
    token = (auth_token or "").strip()
    allowed_hosts = parse_allowed_hosts(allowed_hosts_raw)
    if not token:
        logger.warning(
            "WEB_AUTH_TOKEN no está definido: la API web no exige token. "
            "Define WEB_AUTH_TOKEN en .env para protegerla."
        )

    @app.middleware("http")
    async def _web_security(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        host = _host_only(request.headers.get("host", ""))
        if allowed_hosts is not None and host not in allowed_hosts:
            return JSONResponse(
                {"detail": f"Host '{host}' no permitido. Añádelo a WEB_ALLOWED_HOSTS si es legítimo."},
                status_code=421,
            )

        path = request.url.path
        if request.method not in _SAFE_METHODS:
            fetch_site = request.headers.get("sec-fetch-site", "").lower()
            origin = request.headers.get("origin", "")
            origin_host = _host_only(urlsplit(origin).netloc) if origin and origin != "null" else ""
            cross_site = fetch_site == "cross-site" or origin == "null" or (
                origin_host and origin_host != host
            )
            if cross_site and not path.startswith("/api/webhooks/"):
                return JSONResponse({"detail": "Petición entre sitios bloqueada."}, status_code=403)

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
                return JSONResponse({"detail": "Token inválido."}, status_code=401)

            if path.startswith("/api/") and not path.startswith(_TOKEN_EXEMPT_PREFIXES):
                if not _token_ok(request, token):
                    return JSONResponse(
                        {"detail": "No autorizado. Abre la web con /?token=<WEB_AUTH_TOKEN> una vez."},
                        status_code=401,
                    )

        return await call_next(request)
