"""Execution plane: bounded pool, priorities, real cancellation and the subagent cap."""

from __future__ import annotations

import threading
import time
from pathlib import Path

from src.core import job_executor
from src.core.background_jobs import LiveAgentTracker
from src.core.database import Database
from src.core.job_executor import JobExecutor
from src.factory import build_app_container
from tests.test_gmail_and_upgrades import _make_settings


def _wait(predicate, timeout: float = 5.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


def test_pool_never_runs_more_jobs_than_max_workers() -> None:
    ex = JobExecutor(max_workers=2, name="t", idle_seconds=0.2)
    lock = threading.Lock()
    state = {"now": 0, "peak": 0, "done": 0}

    def work() -> None:
        with lock:
            state["now"] += 1
            state["peak"] = max(state["peak"], state["now"])
        time.sleep(0.05)
        with lock:
            state["now"] -= 1
            state["done"] += 1

    for _ in range(8):
        ex.submit(work)
    assert _wait(lambda: state["done"] == 8)
    assert state["peak"] <= 2
    # Idle workers exit: an idle assistant keeps no extra threads.
    assert _wait(lambda: ex.stats()["running"] == 0 and not [t for t in threading.enumerate() if t.name == "t-worker"], 3)


def test_lower_priority_number_runs_first() -> None:
    ex = JobExecutor(max_workers=1, name="p", idle_seconds=0.2)
    gate = threading.Event()
    order: list[str] = []
    ex.submit(lambda: gate.wait(2))
    assert _wait(lambda: ex.stats()["running"] == 1)
    ex.submit(lambda: order.append("scheduled"), priority=job_executor.PRIORITY_SCHEDULED)
    ex.submit(lambda: order.append("default"), priority=job_executor.PRIORITY_DEFAULT)
    ex.submit(lambda: order.append("interactive"), priority=job_executor.PRIORITY_INTERACTIVE)
    gate.set()
    assert _wait(lambda: len(order) == 3)
    assert order == ["interactive", "default", "scheduled"]


def test_background_job_goes_queued_then_running_then_done(tmp_path: Path) -> None:
    job_executor.configure_limits(max_background_jobs=1, max_parallel_subagents=4)
    db = Database(tmp_path / "d.db")
    try:
        tracker = LiveAgentTracker(db=db)
        gate = threading.Event()

        def slow(_job_id: str) -> dict:
            gate.wait(3)
            return {"status": "ok", "reply": "listo"}

        first = tracker.submit_background(session_id="s", agent_name="a", task="uno", runner_fn=slow)
        second = tracker.submit_background(session_id="s", agent_name="a", task="dos", runner_fn=lambda j: {"reply": "2"})
        assert _wait(lambda: tracker.get_job(first)["status"] == "running")
        assert tracker.get_job(second)["status"] == "queued"
        snap = tracker.snapshot()
        assert [j["job_id"] for j in snap["queued"]] == [second]
        gate.set()
        assert _wait(lambda: tracker.get_job(second)["status"] == "done")
        assert tracker.get_job(first)["status"] == "done"
    finally:
        job_executor.configure_limits(max_background_jobs=3, max_parallel_subagents=4)
        db.close()


def test_cancelling_a_queued_job_skips_it_and_a_running_one_sees_the_flag(tmp_path: Path) -> None:
    job_executor.configure_limits(max_background_jobs=1, max_parallel_subagents=4)
    db = Database(tmp_path / "d.db")
    try:
        tracker = LiveAgentTracker(db=db)
        gate = threading.Event()
        saw_cancel: list[bool] = []
        ran: list[str] = []

        def running(_job_id: str) -> dict:
            gate.wait(3)
            saw_cancel.append(job_executor.cancel_requested())
            return {"reply": "x"}

        first = tracker.submit_background(session_id="s", agent_name="a", task="uno", runner_fn=running)
        queued = tracker.submit_background(
            session_id="s", agent_name="a", task="dos", runner_fn=lambda j: ran.append(j) or {"reply": "2"}
        )
        assert _wait(lambda: tracker.get_job(first)["status"] == "running")
        assert tracker.request_cancel(queued) and tracker.request_cancel(first)
        gate.set()
        assert _wait(lambda: saw_cancel == [True])
        time.sleep(0.2)
        assert ran == [], "un trabajo cancelado en cola no debe arrancar"
        assert tracker.get_job(queued)["status"] == "cancelled"
    finally:
        job_executor.configure_limits(max_background_jobs=3, max_parallel_subagents=4)
        db.close()


def test_cancelling_a_parent_cancels_its_subagents(tmp_path: Path) -> None:
    db = Database(tmp_path / "d.db")
    try:
        tracker = LiveAgentTracker(db=db)
        parent = tracker.start_job(session_id="s", agent_name="orchestrator", task="p")
        token = job_executor.current_job_var.set(parent)
        try:
            child = tracker.start_job(session_id="s", agent_name="orchestrator", task="c", mode="subagent", is_subagent=True)
        finally:
            job_executor.current_job_var.reset(token)
        assert not job_executor.is_cancelled(child)
        tracker.request_cancel(parent)
        assert job_executor.is_cancelled(child)
        t2 = job_executor.current_job_var.set(child)
        try:
            assert job_executor.cancel_requested()
        finally:
            job_executor.current_job_var.reset(t2)
    finally:
        db.close()


def test_queued_jobs_are_reported_as_interrupted_after_a_restart(tmp_path: Path) -> None:
    db = Database(tmp_path / "d.db")
    try:
        tracker = LiveAgentTracker(db=db)
        jid = tracker.start_job(session_id="s", agent_name="a", task="t", mode="background", status="queued")
        lost = LiveAgentTracker(db=db).recover_interrupted_jobs()
        assert [j["job_id"] for j in lost] == [jid]
    finally:
        db.close()


def test_a_cancelled_specialist_loop_stops_before_calling_the_model(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))
    engineer = container.orchestrator.specialists["engineer"]
    job_executor.request_cancel("job_cancelled_test")
    token = job_executor.current_job_var.set("job_cancelled_test")
    try:
        res = engineer.run(session_id="web:c", turn_id="t1", task="hazme un resumen del repo")
    finally:
        job_executor.current_job_var.reset(token)
        job_executor.forget("job_cancelled_test")
    assert "cancelada" in res.reply.lower()
    assert res.tools_executed == []


def test_subagent_slots_are_capped_globally() -> None:
    job_executor.configure_limits(max_background_jobs=3, max_parallel_subagents=1)
    try:
        with job_executor.subagent_slot(timeout=0.5) as first:
            assert first is True
            with job_executor.subagent_slot(timeout=0.1) as second:
                assert second is False
        with job_executor.subagent_slot(timeout=0.5) as again:
            assert again is True
    finally:
        job_executor.configure_limits(max_background_jobs=3, max_parallel_subagents=4)
