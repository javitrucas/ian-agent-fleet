"""Fixes from the Langfuse/VPS log review: Sheets retries, stale Calendar connections,
Garmin previous-day fallback and specialist tool-name/dedupe handling."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from src.agents.base import SpecialistAgent, is_read_only_tool, resolve_tool_name
from src.core.interfaces import LLMTurnResult, ToolCallRequest, ToolSpec
from src.factory import build_app_container
from src.tools import finance_api
from src.tools.garmin_api import GarminService
from tests.test_phase1_streaming_and_latency import _make_settings


# --------------------------------------------------------------------------- finance
class _Resp:
    def __init__(self, status: int) -> None:
        self.status = status


class _HttpErr(Exception):
    def __init__(self, status: int) -> None:
        super().__init__(f"<HttpError {status}>")
        self.resp = _Resp(status)


def test_sheets_execute_retries_transient_then_succeeds() -> None:
    attempts: list[int] = []
    sleeps: list[float] = []

    class _Req:
        def execute(self) -> dict[str, Any]:
            attempts.append(1)
            if len(attempts) < 3:
                raise _HttpErr(503)
            return {"values": [["ok"]]}

    out = finance_api._execute_with_retry(lambda: _Req(), sleep=sleeps.append)
    assert out == {"values": [["ok"]]}
    assert len(attempts) == 3
    assert sleeps == [1.0, 3.0]


def test_sheets_execute_does_not_retry_client_errors() -> None:
    attempts: list[int] = []

    class _Req:
        def execute(self) -> dict[str, Any]:
            attempts.append(1)
            raise _HttpErr(403)

    with pytest.raises(_HttpErr):
        finance_api._execute_with_retry(lambda: _Req(), sleep=lambda _s: None)
    assert len(attempts) == 1


def test_sheets_execute_gives_up_after_three_attempts() -> None:
    attempts: list[int] = []

    class _Req:
        def execute(self) -> dict[str, Any]:
            attempts.append(1)
            raise _HttpErr(503)

    with pytest.raises(_HttpErr):
        finance_api._execute_with_retry(lambda: _Req(), sleep=lambda _s: None)
    assert len(attempts) == 3


# ------------------------------------------------------------------- notifications
def test_proactive_calendar_check_reconnects_on_broken_pipe(tmp_path: Path) -> None:
    from src.core.notifications import _is_stale_connection_error, _reset_google_client

    assert _is_stale_connection_error(BrokenPipeError(32, "Broken pipe"))
    assert _is_stale_connection_error(OSError("[SSL: UNEXPECTED_EOF_WHILE_READING] unexpected eof"))
    assert not _is_stale_connection_error(ValueError("bad date"))

    class _Svc:
        def __init__(self) -> None:
            self.resets = 0
            self._service = object()

        def reset_api_client(self) -> None:
            self.resets += 1
            self._service = None

    svc = _Svc()
    _reset_google_client(svc)
    assert svc.resets == 1 and svc._service is None

    container = build_app_container(_make_settings(tmp_path))
    try:
        notifier = container.reminder_service
        tz = ZoneInfo(notifier.timezone_name)
        start = (datetime.now(tz) + timedelta(minutes=5)).replace(microsecond=0)

        class _FlakyCal:
            calendars = [{"name": "Personal", "id": "me@example.com"}]

            def __init__(self) -> None:
                self.calls = 0
                self.resets = 0

            def reset_api_client(self) -> None:
                self.resets += 1

            def list_events(self, **_kw: Any) -> dict[str, Any]:
                self.calls += 1
                if self.calls == 1:
                    raise BrokenPipeError(32, "Broken pipe")
                return {"events": [{"id": "e1", "title": "Dentista", "start": start.isoformat()}]}

        flaky = _FlakyCal()
        notifier.calendar_service = flaky
        asyncio.run(notifier.check_and_dispatch_due_items())
        assert flaky.calls == 2
        assert flaky.resets == 1
    finally:
        container.db.close()


# --------------------------------------------------------------------------- garmin
def test_garmin_health_includes_previous_day_when_today_not_synced(monkeypatch: Any, tmp_path: Path) -> None:
    tok_dir = tmp_path / "garmin_tokens"
    tok_dir.mkdir(parents=True)
    (tok_dir / "session.json").write_text('{"ok": true}', encoding="utf-8")
    stats_calls: list[str] = []

    class _FakeGarmin:
        def __init__(self, *a: Any, **k: Any) -> None:
            pass

        def login(self, tokenstore: str | None = None):
            return (None, None)

        def get_stats(self, cdate: str):
            stats_calls.append(cdate)
            if cdate == "2026-12-14":
                return {"dailyStepGoal": 6340}
            return {"totalSteps": 6755, "restingHeartRate": 55, "bodyBatteryMostRecentValue": 59}

        def get_sleep_data(self, cdate: str):
            return {"dailySleepDTO": {"sleepTimeSeconds": 25200, "sleepScores": {"overall": {"value": 80}}}}

        def get_hrv_data(self, cdate: str):
            return {}

    import garminconnect

    monkeypatch.setattr(garminconnect, "Garmin", _FakeGarmin)
    svc = GarminService(use_mock=False, token_path=tok_dir, cache_ttl_sec=60.0)
    res = svc.get_garmin_health_stats(target_date="2026-12-14")
    assert res["status"] == "ok"
    assert res["stats"]["steps"] is None
    assert res["stats"]["sleep_hours"] == 7.0
    assert res["previous_day"]["date"] == "2026-12-13"
    assert res["previous_day"]["stats"]["steps"] == 6755
    assert "ayer" in res["note"]

    synced = svc.get_garmin_health_stats(target_date="2026-12-13")
    assert "previous_day" not in synced


# --------------------------------------------------------------------- base agent
def test_resolve_tool_name_and_read_only_heuristic() -> None:
    tools = {"read_code_file": object(), "upsert_note": object()}
    assert resolve_tool_name("read_code_file", tools) == "read_code_file"
    assert resolve_tool_name("api:read_code_file", tools) == "read_code_file"
    assert resolve_tool_name("functions.upsert_note", tools) == "upsert_note"
    assert resolve_tool_name("default_api:nope", tools) == ""
    assert is_read_only_tool("get_garmin_health_stats")
    assert not is_read_only_tool("upsert_note")


def test_specialist_prefixed_names_and_read_dedupe(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))
    try:
        counts = {"read": 0, "write": 0}

        def _read(path: str = "") -> dict[str, Any]:
            counts["read"] += 1
            return {"status": "ok", "content": f"file {path}"}

        def _write(text: str = "") -> dict[str, Any]:
            counts["write"] += 1
            return {"status": "ok"}

        seen_results: list[list[dict[str, Any]]] = []

        class _LLM:
            def __init__(self) -> None:
                self.step = 0

            def make_user_message(self, text: str) -> dict[str, Any]:
                return {"role": "user", "text": text}

            def make_model_message(self, text: str, raw_content: Any = None) -> dict[str, Any]:
                return {"role": "model", "text": text}

            def make_tool_results_message(self, calls: list[ToolCallRequest], results: list[dict[str, Any]]) -> dict[str, Any]:
                seen_results.append(results)
                return {"role": "tool", "results": results}

            def generate(self, **kwargs: Any) -> LLMTurnResult:
                self.step += 1
                if self.step <= 2:
                    return LLMTurnResult(
                        text="",
                        function_calls=[
                            ToolCallRequest(id=f"r{self.step}", name="api:read_code_file", args={"path": "a.py"}),
                            ToolCallRequest(id=f"w{self.step}", name="write_thing", args={"text": "x"}),
                        ],
                    )
                return LLMTurnResult(text="Hecho.")

            def transcribe_audio(self, **kwargs: Any) -> str:
                return ""

        sp = SpecialistAgent(
            name="engineer",
            description="test",
            system_prompt_builder=lambda: "sys",
            model_name="gemini-3.1-flash-lite",
            tools=[
                ToolSpec(name="read_code_file", description="r", parameters={"type": "object", "properties": {}}, func=_read),
                ToolSpec(name="write_thing", description="w", parameters={"type": "object", "properties": {}}, func=_write),
            ],
            llm_client=_LLM(),
            db=container.db,
            settings=container.settings,
        )
        res = sp.run(session_id="s1", turn_id="t1", task="go")
        assert res.reply == "Hecho."
        assert counts["read"] == 1  # second identical read served from cache
        assert counts["write"] == 2  # writes are never cached
        assert seen_results[0][0]["content"] == "file a.py"
        assert seen_results[1][0]["_note"].startswith("Resultado repetido")
    finally:
        container.db.close()
