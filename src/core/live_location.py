"""Javi's live location from the iPhone (OwnTracks): last fix, a short history and region enter/leave events.

`user_location` keeps the coarse city/time zone (re-geocoded only after >15 km). This module keeps the
precise, fresh position so Ian can answer "¿dónde estoy?" / "¿qué hay cerca?" and react to arriving
or leaving places defined in OwnTracks (Casa, Gimnasio…).
"""

from __future__ import annotations

import logging
import math
import threading
from datetime import datetime, timedelta, timezone
from typing import Any

from src.core import user_location

logger = logging.getLogger(__name__)

HISTORY_DAYS = 30
_RELABEL_MOVE_M = 250.0
_RELABEL_AGE_S = 15 * 60
_PROMPT_MAX_AGE_S = 3 * 60 * 60

_DDL = """
CREATE TABLE IF NOT EXISTS location_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    latitude REAL NOT NULL,
    longitude REAL NOT NULL,
    accuracy_m REAL,
    battery INTEGER,
    velocity_kmh REAL,
    source TEXT NOT NULL DEFAULT 'owntracks',
    regions TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_location_history_ts ON location_history(ts);
CREATE TABLE IF NOT EXISTS location_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    event TEXT NOT NULL,
    region TEXT NOT NULL,
    latitude REAL,
    longitude REAL
);
"""

_lock = threading.Lock()
_db: Any = None
_maps: Any = None
_latest: dict[str, Any] | None = None
_label: dict[str, Any] = {}


def configure(db: Any, *, maps_service: Any = None) -> None:
    global _db, _maps, _latest
    _db, _maps = db, maps_service
    db.ensure_schema(_DDL)
    with db.transaction() as conn:
        row = conn.execute("SELECT * FROM location_history ORDER BY id DESC LIMIT 1").fetchone()
    _latest = dict(row) if row else None


def reset() -> None:
    global _db, _maps, _latest, _label
    _db = _maps = _latest = None
    _label = {}


def _meters(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6_371_000 * math.asin(math.sqrt(h))


def _iso(ts: float | int | None) -> str:
    when = datetime.fromtimestamp(float(ts), timezone.utc) if ts else datetime.now(timezone.utc)
    return when.isoformat()


def record_fix(
    latitude: float,
    longitude: float,
    *,
    ts: float | int | None = None,
    accuracy_m: float | None = None,
    battery: int | None = None,
    velocity_kmh: float | None = None,
    regions: list[str] | None = None,
    source: str = "owntracks",
) -> dict[str, Any] | None:
    """Store a GPS fix. Returns the stored fix, or None if the coordinates are invalid."""
    try:
        lat, lon = float(latitude), float(longitude)
    except (TypeError, ValueError):
        return None
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0) or (lat == 0.0 and lon == 0.0) or _db is None:
        return None
    fix = {
        "ts": _iso(ts),
        "latitude": lat,
        "longitude": lon,
        "accuracy_m": accuracy_m,
        "battery": battery,
        "velocity_kmh": velocity_kmh,
        "source": source,
        "regions": ",".join(r for r in (regions or []) if r),
    }
    cutoff = (datetime.now(timezone.utc) - timedelta(days=HISTORY_DAYS)).isoformat()
    with _db.transaction() as conn:
        conn.execute(
            "INSERT INTO location_history (ts, latitude, longitude, accuracy_m, battery, velocity_kmh, source, regions) "
            "VALUES (:ts, :latitude, :longitude, :accuracy_m, :battery, :velocity_kmh, :source, :regions)",
            fix,
        )
        conn.execute("DELETE FROM location_history WHERE ts < ?", (cutoff,))
    global _latest
    with _lock:
        _latest = dict(fix)
    # City / time zone (self-throttled to real moves of >15 km) and a fresh street-level label.
    user_location.update_from_coordinates_async(lat, lon, source=f"gps_{source}")
    if _needs_label(lat, lon):
        threading.Thread(target=_relabel, args=(lat, lon), daemon=True, name="live-location-label").start()
    return fix


def record_transition(event: str, region: str, *, ts: float | int | None = None, latitude: Any = None, longitude: Any = None) -> None:
    clean_event = "enter" if str(event).lower().startswith("ent") else "leave"
    if _db is None or not str(region or "").strip():
        return
    with _db.transaction() as conn:
        conn.execute(
            "INSERT INTO location_events (ts, event, region, latitude, longitude) VALUES (?, ?, ?, ?, ?)",
            (_iso(ts), clean_event, str(region).strip()[:80], latitude, longitude),
        )


def _needs_label(lat: float, lon: float) -> bool:
    with _lock:
        prev = dict(_label)
    if not prev:
        return True
    moved = _meters((lat, lon), (prev["latitude"], prev["longitude"])) >= _RELABEL_MOVE_M
    old = (datetime.now(timezone.utc).timestamp() - float(prev.get("at", 0))) >= _RELABEL_AGE_S
    return moved or old


def _relabel(lat: float, lon: float) -> None:
    global _label
    with _lock:  # claim the slot first so a burst of fixes does not fire several lookups
        _label = {"latitude": lat, "longitude": lon, "at": datetime.now(timezone.utc).timestamp(), "place": _label.get("place", "")}
    if _maps is None:
        return
    try:
        rev = _maps.reverse_geocode(lat, lon)
    except Exception as exc:  # noqa: BLE001
        logger.debug("reverse geocode failed: %s", exc)
        return
    if rev.get("status") == "ok":
        place = str(rev.get("short_location") or rev.get("display_name") or "").strip()
        with _lock:
            _label["place"] = place


def latest() -> dict[str, Any] | None:
    with _lock:
        if _latest is None:
            return None
        out = dict(_latest)
        if _label.get("place") and _meters((out["latitude"], out["longitude"]), (_label["latitude"], _label["longitude"])) < 1000:
            out["place"] = _label["place"]
    return out


def recent_events(limit: int = 5) -> list[dict[str, Any]]:
    if _db is None:
        return []
    with _db.transaction() as conn:
        rows = conn.execute("SELECT * FROM location_events ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def _ago(ts_iso: str, now: datetime) -> str:
    try:
        secs = max(0, int((now - datetime.fromisoformat(ts_iso)).total_seconds()))
    except ValueError:
        return ""
    if secs < 90:
        return "ahora mismo"
    if secs < 3600:
        return f"hace {secs // 60} min"
    return f"hace {secs // 3600} h"


def describe_for_prompt(now: datetime | None = None) -> str:
    """One line for Ian's live context, only while the fix is fresh."""
    fix = latest()
    if not fix:
        return ""
    now = now or datetime.now(timezone.utc)
    try:
        age = (now - datetime.fromisoformat(fix["ts"])).total_seconds()
    except ValueError:
        return ""
    if age > _PROMPT_MAX_AGE_S:
        return ""
    where = fix.get("place") or f"{fix['latitude']:.5f}, {fix['longitude']:.5f}"
    parts = [f"Ubicación en vivo del iPhone: {where} ({fix['latitude']:.5f}, {fix['longitude']:.5f}), {_ago(fix['ts'], now)}"]
    if fix.get("regions"):
        parts.append(f"dentro de: {fix['regions']}")
    if fix.get("battery") is not None:
        parts.append(f"batería {fix['battery']}%")
    return " · ".join(parts)
