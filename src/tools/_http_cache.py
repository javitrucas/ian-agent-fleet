"""Lightweight shared HTTP client, SSRF guard, rate limiter, and bounded TTL cache."""

from __future__ import annotations

import ipaddress
import json
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import OrderedDict
from typing import Any

DEFAULT_USER_AGENT = "PersonalAgentFleet/1.0 (+https://github.com/javitrucas/ian-agent-fleet)"


class TTLCache:
    """Thread-safe bounded in-memory cache with per-entry TTL expiration."""

    def __init__(self, *, max_entries: int = 256) -> None:
        self.max_entries = max(16, int(max_entries))
        self._lock = threading.Lock()
        self._store: OrderedDict[str, tuple[float, Any]] = OrderedDict()

    def get(self, key: str) -> tuple[bool, Any]:
        """Return (hit, value) if key exists and has not expired."""
        now = time.monotonic()
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                return False, None
            expires_at, value = entry
            if now >= expires_at:
                self._store.pop(key, None)
                return False, None
            self._store.move_to_end(key)
            return True, value

    def set(self, key: str, value: Any, *, ttl_sec: float) -> None:
        """Insert or update a cached entry with TTL in seconds."""
        if ttl_sec <= 0:
            return
        expires_at = time.monotonic() + float(ttl_sec)
        with self._lock:
            if key in self._store:
                self._store.move_to_end(key)
            self._store[key] = (expires_at, value)
            while len(self._store) > self.max_entries:
                self._store.popitem(last=False)

    def clear(self) -> None:
        """Drop all cached entries."""
        with self._lock:
            self._store.clear()


class RateLimiter:
    """Thread-safe minimum-interval rate limiter for polite public API usage."""

    def __init__(self, *, min_interval_sec: float = 1.0) -> None:
        self.min_interval_sec = max(0.0, float(min_interval_sec))
        self._lock = threading.Lock()
        self._last_ts = 0.0

    def wait(self) -> None:
        """Sleep if needed so consecutive calls respect `min_interval_sec`."""
        if self.min_interval_sec <= 0:
            return
        with self._lock:
            now = time.monotonic()
            elapsed = now - self._last_ts
            if self._last_ts > 0 and elapsed < self.min_interval_sec:
                time.sleep(self.min_interval_sec - elapsed)
            self._last_ts = time.monotonic()


def validate_public_http_url(url: str) -> str:
    """Ensure URL is public http(s) and block loopback/private/link-local targets (SSRF guard)."""
    cleaned = (url or "").strip()
    if not cleaned:
        raise ValueError("La URL es obligatoria.")
    parsed = urllib.parse.urlsplit(cleaned)
    scheme = (parsed.scheme or "").lower()
    if scheme not in {"http", "https"}:
        raise ValueError("Solo se permiten URLs con esquema http:// o https://.")
    hostname = (parsed.hostname or "").strip().lower()
    if not hostname:
        raise ValueError("La URL no contiene un dominio válido.")
    if hostname in {"localhost", "localhost.localdomain"} or hostname.endswith(".local"):
        raise ValueError(f"Host interno no permitido: {hostname}")

    # Direct IP literal check
    try:
        ip_obj = ipaddress.ip_address(hostname)
        if _is_disallowed_ip(ip_obj):
            raise ValueError(f"Dirección IP privada o reservada no permitida: {hostname}")
        return cleaned
    except ValueError as exc:
        if "no permitida" in str(exc):
            raise

    # DNS resolution check (best-effort; skips if offline/mocked)
    try:
        infos = socket.getaddrinfo(hostname, None, type=socket.SOCK_STREAM)
        for info in infos:
            addr = info[4][0]
            ip_obj = ipaddress.ip_address(addr.split("%", 1)[0])
            if _is_disallowed_ip(ip_obj):
                raise ValueError(f"El dominio '{hostname}' resuelve a una IP interna no permitida.")
    except socket.gaierror:
        # Let the HTTP fetcher handle unreachable/unresolvable hosts cleanly
        pass
    return cleaned


def _is_disallowed_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return bool(
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def fetch_text(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout_sec: float = 12.0,
    max_bytes: int = 512_000,
) -> str:
    """Perform an HTTP GET and return decoded UTF-8 text within `max_bytes`."""
    req_headers = {"User-Agent": DEFAULT_USER_AGENT}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=float(timeout_sec)) as resp:
            raw = resp.read(max_bytes + 1)
    except urllib.error.HTTPError as exc:
        body = exc.read(512).decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} al consultar {url}: {body or exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Error de red al consultar {url}: {exc.reason}") from exc
    if len(raw) > max_bytes:
        raw = raw[:max_bytes]
    return raw.decode("utf-8", errors="replace")


def fetch_json(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout_sec: float = 12.0,
) -> Any:
    """Perform an HTTP GET and parse JSON payload."""
    merged = {"Accept": "application/json"}
    if headers:
        merged.update(headers)
    text = fetch_text(url, headers=merged, timeout_sec=timeout_sec)
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Respuesta JSON inválida de {url}: {exc}") from exc
