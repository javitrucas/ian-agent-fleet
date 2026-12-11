"""Última ubicación compartida por el dispositivo del usuario (GPS del navegador), por sesión.

Este almacén vive solo en memoria y caduca a los 15 min. Ojo: cuando Claudia usa
`get_user_current_location`, el resultado (lugar y coordenadas) queda en el registro local de llamadas a
herramientas (`tool_calls`), como cualquier otra consulta. La web solo la envía cuando el mensaje habla de
ubicación y el usuario ha dado permiso en el navegador.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Any

_TTL_SEC = 15 * 60


@dataclass(frozen=True)
class ClientLocation:
    latitude: float
    longitude: float
    accuracy_m: float | None
    received_at: float


_lock = threading.Lock()
_by_session: dict[str, ClientLocation] = {}


def set_client_location(session_id: str, payload: dict[str, Any] | None) -> ClientLocation | None:
    """Guarda la ubicación enviada por el cliente si es válida. Devuelve lo guardado o None."""
    if not session_id or not isinstance(payload, dict):
        return None
    try:
        lat = float(payload.get("latitude"))
        lon = float(payload.get("longitude"))
    except (TypeError, ValueError):
        return None
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return None
    acc_raw = payload.get("accuracy_m")
    try:
        acc = float(acc_raw) if acc_raw is not None else None
    except (TypeError, ValueError):
        acc = None
    loc = ClientLocation(latitude=lat, longitude=lon, accuracy_m=acc, received_at=time.time())
    with _lock:
        _by_session[session_id] = loc
    return loc


def get_client_location(session_id: str) -> ClientLocation | None:
    with _lock:
        loc = _by_session.get(session_id)
        if loc is None:
            return None
        if time.time() - loc.received_at > _TTL_SEC:
            _by_session.pop(session_id, None)
            return None
        return loc


def clear_client_locations() -> None:
    with _lock:
        _by_session.clear()
