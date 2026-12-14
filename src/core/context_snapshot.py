"""In-RAM Live Context Snapshot (~200 tokens) refreshed every 10-15 min with disk cache."""

from __future__ import annotations

import json
import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from src.core.parallel import run_parallel_sync
from src.core import live_location
from src.core.user_location import DynamicTimezone, current_city

if TYPE_CHECKING:
    from src.core.database import Database
    from src.tools.calendar_api import CalendarService
    from src.tools.finance_api import FinanceService
    from src.tools.garmin_api import GarminService
    from src.tools.strava_api import StravaService
    from src.tools.weather_api import WeatherService

logger = logging.getLogger(__name__)


def _safe_tz(tz_name: str) -> ZoneInfo:
    try:
        return ZoneInfo(tz_name or "Europe/Madrid")
    except ZoneInfoNotFoundError:
        return ZoneInfo("UTC")


class ContextSnapshotService:
    """Maintains a compact zero-token live snapshot of weather, agenda, fitness, and finance."""

    # Follows Javi's current location (Cork, Granada…); the constructor value is only the fallback.
    timezone_name = DynamicTimezone()

    def __init__(
        self,
        *,
        cache_path: Path,
        timezone_name: str = "Europe/Madrid",
        default_city: str = "Valencia",
        ttl_seconds: int = 720,  # 12 minutes default (10-15 min target)
        db: Database | None = None,
        weather_service: WeatherService | None = None,
        calendar_service: CalendarService | None = None,
        garmin_service: GarminService | None = None,
        strava_service: StravaService | None = None,
        finance_service: FinanceService | None = None,
    ) -> None:
        self.cache_path = Path(cache_path)
        self.timezone_name = timezone_name or "Europe/Madrid"
        self.default_city = default_city or "Valencia"
        self.ttl_seconds = max(60, int(ttl_seconds))
        self.db = db
        self.weather_service = weather_service
        self.calendar_service = calendar_service
        self.garmin_service = garmin_service
        self.strava_service = strava_service
        self.finance_service = finance_service

        self._lock = threading.RLock()
        self._snapshot: dict[str, Any] = {}
        self._last_refresh_mono: float = 0.0
        self._load_disk_cache()

    def _load_disk_cache(self) -> None:
        if not self.cache_path.exists():
            return
        try:
            raw = json.loads(self.cache_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and raw.get("prompt_block"):
                with self._lock:
                    self._snapshot = raw
                    # Treat disk cache as warm for up to half TTL if refreshed recently
                    updated_epoch = float(raw.get("updated_epoch") or 0.0)
                    age = max(0.0, time.time() - updated_epoch) if updated_epoch else float(self.ttl_seconds)
                    if age < self.ttl_seconds:
                        self._last_refresh_mono = time.monotonic() - age
        except Exception as exc:
            logger.debug("No se pudo cargar cache de context_snapshot: %s", exc)

    def _save_disk_cache(self, payload: dict[str, Any]) -> None:
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            self.cache_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as exc:
            logger.debug("No se pudo persistir cache de context_snapshot: %s", exc)

    def _resolve_city(self) -> str:
        live = current_city("")
        if live:
            return live
        if self.db is not None:
            try:
                cfg = self.db.get_autonomy_config()
                city = str(cfg.get("default_city") or "").strip()
                if city:
                    return city
            except Exception:
                pass
        return self.default_city

    def _fetch_weather_slice(self, city: str) -> str:
        if self.weather_service is None:
            return ""
        res = self.weather_service.get_weather_forecast(location=city, days=1)
        if res.get("status") != "ok":
            return ""
        cur = res.get("current") or {}
        loc = res.get("location") or {}
        loc_name = loc.get("name") or city
        temp = cur.get("temperature_c")
        cond = cur.get("condition") or ""
        rain = cur.get("precipitation_mm")
        temp_txt = f"{temp}°C" if temp is not None else "N/D"
        rain_txt = f", lluvia {rain}mm" if rain and float(rain) > 0 else ""
        return f"Clima {loc_name}: {temp_txt} ({cond}{rain_txt})"

    def _fetch_calendar_slice(self) -> str:
        if self.calendar_service is None:
            return ""
        tz = _safe_tz(self.timezone_name)
        now = datetime.now(tz)
        end = now + timedelta(days=3)
        res = self.calendar_service.list_events(now.isoformat(), end.isoformat(), max_results=12)
        events = res.get("events") or []
        upcoming: list[str] = []
        day_names = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")
        for ev in events[:3]:
            title = str(ev.get("title") or "Evento").strip()[:36]
            start_raw = str(ev.get("start") or "")
            # Always include the day: a bare "18:30" makes the model assume it's today.
            try:
                start_dt = datetime.fromisoformat(start_raw.replace("Z", "+00:00"))
                if start_dt.tzinfo is not None:
                    start_dt = start_dt.astimezone(tz)
                day_label = f"{day_names[start_dt.weekday()]} {start_dt.day:02d}/{start_dt.month:02d}"
                when = f"{day_label} {start_dt.strftime('%H:%M')}" if "T" in start_raw else f"{day_label} (todo el día)"
            except ValueError:
                when = start_raw[:16]
            upcoming.append(f"{when} {title}".strip())
        if not upcoming:
            return "Agenda (72h): despejada"
        more = " (+ más; usa list_events para el detalle)" if len(events) > 3 else ""
        return "Agenda próxima (extracto 72h): " + " | ".join(upcoming) + more

    def _fetch_fitness_slice(self) -> str:
        pieces: list[str] = []
        if self.garmin_service is not None:
            try:
                acts = self.garmin_service.get_garmin_activities(limit=1)
                act_list = acts.get("activities") or []
                if act_list:
                    a = act_list[0]
                    name = str(a.get("name") or a.get("sport_type") or "Entreno")[:28]
                    dist = a.get("distance_km")
                    dur = a.get("duration_min")
                    d_part = f" {dist}km" if dist else (f" {dur}m" if dur else "")
                    pieces.append(f"Último entreno: {name}{d_part}")
            except Exception:
                pass
            try:
                hs = self.garmin_service.get_garmin_health_stats()
                st = hs.get("stats") or {}
                bb = st.get("body_battery_most_recent")
                slp = st.get("sleep_hours")
                hrv = st.get("hrv_last_night_avg")
                rec_parts = []
                if bb is not None:
                    rec_parts.append(f"BB {bb}")
                if slp is not None:
                    rec_parts.append(f"Sueño {slp}h")
                if hrv is not None:
                    rec_parts.append(f"HRV {hrv}")
                if rec_parts:
                    pieces.append("Recuperación: " + "/".join(rec_parts))
            except Exception:
                pass
        elif self.strava_service is not None:
            try:
                acts = self.strava_service.list_activities(limit=1)
                act_list = acts.get("activities") or []
                if act_list:
                    a = act_list[0]
                    pieces.append(f"Último entreno: {str(a.get('name') or 'Entreno')[:28]}")
            except Exception:
                pass
        return " · ".join(pieces)

    def _fetch_finance_slice(self) -> str:
        if self.finance_service is None:
            return ""
        tz = _safe_tz(self.timezone_name)
        month_str = datetime.now(tz).strftime("%Y-%m")
        res = self.finance_service.summarize_expenses(month=month_str, group_by="category", tipo="Gasto")
        if res.get("status") == "error":
            return ""
        gasto = res.get("total_gastos_corrientes_eur")
        if gasto is None:
            gasto = res.get("total_eur", 0)
        ing = res.get("total_ingresos_eur", 0)
        ahorro = res.get("ahorro_neto_eur", 0)
        tasa = res.get("tasa_ahorro_pct", 0)
        return f"Finanzas ({month_str}): gasto {gasto}€, ingresos {ing}€, ahorro {ahorro}€ ({tasa}%)"

    def refresh(self, *, force: bool = False) -> dict[str, Any]:
        """Refresh the compact context snapshot in parallel without calling any LLM."""
        now_mono = time.monotonic()
        with self._lock:
            if not force and self._snapshot and (now_mono - self._last_refresh_mono) < self.ttl_seconds:
                return dict(self._snapshot)

        city = self._resolve_city()
        tz = _safe_tz(self.timezone_name)
        now_local = datetime.now(tz)

        outcomes = run_parallel_sync(
            [
                lambda: self._fetch_weather_slice(city),
                self._fetch_calendar_slice,
                self._fetch_fitness_slice,
                self._fetch_finance_slice,
            ]
        )

        lines: list[str] = [f"Ahora ({self.timezone_name}): {now_local.strftime('%Y-%m-%d %H:%M')}"]
        labels = ["weather", "calendar", "fitness", "finance"]
        sections: dict[str, str] = {}
        for lbl, out in zip(labels, outcomes, strict=True):
            if isinstance(out, BaseException):
                logger.debug("ContextSnapshot slice %s error: %s", lbl, out)
                continue
            txt = str(out or "").strip()
            if txt:
                sections[lbl] = txt
                lines.append(f"- {txt}")

        block = "\n".join(lines)
        # Keep strictly <= ~200 tokens (~760 chars max)
        if len(block) > 760:
            block = block[:757].rstrip() + "…"

        payload = {
            "updated_at": now_local.isoformat(),
            "updated_epoch": time.time(),
            "sections": sections,
            "prompt_block": block,
        }
        with self._lock:
            self._snapshot = payload
            self._last_refresh_mono = time.monotonic()
        self._save_disk_cache(payload)
        return dict(payload)

    def get_prompt_block(self, *, auto_refresh: bool = False) -> str:
        """Return the cached RAM snapshot block (0 ms) for prompt injection."""
        with self._lock:
            snap = self._snapshot
            stale = not snap or (time.monotonic() - self._last_refresh_mono) >= self.ttl_seconds
        if stale and auto_refresh:
            snap = self.refresh(force=False)
        block = str((snap or {}).get("prompt_block") or "").strip()
        live = live_location.describe_for_prompt()
        if live:
            block = f"{block}\n{live}".strip()
        if not block:
            return ""
        return f"\n\nCONTEXTO EN VIVO (RAM):\n{block}"

    def get_snapshot(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._snapshot)
