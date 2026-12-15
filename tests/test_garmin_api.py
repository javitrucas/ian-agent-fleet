"""Unit & wiring tests for Garmin Connect integration on Matías (trainer agent)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from src.config import Settings
from src.factory import build_app_container
from src.interfaces.web_api import create_web_app
from src.tools.garmin_api import GarminService


def test_garmin_mock_activities_health_and_summary(tmp_path: Path) -> None:
    svc = GarminService(use_mock=True, token_path=tmp_path / "garmin_tokens")
    acts = svc.get_garmin_activities(limit=5)
    assert acts["status"] == "ok"
    assert acts["source"] == "mock_garmin"
    assert acts["count"] == 3

    gym = svc.get_garmin_activities(limit=5, sport_type="gimnasio")
    assert gym["count"] == 1
    assert gym["activities"][0]["sport_type"] == "strength_training"

    aid = int(gym["activities"][0]["id"])
    detail = svc.get_garmin_activity_detail(activity_id=aid)
    assert detail["status"] == "ok"
    assert "Hyrox" in detail["activity"]["name"]

    health = svc.get_garmin_health_stats(target_date="2026-12-10")
    assert health["status"] == "ok"
    assert health["stats"]["resting_hr"] == 49
    assert health["stats"]["sleep_score"] == 84

    summary = svc.get_garmin_training_summary(days=7)
    assert summary["status"] == "ok"
    assert summary["total_sessions"] == 3
    assert "strength_training" in summary["by_sport"]


def test_garmin_missing_tokens_returns_auth_required_gracefully(tmp_path: Path) -> None:
    svc = GarminService(use_mock=False, token_path=tmp_path / "missing_garmin_tokens")
    st = svc.get_oauth_status()
    assert st["connected"] is False
    assert "generate_garmin_tokens.py" in st["hint"]

    acts = svc.get_garmin_activities()
    assert acts["status"] == "auth_required"
    assert "generate_garmin_tokens.py" in acts["message"]


def test_garmin_real_client_loads_tokens_and_caches(monkeypatch: Any, tmp_path: Path) -> None:
    tok_dir = tmp_path / "garmin_tokens"
    tok_dir.mkdir(parents=True)
    (tok_dir / "session.json").write_text('{"ok": true}', encoding="utf-8")

    calls: list[str] = []

    class _FakeGarmin:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def login(self, tokenstore: str | None = None):
            calls.append(f"login:{tokenstore}")
            return (None, None)

        def get_activities(self, start: int = 0, limit: int = 20):
            calls.append(f"get_activities:{limit}")
            return [
                {
                    "activityId": 555,
                    "activityName": "Series Pista 5K",
                    "activityType": {"typeKey": "running"},
                    "startTimeLocal": "2026-12-10 08:00:00",
                    "duration": 1500,
                    "distance": 5000.0,
                    "calories": 380,
                    "averageHR": 165,
                    "maxHR": 182,
                    "aerobicTrainingEffect": 3.8,
                    "elevationGain": 12.0,
                }
            ]

        def get_activity(self, aid: str):
            calls.append(f"get_activity:{aid}")
            return {
                "activityId": 555,
                "activityName": "Series Pista 5K",
                "activityTypeDTO": {"typeKey": "running"},
                "summaryDTO": {
                    "startTimeLocal": "2026-12-10 08:00:00",
                    "duration": 1500,
                    "distance": 5000.0,
                    "averageSpeed": 3.33,
                    "averageRunCadence": 178,
                },
            }

        def get_stats(self, cdate: str):
            calls.append(f"get_stats:{cdate}")
            return {"totalSteps": 11200, "dailyStepGoal": 10000, "restingHeartRate": 47, "bodyBatteryMostRecentValue": 81}

        def get_sleep_data(self, cdate: str):
            return {"dailySleepDTO": {"sleepTimeSeconds": 28800, "sleepScores": {"overall": {"value": 89}}}}

        def get_hrv_data(self, cdate: str):
            return {"hrvSummary": {"lastNightAvg": 67, "status": "BALANCED"}}

    import garminconnect

    monkeypatch.setattr(garminconnect, "Garmin", _FakeGarmin)

    svc = GarminService(use_mock=False, token_path=tok_dir, cache_ttl_sec=60.0)
    r1 = svc.get_garmin_activities(limit=5)
    assert r1["status"] == "ok"
    assert r1["source"] == "garmin"
    assert r1["activities"][0]["distance_km"] == 5.0

    # Cached call avoids duplicate API hit
    r2 = svc.get_garmin_activities(limit=5)
    assert r2["count"] == 1
    assert calls.count("get_activities:5") == 1

    det = svc.get_garmin_activity_detail(activity_id=555)
    assert det["status"] == "ok"
    assert det["activity"]["avg_cadence"] == 178

    health = svc.get_garmin_health_stats(target_date="2026-12-10")
    assert health["status"] == "ok"
    assert health["stats"]["steps"] == 11200
    assert health["stats"]["sleep_hours"] == 8.0
    assert health["stats"]["hrv_last_night_avg"] == 67


def test_trainer_and_oauth_endpoint_expose_garmin(tmp_path: Path) -> None:
    settings = Settings(
        telegram_bot_token="t",
        telegram_allowed_user_id=123,
        gemini_api_key="k",
        gemini_model="auto",
        orchestrator_model="auto",
        specialist_model="auto",
        max_output_tokens=512,
        max_history_messages=8,
        max_tool_iterations=24,
        thinking_budget=0,
        use_mock_google=True,
        use_mock_llm=True,
        google_credentials_path=tmp_path / "creds.json",
        google_token_path=tmp_path / "gt.json",
        google_calendar_id="primary",
        expenses_sheet_id="",
        expenses_sheet_range="Gastos!A1:F200",
        timezone="Europe/Madrid",
        vault_path=tmp_path / "vault",
        db_path=tmp_path / "demo.db",
        git_user_name="Bot",
        git_user_email="bot@local",
        log_level="INFO",
        repo_path=tmp_path,
        use_mock_garmin=True,
        garmin_token_path=tmp_path / "garmin_tokens",
    )
    container = build_app_container(settings)
    try:
        tools = {t.name for t in container.orchestrator.toolkits["entreno"].tools}
        assert {
            "get_garmin_activities",
            "get_garmin_activity_detail",
            "get_garmin_health_stats",
            "get_garmin_training_summary",
            "list_gym_notes",
            "save_gym_note",
        } <= tools

        client = TestClient(create_web_app(container, static_dir=tmp_path))
        resp = client.get("/api/integrations/oauth")
        assert resp.status_code == 200
        assert "garmin" in resp.json()
        assert resp.json()["garmin"]["connected"] is True
    finally:
        container.db.close()
