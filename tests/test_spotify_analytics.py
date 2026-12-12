"""Unit tests for Spotify listening time-series analytics and Natalia compatibility."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.core.database import Database
from src.tools.data_analysis import DataAnalysisService
from src.tools.spotify_api import SpotifyService, build_listening_timeseries


def test_build_listening_timeseries_by_day() -> None:
    tracks = [
        {"played_at": "2026-12-11T10:15:00Z", "duration_ms": 180_000},  # 3.0 min
        {"played_at": "2026-12-10T08:00:00Z", "duration_ms": 240_000},  # 4.0 min
        {"played_at": "2026-12-10T21:30:00Z", "duration_ms": 120_000},  # 2.0 min
    ]

    result = build_listening_timeseries(tracks, granularity="day")

    assert result["status"] == "ok"
    assert result["granularity"] == "day"
    assert result["total_tracks"] == 3
    assert result["total_minutes"] == 9.0
    assert result["timeline"] == [
        {"timestamp": "2026-12-10", "minutes": 6.0, "track_count": 2},
        {"timestamp": "2026-12-11", "minutes": 3.0, "track_count": 1},
    ]
    assert result["dataset_records"] == result["timeline"]


def test_build_listening_timeseries_by_hour() -> None:
    tracks = [
        {"played_at": "2026-12-10T08:10:00Z", "duration_ms": 150_000},  # 2.5 min
        {"played_at": "2026-12-10T08:45:00Z", "duration_ms": 90_000},   # 1.5 min
        {"played_at": "2026-12-10T09:05:00+00:00", "duration_ms": 300_000},  # 5.0 min
    ]

    result = build_listening_timeseries(tracks, granularity="hour")

    assert result["status"] == "ok"
    assert result["granularity"] == "hour"
    assert result["total_tracks"] == 3
    assert result["total_minutes"] == 9.0
    assert result["timeline"] == [
        {"timestamp": "2026-12-10T08:00:00Z", "minutes": 4.0, "track_count": 2},
        {"timestamp": "2026-12-10T09:00:00Z", "minutes": 5.0, "track_count": 1},
    ]


def test_build_listening_timeseries_handles_empty_and_invalid_entries() -> None:
    assert build_listening_timeseries([])["total_minutes"] == 0.0
    assert build_listening_timeseries([])["timeline"] == []

    tracks = [
        {"played_at": "", "duration_ms": 120_000},
        {"played_at": "not-a-date", "duration_ms": 120_000},
        {"played_at": "2026-12-10T12:00:00Z", "duration_ms": -500},
    ]
    res = build_listening_timeseries(tracks, granularity="day")
    assert res["total_tracks"] == 1
    assert res["total_minutes"] == 0.0
    assert res["timeline"] == [{"timestamp": "2026-12-10", "minutes": 0.0, "track_count": 1}]

    with pytest.raises(ValueError, match="Granularidad inválida"):
        build_listening_timeseries(tracks, granularity="week")


def test_spotify_service_mock_get_listening_timeseries() -> None:
    svc = SpotifyService(use_mock=True)
    recent = svc.get_recently_played(limit=5)
    assert recent["status"] == "ok"
    assert all("duration_ms" in t for t in recent["tracks"])

    ts = svc.get_listening_timeseries(granularity="day")
    assert ts["status"] == "ok"
    assert ts["source"] == "mock"
    assert ts["total_tracks"] == 2
    assert ts["total_minutes"] == round((243960 + 337560) / 60_000, 2)
    assert len(ts["timeline"]) == 1
    assert ts["timeline"][0]["timestamp"] == "2026-12-10"


def test_timeseries_compatible_with_natalia_data_analysis(tmp_path: Path) -> None:
    svc = SpotifyService(use_mock=True)
    ts = svc.get_listening_timeseries(granularity="hour")

    db = Database(tmp_path / "test.db")
    analysis_svc = DataAnalysisService(db=db, data_dir=tmp_path)
    meta = analysis_svc.create_from_inline(
        records=ts["dataset_records"],
        name="spotify_listening_timeseries",
    )

    assert meta["rows"] == len(ts["timeline"])
    column_names = [c["name"] for c in meta["columns"]]
    assert "timestamp" in column_names
    assert "minutes" in column_names
    assert "track_count" in column_names
