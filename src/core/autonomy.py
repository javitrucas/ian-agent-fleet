"""Deterministic zero-LLM-token proactive autonomy engine and cross-agent workflows."""

from __future__ import annotations

import asyncio
import inspect
import logging
import re
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Callable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from src.core.database import Database
from src.core.vault_provenance import autonomous_writer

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
_IMPORTANT_EMAIL_RE = re.compile(
    r"\b(vuelo|flight|boarding|billete|renfe|ave|iryo|ouigo|reserva|booking|hotel|factura|invoice|recibo|banco|transferencia|cita|urgente|entrevista|contrato|hacienda|env[ií]o|paquete|vinted|dhl|correos)\b",
    re.IGNORECASE,
)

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
        self.sleep_cycle_hour = max(0, min(23, int(sleep_cycle_hour)))
        self.sleep_cycle_minute = max(0, min(59, int(sleep_cycle_minute)))
        self.vault_gardening_weekday = max(0, min(6, int(vault_gardening_weekday)))
        self.timezone_name = timezone_name or "Europe/Madrid"
        self._last_run_monotonic: dict[str, float] = {}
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
    ) -> None:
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

            if not location_label:
                location_label = cfg["default_city"]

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
            )
            synced.append(meta)

        return {"status": "ok", "synced_count": len(synced), "synced": synced, "skipped": skipped}

    # ------------------------------------------------------------------
    # Workflow 2: Morning Briefing (Calendar + Weather + Garmin Readiness + Emails)
    # ------------------------------------------------------------------

    def run_morning_briefing(
        self,
        *,
        force: bool = False,
        pending_tg_messages: list[str] | None = None,
    ) -> dict[str, Any]:
        """Generate and send daily 08:30 briefing once per local day using zero LLM tokens."""
        cfg = self.db.get_autonomy_config()
        if not force and not cfg["morning_briefing"]:
            return {"status": "disabled"}

        tz = _safe_tz(self.timezone_name)
        now_local = datetime.now(tz)
        date_str = now_local.strftime("%Y-%m-%d")
        event_key = f"briefing:{date_str}"

        if not force:
            target_dt = now_local.replace(
                hour=int(cfg["morning_briefing_hour"]),
                minute=int(cfg["morning_briefing_minute"]),
                second=0,
                microsecond=0,
            )
            if now_local < target_dt:
                return {"status": "waiting_schedule", "scheduled_for": target_dt.isoformat()}
            if self.db.is_external_event_processed(event_key):
                return {"status": "already_sent", "date": date_str}

        lines: list[str] = []

        # 1) Weather for default city
        if self.weather_service is not None:
            try:
                w = self.weather_service.get_weather_forecast(location=cfg["default_city"], days=1, target_date=date_str)
                if w.get("status") == "ok":
                    today_row = (w.get("daily") or [{}])[0]
                    cur = w.get("current") or {}
                    lines.append(
                        f"🌤️ {cfg['default_city']}: {today_row.get('condition') or cur.get('condition') or 'N/D'} "
                        f"({today_row.get('temp_min_c', '?')}°–{today_row.get('temp_max_c', '?')}°C, "
                        f"lluvia {today_row.get('precip_prob_max_pct', 0)}%)"
                    )
            except Exception as exc:
                logger.debug("Morning briefing weather failed: %s", exc)

        # 2) Garmin readiness
        if self.garmin_service is not None:
            try:
                g = self.garmin_service.get_garmin_health_stats(target_date=date_str)
                if g.get("status") == "ok":
                    h = g.get("stats") or g.get("health") or {}
                    bb = h.get("body_battery_most_recent") or h.get("body_battery_highest")
                    sleep_h = h.get("sleep_hours")
                    rhr = h.get("resting_hr")
                    hrv = h.get("hrv_last_night_avg") or h.get("hrv_last_night")
                    parts = []
                    if sleep_h is not None:
                        parts.append(f"sueño {sleep_h}h")
                    if bb is not None:
                        parts.append(f"Body Battery {bb}")
                    if rhr is not None:
                        parts.append(f"FC reposo {rhr} ppm")
                    if hrv is not None:
                        parts.append(f"VFC {hrv} ms")
                    if parts:
                        lines.append("⌚ Garmin hoy: " + " · ".join(parts))
            except Exception as exc:
                logger.debug("Morning briefing Garmin failed: %s", exc)

        # 3) Today's Calendar agenda
        if self.calendar_service is not None:
            try:
                day_start = now_local.replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
                day_end = now_local.replace(hour=23, minute=59, second=59, microsecond=0).isoformat()
                cal = self.calendar_service.list_events(start_iso=day_start, end_iso=day_end, max_results=10)
                events = list(cal.get("events") or [])
                if events:
                    ev_txts = []
                    for ev in events[:5]:
                        st = _parse_local_dt(str(ev.get("start") or ""), tz)
                        hhmm = st.strftime("%H:%M") if st else "--:--"
                        ev_txts.append(f"• {hhmm} — {ev.get('title', 'Sin título')}")
                    lines.append("📅 Agenda de hoy:\n" + "\n".join(ev_txts))
                else:
                    lines.append("📅 Agenda despejada hoy.")
            except Exception as exc:
                logger.debug("Morning briefing calendar failed: %s", exc)

        # 4) Unread emails summary
        if self.gmail_service is not None:
            try:
                em = self.gmail_service.search_emails(query="newer_than:1d", max_results=5, unread_only=True)
                if em.get("status") == "ok":
                    msgs = list(em.get("messages") or [])
                    if msgs:
                        lines.append(f"📬 {len(msgs)} correo(s) sin leer recientes (último: «{msgs[0].get('subject', '')}»).")
            except Exception as exc:
                logger.debug("Morning briefing Gmail failed: %s", exc)

        body = "\n\n".join(lines) if lines else "Buenos días. Todos los sistemas de tu flota están listos."
        title = f"☀️ Briefing matinal ({now_local.strftime('%d/%m')})"

        self.db.mark_external_event_processed(
            event_key=event_key,
            source="briefing",
            summary=title,
            metadata={"date": date_str, "sections": len(lines)},
        )
        self._emit_alert(
            event_key=f"auto:{event_key}",
            title=title,
            body=body,
            kind="autonomy_briefing",
            notify_telegram=True,
            pending_tg_messages=pending_tg_messages,
        )
        return {"status": "ok", "date": date_str, "title": title, "body": body}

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
            loc = str(ev.get("location") or "").strip() or cfg["default_city"]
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
        """Notify once per high-signal unread recent email without mutating Gmail state."""
        cfg = self.db.get_autonomy_config()
        if not force and not cfg["gmail_triage_alerts"]:
            return {"status": "disabled", "notified": []}
        if not self.gmail_service:
            return {"status": "skipped", "notified": []}

        em = self.gmail_service.search_emails(query="newer_than:2d", max_results=10, unread_only=True)
        if em.get("status") != "ok":
            return {"status": str(em.get("status") or "error"), "notified": []}

        notified: list[dict[str, Any]] = []
        for msg in list(em.get("messages") or []):
            mid = str(msg.get("id") or "").strip()
            subject = str(msg.get("subject") or "")
            sender = str(msg.get("from") or "")
            snippet = str(msg.get("snippet") or "")
            if not mid:
                continue
            if not _IMPORTANT_EMAIL_RE.search(f"{subject} {sender} {snippet}"):
                continue

            event_key = f"gmail:important:{mid}"
            if not force and self.db.is_external_event_processed(event_key):
                continue

            self.db.mark_external_event_processed(
                event_key=event_key,
                source="gmail_triage",
                summary=subject[:100] or "Correo importante",
                metadata={"message_id": mid, "from": sender},
            )
            self._emit_alert(
                event_key=f"auto:{event_key}",
                title=f"📩 Correo importante: {subject[:80] or '(Sin asunto)'}",
                body=f"De: {sender}\n{snippet[:220]}",
                kind="autonomy_gmail",
                notify_telegram=True,
                pending_tg_messages=pending_tg_messages,
            )
            notified.append({"id": mid, "subject": subject, "from": sender})

        return {"status": "ok", "notified_count": len(notified), "notified": notified}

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
            if clean in {"briefing", "morning_briefing", "all"}:
                results["morning_briefing"] = await asyncio.to_thread(
                    self.run_morning_briefing, force=force, pending_tg_messages=pending_tg
                )
            if clean in {"weather", "weather_check", "outdoor", "all"}:
                results["weather_check"] = await asyncio.to_thread(
                    self.check_outdoor_workout_weather_conflicts, force=force, pending_tg_messages=pending_tg
                )
            if clean in {"gmail", "gmail_triage", "email", "all"}:
                results["gmail_triage"] = await asyncio.to_thread(
                    self.triage_important_emails, force=force, pending_tg_messages=pending_tg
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
            if cfg["garmin_to_calendar"] or cfg["garmin_to_obsidian"]:
                if self._due("garmin", garmin_interval, mono):
                    executed["garmin_sync"] = await asyncio.to_thread(
                        self.sync_new_garmin_workouts, force=False, pending_tg_messages=pending_tg
                    )

            if cfg["morning_briefing"]:
                if self._due("briefing", 180.0, mono):
                    executed["morning_briefing"] = await asyncio.to_thread(
                        self.run_morning_briefing, force=False, pending_tg_messages=pending_tg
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
