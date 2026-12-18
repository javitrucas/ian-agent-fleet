"""Pre-LLM gates and the [SIN NOVEDAD] sentinel for prompt schedules."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.core.attention import AttentionPolicy
from src.core.database import Database
from src.core.schedule_gate import GateResult, evaluate_gate, is_silent_reply
from src.core.schedules import ScheduleService, build_scheduled_prompt

UTC = timezone.utc


# --- evaluate_gate -----------------------------------------------------------------------


def test_default_gates_always_run() -> None:
    assert evaluate_gate("") == GateResult(True, "")
    assert evaluate_gate("siempre").run is True
    assert evaluate_gate("  Siempre ").run is True


def test_calendario_hoy() -> None:
    assert evaluate_gate("calendario_hoy", calendar_events_today=lambda: [{"id": 1}]).run is True
    closed = evaluate_gate("calendario_hoy", calendar_events_today=lambda: [])
    assert closed.run is False and "calendario" in closed.reason.lower()
    assert evaluate_gate("calendario_hoy", calendar_events_today=lambda: {"events": [], "count": 0}).run is False
    assert evaluate_gate("calendario_hoy", calendar_events_today=lambda: {"events": [1]}).run is True
    assert evaluate_gate("calendario hoy", calendar_events_today=lambda: 0).run is False


def test_correo_nuevo_and_compromisos() -> None:
    assert evaluate_gate("correo_nuevo", new_important_emails=lambda: 0).run is False
    assert evaluate_gate("correo_nuevo", new_important_emails=lambda: 3).run is True
    assert evaluate_gate("compromisos_abiertos", open_commitments=lambda: []).run is False
    assert evaluate_gate("compromisos_abiertos", open_commitments=lambda: [{"id": 1}]).run is True


def test_gates_fail_open() -> None:
    def boom() -> int:
        raise RuntimeError("calendar down")

    assert evaluate_gate("calendario_hoy", calendar_events_today=boom).run is True
    assert evaluate_gate("correo_nuevo").run is True  # no provider bound
    assert evaluate_gate("puerta_inventada").run is True


# --- is_silent_reply ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    ["[SIN NOVEDAD]", "  [sin novedad] ", "**[SIN NOVEDAD]**", "[SIN NOVEDAD] Nada que reportar hoy.", "\n[SIN NOVEDAD]\n"],
)
def test_silent_replies(text: str) -> None:
    assert is_silent_reply(text) is True


@pytest.mark.parametrize(
    "text",
    ["", "Hoy tienes 3 reuniones", "No hay [SIN NOVEDAD] aquí", "[SIN NOVEDAD] " + "x" * 300, "SIN NOVEDAD"],
)
def test_not_silent_replies(text: str) -> None:
    assert is_silent_reply(text) is False


# --- ScheduleService integration ---------------------------------------------------------


class _Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 18, 8, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


class _Runner:
    def __init__(self, reply: str = "• Reunión a las 10") -> None:
        self.reply = reply
        self.calls = 0

    def __call__(self, schedule: dict[str, Any]) -> dict[str, Any]:
        self.calls += 1
        return {"status": "ok", "reply": self.reply, "summary": "", "pending_confirmations": []}


def _service(tmp_path: Path, runner: _Runner) -> tuple[ScheduleService, Database, _Clock]:
    db = Database(tmp_path / "s.db")
    clock = _Clock()
    return ScheduleService(db, "Europe/Madrid", runner=runner, now_fn=clock), db, clock


def _run_scheduled(svc: ScheduleService, sched: dict[str, Any], sent: list[str] | None = None) -> dict[str, Any]:
    fresh = svc.get(sched["id"])
    run_id = svc._start_run_row(fresh["id"], "schedule")
    svc._running.add(fresh["id"])
    svc._execute_safe(fresh, run_id, "schedule", (sent.append if sent is not None else None), None)
    return svc.list_runs(fresh["id"])[0]


def _create(svc: ScheduleService, **params: Any) -> dict[str, Any]:
    return svc.create(
        {"name": "Agenda", "prompt": "Resume mi día", "kind": "daily", "time": "08:00", "params": params,
         "deliver_telegram": True, "deliver_web": True}
    )


def test_closed_gate_skips_without_calling_llm(tmp_path: Path) -> None:
    runner = _Runner()
    svc, db, _ = _service(tmp_path, runner)
    svc.set_gate_providers(calendar_events_today=lambda: [])
    s = _create(svc, gate="calendario_hoy")
    sent: list[str] = []
    run = _run_scheduled(svc, s, sent)
    assert run["status"] == "skipped" and "calendario" in run["summary"].lower()
    assert runner.calls == 0 and sent == []
    assert db.list_notifications()["notifications"] == []
    after = svc.get(s["id"])
    assert after["last_status"] == "skipped" and after["run_count"] == 0


def test_open_gate_runs_and_notifies(tmp_path: Path) -> None:
    runner = _Runner()
    svc, db, _ = _service(tmp_path, runner)
    svc.set_gate_providers(calendar_events_today=lambda: [{"id": "e1"}])
    s = _create(svc, gate="calendario_hoy")
    sent: list[str] = []
    run = _run_scheduled(svc, s, sent)
    assert run["status"] == "ok" and runner.calls == 1 and len(sent) == 1
    assert len(db.list_notifications()["notifications"]) == 1


def test_manual_run_bypasses_gate(tmp_path: Path) -> None:
    runner = _Runner()
    svc, _db, _ = _service(tmp_path, runner)
    svc.set_gate_providers(calendar_events_today=lambda: [])
    s = _create(svc, gate="calendario_hoy")
    res = svc.run_now(s["id"], wait=True)
    assert res["run"]["status"] == "ok" and runner.calls == 1


def test_no_gate_param_is_unchanged(tmp_path: Path) -> None:
    runner = _Runner()
    svc, db, _ = _service(tmp_path, runner)
    s = _create(svc)
    assert _run_scheduled(svc, s)["status"] == "ok" and runner.calls == 1
    assert len(db.list_notifications()["notifications"]) == 1


def test_silent_sentinel_is_recorded_but_not_notified(tmp_path: Path) -> None:
    runner = _Runner(reply="[SIN NOVEDAD]")
    svc, db, _ = _service(tmp_path, runner)
    s = _create(svc, silent_if_nothing=True)
    sent: list[str] = []
    run = _run_scheduled(svc, s, sent)
    assert run["status"] == "ok" and run["reply"] == "[SIN NOVEDAD]" and run["summary"] == "Sin novedad."
    assert sent == [] and db.list_notifications()["notifications"] == []
    assert svc.get(s["id"])["run_count"] == 1


def test_silent_sentinel_ignored_when_flag_off(tmp_path: Path) -> None:
    runner = _Runner(reply="[SIN NOVEDAD]")
    svc, db, _ = _service(tmp_path, runner)
    s = _create(svc)
    _run_scheduled(svc, s)
    assert len(db.list_notifications()["notifications"]) == 1


def test_silent_does_not_hide_real_content(tmp_path: Path) -> None:
    runner = _Runner(reply="Tienes una reunión a las 10.")
    svc, db, _ = _service(tmp_path, runner)
    s = _create(svc, silent_if_nothing=True)
    _run_scheduled(svc, s)
    assert len(db.list_notifications()["notifications"]) == 1


def test_manual_run_of_silent_schedule_still_reports(tmp_path: Path) -> None:
    runner = _Runner(reply="[SIN NOVEDAD]")
    svc, db, _ = _service(tmp_path, runner)
    s = _create(svc, silent_if_nothing=True)
    svc.run_now(s["id"], wait=True)
    notes = db.list_notifications()["notifications"]
    assert len(notes) == 1 and "Sin novedad" in notes[0]["body"]


def test_prompt_mentions_sentinel_only_when_flag_on() -> None:
    base = {"name": "X", "prompt": "haz algo", "agent": "orchestrator"}
    now = datetime(2026, 12, 18, 8, 0)
    assert "[SIN NOVEDAD]" not in build_scheduled_prompt(base, now)
    assert "[SIN NOVEDAD]" in build_scheduled_prompt({**base, "params": {"silent_if_nothing": True}}, now)


# --- schedule delivery through the attention policy ---------------------------------------


def _policy(db: Database, clock: _Clock, **cfg: Any) -> AttentionPolicy:
    settings = SimpleNamespace(
        quiet_hours=cfg.get("quiet_hours", "23:00-07:30"), digest_times="09:00,18:00", max_push_per_day=10, timezone="UTC"
    )
    return AttentionPolicy(db, settings=settings, clock=clock, tz="UTC")


def test_schedule_result_is_p2_through_policy(tmp_path: Path) -> None:
    runner = _Runner()
    svc, db, clock = _service(tmp_path, runner)
    pushed: list[dict[str, Any]] = []
    db.add_notification_listener(pushed.append)
    policy = _policy(db, clock)
    svc.set_attention(policy)
    s = _create(svc)
    sent: list[str] = []
    _run_scheduled(svc, s, sent)
    assert len(pushed) == 1 and len(sent) == 1
    row = db.list_notifications()["notifications"][0]
    assert row["kind"] == "schedule" and row["urgency"] == 2 and row["topic"] == f"schedule:{s['id']}"


def test_schedule_result_in_quiet_hours_is_held_then_released(tmp_path: Path) -> None:
    runner = _Runner()
    svc, db, clock = _service(tmp_path, runner)
    pushed: list[dict[str, Any]] = []
    db.add_notification_listener(pushed.append)
    tg: list[str] = []
    policy = _policy(db, clock)
    policy.set_telegram_sender(tg.append)
    svc.set_attention(policy)
    s = _create(svc)
    clock.now = datetime(2026, 12, 18, 23, 30, tzinfo=UTC)
    sent: list[str] = []
    _run_scheduled(svc, s, sent)
    assert pushed == [] and sent == [] and len(db.list_notifications()["notifications"]) == 1
    clock.now = datetime(2026, 12, 19, 7, 31, tzinfo=UTC)
    policy.flush_due()
    assert len(pushed) == 1 and len(tg) == 1 and "Agenda" in tg[0]


def test_schedule_urgency_param_overrides_default(tmp_path: Path) -> None:
    runner = _Runner()
    svc, db, clock = _service(tmp_path, runner)
    pushed: list[dict[str, Any]] = []
    db.add_notification_listener(pushed.append)
    svc.set_attention(_policy(db, clock))
    s = _create(svc, urgency=4)
    sent: list[str] = []
    _run_scheduled(svc, s, sent)
    assert pushed == [] and sent == []  # P4: inbox only
    assert db.list_notifications()["notifications"][0]["urgency"] == 4
