"""`GET /api/life/overview`: optional sections, no empty-data noise, broken services omitted."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from src.factory import build_app_container
from src.interfaces.api_life import build_life_overview
from src.interfaces.web_api import create_web_app
from tests.test_web_api import _make_settings


def test_life_overview_endpoint_returns_present_sections(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))
    try:
        container.reminder_service.create_reminder(title="Imprimir pegatina", due_at="2099-01-01T09:00:00", sync_to_personal_calendar=False)
        client = TestClient(create_web_app(container))
        res = client.get("/api/life/overview")
        assert res.status_code == 200
        data = res.json()
        assert data["now"]["weekday"] in {"lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"}
        assert data["reminders"]["items"][0]["title"] == "Imprimir pegatina"
        assert data["agenda"]["events"]  # mock calendar is seeded
        # every returned section has content (no empty placeholders)
        for key, value in data.items():
            assert value, key
    finally:
        container.db.close()


class _EmptyGarmin:
    def get_garmin_health_stats(self, **_):
        return {"status": "ok", "date": "2026-12-14", "stats": {"steps": None, "resting_hr": None}}

    def get_garmin_activities(self, **_):
        return {"status": "ok", "activities": []}


class _BrokenWeather:
    def get_weather_forecast(self, **_):
        raise RuntimeError("open-meteo caído")


def test_life_overview_omits_empty_or_failing_sections(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))
    try:
        container.garmin_service = _EmptyGarmin()  # type: ignore[assignment]
        container.weather_service = _BrokenWeather()  # type: ignore[assignment]
        data = build_life_overview(container)
        assert "health" not in data
        assert "weather" not in data
        assert "approvals" not in data
    finally:
        container.db.close()
