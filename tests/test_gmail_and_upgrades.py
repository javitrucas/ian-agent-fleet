"""Tests for Gmail tools on Claudia (Secretaria), Gym notes on Matías, Web Search on Claudia, and OAuth callbacks."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from src.config import Settings
from src.factory import build_app_container
from src.interfaces.web_api import create_web_app
from src.tools.gmail_api import GmailService


def _make_settings(tmp_path: Path, *, use_mock_google: bool = True) -> Settings:
    return Settings(
        telegram_bot_token="test-token",
        telegram_allowed_user_id=123456,
        gemini_api_key="fake-gem",
        gemini_model="auto",
        orchestrator_model="auto",
        specialist_model="auto",
        max_output_tokens=512,
        max_history_messages=8,
        max_tool_iterations=24,
        thinking_budget=0,
        use_mock_google=use_mock_google,
        use_mock_llm=True,
        google_credentials_path=tmp_path / "creds.json",
        google_token_path=tmp_path / "google_token.json",
        google_oauth_client_path=tmp_path / "client_secret.json",
        google_calendar_id="primary",
        expenses_sheet_id="",
        expenses_sheet_range="Gastos!A1:F200",
        timezone="Europe/Madrid",
        vault_path=tmp_path / "vault",
        db_path=tmp_path / "test.db",
        git_user_name="Test Bot",
        git_user_email="test@local.demo",
        log_level="INFO",
        repo_path=tmp_path,
        use_mock_spotify=True,
        spotify_client_id="sp_cid",
        spotify_client_secret="sp_sec",
        spotify_redirect_uri="http://localhost:8000/callback/spotify",
        spotify_token_path=tmp_path / "spotify_token.json",
        use_mock_strava=True,
        strava_client_id="st_cid",
        strava_client_secret="st_sec",
        strava_redirect_uri="http://localhost:8000/callback/strava",
        strava_token_path=tmp_path / "strava_token.json",
    )


def test_gmail_service_mock_search_read_and_confirmation_guard(tmp_path: Path) -> None:
    svc = GmailService(use_mock=True)
    res_all = svc.search_emails(query="hyrox", max_results=5)
    assert res_all["status"] == "ok"
    assert res_all["count"] == 1
    mid = res_all["messages"][0]["id"]

    read_res = svc.read_email(message_id=mid)
    assert read_res["status"] == "ok"
    assert "Hyrox" in read_res["message"]["subject"]

    # Must block send without confirmed=True
    pending = svc.send_email(to="coach@hyrox.es", subject="Duda dorsal", body="Hola!", confirmed=False)
    assert pending["status"] == "confirmation_required"

    sent = svc.send_email(to="coach@hyrox.es", subject="Duda dorsal", body="Hola!", confirmed=True)
    assert sent["status"] == "sent"
    assert sent["sent_message"]["to"] == "coach@hyrox.es"


def test_gmail_service_missing_token_returns_auth_required_gracefully(tmp_path: Path) -> None:
    svc = GmailService(
        use_mock=False,
        oauth_client_path=tmp_path / "missing_secret.json",
        token_path=tmp_path / "missing_token.json",
    )
    res = svc.search_emails(query="test")
    assert res["status"] == "auth_required"
    assert "generate_google_oauth_token.py" in res["message"]


def test_claudia_has_web_search_and_gmail_and_matias_saves_gym_notes(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path, use_mock_google=True))
    try:
        cal_tools = {t.name: t for t in container.orchestrator.calendar_agent.tools}
        assert {"web_search", "web_search_news", "read_web_page", "search_emails", "read_email", "send_email"} <= set(
            cal_tools
        )

        # Confirmation flow stored cleanly in DB for send_email via Claudia's tool
        need_conf = cal_tools["send_email"].func(to="a@b.com", subject="Reunión", body="Confirmado", confirmed=False)
        assert need_conf["status"] == "confirmation_required"
        assert "confirmation_id" in need_conf

        # Matías (trainer) manages Obsidian Gimnasio/ notes directly
        tr_tools = {t.name: t for t in container.orchestrator.trainer_agent.tools}
        assert {"list_gym_notes", "read_gym_note", "save_gym_note", "list_activities"} <= set(tr_tools)

        saved = tr_tools["save_gym_note"].func(
            title="Rutina Fuerza Hyrox",
            content="Sentadilla 4x6 @ 100kg\nSled Push 4x50m",
            tags=["hyrox", "fuerza"],
        )
        assert saved["status"] in {"created", "updated"}
        assert "Gimnasio/" in saved["path"]

        listed = tr_tools["list_gym_notes"].func(query="Hyrox")
        assert listed["count"] >= 1
    finally:
        container.db.close()


def test_oauth_status_and_spotify_strava_callbacks(monkeypatch: Any, tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path, use_mock_google=True))
    try:
        app = create_web_app(container, static_dir=tmp_path)
        client = TestClient(app)

        st = client.get("/api/integrations/oauth")
        assert st.status_code == 200
        body = st.json()
        assert "accounts.spotify.com/authorize" in body["spotify"]["auth_url"]
        assert "strava.com/oauth/authorize" in body["strava"]["auth_url"]
        assert body["gmail"]["connected"] is True

        # Mock HTTP exchange cleanly for /callback/spotify and /callback/strava
        class _FakeResp:
            def __init__(self, payload: dict[str, Any]) -> None:
                self._payload = payload

            def read(self) -> bytes:
                return json.dumps(self._payload).encode("utf-8")

            def __enter__(self):
                return self

            def __exit__(self, *args: Any) -> bool:
                return False

        def _fake_urlopen(req: Any, timeout: float = 15.0):
            if "accounts.spotify.com" in req.full_url:
                return _FakeResp({"access_token": "sp_acc", "refresh_token": "sp_ref", "expires_in": 3600})
            if "strava.com/oauth/token" in req.full_url:
                return _FakeResp({"access_token": "st_acc", "refresh_token": "st_ref", "expires_at": 9999999999})
            raise AssertionError(f"Unexpected URL {req.full_url}")

        monkeypatch.setattr("urllib.request.urlopen", _fake_urlopen)

        r_sp = client.get("/callback/spotify?code=auth_code_123")
        assert r_sp.status_code == 200
        assert "Spotify conectado" in r_sp.text
        assert (tmp_path / "spotify_token.json").exists()

        r_st = client.get("/callback/strava?code=strava_code_456")
        assert r_st.status_code == 200
        assert "Strava conectado" in r_st.text
        assert (tmp_path / "strava_token.json").exists()
    finally:
        container.db.close()
