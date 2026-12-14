"""Built-in automations live in Tareas programadas: created once, editable, pausable, not deletable."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from src.core.schedules import ScheduleError
from src.core.system_automations import MIGRATION_KEY, install_system_automations
from src.factory import build_app_container
from tests.test_web_api import _make_settings


def _system(container):  # type: ignore[no-untyped-def]
    return {s["params"]["task"]: s for s in container.schedule_service.list() if s["action"] == "system"}


def test_automations_become_schedules_once(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))
    autos = _system(container)
    assert {"gmail_triage", "travel_email", "garmin_sync", "weather_check", "expenses_check", "travel_arrival"} <= set(autos)
    assert autos["gmail_triage"]["kind"] == "interval" and autos["gmail_triage"]["spec"]["every_minutes"] == 15
    assert autos["expenses_check"]["kind"] == "daily" and autos["expenses_check"]["spec"]["time"] == "21:30"
    assert not autos["gmail_triage"]["deliver_web"] and not autos["gmail_triage"]["deliver_telegram"]
    assert container.db.get_runtime_settings()[MIGRATION_KEY] is True
    assert container.autonomy_engine.scheduled_externally is True

    # A restart (or a second install) never duplicates them, and paused ones stay paused.
    svc = container.schedule_service
    svc.update(autos["gmail_triage"]["id"], {"enabled": False, "kind": "interval", "every_minutes": 30})
    install_system_automations(container)
    again = _system(container)
    assert len(again) == len(autos)
    assert again["gmail_triage"]["enabled"] is False
    assert again["gmail_triage"]["action"] == "system"  # editing the timing keeps it an automation


def test_system_automation_runs_records_history_and_cannot_be_deleted(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))
    svc = container.schedule_service
    calls: list[str] = []
    svc.register_system_task("travel_arrival", lambda: calls.append("x") or {"status": "ok", "summary": "Nada nuevo."})
    sched = _system(container)["travel_arrival"]
    svc.run_now(sched["id"], wait=True)
    assert calls == ["x"]
    after = svc.get(sched["id"])
    assert after["last_status"] == "ok" and after["last_summary"] == "Nada nuevo."
    assert not [n for n in container.db.list_notifications()["notifications"] if n["kind"] == "schedule"]
    with pytest.raises(ScheduleError):
        svc.delete(sched["id"])


def test_legacy_loop_no_longer_runs_migrated_workflows(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))
    out = asyncio.run(container.autonomy_engine.run_tick(now_monotonic=1000.0))
    assert not {"gmail_triage", "travel_email", "garmin_sync", "weather_check"} & set(out.get("executed", {}))
