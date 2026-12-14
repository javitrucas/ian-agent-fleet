"""Agent schedules: cron parsing, next-run per kind (incl. DST), missed runs, dispatch, migration and API."""

from __future__ import annotations

import asyncio
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.core.database import Database
from src.core.interfaces import AgentExecutionResult, PendingConfirmationInfo
from src.core.schedules import (
    BRIEFING_NAME,
    BRIEFING_PROMPT,
    ScheduleError,
    ScheduleService,
    build_scheduled_prompt,
    cron_next,
    describe_spec,
    make_orchestrator_runner,
    migrate_morning_briefing,
    next_occurrence,
    normalize_spec,
    parse_cron,
)
from src.interfaces.api_schedules import build_schedules_router

MADRID = ZoneInfo("Europe/Madrid")
UTC = timezone.utc


def _local(y: int, mo: int, d: int, h: int = 0, mi: int = 0) -> datetime:
    return datetime(y, mo, d, h, mi, tzinfo=MADRID)


class _Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now.astimezone(UTC)

    def __call__(self) -> datetime:
        return self.now


class _FakeRunner:
    def __init__(self, reply: str = "• Sol, 14°C\n• 2 reuniones", block: threading.Event | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self.reply = reply
        self.block = block

    def __call__(self, schedule: dict[str, Any]) -> dict[str, Any]:
        self.calls.append(schedule)
        if self.block is not None:
            self.block.wait(5)
        return {"status": "ok", "reply": self.reply, "summary": "", "pending_confirmations": []}


@pytest.fixture()
def db(tmp_path: Path) -> Database:
    return Database(tmp_path / "s.db")


def _svc(db: Database, now: datetime, runner: Any = None) -> tuple[ScheduleService, _Clock]:
    clock = _Clock(now)
    return ScheduleService(db, "Europe/Madrid", runner=runner, now_fn=clock), clock


# --------------------------------------------------------------------- cron


def test_cron_parsing_fields_and_errors() -> None:
    c = parse_cron("*/15 8-10 * * 1-5")
    assert c.minutes == frozenset({0, 15, 30, 45})
    assert c.hours == frozenset({8, 9, 10})
    assert c.weekdays == frozenset({1, 2, 3, 4, 5}) and c.dom_any and not c.dow_any
    assert parse_cron("0 9 * * 7").weekdays == frozenset({0})  # Sunday as 7
    assert parse_cron("0 9 1,15 * *").days == frozenset({1, 15})
    assert parse_cron("5/20 * * * *").minutes == frozenset({5, 25, 45})
    for bad in ("", "* * * *", "61 * * * *", "* * * * 8", "a * * * *", "5-1 * * * *", "*/0 * * * *"):
        with pytest.raises(ScheduleError):
            parse_cron(bad)


def test_cron_next_weekdays_and_dom_dow_or() -> None:
    c = parse_cron("30 8 * * 1-5")
    # Friday 2026-12-11 09:00 → next is Monday 14th 08:30
    nxt = cron_next(c, _local(2026, 12, 11, 9, 0), MADRID)
    assert nxt is not None and nxt.astimezone(MADRID) == _local(2026, 12, 14, 8, 30)
    # Both dom and dow restricted → either matches (1st of month OR Sunday)
    c2 = parse_cron("0 12 1 * 0")
    nxt2 = cron_next(c2, _local(2026, 12, 11, 13), MADRID)
    assert nxt2.astimezone(MADRID) == _local(2026, 12, 13, 12)  # Sunday 13th comes before Jan 1st


# ---------------------------------------------------------------- next runs


def test_next_run_each_kind() -> None:
    after = _local(2026, 12, 11, 9, 0)  # Friday
    daily = normalize_spec("daily", {"time": "8:30"}, MADRID)
    assert daily == {"time": "08:30"}
    assert next_occurrence("daily", daily, after, MADRID).astimezone(MADRID) == _local(2026, 12, 12, 8, 30)
    weekly = normalize_spec("weekly", {"time": "19:00", "weekdays": [4, 0, 2, 2]}, MADRID)
    assert weekly["weekdays"] == [0, 2, 4]
    assert next_occurrence("weekly", weekly, after, MADRID).astimezone(MADRID) == _local(2026, 12, 11, 19, 0)
    once = normalize_spec("once", {"at": "2026-12-12T10:00"}, MADRID)
    assert next_occurrence("once", once, after, MADRID).astimezone(MADRID) == _local(2026, 12, 12, 10)
    assert next_occurrence("once", once, _local(2026, 12, 13), MADRID) is None
    win = normalize_spec("interval", {"every_minutes": 120, "start": "08:00", "end": "22:00"}, MADRID)
    assert next_occurrence("interval", win, _local(2026, 12, 11, 9, 0), MADRID).astimezone(MADRID) == _local(2026, 12, 11, 10)
    assert next_occurrence("interval", win, _local(2026, 12, 11, 22, 0), MADRID).astimezone(MADRID) == _local(2026, 12, 12, 8)
    anchored = {"every_minutes": 90, "anchor": "2026-12-11T08:00:00+00:00"}
    assert next_occurrence("interval", anchored, datetime(2026, 12, 11, 10, 0, tzinfo=UTC), MADRID) == datetime(
        2026, 12, 11, 11, 0, tzinfo=UTC
    )


def test_daily_next_run_is_dst_correct_in_madrid() -> None:
    spec = {"time": "08:30"}
    # Spring forward: 2027-03-28 (CET+1 → CEST+2). 08:30 local stays 08:30 local.
    before = next_occurrence("daily", spec, _local(2027, 3, 27, 9), MADRID)
    assert before.astimezone(MADRID).hour == 8 and before.astimezone(MADRID).minute == 30
    assert before == datetime(2027, 3, 28, 6, 30, tzinfo=UTC)
    prev = next_occurrence("daily", spec, _local(2027, 3, 26, 9), MADRID)
    assert prev == datetime(2027, 3, 27, 7, 30, tzinfo=UTC)
    # Fall back: 2026-10-25 → UTC offset +1 again
    autumn = next_occurrence("daily", spec, _local(2026, 10, 24, 9), MADRID)
    assert autumn == datetime(2026, 10, 25, 7, 30, tzinfo=UTC)
    # Non-existent 02:30 on spring-forward day shifts to 03:30 and fires once.
    gap = next_occurrence("daily", {"time": "02:30"}, _local(2027, 3, 27, 9), MADRID)
    assert gap == datetime(2027, 3, 28, 1, 30, tzinfo=UTC)
    # Cron in local time across DST
    c = parse_cron("0 9 * * *")
    assert cron_next(c, _local(2027, 3, 27, 10), MADRID) == datetime(2027, 3, 28, 7, 0, tzinfo=UTC)


def test_describe_texts() -> None:
    now = _local(2026, 12, 11)
    assert describe_spec("daily", {"time": "08:30"}, MADRID) == "Cada día a las 08:30"
    assert describe_spec("weekly", {"time": "19:00", "weekdays": [0, 2, 4]}, MADRID) == "Lunes, miércoles y viernes a las 19:00"
    assert describe_spec("weekly", {"time": "08:00", "weekdays": [0, 1, 2, 3, 4]}, MADRID) == "Días laborables a las 08:00"
    assert describe_spec("weekly", {"time": "10:00", "weekdays": [6]}, MADRID) == "Cada domingo a las 10:00"
    assert describe_spec("once", {"at": "2026-12-12T10:00:00+01:00"}, MADRID, now=now) == "Una vez el 12/12 a las 10:00"
    assert describe_spec("interval", {"every_minutes": 120, "start": "08:00", "end": "22:00"}, MADRID) == "Cada 2 h entre 08:00 y 22:00"
    assert describe_spec("interval", {"every_minutes": 45}, MADRID) == "Cada 45 min"
    assert describe_spec("cron", {"cron": "30 8 * * 1-5"}, MADRID) == "Cron: 30 8 * * 1-5"


# ---------------------------------------------------------------- CRUD


def test_crud_and_validation(db: Database) -> None:
    svc, clock = _svc(db, _local(2026, 12, 11, 9))
    s = svc.create({"name": "Gastos", "prompt": "Resumen semanal de gastos", "kind": "weekly", "time": "20:00", "weekdays": [6], "agent": "finance"})
    # Retired agents (now Ian's packages) are mapped to Ian.
    assert s["id"].startswith("sch_") and s["enabled"] and s["agent"] == "orchestrator"
    assert _parse(s["next_run_at"]).astimezone(MADRID) == _local(2026, 12, 13, 20)
    assert svc.describe(s) == "Cada domingo a las 20:00"

    with pytest.raises(ScheduleError, match="nombre"):
        svc.create({"name": " ", "prompt": "x", "kind": "daily", "time": "08:00"})
    with pytest.raises(ScheduleError, match="prompt"):
        svc.create({"name": "a", "prompt": "", "kind": "daily", "time": "08:00"})
    with pytest.raises(ScheduleError, match="HH:MM"):
        svc.create({"name": "a", "prompt": "x", "kind": "daily", "time": "25:00"})
    with pytest.raises(ScheduleError, match="ya ha pasado"):
        svc.create({"name": "a", "prompt": "x", "kind": "once", "at": "2026-12-10T10:00"})
    with pytest.raises(ScheduleError, match="Agente"):
        svc.create({"name": "a", "prompt": "x", "kind": "daily", "time": "08:00", "agent": "nadie"})
    with pytest.raises(ScheduleError, match="mínimo"):
        svc.create({"name": "a", "prompt": "x", "kind": "interval", "every_minutes": 2})
    with pytest.raises(ScheduleError, match="al menos un día"):
        svc.create({"name": "a", "prompt": "x", "kind": "weekly", "time": "08:00", "weekdays": []})
    with pytest.raises(ScheduleError, match="cron"):
        svc.create({"name": "a", "prompt": "x", "kind": "cron", "cron": "bad"})

    # Partial update keeps the rule; changing time recomputes next run
    upd = svc.update(s["id"], {"time": "09:15"})
    assert upd["spec"] == {"time": "09:15", "weekdays": [6]}
    assert _parse(upd["next_run_at"]).astimezone(MADRID) == _local(2026, 12, 13, 9, 15)
    paused = svc.pause(s["id"])
    assert not paused["enabled"] and paused["next_run_at"] is None
    resumed = svc.resume(s["id"])
    assert resumed["enabled"] and resumed["next_run_at"]
    kind_change = svc.update(s["id"], {"kind": "daily"})  # time carries over
    assert kind_change["spec"] == {"time": "09:15"}
    assert len(svc.list()) == 1
    assert svc.delete(s["id"]) is True and svc.get(s["id"]) is None
    assert svc.delete(s["id"]) is False


def _parse(raw: str) -> datetime:
    return datetime.fromisoformat(raw)


# ---------------------------------------------------------------- dispatch


def test_run_due_fires_once_delivers_and_never_double_fires(db: Database) -> None:
    runner = _FakeRunner()
    svc, clock = _svc(db, _local(2026, 12, 11, 8, 0), runner)
    s = svc.create({"name": "Briefing", "prompt": "Hazme el briefing", "kind": "daily", "time": "08:30"})
    sent: list[str] = []

    async def fake_tg(text: str) -> None:
        sent.append(text)

    async def scenario() -> list[dict[str, Any]]:
        out = [await svc.run_due(fake_tg)]  # not due yet
        clock.now = _local(2026, 12, 11, 8, 31).astimezone(UTC)
        out.append(await svc.run_due(fake_tg))
        out.append(await svc.run_due(fake_tg))  # same minute, second tick: nothing
        await asyncio.to_thread(svc.wait_idle)
        return out

    first, second, third = asyncio.run(scenario())
    assert first["started"] == [] and second["started"] == [s["id"]] and third["started"] == []
    assert len(runner.calls) == 1
    assert sent == ["⏰ Briefing\n\n• Sol, 14°C\n• 2 reuniones"]
    after = svc.get(s["id"])
    assert after["run_count"] == 1 and after["last_status"] == "ok"
    assert _parse(after["next_run_at"]).astimezone(MADRID) == _local(2026, 12, 12, 8, 30)
    runs = svc.list_runs(s["id"])
    assert runs[0]["status"] == "ok" and runs[0]["summary"] == "Sol, 14°C"
    notifs = db.list_notifications()["notifications"]
    assert notifs[0]["kind"] == "schedule" and notifs[0]["title"] == "⏰ Briefing"


def test_skip_while_previous_still_running(db: Database) -> None:
    gate = threading.Event()
    runner = _FakeRunner(block=gate)
    svc, clock = _svc(db, _local(2026, 12, 11, 8, 0), runner)
    s = svc.create({"name": "Pulso", "prompt": "ping", "kind": "interval", "every_minutes": 5})
    clock.now = clock.now + timedelta(minutes=5)
    res1 = svc._dispatch_due(None, None)
    clock.now = clock.now + timedelta(minutes=5)
    res2 = svc._dispatch_due(None, None)
    gate.set()
    svc.wait_idle()
    assert res1["started"] == [s["id"]] and res2["skipped"] == [s["id"]]
    statuses = [r["status"] for r in svc.list_runs(s["id"])]
    assert sorted(statuses) == ["ok", "skipped"]
    assert len(runner.calls) == 1


def test_missed_run_policy(db: Database) -> None:
    runner = _FakeRunner()
    svc, clock = _svc(db, _local(2026, 12, 11, 7, 0), runner)
    daily = svc.create({"name": "Diario", "prompt": "x", "kind": "daily", "time": "08:00"})
    once_ok = svc.create({"name": "Una vez cerca", "prompt": "x", "kind": "once", "at": "2026-12-11T09:00"})
    once_late = svc.create({"name": "Una vez lejos", "prompt": "x", "kind": "once", "at": "2026-12-11T07:30"})
    # Server was down until 20:00: daily is 12 h late (skip), once_ok 11 h late (runs), once_late 12.5 h (skip+disable)
    clock.now = _local(2026, 12, 11, 20, 0).astimezone(UTC)
    res = svc._dispatch_due(None, None)
    svc.wait_idle()
    assert set(res["skipped"]) == {daily["id"], once_late["id"]}
    assert res["started"] == [once_ok["id"]]

    d = svc.get(daily["id"])
    assert d["enabled"] and d["last_status"] == "skipped"
    assert _parse(d["next_run_at"]).astimezone(MADRID) == _local(2026, 12, 12, 8)
    assert svc.list_runs(daily["id"])[0]["status"] == "skipped"

    ok = svc.get(once_ok["id"])
    assert not ok["enabled"] and ok["next_run_at"] is None and ok["last_status"] == "ok"
    late = svc.get(once_late["id"])
    assert not late["enabled"] and late["last_status"] == "skipped"
    assert [c["id"] for c in runner.calls] == [once_ok["id"]]


def test_once_disables_after_run_and_run_now_does_not(db: Database) -> None:
    runner = _FakeRunner()
    svc, clock = _svc(db, _local(2026, 12, 11, 9), runner)
    s = svc.create({"name": "Vuelos", "prompt": "Revisar vuelos a Lisboa", "kind": "once", "at": "2026-12-11T10:00"})
    manual = svc.run_now(s["id"], wait=True)
    assert manual["run"]["status"] == "ok"
    assert svc.get(s["id"])["enabled"] is True  # manual test run keeps it scheduled
    clock.now = _local(2026, 12, 11, 10, 0, ).astimezone(UTC) + timedelta(seconds=30)
    svc._dispatch_due(None, None)
    svc.wait_idle()
    final = svc.get(s["id"])
    assert final["enabled"] is False and final["next_run_at"] is None and final["run_count"] == 2
    assert len(runner.calls) == 2


def test_runner_errors_and_confirmations(db: Database) -> None:
    def failing(_s: dict[str, Any]) -> dict[str, Any]:
        raise RuntimeError("LLM caído")

    svc, _ = _svc(db, _local(2026, 12, 11, 9), failing)
    s = svc.create({"name": "Falla", "prompt": "x", "kind": "daily", "time": "10:00"})
    run = svc.run_now(s["id"], wait=True)["run"]
    assert run["status"] == "error" and "LLM caído" in run["error"]

    svc.set_runner(lambda _s: {"status": "ok", "reply": "Propongo borrar el evento", "pending_confirmations": [{"summary_text": "Borrar evento"}]})
    run = svc.run_now(s["id"], wait=True)["run"]
    assert run["status"] == "confirmation_required"

    import pytest

    with pytest.raises(ScheduleError):
        svc.create({"name": "Francés", "kind": "daily", "time": "19:00", "action": "flashcards_review"})


def test_orchestrator_runner_builds_prompt_and_extracts_confirmations() -> None:
    calls: list[tuple[str, str]] = []

    class _Orch:
        def handle_user_message(self, session_id: str, user_text: str, on_event: Any = None) -> AgentExecutionResult:
            calls.append((session_id, user_text))
            return AgentExecutionResult(
                reply="Hecho",
                pending_confirmations=[PendingConfirmationInfo(confirmation_id=7, action_type="send_email", summary_text="Enviar correo")],
            )

    runner = make_orchestrator_runner(_Orch(), "Europe/Madrid")
    out = runner({"id": "sch_abc", "name": "Gastos", "prompt": "Resume gastos", "agent": "graphics"})
    assert calls[0][0] == "schedule:sch_abc"
    assert "Tarea programada «Gastos»" in calls[0][1] and "delegate_to_graphics" in calls[0][1]
    assert calls[0][1].rstrip().endswith("Resume gastos")
    assert out["status"] == "confirmation_required" and out["pending_confirmations"][0]["confirmation_id"] == 7
    assert "delegate_to" not in build_scheduled_prompt({"name": "x", "prompt": "y", "agent": "orchestrator"}, datetime.now(MADRID))
    # A not-yet-migrated row of a retired agent runs through Ian without a delegation hint.
    assert "delegate_to" not in build_scheduled_prompt({"name": "x", "prompt": "y", "agent": "finance"}, datetime.now(MADRID))


# ---------------------------------------------------------------- migration & tools


def test_migrate_morning_briefing_once(db: Database) -> None:
    db.set_runtime_settings({"autonomy_config": {"morning_briefing": True, "morning_briefing_hour": 7, "morning_briefing_minute": 45}})
    svc, _ = _svc(db, _local(2026, 12, 11, 9))
    created = migrate_morning_briefing(db, svc)
    assert created is not None and created["name"] == BRIEFING_NAME
    assert created["prompt"] == BRIEFING_PROMPT and created["spec"] == {"time": "07:45"} and created["kind"] == "daily"
    assert migrate_morning_briefing(db, svc) is None
    assert len(svc.list()) == 1


def test_migrate_skips_when_disabled_or_existing(tmp_path: Path) -> None:
    db1 = Database(tmp_path / "a.db")
    db1.set_runtime_settings({"autonomy_config": {"morning_briefing": False}})
    svc1, _ = _svc(db1, _local(2026, 12, 11, 9))
    assert migrate_morning_briefing(db1, svc1) is None and svc1.list() == []
    assert db1.get_runtime_settings()["schedules_briefing_migrated"] is True

    db2 = Database(tmp_path / "b.db")
    svc2, _ = _svc(db2, _local(2026, 12, 11, 9))
    svc2.create({"name": BRIEFING_NAME, "prompt": "mío", "kind": "daily", "time": "09:00"})
    assert migrate_morning_briefing(db2, svc2) is None
    assert [s["prompt"] for s in svc2.list()] == ["mío"]


def test_agent_tools(db: Database) -> None:
    svc, _ = _svc(db, _local(2026, 12, 11, 9), _FakeRunner())
    tools = {t.name: t for t in svc.build_tools()}
    assert set(tools) == {"create_schedule", "list_schedules", "update_schedule", "delete_schedule", "run_schedule_now"}
    res = tools["create_schedule"].func(name="Francés", prompt="Repaso de francés", kind="weekly", time="19:00", weekdays=[0, 2, 4])
    assert res["status"] == "ok" and "Lunes, miércoles y viernes a las 19:00" in res["message"]
    assert res["schedule"]["next_run_local"] == "11/12/2026 19:00"  # Friday 11th is today
    bad = tools["create_schedule"].func(name="x", prompt="y", kind="daily", time="")
    assert bad["status"] == "error" and "HH:MM" in bad["error"]
    sid = res["schedule"]["id"]
    assert tools["list_schedules"].func()["count"] == 1
    upd = tools["update_schedule"].func(schedule_id=sid, enabled=False)
    assert upd["status"] == "ok" and upd["schedule"]["enabled"] is False
    prev = tools["delete_schedule"].func(schedule_id=sid)
    assert prev["status"] == "confirmation_required" and svc.get(sid) is not None
    assert tools["delete_schedule"].func(schedule_id=sid, confirmed=True)["status"] == "ok"
    assert svc.get(sid) is None


# ---------------------------------------------------------------- API


def _client(svc: ScheduleService | None) -> TestClient:
    app = FastAPI()
    app.include_router(build_schedules_router(SimpleNamespace(schedule_service=svc)))
    return TestClient(app)


def test_api_router_crud_preview_run(db: Database) -> None:
    runner = _FakeRunner()
    svc, _ = _svc(db, _local(2026, 12, 11, 9), runner)
    client = _client(svc)

    prev = client.get("/api/schedules/preview", params={"kind": "weekly", "time": "08:30", "weekdays": "0,1,2,3,4", "count": 3})
    assert prev.status_code == 200, prev.text
    body = prev.json()
    assert body["description"] == "Días laborables a las 08:30"
    assert [r["label"] for r in body["next_runs"]] == ["14/12/2026 08:30", "15/12/2026 08:30", "16/12/2026 08:30"]
    assert client.get("/api/schedules/preview", params={"kind": "cron", "cron": "x"}).status_code == 400

    created = client.post(
        "/api/schedules",
        json={"name": "Briefing", "prompt": "Hazme el briefing", "kind": "daily", "time": "08:30", "deliver_telegram": False},
    )
    assert created.status_code == 200, created.text
    sched = created.json()["schedule"]
    assert sched["description"] == "Cada día a las 08:30" and sched["next_run_local"] == "12/12/2026 08:30"
    assert sched["next_run_local_iso"].startswith("2026-12-12T08:30:00+01:00")
    sid = sched["id"]

    assert client.post("/api/schedules", json={"name": "x", "prompt": "y", "kind": "daily"}).status_code == 400
    listed = client.get("/api/schedules").json()
    assert listed["timezone"] == "Europe/Madrid" and len(listed["schedules"]) == 1

    patched = client.patch(f"/api/schedules/{sid}", json={"enabled": False})
    assert patched.status_code == 200 and patched.json()["schedule"]["enabled"] is False
    assert client.patch("/api/schedules/sch_nope", json={"enabled": True}).status_code == 404

    run = client.post(f"/api/schedules/{sid}/run")
    assert run.status_code == 200 and run.json()["status"] == "started"
    svc.wait_idle()
    runs = client.get(f"/api/schedules/{sid}/runs").json()["runs"]
    assert runs[0]["status"] == "ok" and runs[0]["trigger"] == "manual"

    assert client.delete(f"/api/schedules/{sid}").status_code == 200
    assert client.delete(f"/api/schedules/{sid}").status_code == 404
    assert client.get(f"/api/schedules/{sid}/runs").status_code == 404


def test_api_503_without_service() -> None:
    assert _client(None).get("/api/schedules").status_code == 503


def test_migrate_retired_agents_moves_schedules_to_ian_and_drops_flashcards(tmp_path) -> None:
    from src.core.database import Database
    from src.core.schedules import ScheduleService

    db = Database(tmp_path / "t.db")
    svc = ScheduleService(db, "Europe/Madrid")
    keep = svc.create({"name": "Natalia", "prompt": "Gráfica semanal", "kind": "daily", "time": "09:00", "agent": "graphics"})
    ian = svc.create({"name": "Agenda", "prompt": "Resumen", "kind": "daily", "time": "08:00"})
    now = "2026-12-14T00:00:00+00:00"
    with db.transaction() as conn:
        conn.execute("UPDATE agent_schedules SET agent = 'calendar' WHERE id = ?", (ian["id"],))
        conn.execute(
            "INSERT INTO agent_schedules (id, name, agent, prompt, action, params_json, kind, spec_json, enabled, "
            "created_at, updated_at) VALUES ('sch_fc', 'Francés', 'teacher', '', 'flashcards_review', '{}', 'daily', "
            "'{\"time\": \"19:00\"}', 1, ?, ?)",
            (now, now),
        )
    assert svc.migrate_retired_agents() == 2
    rows = {s["id"]: s for s in svc.list()}
    assert "sch_fc" not in rows
    assert rows[ian["id"]]["agent"] == "orchestrator"
    assert rows[keep["id"]]["agent"] == "graphics"
    assert svc.migrate_retired_agents() == 0
    db.close()
