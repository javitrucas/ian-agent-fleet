"""Javi's current location (city + time zone), persisted across restarts.

Javi moves between Cork, Granada and other places, so neither a fixed `TIMEZONE` nor a fixed
"default city" is good enough: workouts got logged as "Madrid" and dates/hours drifted. This
module keeps ONE current location in `runtime_settings["user_location"]` and every component reads
its time zone / city from here, falling back to the configured defaults when nothing is known.

Sources (latest wins): GPS shared from the web app, a Telegram location, Garmin outdoor workouts
with coordinates, or Javi simply saying where he is (`set_current_location`).
"""

from __future__ import annotations

import logging
import math
import threading
from datetime import datetime, timezone
from typing import Any, Callable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

logger = logging.getLogger(__name__)

_SETTINGS_KEY = "user_location"
_MIN_MOVE_KM = 15.0

_lock = threading.RLock()
_db: Any = None
_weather: Any = None
_maps: Any = None
_cached: dict[str, Any] | None = None
# Called when the city or time zone really changes; each returns a short Spanish note of what it updated.
_change_listeners: list[Callable[[dict[str, Any], dict[str, Any] | None], str]] = []


def add_change_listener(listener: Callable[[dict[str, Any], dict[str, Any] | None], str]) -> None:
    _change_listeners.append(listener)


def _notify_change(new: dict[str, Any], old: dict[str, Any] | None) -> list[str]:
    if old and old.get("city") == new.get("city") and old.get("timezone") == new.get("timezone"):
        return []
    notes: list[str] = []
    for listener in list(_change_listeners):
        try:
            note = listener(new, old)
        except Exception:  # noqa: BLE001 - one consumer failing must not block the rest
            logger.exception("Location change listener failed")
            continue
        if note:
            notes.append(note)
    return notes


def configure(db: Any, *, weather_service: Any = None, maps_service: Any = None) -> None:
    """Bind the store (called once from the factory). Loads the persisted location into memory."""
    global _db, _weather, _maps, _cached
    with _lock:
        _db, _weather, _maps = db, weather_service, maps_service
        _cached = None
        _change_listeners.clear()  # the new container registers its own
        try:
            saved = db.get_runtime_settings().get(_SETTINGS_KEY) if db is not None else None
            if isinstance(saved, dict) and saved.get("city"):
                _cached = dict(saved)
        except Exception as exc:  # noqa: BLE001
            logger.debug("user_location load failed: %s", exc)


def reset() -> None:
    """Forget everything (tests)."""
    configure(None)
    _change_listeners.clear()


def get_location() -> dict[str, Any] | None:
    with _lock:
        return dict(_cached) if _cached else None


def _valid_tz(name: str) -> bool:
    try:
        ZoneInfo(name)
        return True
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        return False


def effective_timezone(default: str) -> str:
    """The user's current time zone, or `default` if we don't know where he is."""
    loc = _cached
    tz = str((loc or {}).get("timezone") or "")
    return tz if tz and _valid_tz(tz) else (default or "Europe/Madrid")


def current_city(default: str = "") -> str:
    loc = _cached
    return str((loc or {}).get("city") or default or "")


def _distance_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(h))


def _persist(loc: dict[str, Any]) -> dict[str, Any]:
    global _cached
    with _lock:
        previous = dict(_cached) if _cached else None
        _cached = dict(loc)
        if _db is not None:
            try:
                _db.set_runtime_settings({_SETTINGS_KEY: loc})
            except Exception as exc:  # noqa: BLE001
                logger.warning("No se pudo guardar la ubicación del usuario: %s", exc)
    logger.info("Ubicación del usuario: %s (%s, fuente %s)", loc.get("city"), loc.get("timezone"), loc.get("source"))
    out = dict(loc)
    updated = _notify_change(out, previous)
    if updated:
        out["updated"] = updated
    return out


def set_location_by_city(city: str, *, source: str = "usuario") -> dict[str, Any]:
    """Javi says where he is ("estoy en Granada"): geocode the city to get coordinates + time zone."""
    clean = (city or "").strip()
    if not clean:
        return {"status": "error", "message": "Indica la ciudad."}
    if _weather is None:
        return {"status": "error", "message": "No hay servicio de geocodificación disponible."}
    try:
        geo = _weather._geocode_city(clean)
    except Exception as exc:  # noqa: BLE001
        return {"status": "error", "message": f"No encuentro '{clean}': {exc}"}
    loc = {
        "city": str(geo.get("name") or clean),
        "region": str(geo.get("admin1") or ""),
        "country": str(geo.get("country") or ""),
        "latitude": float(geo["latitude"]),
        "longitude": float(geo["longitude"]),
        "timezone": str(geo.get("timezone") or ""),
        "source": source,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    return {"status": "ok", "location": _persist(loc)}


def update_from_coordinates(latitude: float, longitude: float, *, source: str) -> dict[str, Any] | None:
    """GPS from the browser/Telegram/Garmin. Only re-geocodes when he actually moved (>15 km)."""
    try:
        lat, lon = float(latitude), float(longitude)
    except (TypeError, ValueError):
        return None
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0) or (lat == 0.0 and lon == 0.0):
        return None
    prev = _cached
    if prev and prev.get("latitude") is not None and prev.get("timezone"):
        try:
            if _distance_km((lat, lon), (float(prev["latitude"]), float(prev["longitude"]))) < _MIN_MOVE_KM:
                return dict(prev)
        except (TypeError, ValueError):
            pass
    city = ""
    if _maps is not None:
        try:
            rev = _maps.reverse_geocode(lat, lon)
            if rev.get("status") == "ok":
                city = str(rev.get("city") or "").strip() or str(rev.get("short_location") or "").split(",")[-1].strip()
        except Exception as exc:  # noqa: BLE001
            logger.debug("reverse geocode failed: %s", exc)
    tz = ""
    region = country = ""
    if city and _weather is not None:
        try:
            geo = _weather._geocode_city(city)
            tz = str(geo.get("timezone") or "")
            region = str(geo.get("admin1") or "")
            country = str(geo.get("country") or "")
        except Exception as exc:  # noqa: BLE001
            logger.debug("geocode for timezone failed: %s", exc)
    if not city:
        city = f"{lat:.3f}, {lon:.3f}"
    loc = {
        "city": city,
        "region": region,
        "country": country,
        "latitude": lat,
        "longitude": lon,
        "timezone": tz or (prev or {}).get("timezone") or "",
        "source": source,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    return _persist(loc)


def update_from_coordinates_async(latitude: float, longitude: float, *, source: str) -> None:
    """Fire-and-forget variant for request handlers (geocoding hits the network)."""
    threading.Thread(
        target=update_from_coordinates, args=(latitude, longitude), kwargs={"source": source},
        daemon=True, name="user-location",
    ).start()


class DynamicTimezone:
    """Descriptor for `timezone_name`: stores the configured default, reads the user's current zone."""

    def __get__(self, obj: Any, objtype: Any = None) -> Any:
        if obj is None:
            return self
        return effective_timezone(obj.__dict__.get("_tz_default") or "Europe/Madrid")

    def __set__(self, obj: Any, value: str) -> None:
        obj.__dict__["_tz_default"] = value
