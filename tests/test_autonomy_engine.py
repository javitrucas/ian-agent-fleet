"""Unit and API tests for Phase 1 enrichment tools and Phase 2 FleetAutonomyEngine."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

from src.config import Settings
from src.core.autonomy import FleetAutonomyEngine
from src.factory import build_app_container
from src.interfaces.web_api import create_web_app
from src.tools.spotify_api import SpotifyService
from src.tools.weather_api import WeatherService


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        telegram_bot_token="",
        telegram_allowed_user_id=123456,
        gemini_api_key="",
        gemini_model="gemini-2.5-flash-lite",
        orchestrator_model="gemini-2.5-flash-lite",
        specialist_model="gemini-2.5-flash-lite",
        max_output_tokens=1024,
        max_history_messages=12,
        max_tool_iterations=6,
        thinking_budget=0,
        use_mock_google=True,
        use_mock_llm=True,
        google_credentials_path=tmp_path / "credentials" / "service_account.json",
        google_token_path=tmp_path / "data" / "token.json",
        google_calendar_id="primary",
        expenses_sheet_id="mock_sheet",
        expenses_sheet_range="Gastos!A1:F200",
        timezone="Europe/Madrid",
        vault_path=tmp_path / "vault_demo",
        db_path=tmp_path / "data" / "demo.db",
        git_user_name="Agente Obsidian",
        git_user_email="agente@local.demo",
        log_level="INFO",
    )


def test_phase1_weather_at_time_and_maps_reverse_geocode(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))
    geo = container.maps_service.reverse_geocode(latitude=40.4153, longitude=-3.6844)
    assert geo["status"] == "ok"
    assert "Madrid" in geo["display_name"]

    weather = container.weather_service.get_weather_at_time(
        location="40.4153,-3.6844",
        target_datetime_iso=datetime.now(ZoneInfo("Europe/Madrid")).replace(minute=15, second=0, microsecond=0).isoformat(),
    )
    assert weather["status"] == "ok"
    assert weather["temperature_c"] is not None
    assert weather["relative_humidity_pct"] is not None
    assert weather["granularity"] == "hourly"


def test_garmin_post_workout_enrichment_and_idempotency(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))
    tg_out: list[str] = []

    res = container.autonomy_engine.sync_new_garmin_workouts(
        force=False,
        max_items=1,
        pending_tg_messages=tg_out,
    )
    assert res["status"] == "ok"
    assert res["synced_count"] == 1
    meta = res["synced"][0]
    assert meta["temperature_c"] is not None
    assert meta["relative_humidity_pct"] is not None
    assert meta["tracks_count"] >= 1
    assert meta["calendar_status"] in {"created", "ok"}
    # Automatic Garmin logs live in the agent zone, never among the user's own gym notes.
    assert meta["obsidian_path"].startswith("_ian/Gimnasio/Entrenos_")
    # Attention policy: a finished workout is P3 (inbox + digest), so it is no longer pushed to Telegram
    # right away; the inbox row carries the same text.
    assert tg_out == []
    inbox = container.db.list_notifications()["notifications"]
    garmin = [n for n in inbox if "hum." in f"{n['title']} {n['body']}"]
    assert len(garmin) == 1 and garmin[0]["urgency"] == 3

    # Verify Calendar event description contains Garmin stats + weather/humidity + Spotify playlist/tracks
    events = container.calendar_service.list_events(
        start_iso=(datetime.now(ZoneInfo("Europe/Madrid")) - timedelta(days=5)).isoformat(),
        end_iso=(datetime.now(ZoneInfo("Europe/Madrid")) + timedelta(days=2)).isoformat(),
        max_results=25,
    )["events"]
    matching = [ev for ev in events if "ESTADÍSTICAS GARMIN" in str(ev.get("description") or "")]
    assert matching, "Expected a Calendar event created from Garmin activity"
    desc = matching[0]["description"]
    assert "Humedad relativa:" in desc
    assert "BANDA SONORA SPOTIFY" in desc

    # Second run without force must skip the already processed workout (idempotent)
    tg_out_2: list[str] = []
    res_2 = container.autonomy_engine.sync_new_garmin_workouts(
        force=False,
        max_items=1,
        pending_tg_messages=tg_out_2,
    )
    assert res_2["synced_count"] == 0
    assert len(res_2["skipped"]) == 1
    assert tg_out_2 == []


def test_garmin_sync_handles_spotify_scope_upgrade_gracefully(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))

    def _scope_upgrade_stub(**kwargs: Any) -> dict[str, Any]:
        return {
            "status": "scope_upgrade_required",
            "message": "Re-autoriza Spotify para incluir historial reciente.",
            "playlists": [],
            "tracks": [],
        }

    container.autonomy_engine.spotify_service = type(
        "_StubSpotify",
        (),
        {"get_recently_played": staticmethod(_scope_upgrade_stub)},
    )()

    res = container.autonomy_engine.sync_new_garmin_workouts(force=True, max_items=1)
    assert res["status"] == "ok"
    assert res["synced_count"] == 1
    assert res["synced"][0]["spotify_status"] == "scope_upgrade_required"


def test_outdoor_weather_conflict_and_gmail_triage(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))
    # The hard-coded morning briefing is gone: it is now a user schedule (src/core/schedules.py).
    assert not hasattr(container.autonomy_engine, "run_morning_briefing")
    assert "morning_briefing" not in container.db.get_autonomy_config()

    # 1) Outdoor weather conflict when check_outdoor_conditions reports unfavorable weather
    future_start = (datetime.now(ZoneInfo("Europe/Madrid")) + timedelta(hours=4)).replace(minute=0, second=0, microsecond=0)
    future_end = future_start + timedelta(hours=1)
    container.calendar_service.create_event(
        title="Running series Retiro",
        start_iso=future_start.isoformat(),
        end_iso=future_end.isoformat(),
        location="Parque del Retiro, Madrid",
        allow_overlap=True,
    )

    class _RainyWeatherStub(WeatherService):
        def check_outdoor_conditions(self, location: str, date_iso: str = "", time_hour: int | None = None, activity_type: str = "running") -> dict[str, Any]:
            return {
                "status": "ok",
                "suitability": "desfavorable",
                "condition": "Lluvia fuerte",
                "temperature_c": 11.0,
                "precipitation_prob_pct": 85,
                "wind_kmh": 28.0,
            }

    container.autonomy_engine.weather_service = _RainyWeatherStub(use_mock=True)
    weather_tg: list[str] = []
    w_alerts = container.autonomy_engine.check_outdoor_workout_weather_conflicts(
        force=False,
        pending_tg_messages=weather_tg,
    )
    assert w_alerts["alerts_count"] == 1
    assert len(weather_tg) == 1
    assert "Lluvia fuerte" in weather_tg[0]

    # Repeat weather check should deduplicate
    w_alerts_2 = container.autonomy_engine.check_outdoor_workout_weather_conflicts(force=False)
    assert w_alerts_2["alerts_count"] == 0

    # 2) Gmail triage (mock messages contain high-signal unread subjects)
    gmail_tg: list[str] = []
    gm_res = container.autonomy_engine.triage_important_emails(force=False, pending_tg_messages=gmail_tg)
    assert gm_res["status"] == "ok"
    assert gm_res["notified_count"] >= 0


def test_autonomy_web_api_and_webhook_secret_protection(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))
    app = create_web_app(container)
    client = TestClient(app)

    # Initial GET /api/autonomy
    get_res = client.get("/api/autonomy")
    assert get_res.status_code == 200
    payload = get_res.json()
    assert payload["config"]["enabled"] is True
    assert payload["config"]["has_webhook_secret"] is False

    # PATCH config including webhook secret
    patch_res = client.patch(
        "/api/autonomy",
        json={"default_city": "Valencia", "garmin_poll_minutes": 15, "webhook_secret": "mi-secreto-123"},
    )
    assert patch_res.status_code == 200
    patched = patch_res.json()
    assert patched["config"]["default_city"] == "Valencia"
    assert patched["config"]["garmin_poll_minutes"] == 15
    assert patched["config"]["has_webhook_secret"] is True

    # Webhook without token -> 401
    unauth = client.post("/api/webhooks/garmin")
    assert unauth.status_code == 401

    # Webhook with valid header -> 200 and executes garmin_sync
    ok_hook = client.post("/api/webhooks/garmin", headers={"X-Webhook-Token": "mi-secreto-123"})
    assert ok_hook.status_code == 200
    body = ok_hook.json()
    assert body["mapped_trigger"] == "garmin_sync"
    assert body["result"]["results"]["garmin_sync"]["synced_count"] >= 1

    # Manual trigger from Web UI (briefing trigger no longer exists; garmin sync does)
    trig = client.post("/api/autonomy/trigger/garmin_sync?force=true")
    assert trig.status_code == 200
    trig_json = trig.json()
    assert "garmin_sync" in trig_json["result"]["results"]
    assert "morning_briefing" not in trig_json["result"]["results"]
    assert len(trig_json["recent_events"]) >= 1
