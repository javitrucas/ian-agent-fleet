"""Web Push: subscriptions, inbox → push fan-out, dead endpoints pruned, API and SPA root files."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from src.core.database import Database
from src.core.push import PushService
from src.factory import build_app_container
from src.interfaces.web_api import create_web_app
from tests.test_schedules import _FakeRunner, _local, _svc
from tests.test_web_api import _make_settings

SUB = {"endpoint": "https://web.push.apple.com/abc", "keys": {"p256dh": "BPk", "auth": "au"}}


@pytest.fixture()
def db(tmp_path: Path) -> Database:
    return Database(tmp_path / "t.db")


def test_vapid_keys_are_generated_once_and_reused(db: Database, tmp_path: Path) -> None:
    first = PushService(db, tmp_path).public_key
    assert len(first) == 87 and "=" not in first  # base64url of a 65-byte P-256 point
    assert PushService(db, tmp_path).public_key == first
    assert (tmp_path / "vapid.json").stat().st_mode & 0o777 == 0o600


def test_subscribe_validates_and_upserts(db: Database, tmp_path: Path) -> None:
    svc = PushService(db, tmp_path)
    with pytest.raises(ValueError):
        svc.subscribe({"endpoint": "http://insecure", "keys": {"p256dh": "a", "auth": "b"}})
    svc.subscribe(SUB, "iPhone")
    svc.subscribe({**SUB, "keys": {"p256dh": "new", "auth": "au2"}}, "iPhone")
    subs = svc.subscriptions()
    assert len(subs) == 1 and subs[0]["p256dh"] == "new"
    assert svc.has_subscription(SUB["endpoint"])
    svc.unsubscribe(SUB["endpoint"])
    assert svc.subscriptions() == []


def test_send_prunes_gone_devices(db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import pywebpush

    svc = PushService(db, tmp_path)
    svc.subscribe(SUB)
    svc.subscribe({**SUB, "endpoint": "https://web.push.apple.com/gone"})
    payloads: list[dict[str, Any]] = []

    def fake_webpush(info: dict[str, Any], data: str, **_: Any) -> None:
        if info["endpoint"].endswith("gone"):
            raise pywebpush.WebPushException("gone", response=SimpleNamespace(status_code=410))
        payloads.append(json.loads(data))

    monkeypatch.setattr(pywebpush, "webpush", fake_webpush)
    assert svc.send("Recordatorio: pan", "Programado para las 10:00.", url="/#/chat", tag="t") == {
        "sent": 1,
        "removed": 1,
        "failed": 0,
    }
    assert payloads == [{"title": "Recordatorio: pan", "body": "Programado para las 10:00.", "url": "/#/chat", "tag": "t"}]
    assert [s["endpoint"] for s in svc.subscriptions()] == [SUB["endpoint"]]


def test_inbox_notifications_reach_listeners_and_survive_failures(db: Database) -> None:
    seen: list[dict[str, Any]] = []

    def broken(_: dict[str, Any]) -> None:
        raise RuntimeError("push down")

    db.add_notification_listener(broken)
    db.add_notification_listener(seen.append)
    row = db.create_notification(title="Agenda: Hyrox", body="Empieza en 15 min", kind="calendar")
    assert row["id"] and seen == [row]


def test_telegram_only_schedule_reaches_the_app_when_telegram_is_off(db: Database) -> None:
    svc, clock = _svc(db, _local(2026, 12, 11, 8, 0), _FakeRunner())
    svc.create({"name": "Pulso", "prompt": "ping", "kind": "daily", "time": "08:30", "deliver_web": False})
    clock.now = _local(2026, 12, 11, 8, 31)

    async def scenario() -> None:
        await svc.run_due(None)
        await asyncio.to_thread(svc.wait_idle)

    asyncio.run(scenario())
    notifs = db.list_notifications()["notifications"]
    assert [n["title"] for n in notifs] == ["⏰ Pulso"]


def test_push_api_and_spa_root_files(tmp_path: Path) -> None:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>spa</html>")
    (dist / "sw.js").write_text("self.addEventListener('push', () => {});")
    (dist / "manifest.webmanifest").write_text('{"name": "Ian - Flota de Agentes"}')
    container = build_app_container(_make_settings(tmp_path))
    client = TestClient(create_web_app(container, static_dir=dist))

    key = client.get("/api/push/public-key").json()["public_key"]
    assert len(key) == 87
    assert client.post("/api/push/subscribe", json={"endpoint": "nope"}).status_code == 400
    assert client.post("/api/push/subscribe", json=SUB).json() == {"ok": True}
    assert client.post("/api/push/status", json={"endpoint": SUB["endpoint"]}).json() == {"subscribed": True, "devices": 1}
    assert client.post("/api/push/unsubscribe", json={"endpoint": SUB["endpoint"]}).json() == {"ok": True}
    assert client.post("/api/push/test").status_code == 409  # nobody subscribed

    sw = client.get("/sw.js")
    assert sw.status_code == 200 and "text/javascript" in sw.headers["content-type"]
    assert sw.headers["cache-control"] == "no-cache"
    # La página principal también se revalida: si no, el móvil se queda con la versión anterior tras un despliegue.
    assert client.get("/").headers["cache-control"] == "no-cache"
    manifest = client.get("/manifest.webmanifest")
    assert manifest.headers["content-type"].startswith("application/manifest+json")
    assert client.get("/chat").text == "<html>spa</html>"
    assert client.get("/../t.db").text == "<html>spa</html>"


def test_built_assets_are_compressed_and_cached(tmp_path: Path) -> None:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>spa</html>")
    code = "console.log('ian');\n" * 400
    (dist / "assets" / "index-abc123.js").write_text(code)
    (dist / "assets" / "foto-abc123.webp").write_bytes(b"RIFF" * 50)
    client = TestClient(create_web_app(build_app_container(_make_settings(tmp_path)), static_dir=dist))

    js = client.get("/assets/index-abc123.js", headers={"Accept-Encoding": "gzip"})
    assert js.text == code and js.headers["content-encoding"] == "gzip"
    assert int(js.headers["content-length"]) < len(code) / 4
    assert "javascript" in js.headers["content-type"] and "immutable" in js.headers["cache-control"]
    plain = client.get("/assets/index-abc123.js", headers={"Accept-Encoding": "identity"})
    assert plain.text == code and "content-encoding" not in plain.headers
    photo = client.get("/assets/foto-abc123.webp", headers={"Accept-Encoding": "gzip"})
    assert "content-encoding" not in photo.headers and "immutable" in photo.headers["cache-control"]
    assert client.get("/assets/no-existe.js").status_code == 404
    etag = js.headers["etag"]
    assert client.get("/assets/index-abc123.js", headers={"If-None-Match": etag}).status_code == 304
