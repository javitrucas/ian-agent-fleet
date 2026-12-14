"""Location without GPS apps: ask after a trip lands elsewhere, and re-adjust when Javi says where he is."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from src.core import user_location
from src.core.database import Database
from src.core.location_prompts import TravelArrivalPrompt, parse_trip
from src.core.schedules import ScheduleService


class _Cal:
    def __init__(self, events: list[dict[str, Any]]) -> None:
        self.events = events

    def list_events(self, **_: Any) -> dict[str, Any]:
        return {"events": self.events}


class _Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture()
def db(tmp_path: Path):  # type: ignore[no-untyped-def]
    database = Database(tmp_path / "t.db")
    user_location.configure(database)
    yield database
    user_location.reset()


def _set_city(city: str, tz: str) -> None:
    user_location._persist({"city": city, "timezone": tz, "latitude": 1.0, "longitude": 1.0, "source": "test"})


def test_parse_trip_titles() -> None:
    assert parse_trip("Vuelo: Cork - Málaga (FR7735)") == {"kind": "vuelo", "origin": "Cork", "dest": "Málaga"}
    assert parse_trip("Tren: Málaga → Granada")["dest"] == "Granada"
    assert parse_trip("Cena en Hako Ramen") is None


def test_asks_once_after_landing_somewhere_else(db: Database) -> None:
    _set_city("Cork", "Europe/Dublin")
    landed = datetime(2026, 12, 15, 20, 10, tzinfo=timezone.utc)  # 21:10 in Málaga
    flight = {"id": "ev1", "title": "Vuelo: Cork - Málaga (FR7735)", "start": "2026-12-15T18:20:00+00:00", "end": "2026-12-15T21:10:00+01:00"}
    clock = _Clock(landed - timedelta(minutes=30))
    prompt = TravelArrivalPrompt(db, _Cal([flight]), now_fn=clock)
    assert prompt.run_due() == []  # still in the air
    clock.now = landed + timedelta(minutes=20)
    created = prompt.run_due()
    assert len(created) == 1 and created[0]["title"] == "📍 ¿Ya estás en Málaga?" and "Cork" in created[0]["body"]
    clock.now += timedelta(minutes=11)
    assert prompt.run_due() == []  # never twice for the same trip
    clock.now += timedelta(minutes=1)
    assert prompt.run_due() == []  # throttled


def test_no_question_when_already_there_or_trip_is_old(db: Database) -> None:
    _set_city("Málaga", "Europe/Madrid")
    now = datetime(2026, 12, 15, 23, 0, tzinfo=timezone.utc)
    events = [
        {"id": "a", "title": "Vuelo: Cork - Málaga (FR7735)", "start": "2026-12-15T18:20:00+00:00", "end": "2026-12-15T21:10:00+01:00"},
        {"id": "b", "title": "Tren: Cork - Dublin", "start": "2026-12-14T08:00:00+00:00", "end": "2026-12-14T10:30:00+00:00"},
    ]
    assert TravelArrivalPrompt(db, _Cal(events), now_fn=_Clock(now)).run_due() == []


def test_saying_where_you_are_realigns_daily_schedules(db: Database) -> None:
    _set_city("Cork", "Europe/Dublin")
    clock = _Clock(datetime(2026, 12, 16, 6, 0, tzinfo=timezone.utc))
    svc = ScheduleService(db, "Europe/Madrid", runner=lambda s: {"reply": "ok"}, now_fn=clock)
    s = svc.create({"name": "Briefing", "prompt": "briefing", "kind": "daily", "time": "08:30"})
    assert svc.get(s["id"])["next_run_at"].startswith("2026-12-16T08:30")  # 08:30 Cork = 08:30 UTC
    user_location.add_change_listener(
        lambda new, old: f"{svc.realign_to_timezone()} programación(es)" if (old or {}).get("timezone") != new.get("timezone") else ""
    )
    loc = user_location._persist({"city": "Granada", "timezone": "Europe/Madrid", "latitude": 37.1, "longitude": -3.6, "source": "usuario"})
    assert loc["updated"] == ["1 programación(es)"]
    assert svc.get(s["id"])["next_run_at"].startswith("2026-12-16T07:30")  # 08:30 Granada = 07:30 UTC
    same = user_location._persist({"city": "Granada", "timezone": "Europe/Madrid", "latitude": 37.1, "longitude": -3.6, "source": "usuario"})
    assert "updated" not in same
