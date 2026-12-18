"""Deterministic zero-LLM-token proactive autonomy engine and cross-agent workflows."""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any, Callable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from src.core.database import Database
from src.core.email_triage import MutedSenderStore, classify_email
from src.core.travel_email import (
    EXTRACTION_SYSTEM,
    TRAVEL_GMAIL_QUERY,
    TravelSegment,
    build_extraction_prompt,
    fallback_extract_flight,
    find_duplicate_event,
    is_travel_booking_candidate,
    parse_extraction,
)
from src.core.vault_provenance import autonomous_writer
from src.core.user_location import DynamicTimezone, current_city, update_from_coordinates

if TYPE_CHECKING:
    from src.tools.calendar_api import CalendarService
    from src.tools.garmin_api import GarminService
    from src.tools.gmail_api import GmailService
    from src.tools.maps_api import MapsService
    from src.tools.obsidian import ObsidianVaultService
    from src.tools.spotify_api import SpotifyService
    from src.tools.weather_api import WeatherService

logger = logging.getLogger(__name__)

_OUTDOOR_SPORT_RE = re.compile(
    r"\b(run(?:ning)?|correr|carrera|trail|hyrox|bici|ciclismo|cycling|p[aá]del|tenis|senderismo|hiking|monta[ñn]a|outdoor)\b",
    re.IGNORECASE,
)
# Search for the important-mail triage: Gmail's own noisy categories never reach the rules.
_TRIAGE_GMAIL_QUERY = "newer_than:2d -category:promotions -category:social -category:forums"
_TRIAGE_LLM_SYSTEM = (
    "Decides si un correo merece interrumpir al usuario con una notificación en el móvil. "
    "Sí: dinero movido, citas, contratos, trámites oficiales, problemas con cuentas, personas reales escribiéndole. "
    "No: publicidad, newsletters, redes sociales, avisos rutinarios, encuestas. "
    'Responde SOLO con JSON: {"important": true|false}'
)
# Max LLM calls per run (cost guard: the engine is zero-token by default).
_MAX_TRIAGE_LLM_CALLS = 3
_MAX_TRAVEL_LLM_CALLS = 5
_WEEKDAYS_SHORT_ES = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")

_SPORT_EMOJI: dict[str, str] = {
    "running": "🏃",
    "trail_running": "⛰️",
    "track_running": "🏃",
    "treadmill_running": "🏃",
    "cycling": "🚴",
    "road_biking": "🚴",
    "indoor_cycling": "🚴",
    "strength_training": "🏋️",
    "fitness_equipment": "🏋️",
    "hiit": "🔥",
    "swimming": "🏊",
    "lap_swimming": "🏊",
    "walking": "🚶",
    "hiking": "🥾",
    "padel": "🎾",
    "tennis": "🎾",
}


def _safe_tz(tz_name: str) -> ZoneInfo:
    try:
        return ZoneInfo(tz_name or "Europe/Madrid")
    except ZoneInfoNotFoundError:
        return ZoneInfo("UTC")


def _parse_local_dt(raw: str, tz: ZoneInfo) -> datetime | None:
    clean = (raw or "").strip()
    if not clean:
        return None
    normalized = clean.replace("Z", "+00:00").replace(" ", "T")
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=tz)
    return dt.astimezone(tz)


def _format_duration_human(duration_sec: float | int | None) -> str:
    sec = int(float(duration_sec or 0))
    if sec <= 0:
        return "N/D"
    hours, rem = divmod(sec, 3600)
    minutes, seconds = divmod(rem, 60)
    if hours > 0:
        return f"{hours}h {minutes:02d}m {seconds:02d}s"
    return f"{minutes}m {seconds:02d}s"


def _sport_icon(sport_type: str) -> str:
    low = (sport_type or "").strip().lower()
    for key, emoji in _SPORT_EMOJI.items():
        if key in low:
            return emoji
    return "🏅"


def _slugify_sport(sport_type: str) -> str:
    low = re.sub(r"[^a-z0-9]+", "-", (sport_type or "entreno").lower()).strip("-")
    return low or "entreno"


class FleetAutonomyEngine:
    """Runs periodic, deduplicated, zero-token proactive workflows across connected services."""

    # Follows Javi's current location (Cork, Granada…); the constructor value is only the fallback.
    timezone_name = DynamicTimezone()

    def __init__(
        self,
        *,
        db: Database,
        garmin_service: GarminService | None = None,
        spotify_service: SpotifyService | None = None,
        weather_service: WeatherService | None = None,
        maps_service: MapsService | None = None,
        calendar_service: CalendarService | None = None,
        vault_service: ObsidianVaultService | None = None,
        gmail_service: GmailService | None = None,
        context_snapshot: Any | None = None,
        gardener_service: Any | None = None,
        llm_fn: Callable[[str, str, int], str] | None = None,
        sleep_cycle_hour: int = 3,
        sleep_cycle_minute: int = 0,
        vault_gardening_weekday: int = 6,
        timezone_name: str = "Europe/Madrid",
    ) -> None:
        self.db = db
        self.garmin_service = garmin_service
        self.spotify_service = spotify_service
        self.weather_service = weather_service
        self.maps_service = maps_service
        self.calendar_service = calendar_service
        self.vault_service = vault_service
        self.gmail_service = gmail_service
        self.context_snapshot = context_snapshot
        self.gardener_service = gardener_service
        # Optional cheap LLM call `(system_instruction, user_text, max_output_tokens) -> text`.
        # None (mock mode / no keys) → rules-only triage and rule-based travel extraction.
        self.llm_fn = llm_fn
        self.muted_senders = MutedSenderStore(db)
        self.sleep_cycle_hour = max(0, min(23, int(sleep_cycle_hour)))
        self.sleep_cycle_minute = max(0, min(59, int(sleep_cycle_minute)))
        self.vault_gardening_weekday = max(0, min(6, int(vault_gardening_weekday)))
        self.timezone_name = timezone_name or "Europe/Madrid"
        self._last_run_monotonic: dict[str, float] = {}
        # True once the workflows run as schedules (system_automations): run_tick only refreshes context.
        self.scheduled_externally = False
        self._run_lock = asyncio.Lock()
        # Set by the entrypoint once Telegram is up, so workflows triggered from the web
        # or webhooks (which mark events as processed) still notify on Telegram.
        self.default_telegram_send_fn: Callable[[str], Any] | None = None

    async def _send_telegram(
        self,
        telegram_send_fn: Callable[[str], Any] | None,
        text: str,
    ) -> None:
        send_fn = telegram_send_fn or self.default_telegram_send_fn
        if send_fn is None or not text.strip():
            return
        try:
            res = send_fn(text)
            if inspect.isawaitable(res):
                await res
        except Exception as exc:
            logger.warning("Autonomy Telegram delivery failed: %s", exc)

    # Optional src.core.attention.AttentionPolicy (None = legacy behaviour: inbox + push + Telegram right away).
    attention: Any | None = None

    def set_attention(self, policy: Any | None) -> None:
        self.attention = policy

    def _emit_alert(
        self,
        *,
        event_key: str,
        title: str,
        body: str,
        kind: str,
        link_path: str = "",
        notify_telegram: bool = True,
        pending_tg_messages: list[str] | None = None,
        topic: str = "",
        urgency: int = 3,
    ) -> None:
        if self.attention is not None:
            wants_tg = bool(notify_telegram and pending_tg_messages is not None)
            res = self.attention.notify(
                topic=topic or kind, urgency=urgency, title=title, body=body, kind=kind,
                source_agent="autonomy", link_path=link_path, event_uid=event_key,
                telegram=wants_tg, telegram_text=f"{title}\n\n{body}", caller_delivers_telegram=True,
            )
            # Delivered now: the engine's own pending list sends it. Queued: the policy sends it on release.
            if wants_tg and res.get("telegram_due"):
                pending_tg_messages.append(f"{title}\n\n{body}")  # type: ignore[union-attr]
            return
        self.db.create_notification(
            event_uid=event_key,
            title=title,
            body=body,
            kind=kind,
            source_agent="autonomy",
            link_path=link_path,
        )
        if notify_telegram and pending_tg_messages is not None:
            pending_tg_messages.append(f"{title}\n\n{body}")

    # ------------------------------------------------------------------
    # Workflow 1: Post-Workout Pipeline (Garmin -> Maps -> Weather -> Spotify -> Calendar + Obsidian)
    # ------------------------------------------------------------------

    def sync_new_garmin_workouts(
        self,
        *,
        force: bool = False,
        max_items: int = 3,
        pending_tg_messages: list[str] | None = None,
    ) -> dict[str, Any]:
        """Enrich newly completed Garmin workouts with place, weather/humidity and Spotify soundtrack."""
        cfg = self.db.get_autonomy_config()
        if not self.garmin_service:
            return {"status": "skipped", "reason": "garmin_service_unavailable", "synced": [], "skipped": []}
        if not force and not (cfg["garmin_to_calendar"] or cfg["garmin_to_obsidian"]):
            return {"status": "disabled", "synced": [], "skipped": []}

        acts_res = self.garmin_service.get_garmin_activities(limit=max(1, min(10, int(max_items))), sport_type="")
        if acts_res.get("status") != "ok":
            return {
                "status": str(acts_res.get("status") or "error"),
                "reason": str(acts_res.get("message") or ""),
                "synced": [],
                "skipped": [],
            }

        tz = _safe_tz(self.timezone_name)
        activities = list(acts_res.get("activities") or [])[:max_items]
        synced: list[dict[str, Any]] = []
        skipped: list[str] = []

        for act in activities:
            aid = act.get("id")
            if aid is None:
                continue
            event_key = f"garmin:activity:{aid}"
            if not force and self.db.is_external_event_processed(event_key):
                skipped.append(event_key)
                continue

            enriched = dict(act)
            detail_res = self.garmin_service.get_garmin_activity_detail(activity_id=int(aid))
            if detail_res.get("status") == "ok" and isinstance(detail_res.get("activity"), dict):
                for k, v in detail_res["activity"].items():
                    if v is not None and v != "":
                        enriched[k] = v

            start_raw = str(enriched.get("start_time_local") or enriched.get("start_local") or "")
            start_dt = _parse_local_dt(start_raw, tz) or datetime.now(tz)
            dur_sec = float(enriched.get("duration_sec") or 0.0)
            if dur_sec <= 0 and enriched.get("duration_min"):
                dur_sec = float(enriched["duration_min"]) * 60.0
            end_dt = _parse_local_dt(str(enriched.get("end_time_local") or ""), tz)
            if end_dt is None or end_dt <= start_dt:
                end_dt = start_dt + timedelta(seconds=dur_sec if dur_sec > 0 else 2700)

            lat = enriched.get("start_latitude")
            lon = enriched.get("start_longitude")
            location_label = str(enriched.get("location_name") or "").strip()

            # 1) Reverse-geocode GPS coordinates if present
            place_info: dict[str, Any] = {}
            if lat is not None and lon is not None and self.maps_service is not None:
                try:
                    geo = self.maps_service.reverse_geocode(latitude=float(lat), longitude=float(lon))
                    if geo.get("status") == "ok":
                        place_info = geo
                        location_label = str(geo.get("short_name") or geo.get("display_name") or location_label).strip()
                except Exception as exc:
                    logger.debug("Reverse geocode failed for Garmin %s: %s", aid, exc)

            if lat is not None and lon is not None and (datetime.now(timezone.utc) - start_dt.astimezone(timezone.utc)).total_seconds() < 86400:
                # A recent outdoor workout with GPS is a reliable "where is Javi now".
                update_from_coordinates(float(lat), float(lon), source="garmin")
            if not location_label:
                # Indoor workouts have no GPS: use where Javi is now, never a hard-coded city.
                location_label = current_city(cfg["default_city"])

            # 2) Weather & relative humidity at exact workout time
            weather_info: dict[str, Any] = {}
            if self.weather_service is not None:
                weather_loc = f"{lat},{lon}" if (lat is not None and lon is not None) else location_label
                try:
                    w_res = self.weather_service.get_weather_at_time(
                        location=weather_loc,
                        target_datetime_iso=start_dt.isoformat(),
                    )
                    if w_res.get("status") == "ok":
                        weather_info = w_res
                except Exception as exc:
                    logger.debug("Weather lookup failed for Garmin %s: %s", aid, exc)

            # 3) Spotify recently played tracks & playlists during workout window
            music_info: dict[str, Any] = {"status": "unavailable", "playlists": [], "tracks": []}
            if self.spotify_service is not None:
                after_dt = start_dt - timedelta(minutes=5)
                before_dt = end_dt + timedelta(minutes=5)
                try:
                    sp_res = self.spotify_service.get_recently_played(
                        limit=30,
                        after_iso=after_dt.isoformat(),
                        before_iso=before_dt.isoformat(),
                    )
                    music_info = sp_res
                except Exception as exc:
                    logger.debug("Spotify history lookup failed for Garmin %s: %s", aid, exc)

            # 4) Build formatted summaries
            sport_type = str(enriched.get("sport_type") or "Entreno")
            act_name = str(enriched.get("name") or sport_type)
            icon = _sport_icon(sport_type)
            dist_km = enriched.get("distance_km")
            cal_title = f"{icon} {act_name}"
            if dist_km and float(dist_km) > 0:
                cal_title = f"{icon} {act_name} ({float(dist_km):.2f} km)"

            stats_lines = [
                f"• Deporte: {sport_type}",
                f"• Horario: {start_dt.strftime('%d/%m/%Y %H:%M')} - {end_dt.strftime('%H:%M')}",
                f"• Duración: {_format_duration_human(dur_sec)}",
            ]
            if dist_km is not None and float(dist_km) > 0:
                stats_lines.append(f"• Distancia: {float(dist_km):.2f} km")
            pace_val = enriched.get("avg_pace_min_km")
            if not pace_val and dist_km and float(dist_km) >= 0.3 and dur_sec > 0 and "run" in sport_type.lower():
                pace_sec_km = dur_sec / float(dist_km)
                pm, ps = divmod(int(round(pace_sec_km)), 60)
                pace_val = f"{pm}:{ps:02d}"
            if pace_val:
                stats_lines.append(f"• Ritmo medio: {pace_val} min/km")
            elif enriched.get("avg_speed_kmh"):
                stats_lines.append(f"• Velocidad media: {enriched['avg_speed_kmh']} km/h")
            if enriched.get("avg_hr"):
                hr_txt = f"{enriched['avg_hr']} ppm"
                if enriched.get("max_hr"):
                    hr_txt += f" (máx {enriched['max_hr']} ppm)"
                stats_lines.append(f"• Pulso: {hr_txt}")
            if enriched.get("calories"):
                stats_lines.append(f"• Calorías: {enriched['calories']} kcal")
            if enriched.get("elevation_gain_m"):
                stats_lines.append(f"• Desnivel +: {enriched['elevation_gain_m']} m")
            te_aero = enriched.get("aerobic_te")
            if te_aero is None:
                te_aero = enriched.get("training_effect_aerobic")
            if te_aero is not None:
                stats_lines.append(f"• Training Effect aeróbico: {te_aero}")
            if enriched.get("description"):
                stats_lines.append(f"• Notas Garmin: {str(enriched['description'])[:240]}")

            weather_lines: list[str] = [f"• Ubicación: {location_label}"]
            if lat is not None and lon is not None:
                weather_lines.append(f"• Coordenadas: {float(lat):.4f}, {float(lon):.4f}")
            if weather_info:
                temp_c = weather_info.get("temperature_c")
                feels_c = weather_info.get("apparent_temperature_c")
                hum_pct = weather_info.get("relative_humidity_pct")
                wind_kmh = weather_info.get("wind_kmh")
                cond = weather_info.get("condition")
                temp_str = f"{temp_c} °C" if temp_c is not None else "N/D"
                if feels_c is not None:
                    temp_str += f" (sensación {feels_c} °C)"
                weather_lines.append(f"• Tiempo: {cond or 'N/D'} — {temp_str}")
                if hum_pct is not None:
                    weather_lines.append(f"• Humedad relativa: {hum_pct}%")
                if wind_kmh is not None:
                    weather_lines.append(f"• Viento: {wind_kmh} km/h")

            music_lines: list[str] = []
            sp_status = str(music_info.get("status") or "")
            playlists = list(music_info.get("playlists") or [])
            playlist_names = [
                str(p.get("name") if isinstance(p, dict) else p).strip()
                for p in playlists[:3]
                if str(p.get("name") if isinstance(p, dict) else p).strip()
            ]
            tracks = list(music_info.get("tracks") or [])
            if sp_status == "scope_upgrade_required":
                music_lines.append(
                    "• Spotify pendiente de re-autorizar permiso `user-read-recently-played` en Backend -> OAuth."
                )
            elif sp_status == "ok":
                if playlist_names:
                    music_lines.append(f"• Playlist / contexto: {', '.join(playlist_names)}")
                if tracks:
                    top_tracks: list[str] = []
                    for t in tracks[:6]:
                        raw_artists = t.get("artists")
                        artist_str = (
                            ", ".join(str(a) for a in raw_artists if a)
                            if isinstance(raw_artists, list)
                            else str(raw_artists or "")
                        )
                        track_title = str(t.get("track_name") or t.get("name") or "").strip()
                        label = f"{artist_str} — {track_title}".strip(" —")
                        if label:
                            top_tracks.append(label)
                    if top_tracks:
                        music_lines.append(f"• Canciones ({len(tracks)} en la ventana): " + " | ".join(top_tracks))
                if not playlist_names and not tracks:
                    music_lines.append("• Sin reproducción registrada en Spotify durante la franja del entreno.")
            elif sp_status == "auth_required":
                music_lines.append("• Spotify no autorizado aún para leer historial.")

            sections = ["📊 ESTADÍSTICAS GARMIN", *stats_lines, "", "📍 LUGAR Y CLIMA", *weather_lines]
            if music_lines:
                sections.extend(["", "🎵 BANDA SONORA SPOTIFY", *music_lines])
            description_text = "\n".join(sections)

            calendar_res: dict[str, Any] = {}
            if cfg["garmin_to_calendar"] and self.calendar_service is not None:
                try:
                    calendar_res = self.calendar_service.create_event(
                        title=cal_title,
                        start_iso=start_dt.isoformat(),
                        end_iso=end_dt.isoformat(),
                        description=description_text,
                        location=location_label,
                        calendar_name=cfg["garmin_calendar_name"],
                        allow_overlap=True,
                    )
                except Exception as exc:
                    calendar_res = {"status": "error", "message": str(exc)}

            obsidian_res: dict[str, Any] = {}
            if cfg["garmin_to_obsidian"] and self.vault_service is not None:
                md_body = (
                    f"### {cal_title}\n"
                    f"- **ID Garmin:** `{aid}`\n"
                    f"- **Fecha:** {start_dt.strftime('%Y-%m-%d %H:%M')} - {end_dt.strftime('%H:%M')}\n"
                    + "\n".join(
                        f"- {line.lstrip('• ').strip()}"
                        for line in [*stats_lines[2:], *weather_lines, *music_lines]
                    )
                )
                try:
                    # Automatic log -> agent zone (`_ian/Gimnasio/Entrenos_YYYY-MM.md`), one file per month.
                    with autonomous_writer("trainer"):
                        obsidian_res = self.vault_service.upsert_note(
                            folder="Gimnasio",
                            title=f"Entrenos_{start_dt.strftime('%Y-%m')}",
                            content=md_body,
                            tags=["entreno", "garmin", _slugify_sport(sport_type)],
                            summary=f"Registro automático de entrenos de {start_dt.strftime('%Y-%m')}",
                            mode="append_dated_section",
                        )
                except Exception as exc:
                    obsidian_res = {"status": "error", "message": str(exc)}

            meta = {
                "activity_id": aid,
                "sport_type": sport_type,
                "title": cal_title,
                "start_iso": start_dt.isoformat(),
                "end_iso": end_dt.isoformat(),
                "location": location_label,
                "temperature_c": weather_info.get("temperature_c"),
                "relative_humidity_pct": weather_info.get("relative_humidity_pct"),
                "spotify_status": sp_status,
                "tracks_count": len(tracks),
                "playlists": playlist_names,
                "calendar_status": calendar_res.get("status", "skipped"),
                "obsidian_path": obsidian_res.get("path", ""),
            }
            self.db.mark_external_event_processed(
                event_key=event_key,
                source="garmin",
                summary=cal_title,
                metadata=meta,
            )

            short_parts = [_format_duration_human(dur_sec)]
            if dist_km and float(dist_km) > 0:
                short_parts.append(f"{float(dist_km):.2f} km")
            if weather_info.get("temperature_c") is not None:
                hum_frag = (
                    f" · {weather_info['relative_humidity_pct']}% hum."
                    if weather_info.get("relative_humidity_pct") is not None
                    else ""
                )
                short_parts.append(f"{weather_info['temperature_c']}°C{hum_frag}")
            if tracks:
                short_parts.append(f"{len(tracks)} canciones")
            elif playlist_names:
                short_parts.append(playlist_names[0])

            self._emit_alert(
                event_key=f"auto:{event_key}",
                title=f"✅ Entreno registrado: {cal_title}",
                body=f"{location_label} — " + " · ".join(short_parts),
                kind="autonomy_workout",
                link_path=str(obsidian_res.get("path") or ""),
                notify_telegram=bool(cfg["garmin_notify"]),
                pending_tg_messages=pending_tg_messages,
                topic="entrenos",
                urgency=3,
            )
            synced.append(meta)

        return {"status": "ok", "synced_count": len(synced), "synced": synced, "skipped": skipped}

    # ------------------------------------------------------------------
    # Workflow 3: Outdoor Workout Weather Conflict Alerts
    # ------------------------------------------------------------------

    def check_outdoor_workout_weather_conflicts(
        self,
        *,
        force: bool = False,
        pending_tg_messages: list[str] | None = None,
    ) -> dict[str, Any]:
        """Warn once per scheduled outdoor event within 18h if forecast turns unfavorable."""
        cfg = self.db.get_autonomy_config()
        if not force and not cfg["outdoor_weather_alerts"]:
            return {"status": "disabled", "alerts": []}
        if not self.calendar_service or not self.weather_service:
            return {"status": "skipped", "alerts": []}

        tz = _safe_tz(self.timezone_name)
        now_local = datetime.now(tz)
        end_window = now_local + timedelta(hours=18)
        cal = self.calendar_service.list_events(
            start_iso=now_local.isoformat(),
            end_iso=end_window.isoformat(),
            max_results=15,
        )
        events = list(cal.get("events") or [])
        alerts: list[dict[str, Any]] = []

        for ev in events:
            ev_id = str(ev.get("id") or "")
            title = str(ev.get("title") or "")
            desc = str(ev.get("description") or "")
            loc = str(ev.get("location") or "").strip() or current_city(cfg["default_city"])
            if "ESTADÍSTICAS GARMIN" in desc:
                continue  # Already completed workout log
            if not _OUTDOOR_SPORT_RE.search(f"{title} {desc}"):
                continue

            st = _parse_local_dt(str(ev.get("start") or ""), tz)
            if st is None or st <= now_local:
                continue

            ev_date = st.strftime("%Y-%m-%d")
            alert_key = f"weather_alert:{ev_id}:{ev_date}"
            if not force and self.db.is_external_event_processed(alert_key):
                continue

            cond = self.weather_service.check_outdoor_conditions(
                location=loc,
                date_iso=ev_date,
                time_hour=st.hour,
                activity_type="running",
            )
            if cond.get("status") != "ok":
                continue

            suitability = str(cond.get("suitability") or "")
            pprob = float(cond.get("precipitation_prob_pct") or 0)
            if suitability != "desfavorable" and pprob < 65:
                continue

            msg_body = (
                f"Para «{title}» ({st.strftime('%d/%m %H:%M')} en {loc}): "
                f"{cond.get('condition', 'tiempo adverso')}, {cond.get('temperature_c', '?')}°C, "
                f"prob. lluvia {int(pprob)}%, viento {cond.get('wind_kmh', '?')} km/h. "
                "Valora pasarlo a cinta/interior o adelantar la hora."
            )
            self.db.mark_external_event_processed(
                event_key=alert_key,
                source="weather_alert",
                summary=f"Aviso clima: {title}",
                metadata={"event_id": ev_id, "suitability": suitability, "precip_prob_pct": pprob},
            )
            self._emit_alert(
                event_key=f"auto:{alert_key}",
                title=f"🌧️ Alerta clima para tu entreno: {title}",
                body=msg_body,
                kind="autonomy_weather",
                notify_telegram=True,
                pending_tg_messages=pending_tg_messages,
                topic="clima",
                urgency=2 if suitability == "desfavorable" else 3,
            )
            alerts.append({"event_id": ev_id, "title": title, "suitability": suitability})

        return {"status": "ok", "alerts_count": len(alerts), "alerts": alerts}

    # ------------------------------------------------------------------
    # Workflow 4: High-Signal Unread Gmail Triage (Read-only notifications)
    # ------------------------------------------------------------------

    def triage_important_emails(
        self,
        *,
        force: bool = False,
        pending_tg_messages: list[str] | None = None,
    ) -> dict[str, Any]:
        """Notify once per high-signal unread recent email without mutating Gmail state.

        Cheap rules decide (see `src/core/email_triage.py`); senders muted from a notification are
        skipped; ambiguous mails go to an optional LLM tiebreaker, or are dropped without one.
        """
        cfg = self.db.get_autonomy_config()
        if not force and not cfg["gmail_triage_alerts"]:
            return {"status": "disabled", "notified": []}
        if not self.gmail_service:
            return {"status": "skipped", "notified": []}

        em = self.gmail_service.search_emails(query=_TRIAGE_GMAIL_QUERY, max_results=15, unread_only=True)
        if em.get("status") != "ok":
            return {"status": str(em.get("status") or "error"), "notified": []}

        notified: list[dict[str, Any]] = []
        skipped: dict[str, str] = {}
        llm_calls = 0
        for msg in list(em.get("messages") or []):
            mid = str(msg.get("id") or "").strip()
            subject = str(msg.get("subject") or "")
            sender = str(msg.get("from") or "")
            snippet = str(msg.get("snippet") or "")
            if not mid:
                continue
            event_key = f"gmail:important:{mid}"
            if not force and self.db.is_external_event_processed(event_key):
                continue

            verdict = classify_email(
                msg,
                is_muted=self.muted_senders.is_muted,
                travel_workflow_enabled=bool(cfg["travel_from_email"]),
            )
            decision, reason = verdict.decision, verdict.reason
            if decision == "ambiguous":
                llm_key = f"gmail:triage_llm:{mid}"
                cached = self.db.get_external_event(llm_key)
                if cached:
                    decision = "important" if cached.get("metadata", {}).get("important") else "skip"
                    reason = "llm_tiebreaker_cached"
                elif self.llm_fn is not None and llm_calls < _MAX_TRIAGE_LLM_CALLS:
                    llm_calls += 1
                    important = self._llm_is_important(msg)
                    if important is None:
                        continue  # transient LLM failure: retry on the next tick
                    self.db.mark_external_event_processed(
                        event_key=llm_key,
                        source="gmail_triage_llm",
                        summary=subject[:100],
                        metadata={"message_id": mid, "from": sender, "important": important},
                    )
                    decision = "important" if important else "skip"
                    reason = "llm_tiebreaker"
                else:
                    decision = "skip"
            if decision != "important":
                skipped[mid] = reason
                continue

            self.db.mark_external_event_processed(
                event_key=event_key,
                source="gmail_triage",
                summary=subject[:100] or "Correo importante",
                metadata={"message_id": mid, "from": sender, "reason": reason},
            )
            self._emit_alert(
                event_key=f"auto:{event_key}",
                title=f"📩 Correo importante: {subject[:80] or '(Sin asunto)'}",
                body=f"De: {sender}\n{snippet[:220]}",
                kind="autonomy_gmail",
                notify_telegram=True,
                pending_tg_messages=pending_tg_messages,
                topic="correo",
                urgency=2,
            )
            notified.append({"id": mid, "subject": subject, "from": sender, "reason": reason})

        return {"status": "ok", "notified_count": len(notified), "notified": notified, "skipped": skipped}

    def _llm_is_important(self, msg: dict[str, Any]) -> bool | None:
        assert self.llm_fn is not None
        text = (
            f"De: {msg.get('from', '')}\nAsunto: {msg.get('subject', '')}\n"
            f"Etiquetas Gmail: {', '.join(msg.get('labels') or [])}\n\n{str(msg.get('snippet') or '')[:400]}"
        )
        try:
            raw = self.llm_fn(_TRIAGE_LLM_SYSTEM, text, 40) or ""
        except Exception as exc:  # noqa: BLE001 - the tiebreaker is optional
            logger.info("Gmail triage LLM tiebreaker failed: %s", exc)
            return None
        start, end = raw.find("{"), raw.rfind("}")
        if start == -1 or end <= start:
            return False
        try:
            return bool(json.loads(raw[start : end + 1]).get("important"))
        except (json.JSONDecodeError, AttributeError):
            return False

    # ------------------------------------------------------------------
    # Workflow 5: Travel bookings from email -> Calendar + reminders
    # ------------------------------------------------------------------

    def sync_travel_from_email(
        self,
        *,
        force: bool = False,
        pending_tg_messages: list[str] | None = None,
    ) -> dict[str, Any]:
        """Put flights, trains, buses and hotels booked by email in the calendar, once per segment.

        Dedup layers: the email id, the segment (number + local date, or booking ref + route), and
        events already in the calendar for that window (same flight/train number or ~same title).
        `force` only bypasses the config flag: calendar writes must stay idempotent.
        """
        cfg = self.db.get_autonomy_config()
        if not force and not cfg["travel_from_email"]:
            return {"status": "disabled", "added": []}
        if not self.gmail_service or not self.calendar_service:
            return {"status": "skipped", "added": []}

        em = self.gmail_service.search_emails(query=TRAVEL_GMAIL_QUERY, max_results=20, unread_only=False)
        if em.get("status") != "ok":
            return {"status": str(em.get("status") or "error"), "added": []}

        now = datetime.now(_safe_tz(self.timezone_name))
        added: list[dict[str, Any]] = []
        existing: list[dict[str, Any]] = []
        llm_calls = 0
        for msg in list(em.get("messages") or []):
            mid = str(msg.get("id") or "").strip()
            if not mid or not is_travel_booking_candidate(msg):
                continue
            email_key = f"travel:email:{mid}"
            if self.db.is_external_event_processed(email_key):
                continue
            if self.llm_fn is not None:
                if llm_calls >= _MAX_TRAVEL_LLM_CALLS:
                    break  # the rest waits for the next tick
                llm_calls += 1

            full = self.gmail_service.read_email(message_id=mid)
            if full.get("status") != "ok" or not isinstance(full.get("message"), dict):
                continue
            message = full["message"]
            segments = self._extract_travel_segments(message, now=now)
            if segments is None:
                continue  # transient LLM failure: retry on the next tick

            seg_keys: list[str] = []
            failed = False
            for seg in segments:
                outcome = self._register_travel_segment(
                    seg, message=message, now=now, pending_tg_messages=pending_tg_messages
                )
                if outcome["status"] == "error":
                    failed = True
                    continue
                seg_keys.append(outcome["key"])
                if outcome["status"] == "created":
                    added.append(outcome)
                elif outcome["status"] == "already_in_calendar":
                    existing.append(outcome)
            if not failed:
                self.db.mark_external_event_processed(
                    event_key=email_key,
                    source="travel_email",
                    summary=str(message.get("subject") or "")[:100],
                    metadata={"message_id": mid, "from": str(message.get("from") or ""), "segments": seg_keys},
                )

        return {
            "status": "ok",
            "added_count": len(added),
            "added": added,
            "already_in_calendar": existing,
            "llm_calls": llm_calls,
        }

    def _extract_travel_segments(self, message: dict[str, Any], *, now: datetime) -> list[TravelSegment] | None:
        """LLM JSON extraction; without an LLM, a rule-based parser for simple flight confirmations."""
        tz = _safe_tz(self.timezone_name)
        if self.llm_fn is None:
            return fallback_extract_flight(message, today=now.date(), fallback_tz=tz)
        prompt = build_extraction_prompt(message, today=now.date(), user_tz_name=str(self.timezone_name))
        try:
            raw = self.llm_fn(EXTRACTION_SYSTEM, prompt, 900) or ""
        except Exception as exc:  # noqa: BLE001 - retried on the next tick
            logger.info("Travel extraction LLM call failed: %s", exc)
            return None
        return parse_extraction(raw, fallback_tz=tz)

    def _register_travel_segment(
        self,
        seg: TravelSegment,
        *,
        message: dict[str, Any],
        now: datetime,
        pending_tg_messages: list[str] | None,
    ) -> dict[str, Any]:
        assert self.calendar_service is not None
        seg_key = seg.dedup_key()
        title = seg.title()
        if self.db.is_external_event_processed(seg_key):
            return {"status": "duplicate_segment", "key": seg_key, "title": title}

        start_iso, end_iso = seg.start_end()
        tz = _safe_tz(self.timezone_name)
        start_dt = _parse_local_dt(start_iso, tz)
        end_dt = _parse_local_dt(end_iso, tz)
        if start_dt is None or end_dt is None:
            return {"status": "error", "key": seg_key, "reason": "invalid_dates"}
        if end_dt <= now:
            self.db.mark_external_event_processed(
                event_key=seg_key, source="travel_segment", summary=title, metadata={"skipped": "past"}
            )
            return {"status": "past", "key": seg_key, "title": title}

        try:
            window = self.calendar_service.list_events(
                start_iso=(start_dt - timedelta(hours=12)).isoformat(),
                end_iso=(end_dt + timedelta(hours=12)).isoformat(),
                max_results=50,
            )
            duplicate = find_duplicate_event(seg, list(window.get("events") or []))
        except Exception as exc:  # noqa: BLE001 - never risk a duplicate: retry later
            logger.warning("Travel dedup calendar lookup failed: %s", exc)
            return {"status": "error", "key": seg_key, "reason": "calendar_unavailable"}

        if duplicate is not None:
            event_id = str(duplicate.get("id") or "")
            event_title = str(duplicate.get("title") or title)
            created = False
        else:
            try:
                res = self.calendar_service.create_event(
                    title=title,
                    start_iso=start_iso,
                    end_iso=end_iso,
                    description=seg.description(str(message.get("subject") or "")),
                    location=seg.location(),
                    calendar_name="",
                    allow_overlap=True,
                )
            except Exception as exc:  # noqa: BLE001
                res = {"status": "error", "message": str(exc)}
            if res.get("status") != "created":
                logger.warning("Travel event creation failed for %s: %s", seg_key, res.get("message"))
                return {"status": "error", "key": seg_key, "reason": "calendar_create_failed"}
            event_id = str((res.get("event") or {}).get("id") or "")
            event_title = title
            created = True

        reminders = self._create_travel_reminders(seg, seg_key=seg_key, now=now)
        self.db.mark_external_event_processed(
            event_key=seg_key,
            source="travel_segment",
            summary=event_title,
            metadata={
                "type": seg.type,
                "number": seg.number,
                "booking_ref": seg.booking_ref,
                "start_iso": start_iso,
                "end_iso": end_iso,
                "calendar_event_id": event_id,
                "created": created,
                "message_id": str(message.get("id") or ""),
                "reminder_ids": [r["id"] for r in reminders],
            },
        )

        reminder_line = ""
        if reminders:
            reminder_line = "\nTe aviso: " + " · ".join(
                f"{r['label']} {r['due'].astimezone(tz).strftime('%d/%m %H:%M')}" for r in reminders
            )
        if created:
            self._emit_alert(
                event_key=f"auto:{seg_key}",
                title=f"{seg.emoji} {seg.noun} añadido al calendario",
                body=self._travel_summary(seg) + reminder_line,
                kind="autonomy_travel",
                notify_telegram=True,
                pending_tg_messages=pending_tg_messages,
                topic="viajes",
                urgency=2,
            )
        elif reminders:
            # Javi already had it (e.g. typed by hand): only tell him about the new reminders.
            self._emit_alert(
                event_key=f"auto:{seg_key}",
                title=f"⏰ Recordatorios para tu {seg.noun.lower()} {seg.number_key}".rstrip(),
                body=f"Ya lo tenías en el calendario («{event_title}»).{reminder_line}",
                kind="autonomy_travel",
                notify_telegram=True,
                pending_tg_messages=pending_tg_messages,
                topic="viajes",
                urgency=2,
            )
        return {
            "status": "created" if created else "already_in_calendar",
            "key": seg_key,
            "title": event_title,
            "calendar_event_id": event_id,
            "start_iso": start_iso,
            "reminders": [{"id": r["id"], "title": r["title"], "due_at": r["due"].isoformat()} for r in reminders],
        }

    @staticmethod
    def _travel_summary(seg: TravelSegment) -> str:
        if seg.type == "hotel":
            parts = [seg.name or seg.address]
            if seg.check_in:
                out = f" → {seg.check_out.strftime('%d/%m')}" if seg.check_out else ""
                parts.append(f"{seg.check_in.strftime('%d/%m')}{out}")
        else:
            route = " → ".join(p for p in (seg.origin, seg.destination) if p)
            parts = [route, seg.number_key if seg.type == "flight" else seg.number]
            if seg.departure:
                when = f"{_WEEKDAYS_SHORT_ES[seg.departure.weekday()]} {seg.departure.strftime('%d/%m %H:%M')}"
                if seg.arrival:
                    when += f" → {seg.arrival.strftime('%H:%M')}"
                parts.append(when)
        if seg.booking_ref:
            parts.append(f"Reserva {seg.booking_ref}")
        return " · ".join(p for p in parts if p)

    def _create_travel_reminders(self, seg: TravelSegment, *, seg_key: str, now: datetime) -> list[dict[str, Any]]:
        """Leave-for-the-airport/station and online check-in reminders (past ones are skipped)."""
        if not seg.is_transport or seg.departure is None:
            return []
        number = seg.number_key if seg.type == "flight" else seg.number
        route = " → ".join(p for p in (seg.origin, seg.destination) if p)
        what = " ".join(p for p in (number, route) if p)
        planned: list[tuple[str, str, datetime, str]] = []
        if seg.type == "flight":
            planned.append(
                ("leave", "salir al aeropuerto", seg.departure - timedelta(hours=2, minutes=30),
                 f"Sal hacia el aeropuerto ({what})")
            )
        else:
            place = "la estación" if seg.type == "train" else "la estación de autobuses"
            planned.append(
                ("leave", "salir hacia la estación", seg.departure - timedelta(minutes=45), f"Sal hacia {place} ({what})")
            )
        checkin_at = seg.checkin_opens or (seg.departure - timedelta(hours=24) if seg.type == "flight" else None)
        if checkin_at is not None and checkin_at < seg.departure:
            planned.append(("checkin", "check-in", checkin_at, f"Haz el check-in online ({what})"))

        tz = _safe_tz(self.timezone_name)
        notes = " · ".join(
            p
            for p in (
                f"Salida {seg.departure.strftime('%d/%m %H:%M')} (hora local)",
                f"Terminal {seg.terminal}" if seg.terminal else "",
                f"Reserva {seg.booking_ref}" if seg.booking_ref else "",
            )
            if p
        )
        created: list[dict[str, Any]] = []
        for kind, short_label, due, title in planned:
            if due <= now:
                continue
            rem_key = f"travel:reminder:{seg_key}:{kind}"
            if self.db.is_external_event_processed(rem_key):
                continue
            rem = self.db.create_reminder(
                title=title,
                notes=notes,
                due_at=due.astimezone(tz).isoformat(),
                notify_before_minutes=0,
            )
            self.db.mark_external_event_processed(
                event_key=rem_key, source="travel_reminder", summary=title, metadata={"reminder_id": rem["id"]}
            )
            created.append({"id": rem["id"], "title": title, "due": due, "label": short_label})
        return created

    # ------------------------------------------------------------------
    # Unified Scheduler Tick & Manual / Webhook Trigger Entrypoints
    # ------------------------------------------------------------------

    def _due(self, name: str, interval_seconds: float, now_mono: float) -> bool:
        prev = self._last_run_monotonic.get(name)
        if prev is None or (now_mono - prev) >= interval_seconds:
            self._last_run_monotonic[name] = now_mono
            return True
        return False

    async def trigger(
        self,
        trigger_name: str,
        *,
        force: bool = True,
        telegram_send_fn: Callable[[str], Any] | None = None,
    ) -> dict[str, Any]:
        """Run one specific workflow or `'all'` cleanly under the engine lock."""
        clean = (trigger_name or "all").strip().lower()
        pending_tg: list[str] = []
        async with self._run_lock:
            results: dict[str, Any] = {}
            if clean in {"garmin", "garmin_sync", "workout", "all"}:
                results["garmin_sync"] = await asyncio.to_thread(
                    self.sync_new_garmin_workouts, force=force, pending_tg_messages=pending_tg
                )
            if clean in {"weather", "weather_check", "outdoor", "all"}:
                results["weather_check"] = await asyncio.to_thread(
                    self.check_outdoor_workout_weather_conflicts, force=force, pending_tg_messages=pending_tg
                )
            if clean in {"gmail", "gmail_triage", "email", "all"}:
                results["gmail_triage"] = await asyncio.to_thread(
                    self.triage_important_emails, force=force, pending_tg_messages=pending_tg
                )
            if clean in {"travel", "travel_email", "viajes", "trips", "all"}:
                results["travel_email"] = await asyncio.to_thread(
                    self.sync_travel_from_email, force=force, pending_tg_messages=pending_tg
                )
            if clean in {"sleep_cycle", "night", "nightly"} and self.gardener_service is not None:
                results["sleep_cycle"] = await asyncio.to_thread(
                    self.gardener_service.run_sleep_cycle, force=force
                )
            if clean in {"gardening", "vault_gardening", "vault"} and self.gardener_service is not None:
                results["vault_gardening"] = await asyncio.to_thread(
                    self.gardener_service.run_vault_gardening, force=force
                )

        for msg in pending_tg:
            await self._send_telegram(telegram_send_fn, msg)
        return {"status": "ok", "trigger": clean, "results": results, "telegram_sent": len(pending_tg)}

    async def run_tick(
        self,
        *,
        telegram_send_fn: Callable[[str], Any] | None = None,
        now_monotonic: float | None = None,
    ) -> dict[str, Any]:
        """Execute scheduled zero-LLM checks inside the main background loop."""
        cfg = self.db.get_autonomy_config()
        if not cfg["enabled"]:
            return {"status": "disabled"}

        mono = now_monotonic if now_monotonic is not None else asyncio.get_running_loop().time()
        pending_tg: list[str] = []
        executed: dict[str, Any] = {}

        async with self._run_lock:
            garmin_interval = max(300.0, float(cfg["garmin_poll_minutes"]) * 60.0)
            if self.scheduled_externally:
                cfg = {**cfg, "garmin_to_calendar": False, "garmin_to_obsidian": False, "outdoor_weather_alerts": False,
                       "gmail_triage_alerts": False, "travel_from_email": False,
                       "sleep_cycle_enabled": False, "vault_gardening_enabled": False}
            if cfg["garmin_to_calendar"] or cfg["garmin_to_obsidian"]:
                if self._due("garmin", garmin_interval, mono):
                    executed["garmin_sync"] = await asyncio.to_thread(
                        self.sync_new_garmin_workouts, force=False, pending_tg_messages=pending_tg
                    )

            if cfg["outdoor_weather_alerts"]:
                if self._due("weather", 3600.0, mono):
                    executed["weather_check"] = await asyncio.to_thread(
                        self.check_outdoor_workout_weather_conflicts, force=False, pending_tg_messages=pending_tg
                    )

            if cfg["gmail_triage_alerts"]:
                if self._due("gmail", 900.0, mono):
                    executed["gmail_triage"] = await asyncio.to_thread(
                        self.triage_important_emails, force=False, pending_tg_messages=pending_tg
                    )

            if cfg["travel_from_email"]:
                if self._due("travel", 900.0, mono):
                    executed["travel_email"] = await asyncio.to_thread(
                        self.sync_travel_from_email, force=False, pending_tg_messages=pending_tg
                    )

            if self.context_snapshot is not None:
                if self._due("context_snapshot", 720.0, mono):
                    snap = await asyncio.to_thread(self.context_snapshot.refresh, force=True)
                    executed["context_snapshot"] = {"status": "ok", "updated_at": snap.get("updated_at", "")}

            if self.gardener_service is not None:
                tz = _safe_tz(self.timezone_name)
                now_local = datetime.now(tz)
                if cfg.get("sleep_cycle_enabled", True) and self._due("sleep_cycle", 300.0, mono):
                    target_h = int(cfg.get("sleep_cycle_hour", self.sleep_cycle_hour))
                    target_m = int(cfg.get("sleep_cycle_minute", self.sleep_cycle_minute))
                    if (now_local.hour, now_local.minute) >= (target_h, target_m):
                        executed["sleep_cycle"] = await asyncio.to_thread(
                            self.gardener_service.run_sleep_cycle, force=False
                        )
                if cfg.get("vault_gardening_enabled", True) and self._due("vault_gardening", 1800.0, mono):
                    target_wd = int(cfg.get("vault_gardening_weekday", self.vault_gardening_weekday))
                    if now_local.weekday() == target_wd:
                        executed["vault_gardening"] = await asyncio.to_thread(
                            self.gardener_service.run_vault_gardening, force=False
                        )

        for msg in pending_tg:
            await self._send_telegram(telegram_send_fn, msg)
        return {"status": "ok", "executed": executed, "telegram_sent": len(pending_tg)}
