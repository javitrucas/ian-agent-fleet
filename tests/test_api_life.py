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


def test_system_notes_hidden_and_activity_labels() -> None:
    from src.interfaces.api_life import activity_label, is_system_note

    assert is_system_note({"path": "_ian/resumen.md", "title": "x"})
    assert is_system_note({"path": "Proyectos/a.md", "title": "Mapa de Contenidos — Proyectos"})
    assert is_system_note({"path": "x.md", "title": "Resumen de Ian (lunes)"})
    assert is_system_note({"path": "MOC/Salud.md", "title": "Salud"})
    assert not is_system_note({"path": "Ideas/pegatina.md", "title": "Pegatina"})
    assert activity_label({"name": "Cardio", "sport_type": "indoor_cardio", "duration_min": 42.4}) == "Cardio · 42 min"
    assert (
        activity_label({"name": "Valencia Carrera", "sport_type": "running", "duration_min": 52, "distance_km": 10.24})
        == "Valencia Carrera · 10,2 km · 52 min"  # name already says the sport
    )
    assert (
        activity_label({"name": "Fuerza", "sport_type": "strength_training", "duration_min": 65, "distance_km": 1.8})
        == "Fuerza · 65 min"
    )


def test_life_overview_includes_schedules_and_labels(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))
    try:
        container.schedule_service.create(
            {"name": "Briefing matinal", "prompt": "Resumen del día", "kind": "daily", "time": "08:30"}
        )
        data = build_life_overview(container)
        names = [s["name"] for s in data["schedules"]["items"]]
        assert "Briefing matinal" in names
        assert all(s["next_run_local"] for s in data["schedules"]["items"])
        for act in data.get("health", {}).get("activities", []):
            assert act["label"]
    finally:
        container.db.close()


def test_life_series_sections(tmp_path: Path) -> None:
    from src.interfaces.life_series import clear_garmin_day_cache

    clear_garmin_day_cache()
    container = build_app_container(_make_settings(tmp_path))
    try:
        container.db.save_turn_trace(
            {"turn_id": "u1", "session_id": "web:x", "user_message": "hola", "estimated_cost_usd": 0.01}
        )
        client = TestClient(create_web_app(container))
        res = client.get("/api/life/series")
        assert res.status_code == 200
        data = res.json()
        assert data["usage"]["days"][-1]["turns"] == 1
        assert len(data["usage"]["days"]) == 14
        assert len(data["health"]["days"]) == 14  # mock Garmin has data
        assert len(data["workouts"]["weeks"]) == 8
        for key, value in data.items():
            assert value, key
    finally:
        container.db.close()


class _CountingGarmin:
    def __init__(self) -> None:
        self.calls = 0

    def get_garmin_health_stats(self, *, target_date: str = ""):
        self.calls += 1
        return {"status": "ok", "date": target_date, "stats": {"steps": 1000, "resting_hr": 50}}

    def get_garmin_activities(self, **_):
        return {"status": "error", "message": "nope"}


def test_life_series_caches_garmin_days_and_omits_broken(tmp_path: Path) -> None:
    from src.interfaces.life_series import build_life_series, clear_garmin_day_cache

    clear_garmin_day_cache()
    container = build_app_container(_make_settings(tmp_path))
    try:
        garmin = _CountingGarmin()
        container.garmin_service = garmin  # type: ignore[assignment]
        container.weather_service = _BrokenWeather()  # type: ignore[assignment]
        first = build_life_series(container)
        assert garmin.calls == 14
        assert first["health"]["days"][0]["steps"] == 1000
        build_life_series(container)
        assert garmin.calls == 14  # second load served from the server-side cache
        assert "workouts" not in first
        assert "forecast" not in first
        assert "usage" not in first  # no turns recorded
    finally:
        container.db.close()
