"""Current location of Javi: persisted city + time zone that the whole fleet follows."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from src.agents.base import current_datetime_context, upcoming_days_line
from src.core import user_location
from src.core.database import Database
from src.tools.calendar_api import CalendarService


class FakeWeather:
    def _geocode_city(self, city: str) -> dict[str, Any]:
        table = {
            "granada": ("Granada", "Andalucía", "España", 37.18, -3.60, "Europe/Madrid"),
            "cork": ("Cork", "Munster", "Irlanda", 51.90, -8.47, "Europe/Dublin"),
        }
        name, region, country, lat, lon, tz = table[city.strip().lower()]
        return {"name": name, "admin1": region, "country": country, "latitude": lat, "longitude": lon, "timezone": tz}


class FakeMaps:
    def __init__(self) -> None:
        self.calls = 0

    def reverse_geocode(self, lat: float, lon: float) -> dict[str, Any]:
        self.calls += 1
        city = "Granada" if lat < 45 else "Cork"
        return {"status": "ok", "city": city, "short_location": f"Centro, {city}"}


@pytest.fixture()
def loc_db(tmp_path: Path):
    db = Database(tmp_path / "demo.db")
    maps = FakeMaps()
    user_location.configure(db, weather_service=FakeWeather(), maps_service=maps)
    yield db, maps
    user_location.reset()
    db.close()


def test_city_sets_timezone_and_persists(loc_db) -> None:
    db, _ = loc_db
    assert user_location.effective_timezone("Europe/Dublin") == "Europe/Dublin"
    res = user_location.set_location_by_city("Granada")
    assert res["status"] == "ok"
    assert user_location.effective_timezone("Europe/Dublin") == "Europe/Madrid"
    assert user_location.current_city("Madrid") == "Granada"
    # survives a restart
    user_location.configure(db, weather_service=FakeWeather())
    assert user_location.get_location()["city"] == "Granada"


def test_gps_updates_only_when_moved(loc_db) -> None:
    _, maps = loc_db
    user_location.update_from_coordinates(51.90, -8.47, source="gps_web")
    assert user_location.current_city() == "Cork"
    assert user_location.effective_timezone("Europe/Madrid") == "Europe/Dublin"
    user_location.update_from_coordinates(51.91, -8.46, source="gps_web")  # same city: no new lookup
    assert maps.calls == 1
    user_location.update_from_coordinates(37.18, -3.60, source="telegram")
    assert user_location.current_city() == "Granada" and maps.calls == 2
    assert user_location.update_from_coordinates(0, 0, source="x") is None


def test_components_follow_the_current_timezone(loc_db, tmp_path: Path) -> None:
    db, _ = loc_db
    cal = CalendarService(
        use_mock=True, db=db, data_dir=tmp_path, credentials_path=tmp_path / "x.json",
        token_path=tmp_path / "t.json", timezone_name="Europe/Dublin",
    )
    assert cal.timezone_name == "Europe/Dublin"
    user_location.set_location_by_city("Granada")
    assert cal.timezone_name == "Europe/Madrid"
    assert "Europe/Madrid" in current_datetime_context("Europe/Dublin")
    assert "Javi está ahora en Granada" in current_datetime_context("Europe/Dublin")


def test_upcoming_days_line_has_correct_weekdays() -> None:
    line = upcoming_days_line(datetime(2026, 12, 13, 20, 0))
    assert "hoy domingo 13/12" in line
    assert "mañana lunes 14/12" in line
    assert "sábado 19/12" in line and "domingo 20/12" in line


def test_calendar_events_carry_weekday_label(tmp_path: Path) -> None:
    db = Database(tmp_path / "demo.db")
    try:
        cal = CalendarService(
            use_mock=True, db=db, data_dir=tmp_path, credentials_path=tmp_path / "x.json",
            token_path=tmp_path / "t.json", timezone_name="Europe/Dublin",
        )
        cal.create_event(title="Entreno", start_iso="2026-12-14T10:00:00", end_iso="2026-12-14T11:00:00", allow_overlap=True)
        evs = cal.list_events(start_iso="2026-12-14T00:00:00", end_iso="2026-12-15T00:00:00")["events"]
        assert any(e["when"] == "lunes 14/12 10:00" for e in evs)
    finally:
        db.close()
