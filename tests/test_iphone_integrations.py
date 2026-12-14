"""iPhone integrations: Siri shortcut endpoint, OwnTracks live location (Basic auth) and speech cleanup."""

from __future__ import annotations

import base64
import dataclasses
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.core import live_location
from src.core.database import Database
from src.factory import build_app_container
from src.interfaces.web_api import create_web_app, speech_text
from tests.test_gmail_and_upgrades import _make_settings

TOKEN = "s3cret-token"


@pytest.fixture()
def client(tmp_path: Path):  # type: ignore[no-untyped-def]
    settings = dataclasses.replace(_make_settings(tmp_path), web_auth_token=TOKEN)
    container = build_app_container(settings)
    yield TestClient(create_web_app(container)), container
    live_location.reset()


def _basic(user: str, password: str) -> dict[str, str]:
    return {"authorization": "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()}


def test_speech_text_drops_markdown_tables_links_and_long_tails() -> None:
    md = "**Hoy tienes:**\n\n| Hora | Evento |\n|---|---|\n| 19:00 | Entreno Hyrox |\n- [Ver](http://x) mapa\n```py\nx=1\n```\n### Tiempo\nLlovizna, 13°C."
    assert speech_text(md) == "Hoy tienes. Hora, Evento. 19:00, Entreno Hyrox. Ver mapa. Tiempo. Llovizna, 13°C"
    long = speech_text("Frase larga número uno. " * 60, max_chars=120)
    assert long.endswith("Te dejo el resto en el chat.") and len(long) < 170


def test_siri_shortcut_asks_ian_in_the_main_conversation(client) -> None:  # type: ignore[no-untyped-def]
    c, container = client
    auth = {"authorization": f"Bearer {TOKEN}"}
    assert c.post("/api/shortcuts/ask", json={"text": "hola"}).status_code == 401
    assert c.post("/api/shortcuts/ask", json={"text": "  "}, headers=auth).status_code == 400
    res = c.post("/api/shortcuts/ask", json={"text": "¿Qué tengo hoy?"}, headers=auth)
    assert res.status_code == 200
    body = res.json()
    assert body["reply"] and "**" not in body["reply"] and body["full_reply"]
    history = container.db.get_recent_messages("web:local", limit=10)
    assert any("¿Qué tengo hoy?" in str(m) for m in history)  # shows up in the app's chat too


def test_owntracks_basic_auth_location_and_transitions(client) -> None:  # type: ignore[no-untyped-def]
    c, _ = client
    fix = {"_type": "location", "lat": 51.8985, "lon": -8.4756, "tst": int(time.time()), "acc": 12, "batt": 81, "inregions": ["Casa"]}
    assert c.post("/api/owntracks", json=fix).status_code == 401
    assert c.post("/api/owntracks", json=fix, headers=_basic("javi", "wrong")).status_code == 401
    assert c.post("/api/owntracks", json=fix, headers=_basic("javi", TOKEN)).json() == []
    latest = live_location.latest()
    assert latest and latest["latitude"] == 51.8985 and latest["battery"] == 81 and latest["regions"] == "Casa"

    leave = {"_type": "transition", "event": "leave", "desc": "Casa", "tst": int(time.time()), "lat": 51.9, "lon": -8.47}
    assert c.post("/api/owntracks", json=leave, headers=_basic("javi", TOKEN)).json() == []
    assert c.post("/api/owntracks", json={"_type": "waypoints"}, headers=_basic("javi", TOKEN)).json() == []
    events = live_location.recent_events()
    assert events[0]["event"] == "leave" and events[0]["region"] == "Casa"


def test_live_location_prompt_line_only_while_fresh(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db")
    live_location.configure(db)
    try:
        assert live_location.record_fix(0, 0) is None  # null island is junk
        old = datetime.now(timezone.utc) - timedelta(hours=5)
        live_location.record_fix(51.9, -8.47, ts=old.timestamp(), battery=50)
        assert live_location.describe_for_prompt() == ""
        live_location.record_fix(51.9, -8.47, battery=50, regions=["Gimnasio"])
        line = live_location.describe_for_prompt()
        assert "Ubicación en vivo del iPhone" in line and "Gimnasio" in line and "batería 50%" in line
        live_location.reset()
        live_location.configure(db)  # survives a restart via the history table
        assert live_location.latest()["latitude"] == 51.9
    finally:
        live_location.reset()
