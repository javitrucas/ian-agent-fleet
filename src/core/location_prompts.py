"""Ask Javi where he is when a trip in the calendar has just landed somewhere else.

No GPS app: Ian only knows the city Javi tells it (or the web app's GPS when he opens it). After a
flight/train/bus arrives in a city that isn't the current one, push one notification asking where he
is; he answers in the chat ("estoy en Granada") and `set_current_location` re-adjusts everything.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Any

from src.core import user_location
from src.core.database import Database

logger = logging.getLogger(__name__)

CHECK_EVERY = timedelta(minutes=10)
LOOKBACK = timedelta(hours=12)
# "Vuelo: Cork - Málaga (FR7735)", "Tren: Málaga → Granada", "Bus: Granada – Madrid"
_TRIP_RE = re.compile(
    r"^\s*(?P<kind>vuelo|tren|bus|autob[uú]s|ferry)\s*:\s*(?P<origin>.+?)\s*(?:-|–|→|>)\s*(?P<dest>[^()]+?)\s*(?:\(.*\))?\s*$",
    re.IGNORECASE,
)
_KIND_LABEL = {"vuelo": "vuelo", "tren": "tren", "bus": "bus", "autobus": "autobús", "autobús": "autobús", "ferry": "ferry"}


def _norm(text: str) -> str:
    raw = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z ]+", " ", raw).split(",")[0].strip()


def parse_trip(title: str) -> dict[str, str] | None:
    match = _TRIP_RE.match(title or "")
    if not match:
        return None
    kind = match.group("kind").lower()
    return {"kind": _KIND_LABEL.get(kind, kind), "origin": match.group("origin").strip(), "dest": match.group("dest").strip()}


def _same_place(a: str, b: str) -> bool:
    na, nb = _norm(a), _norm(b)
    return bool(na and nb) and (na in nb or nb in na)


def _parse(value: str) -> datetime | None:
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


class TravelArrivalPrompt:
    # Optional src.core.attention.AttentionPolicy (None = notify the inbox directly, as before).
    attention: Any | None = None

    def set_attention(self, policy: Any | None) -> None:
        self.attention = policy

    def _notify(self, *, title: str, body: str, event_uid: str) -> dict[str, Any]:
        if self.attention is None:
            return self.db.create_notification(
                title=title, body=body, kind="location", source_agent="orchestrator", event_uid=event_uid
            )
        res = self.attention.notify(
            topic="ubicacion", urgency=2, title=title, body=body, kind="location",
            source_agent="orchestrator", event_uid=event_uid, telegram=False,
        )
        return res.get("notification") or (
            self.db.get_notification(int(res["notification_id"])) if res.get("notification_id") else {}
        )

    def __init__(self, db: Database, calendar_service: Any, now_fn: Any = None) -> None:
        self.db = db
        self.calendar_service = calendar_service
        self.now_fn = now_fn or (lambda: datetime.now(timezone.utc))
        self._last_check: datetime | None = None

    def run_due(self) -> list[dict[str, Any]]:
        """Throttled to every 10 min. Returns the notifications created (tests)."""
        now = self.now_fn()
        if self._last_check is not None and now - self._last_check < CHECK_EVERY:
            return []
        self._last_check = now
        return self.check(now)

    def check(self, now: datetime | None = None) -> list[dict[str, Any]]:
        """Unthrottled check (the scheduled automation calls this every 10 min)."""
        now = now or self.now_fn()
        if self.calendar_service is None:
            return []
        listed = self.calendar_service.list_events(
            start_iso=(now - LOOKBACK - timedelta(hours=12)).isoformat(), end_iso=now.isoformat(), max_results=50
        )
        here = user_location.current_city("")
        created: list[dict[str, Any]] = []
        for ev in listed.get("events") or []:
            trip = parse_trip(str(ev.get("title") or ""))
            end = _parse(str(ev.get("end") or ""))
            if not trip or end is None or not (now - LOOKBACK <= end <= now):
                continue
            if here and _same_place(trip["dest"], here):
                continue
            key = f"arrival:{ev.get('id') or ev.get('title')}:{ev.get('start')}"
            if self.db.is_external_event_processed(key):
                continue
            self.db.mark_external_event_processed(event_key=key, source="travel_arrival", summary=str(ev.get("title"))[:100])
            created.append(
                self._notify(
                    title=f"📍 ¿Ya estás en {trip['dest']}?",
                    body=(
                        f"Tu {trip['kind']} a {trip['dest']} ya ha llegado"
                        + (f" y te tengo en {here}" if here else "")
                        + ". Dime dónde vas a estar (por ejemplo «estoy en Granada») y actualizo tu hora local, "
                        "el tiempo y las programaciones."
                    ),
                    event_uid=key,
                )
            )
        return created
