"""Tests for Spotify (Sofía - Músico) and Strava (Matías - Entrenador) integrations."""

from __future__ import annotations

import io
import json
import time
import urllib.request
from pathlib import Path
from typing import Any

from src.config import Settings
from src.core.agent_catalog import AGENT_CATALOG, get_agent_profile
from src.core.interfaces import LLMClient, LLMTurnResult, ToolCallRequest, ToolSpec
from src.factory import build_app_container
from src.tools.spotify_api import SpotifyService
from src.tools.strava_api import StravaService


class _FakeHTTPResponse:
    def __init__(self, payload: dict[str, Any] | list[Any]) -> None:
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self) -> "_FakeHTTPResponse":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        return False


class _ScriptedLLMClient(LLMClient):
    """Minimal scripted LLM client to test Orchestrator -> Specialist delegation."""

    def __init__(self, responses: list[LLMTurnResult]) -> None:
        self._responses = list(responses)

    def make_user_message(self, text: str) -> dict[str, Any]:
        return {"role": "user", "text": text}

    def make_model_message(self, text: str, raw_content: Any = None) -> dict[str, Any]:
        return {"role": "model", "text": text, "raw_content": raw_content}

    def make_tool_result_message(self, tool_name: str, result: dict[str, Any], *args: Any, **kwargs: Any) -> dict[str, Any]:
        return {"role": "tool", "name": tool_name, "result": result}

    def generate(
        self,
        *,
        model: str,
        system_instruction: str,
        messages: list[Any],
        tools: list[ToolSpec] | None = None,
        max_output_tokens: int = 1024,
        thinking_budget: int = 0,
    ) -> LLMTurnResult:
        if not self._responses:
            return LLMTurnResult(text="Sin respuesta.")
        return self._responses.pop(0)


def _make_test_settings(tmp_path: Path) -> Settings:
    return Settings(
        telegram_bot_token="test-token",
        telegram_allowed_user_id=123456,
        gemini_api_key="",
        gemini_model="gemini-3.1-flash-lite",
        orchestrator_model="gemini-3.1-flash-lite",
        specialist_model="gemini-3.1-flash-lite",
        max_output_tokens=512,
        max_history_messages=8,
        max_tool_iterations=4,
        thinking_budget=0,
        use_mock_google=True,
        use_mock_llm=True,
        google_credentials_path=tmp_path / "creds.json",
        google_token_path=tmp_path / "google_token.json",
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
        use_mock_strava=True,
        spotify_token_path=tmp_path / "spotify_token.json",
        strava_token_path=tmp_path / "strava_token.json",
    )


def test_settings_defaults_for_spotify_and_strava(monkeypatch: Any, tmp_path: Path) -> None:
    for key in (
        "USE_MOCK_SPOTIFY",
        "SPOTIFY_CLIENT_ID",
        "SPOTIFY_CLIENT_SECRET",
        "SPOTIFY_REDIRECT_URI",
        "SPOTIFY_TOKEN_PATH",
        "USE_MOCK_STRAVA",
        "STRAVA_CLIENT_ID",
        "STRAVA_CLIENT_SECRET",
        "STRAVA_REDIRECT_URI",
        "STRAVA_TOKEN_PATH",
    ):
        monkeypatch.delenv(key, raising=False)

    empty_env = tmp_path / ".env.empty"
    empty_env.write_text("", encoding="utf-8")
    settings = Settings.from_env(env_file=empty_env)

    assert settings.use_mock_spotify is True
    assert settings.spotify_redirect_uri == "http://localhost:8000/callback/spotify"
    assert settings.spotify_token_path.name == "spotify_token.json"
    assert settings.use_mock_strava is True
    assert settings.strava_redirect_uri == "http://localhost:8000/callback/strava"
    assert settings.strava_token_path.name == "strava_token.json"


def test_spotify_service_mock_workflow() -> None:
    svc = SpotifyService(use_mock=True)

    search = svc.search_spotify("Daft Punk")
    assert search["status"] == "ok"
    assert search["source"] == "mock"
    assert any("Daft Punk" in item["artists"] for item in search["results"])

    playback = svc.get_current_playback()
    assert playback["status"] == "ok"
    assert playback["is_playing"] is True
    assert playback["track"]["name"] == "Midnight City"

    initial_pl = svc.list_playlists()
    assert initial_pl["count"] >= 2

    created = svc.create_playlist("Entreno Mañana", description="Energía para empezar", public=False)
    assert created["status"] == "created"
    pid = created["playlist"]["id"]

    added = svc.add_tracks_to_playlist(pid, ["spotify:track:trk_001", "spotify:track:trk_004"])
    assert added["status"] == "updated"
    assert added["added_count"] == 2
    assert added["tracks_total"] == 2

    top = svc.get_top_tracks(time_range="short_term", limit=3)
    assert top["status"] == "ok"
    assert len(top["tracks"]) == 3


def test_spotify_service_http_oauth_refresh_and_search(monkeypatch: Any, tmp_path: Path) -> None:
    token_path = tmp_path / "spotify_token.json"
    token_path.write_text(
        json.dumps(
            {
                "access_token": "expired_tok",
                "refresh_token": "ref_tok_123",
                "expires_at": int(time.time()) - 60,
            }
        ),
        encoding="utf-8",
    )

    calls: list[tuple[str, str, str]] = []

    def _fake_urlopen(req: urllib.request.Request, timeout: float = 15.0) -> _FakeHTTPResponse:
        calls.append((req.get_method(), req.full_url, req.get_header("Authorization") or ""))
        if "accounts.spotify.com/api/token" in req.full_url:
            return _FakeHTTPResponse({"access_token": "fresh_sp_token", "expires_in": 3600})
        if "/v1/search" in req.full_url:
            return _FakeHTTPResponse(
                {
                    "tracks": {
                        "items": [
                            {
                                "id": "sp1",
                                "uri": "spotify:track:sp1",
                                "name": "Veridis Quo",
                                "artists": [{"name": "Daft Punk"}],
                                "album": {"name": "Discovery"},
                                "duration_ms": 344000,
                            }
                        ]
                    }
                }
            )
        raise AssertionError(f"Unexpected URL: {req.full_url}")

    monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen)

    svc = SpotifyService(
        use_mock=False,
        client_id="cid",
        client_secret="csec",
        token_path=token_path,
    )
    auth_url = svc.get_authorization_url(state="xyz")
    assert "accounts.spotify.com/authorize" in auth_url
    assert "playlist-modify-private" in auth_url

    res = svc.search_spotify("Veridis Quo", search_type="track", limit=2)
    assert res["status"] == "ok"
    assert res["source"] == "spotify"
    assert res["results"][0]["name"] == "Veridis Quo"
    assert len(calls) == 2
    assert calls[0][0] == "POST"
    assert calls[1][2] == "Bearer fresh_sp_token"

    persisted = json.loads(token_path.read_text(encoding="utf-8"))
    assert persisted["access_token"] == "fresh_sp_token"
    assert persisted["refresh_token"] == "ref_tok_123"


def test_strava_service_mock_and_confirmation_guard() -> None:
    svc = StravaService(use_mock=True)

    all_acts = svc.list_activities(limit=10)
    assert all_acts["status"] == "ok"
    assert all_acts["count"] == 3

    only_runs = svc.list_activities(limit=10, sport_type="running")
    assert only_runs["count"] == 1
    assert only_runs["activities"][0]["sport_type"] == "Run"

    detail = svc.get_activity_detail(9001)
    assert detail["status"] == "ok"
    assert detail["activity"]["name"] == "Rodaje suave matutino"

    summary = svc.get_training_summary(days=7)
    assert summary["status"] == "ok"
    assert summary["total_sessions"] == 3
    assert "Run" in summary["by_sport"]

    # Must block write without explicit confirmation
    blocked = svc.create_activity(
        name="Series 6x1000",
        sport_type="Run",
        start_date_iso="2026-12-10T07:30:00Z",
        elapsed_time_sec=2400,
        distance_m=9000,
        description="Ritmo 4:05/km",
        confirmed=False,
    )
    assert blocked["status"] == "confirmation_required"
    assert svc.list_activities(limit=10)["count"] == 3

    # Confirmed write succeeds and appears in subsequent listings
    created = svc.create_activity(
        name="Series 6x1000",
        sport_type="Run",
        start_date_iso="2026-12-10T07:30:00Z",
        elapsed_time_sec=2400,
        distance_m=9000,
        description="Ritmo 4:05/km",
        confirmed=True,
    )
    assert created["status"] == "created"
    assert created["source"] == "mock"
    assert created["activity"]["distance_km"] == 9.0
    assert svc.list_activities(limit=10)["count"] == 4

    # Invalid duration rejected
    bad = svc.create_activity(
        name="Entreno inválido",
        sport_type="Run",
        start_date_iso="2026-12-10T07:30:00Z",
        elapsed_time_sec=0,
        confirmed=True,
    )
    assert bad["status"] == "error"


def test_strava_service_http_oauth_refresh_and_create(monkeypatch: Any, tmp_path: Path) -> None:
    token_path = tmp_path / "strava_token.json"
    token_path.write_text(
        json.dumps(
            {
                "access_token": "old_strava_tok",
                "refresh_token": "strava_ref_456",
                "expires_at": int(time.time()) - 10,
            }
        ),
        encoding="utf-8",
    )

    seen_requests: list[tuple[str, str, str, str]] = []

    def _fake_urlopen(req: urllib.request.Request, timeout: float = 15.0) -> _FakeHTTPResponse:
        body_str = req.data.decode("utf-8") if isinstance(req.data, bytes) else ""
        seen_requests.append((req.get_method(), req.full_url, req.get_header("Authorization") or "", body_str))
        if "strava.com/oauth/token" in req.full_url:
            return _FakeHTTPResponse(
                {
                    "access_token": "new_strava_tok",
                    "refresh_token": "strava_ref_789",
                    "expires_at": int(time.time()) + 21600,
                }
            )
        if "/api/v3/activities" in req.full_url and req.get_method() == "POST":
            return _FakeHTTPResponse(
                {
                    "id": 777111,
                    "name": "Tirada larga",
                    "sport_type": "Run",
                    "start_date_local": "2026-12-10T08:00:00Z",
                    "elapsed_time": 3600,
                    "distance": 12000.0,
                }
            )
        raise AssertionError(f"Unexpected URL: {req.full_url}")

    monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen)

    svc = StravaService(
        use_mock=False,
        client_id="scid",
        client_secret="scsec",
        token_path=token_path,
    )
    auth_url = svc.get_authorization_url(state="s1")
    assert "strava.com/oauth/authorize" in auth_url
    assert "activity%3Awrite" in auth_url

    res = svc.create_activity(
        name="Tirada larga",
        sport_type="Run",
        start_date_iso="2026-12-10T08:00:00Z",
        elapsed_time_sec=3600,
        distance_m=12000,
        confirmed=True,
    )
    assert res["status"] == "created"
    assert res["source"] == "strava"
    assert res["activity"]["id"] == 777111
    assert len(seen_requests) == 2
    assert seen_requests[1][2] == "Bearer new_strava_tok"
    assert "sport_type=Run" in seen_requests[1][3]

    saved = json.loads(token_path.read_text(encoding="utf-8"))
    assert saved["access_token"] == "new_strava_tok"
    assert saved["refresh_token"] == "strava_ref_789"


def test_catalog_container_and_orchestrator_delegation(tmp_path: Path) -> None:
    assert "music" in AGENT_CATALOG
    assert "trainer" in AGENT_CATALOG

    sofia = get_agent_profile("music")
    assert sofia.name == "Sofía"
    assert sofia.profession == "Músico"
    assert sofia.color == "#1DB954"
    assert sofia.voice == "es-ES-ElviraNeural"

    matias = get_agent_profile("trainer")
    assert matias.name == "Matías"
    assert matias.profession == "Entrenador"
    assert matias.color == "#FC4C02"
    assert matias.voice == "es-ES-AlvaroNeural"

    settings = _make_test_settings(tmp_path)
    container = build_app_container(settings)

    assert container.spotify_service is not None
    assert container.strava_service is not None
    assert "music" in container.orchestrator.specialists
    assert "trainer" in container.orchestrator.specialists

    # Verify Orchestrator delegates to Sofía (music)
    scripted_music = _ScriptedLLMClient(
        [
            LLMTurnResult(
                text="",
                function_calls=[
                    ToolCallRequest(id="c1", name="delegate_to_music", args={"task": "¿Qué suena ahora?"})
                ],
            ),
            LLMTurnResult(
                text="",
                function_calls=[ToolCallRequest(id="c2", name="get_current_playback", args={})],
            ),
            LLMTurnResult(text="Ahora mismo suena Midnight City de M83."),
            LLMTurnResult(text="Sofía confirma que está sonando Midnight City de M83."),
        ]
    )
    container.orchestrator.llm_client = scripted_music
    container.orchestrator.specialists["music"].llm_client = scripted_music

    music_res = container.orchestrator.handle_user_message("sess-music", "¿Qué canción está sonando?")
    assert "music" in music_res.agents_used
    assert any(t.tool_name == "get_current_playback" for t in music_res.tools_executed)
    assert "Midnight City" in music_res.reply

    # Verify Orchestrator delegates to Matías (trainer)
    scripted_trainer = _ScriptedLLMClient(
        [
            LLMTurnResult(
                text="",
                function_calls=[
                    ToolCallRequest(id="c3", name="delegate_to_trainer", args={"task": "Resumen semanal de entrenos"})
                ],
            ),
            LLMTurnResult(
                text="",
                function_calls=[ToolCallRequest(id="c4", name="get_training_summary", args={"days": 7})],
            ),
            LLMTurnResult(text="Llevas 3 sesiones en los últimos 7 días."),
            LLMTurnResult(text="Matías reporta 3 sesiones esta semana."),
        ]
    )
    container.orchestrator.llm_client = scripted_trainer
    container.orchestrator.specialists["trainer"].llm_client = scripted_trainer

    trainer_res = container.orchestrator.handle_user_message("sess-trainer", "¿Cómo llevo los entrenos esta semana?")
    assert "trainer" in trainer_res.agents_used
    assert any(t.tool_name == "get_training_summary" for t in trainer_res.tools_executed)
    assert "3 sesiones" in trainer_res.reply
