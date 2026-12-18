"""`/api/attention` also exposes quiet hours, digest times and the push cap (for the «Sistema» page)."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from src.factory import build_app_container
from src.interfaces.web_api import create_web_app
from tests.test_gmail_and_upgrades import _make_settings


def test_attention_overview_includes_schedule_config(tmp_path: Path) -> None:
    c = build_app_container(_make_settings(tmp_path))
    try:
        client = TestClient(create_web_app(c, static_dir=tmp_path))
        body = client.get("/api/attention").json()
        assert {"topics", "queued", "pushes_today", "config"} <= set(body)
        cfg = body["config"]
        assert cfg["quiet_start"] == "23:00" and cfg["quiet_end"] == "07:30"
        assert cfg["digest_times"] == ["09:00", "18:00"]
        assert cfg["max_push_per_day"] == 10
        assert cfg["timezone"] == "Europe/Madrid"
        assert len(cfg["local_time"]) == 5 and cfg["local_time"][2] == ":"
    finally:
        c.db.close()


def test_attention_config_follows_runtime_overrides(tmp_path: Path) -> None:
    c = build_app_container(_make_settings(tmp_path))
    try:
        c.db.set_runtime_settings({"quiet_hours": "off", "digest_times": "08:15", "max_push_per_day": 3})
        cfg = TestClient(create_web_app(c, static_dir=tmp_path)).get("/api/attention").json()["config"]
        assert cfg["quiet_start"] is None and cfg["quiet_end"] is None
        assert cfg["digest_times"] == ["08:15"]
        assert cfg["max_push_per_day"] == 3
    finally:
        c.db.close()
