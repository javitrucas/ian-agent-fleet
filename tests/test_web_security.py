"""CSRF, DNS-rebinding and optional token protection for the web API."""

from __future__ import annotations

import dataclasses
from pathlib import Path

from fastapi.testclient import TestClient

from src.factory import build_app_container
from src.interfaces.web_api import create_web_app
from tests.test_gmail_and_upgrades import _make_settings


def _client(tmp_path: Path, **overrides) -> TestClient:
    settings = dataclasses.replace(_make_settings(tmp_path), **overrides)
    return TestClient(create_web_app(build_app_container(settings)))


def test_unknown_host_is_rejected_dns_rebinding(tmp_path: Path) -> None:
    c = _client(tmp_path)
    assert c.get("/api/health").status_code == 200
    assert c.get("/api/health", headers={"host": "localhost:8000"}).status_code == 200
    assert c.get("/api/settings", headers={"host": "evil.example.com"}).status_code == 421


def test_extra_allowed_hosts(tmp_path: Path) -> None:
    c = _client(tmp_path, web_allowed_hosts="ian.example.com")
    assert c.get("/api/health", headers={"host": "ian.example.com"}).status_code == 200


def test_suffix_allowed_hosts_for_tailnet(tmp_path: Path) -> None:
    c = _client(tmp_path, web_allowed_hosts=".tail1234.ts.net")
    assert c.get("/api/health", headers={"host": "vps.tail1234.ts.net"}).status_code == 200
    assert c.get("/api/health", headers={"host": "vps.tail1234.ts.net:443"}).status_code == 200
    assert c.get("/api/health", headers={"host": "eviltail1234.ts.net"}).status_code == 421
    assert c.get("/api/health", headers={"host": "vps.other.ts.net"}).status_code == 421


def test_rejection_declares_utf8_charset(tmp_path: Path) -> None:
    r = _client(tmp_path).get("/api/health", headers={"host": "evil.example.com"})
    assert r.status_code == 421
    assert "charset=utf-8" in r.headers["content-type"]
    assert "Añádelo" in r.json()["detail"]


def test_cross_site_writes_blocked_same_origin_allowed(tmp_path: Path) -> None:
    c = _client(tmp_path)
    r = c.post("/api/notifications/read-all", headers={"origin": "https://evil.example.com"})
    assert r.status_code == 403
    r = c.post("/api/notifications/read-all", headers={"sec-fetch-site": "cross-site"})
    assert r.status_code == 403
    r = c.post(
        "/api/notifications/read-all",
        headers={"origin": "http://testserver", "sec-fetch-site": "same-origin"},
    )
    assert r.status_code == 200


def test_token_required_when_configured(tmp_path: Path) -> None:
    c = _client(tmp_path, web_auth_token="s3cret-token")
    assert c.get("/api/health").status_code == 200  # health stays public
    assert c.get("/api/settings").status_code == 401
    assert c.get("/api/settings", headers={"authorization": "Bearer nope"}).status_code == 401
    assert c.get("/api/settings", headers={"authorization": "Bearer s3cret-token"}).status_code == 200
    assert c.get("/?token=wrong", follow_redirects=False).status_code == 401
    login = c.get("/?token=s3cret-token", follow_redirects=False)
    assert login.status_code == 303 and "token" not in login.headers["location"]
    cookie = login.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert c.get("/api/settings").status_code == 200  # cookie now set on the client
