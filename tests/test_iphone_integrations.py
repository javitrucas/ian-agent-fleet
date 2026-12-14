"""iPhone: the "Oye Siri, Ian" shortcut endpoint and speech cleanup."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.factory import build_app_container
from src.interfaces.web_api import create_web_app, speech_text
from tests.test_gmail_and_upgrades import _make_settings

TOKEN = "s3cret-token"


@pytest.fixture()
def client(tmp_path: Path):  # type: ignore[no-untyped-def]
    settings = dataclasses.replace(_make_settings(tmp_path), web_auth_token=TOKEN)
    container = build_app_container(settings)
    yield TestClient(create_web_app(container)), container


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
