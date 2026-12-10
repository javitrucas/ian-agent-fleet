"""Unit tests for WeatherService (Open-Meteo real parsing via mock HTTP, TTL cache, and mock mode)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from src.tools.weather_api import WeatherService, describe_wmo_code


def test_wmo_code_translation() -> None:
    assert describe_wmo_code(0) == "Despejado"
    assert describe_wmo_code(63) == "Lluvia moderada"
    assert describe_wmo_code(95) == "Tormenta"
    assert "Desconocido" in describe_wmo_code(None)


def test_weather_mock_mode_and_cache() -> None:
    svc = WeatherService(use_mock=True, default_timezone="Europe/Madrid")
    today = datetime.now(ZoneInfo("Europe/Madrid")).date().isoformat()

    first = svc.get_weather_forecast("Madrid", days=3, target_date=today)
    assert first["status"] == "ok"
    assert first["source"] == "mock"
    assert first["cached"] is False
    assert first["location"]["name"] == "Madrid"
    assert len(first["daily"]) == 3
    assert first["target_day"]["date"] == today
    assert len(first["target_day_hourly"]) >= 4

    second = svc.get_weather_forecast("Madrid", days=3, target_date=today)
    assert second["cached"] is True

    # Rainy city in mock mode triggers precaution
    rain_check = svc.check_outdoor_conditions("Bilbao", date_iso=today, time_hour=12, activity_type="running")
    assert rain_check["status"] == "ok"
    assert rain_check["suitability"] == "precaución"
    assert any("lluvia" in rec.lower() for rec in rain_check["recommendations"])


def test_weather_real_mode_with_mocked_http_and_venue_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    svc = WeatherService(use_mock=False, default_timezone="Europe/Madrid", forecast_ttl_sec=900.0)
    calls: list[str] = []

    def _fake_fetch_json(url: str, **kwargs: Any) -> dict[str, Any]:
        calls.append(url)
        if "geocoding-api.open-meteo.com" in url:
            if "Parque+del+Retiro" in url:
                return {"results": []}
            return {
                "results": [
                    {
                        "name": "Madrid",
                        "country": "España",
                        "admin1": "Comunidad de Madrid",
                        "latitude": 40.4165,
                        "longitude": -3.7026,
                        "timezone": "Europe/Madrid",
                    }
                ]
            }
        return {
            "timezone": "Europe/Madrid",
            "current": {
                "temperature_2m": 21.5,
                "apparent_temperature": 21.0,
                "relative_humidity_2m": 45,
                "precipitation": 0.0,
                "weather_code": 1,
                "wind_speed_10m": 9.5,
                "wind_gusts_10m": 16.0,
            },
            "daily": {
                "time": ["2026-12-11", "2026-12-12"],
                "weather_code": [0, 95],
                "temperature_2m_max": [22.0, 15.0],
                "temperature_2m_min": [10.0, 8.0],
                "precipitation_sum": [0.0, 14.5],
                "precipitation_probability_max": [5, 90],
                "wind_speed_10m_max": [12.0, 38.0],
                "sunrise": ["2026-12-11T08:25", "2026-12-12T08:26"],
                "sunset": ["2026-12-11T17:50", "2026-12-12T17:50"],
            },
            "hourly": {
                "time": ["2026-12-11T10:00", "2026-12-12T10:00", "2026-12-12T13:00"],
                "temperature_2m": [16.0, 13.0, 14.5],
                "precipitation_probability": [0, 85, 90],
                "precipitation": [0.0, 3.5, 4.2],
                "weather_code": [0, 95, 95],
                "wind_speed_10m": [8.0, 36.0, 40.0],
            },
        }

    monkeypatch.setattr("src.tools.weather_api.fetch_json", _fake_fetch_json)

    res = svc.get_weather_forecast("Parque del Retiro, Madrid", days=2, target_date="2026-12-11")
    assert res["status"] == "ok"
    assert res["source"] == "open-meteo"
    assert res["cached"] is False
    assert res["location"]["name"] == "Madrid"
    assert res["current"]["condition"] == "Mayormente despejado"
    assert res["target_day"]["condition"] == "Despejado"
    assert len(res["target_day_hourly"]) == 1
    assert len(calls) == 3  # 1st geocode empty, 2nd geocode Madrid, 3rd forecast

    # Second call within TTL must hit forecast cache and not trigger HTTP
    res_cached = svc.get_weather_forecast("Parque del Retiro, Madrid", days=2, target_date="2026-12-11")
    assert res_cached["cached"] is True
    assert len(calls) == 3

    # Storm day check -> desfavorable
    storm = svc.check_outdoor_conditions("Parque del Retiro, Madrid", date_iso="2026-12-12", time_hour=13, activity_type="hyrox")
    assert storm["suitability"] == "desfavorable"
    assert storm["condition"] == "Tormenta"
    assert any("tormenta" in r.lower() for r in storm["recommendations"])


def test_weather_lat_lon_input_skips_geocoding(monkeypatch: pytest.MonkeyPatch) -> None:
    svc = WeatherService(use_mock=False)
    monkeypatch.setattr(
        "src.tools.weather_api.fetch_json",
        lambda url, **kw: {
            "timezone": "Europe/Madrid",
            "current": {"temperature_2m": 18.0, "weather_code": 0},
            "daily": {"time": ["2026-12-11"], "weather_code": [0], "temperature_2m_max": [18.0], "temperature_2m_min": [9.0]},
            "hourly": {"time": []},
        },
    )
    res = svc.get_weather_forecast("39.4699,-0.3763", days=1)
    assert res["status"] == "ok"
    assert abs(res["location"]["latitude"] - 39.4699) < 1e-4
