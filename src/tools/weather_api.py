"""Free weather forecasting service via Open-Meteo (no API key) with TTL cache and mock mode."""

from __future__ import annotations

import re
import urllib.parse
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from src.core.interfaces import ToolSpec
from src.tools._http_cache import TTLCache, fetch_json

OPEN_METEO_GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
OPEN_METEO_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

_LAT_LON_RE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_WMO_DESCRIPTIONS_ES: dict[int, str] = {
    0: "Despejado",
    1: "Mayormente despejado",
    2: "Parcialmente nublado",
    3: "Nublado",
    45: "Niebla",
    48: "Niebla con cencellada",
    51: "Llovizna ligera",
    53: "Llovizna moderada",
    55: "Llovizna intensa",
    56: "Llovizna helada ligera",
    57: "Llovizna helada intensa",
    61: "Lluvia ligera",
    63: "Lluvia moderada",
    65: "Lluvia fuerte",
    66: "Lluvia helada ligera",
    67: "Lluvia helada fuerte",
    71: "Nieve ligera",
    73: "Nieve moderada",
    75: "Nieve intensa",
    77: "Granizo menudo",
    80: "Chubascos ligeros",
    81: "Chubascos moderados",
    82: "Chubascos fuertes",
    85: "Chubascos de nieve ligeros",
    86: "Chubascos de nieve fuertes",
    95: "Tormenta",
    96: "Tormenta con granizo ligero",
    99: "Tormenta con granizo fuerte",
}

_RAINY_CODES = {51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 71, 73, 75, 77, 80, 81, 82, 85, 86, 95, 96, 99}
_STORM_CODES = {65, 67, 82, 95, 96, 99}


def describe_wmo_code(code: int | float | None) -> str:
    """Translate WMO weather code to concise Spanish description."""
    if code is None:
        return "Desconocido"
    return _WMO_DESCRIPTIONS_ES.get(int(code), f"Tiempo variable (código {int(code)})")


def _safe_tz(tz_name: str) -> ZoneInfo:
    try:
        return ZoneInfo(tz_name or "Europe/Madrid")
    except ZoneInfoNotFoundError:
        return ZoneInfo("Europe/Madrid")


class WeatherService:
    """Open-Meteo client with 15-minute forecast TTL cache and deterministic mock mode."""

    def __init__(
        self,
        *,
        use_mock: bool = False,
        default_timezone: str = "Europe/Madrid",
        forecast_ttl_sec: float = 900.0,
        geocode_ttl_sec: float = 21600.0,
        timeout_sec: float = 10.0,
    ) -> None:
        self.use_mock = bool(use_mock)
        self.default_timezone = (default_timezone or "Europe/Madrid").strip()
        self.forecast_ttl_sec = float(forecast_ttl_sec)
        self.geocode_ttl_sec = float(geocode_ttl_sec)
        self.timeout_sec = float(timeout_sec)
        self._cache = TTLCache(max_entries=256)

    def _geocode_city(self, location: str) -> dict[str, Any]:
        clean = (location or "").strip()
        if not clean:
            raise ValueError("Debes indicar una ubicación o ciudad (ej. 'Cork' o 'Granada'; usa get_user_current_location si no la sabes).")

        m = _LAT_LON_RE.match(clean)
        if m:
            lat, lon = float(m.group(1)), float(m.group(2))
            return {
                "name": f"{lat:.4f}, {lon:.4f}",
                "country": "",
                "admin1": "",
                "latitude": lat,
                "longitude": lon,
                "timezone": self.default_timezone,
            }

        cache_key = f"geo:{clean.lower()}"
        hit, cached = self._cache.get(cache_key)
        if hit:
            return dict(cached)

        if self.use_mock:
            loc = self._mock_location(clean)
            self._cache.set(cache_key, loc, ttl_sec=self.geocode_ttl_sec)
            return dict(loc)

        candidates = [clean]
        if "," in clean:
            parts = [p.strip() for p in clean.split(",") if p.strip()]
            if len(parts) > 1:
                candidates.append(parts[-1])
                candidates.append(parts[0])

        for cand in candidates:
            qs = urllib.parse.urlencode(
                {"name": cand, "count": 5, "language": "es", "format": "json"}
            )
            data = fetch_json(f"{OPEN_METEO_GEOCODING_URL}?{qs}", timeout_sec=self.timeout_sec)
            results = data.get("results") if isinstance(data, dict) else None
            if isinstance(results, list) and results:
                best = results[0]
                loc = {
                    "name": best.get("name") or cand,
                    "country": best.get("country") or "",
                    "admin1": best.get("admin1") or "",
                    "latitude": float(best["latitude"]),
                    "longitude": float(best["longitude"]),
                    "timezone": best.get("timezone") or self.default_timezone,
                }
                self._cache.set(cache_key, loc, ttl_sec=self.geocode_ttl_sec)
                return dict(loc)

        raise ValueError(f"No se encontraron coordenadas meteorológicas para '{clean}'.")

    def _mock_location(self, clean: str) -> dict[str, Any]:
        low = clean.lower()
        presets = {
            "madrid": ("Madrid", "España", "Comunidad de Madrid", 40.4168, -3.7038),
            "valencia": ("Valencia", "España", "Comunidad Valenciana", 39.4699, -0.3763),
            "barcelona": ("Barcelona", "España", "Cataluña", 41.3874, 2.1686),
            "sevilla": ("Sevilla", "España", "Andalucía", 37.3891, -5.9845),
        }
        for key, (name, country, admin1, lat, lon) in presets.items():
            if key in low:
                return {
                    "name": name,
                    "country": country,
                    "admin1": admin1,
                    "latitude": lat,
                    "longitude": lon,
                    "timezone": self.default_timezone,
                }
        return {
            "name": clean.title(),
            "country": "España",
            "admin1": "",
            "latitude": 40.4168,
            "longitude": -3.7038,
            "timezone": self.default_timezone,
        }

    def _mock_forecast_payload(self, loc: dict[str, Any], days: int) -> dict[str, Any]:
        today = datetime.now(_safe_tz(loc.get("timezone") or self.default_timezone)).date()
        is_rain_city = "londres" in loc["name"].lower() or "bilbao" in loc["name"].lower()
        daily_times: list[str] = []
        daily_codes: list[int] = []
        daily_tmax: list[float] = []
        daily_tmin: list[float] = []
        daily_precip: list[float] = []
        daily_pprob: list[int] = []
        daily_wind: list[float] = []
        hourly_times: list[str] = []
        hourly_temp: list[float] = []
        hourly_apparent: list[float] = []
        hourly_humidity: list[int] = []
        hourly_pprob: list[int] = []
        hourly_precip: list[float] = []
        hourly_codes: list[int] = []
        hourly_wind: list[float] = []

        for idx in range(-3, days):
            d_str = (today + timedelta(days=idx)).isoformat()
            code = 61 if (is_rain_city or idx == 2) else (1 if idx <= 0 else 2)
            tmax = 16.5 if is_rain_city else (19.0 + max(0, idx) * 0.8)
            tmin = 9.0 if is_rain_city else (10.5 + max(0, idx) * 0.5)
            if idx >= 0:
                daily_times.append(d_str)
                daily_codes.append(code)
                daily_tmax.append(round(tmax, 1))
                daily_tmin.append(round(tmin, 1))
                daily_precip.append(4.2 if code >= 51 else 0.0)
                daily_pprob.append(75 if code >= 51 else 10)
                daily_wind.append(18.0 if code >= 51 else 12.5)
            for h in range(24):
                hourly_times.append(f"{d_str}T{h:02d}:00")
                offset = max(0.0, 1.0 - abs(h - 15) / 10.0)
                t_val = round(tmin + (tmax - tmin) * offset, 1)
                hourly_temp.append(t_val)
                hourly_apparent.append(round(t_val - (1.1 if code >= 51 else 0.4), 1))
                hourly_humidity.append(80 if is_rain_city else max(42, min(88, 76 - int(offset * 24))))
                hourly_pprob.append(70 if code >= 51 else 10)
                hourly_precip.append(0.4 if code >= 51 and 10 <= h <= 18 else 0.0)
                hourly_codes.append(code)
                hourly_wind.append(16.0 if code >= 51 else 11.0)

        return {
            "timezone": loc.get("timezone") or self.default_timezone,
            "current": {
                "temperature_2m": 17.4 if not is_rain_city else 14.2,
                "apparent_temperature": 16.8 if not is_rain_city else 13.0,
                "relative_humidity_2m": 54 if not is_rain_city else 82,
                "precipitation": 0.0 if not is_rain_city else 0.6,
                "weather_code": 1 if not is_rain_city else 61,
                "wind_speed_10m": 11.5,
                "wind_gusts_10m": 19.0,
            },
            "daily": {
                "time": daily_times,
                "weather_code": daily_codes,
                "temperature_2m_max": daily_tmax,
                "temperature_2m_min": daily_tmin,
                "precipitation_sum": daily_precip,
                "precipitation_probability_max": daily_pprob,
                "wind_speed_10m_max": daily_wind,
            },
            "hourly": {
                "time": hourly_times,
                "temperature_2m": hourly_temp,
                "apparent_temperature": hourly_apparent,
                "relative_humidity_2m": hourly_humidity,
                "precipitation_probability": hourly_pprob,
                "precipitation": hourly_precip,
                "weather_code": hourly_codes,
                "wind_speed_10m": hourly_wind,
            },
        }

    def _fetch_forecast_raw(self, loc: dict[str, Any], days: int, *, past_days: int = 0) -> tuple[dict[str, Any], bool]:
        days_clamped = max(1, min(14, int(days)))
        past_clamped = max(0, min(5, int(past_days)))
        lat_r = round(float(loc["latitude"]), 3)
        lon_r = round(float(loc["longitude"]), 3)
        tz = loc.get("timezone") or self.default_timezone
        cache_key = f"fc:{lat_r}:{lon_r}:{days_clamped}:{past_clamped}:{tz}"
        hit, cached = self._cache.get(cache_key)
        if hit:
            return cached, True

        if self.use_mock:
            payload = self._mock_forecast_payload(loc, days_clamped)
            self._cache.set(cache_key, payload, ttl_sec=self.forecast_ttl_sec)
            return payload, False

        params = {
            "latitude": loc["latitude"],
            "longitude": loc["longitude"],
            "timezone": tz,
            "forecast_days": days_clamped,
            "current": (
                "temperature_2m,apparent_temperature,relative_humidity_2m,"
                "precipitation,weather_code,wind_speed_10m,wind_gusts_10m"
            ),
            "hourly": (
                "temperature_2m,apparent_temperature,relative_humidity_2m,"
                "precipitation_probability,precipitation,weather_code,wind_speed_10m"
            ),
            "daily": (
                "weather_code,temperature_2m_max,temperature_2m_min,"
                "precipitation_sum,precipitation_probability_max,wind_speed_10m_max,sunrise,sunset"
            ),
        }
        if past_clamped > 0:
            params["past_days"] = past_clamped
        qs = urllib.parse.urlencode(params)
        payload = fetch_json(f"{OPEN_METEO_FORECAST_URL}?{qs}", timeout_sec=self.timeout_sec)
        self._cache.set(cache_key, payload, ttl_sec=self.forecast_ttl_sec)
        return payload, False

    def get_weather_forecast(
        self,
        location: str,
        days: int = 3,
        target_date: str = "",
    ) -> dict[str, Any]:
        """Get current weather and daily/hourly forecast for a location via Open-Meteo."""
        loc = self._geocode_city(location)
        clean_target = (target_date or "").strip()[:10]
        effective_days = max(1, min(14, int(days or 3)))

        if clean_target and _DATE_RE.match(clean_target):
            tz = _safe_tz(loc.get("timezone") or self.default_timezone)
            today_local = datetime.now(tz).date()
            target_d = date.fromisoformat(clean_target)
            delta = (target_d - today_local).days + 1
            if 1 <= delta <= 14:
                effective_days = max(effective_days, delta)

        raw, cached = self._fetch_forecast_raw(loc, effective_days)
        current_raw = raw.get("current") or {}
        daily_raw = raw.get("daily") or {}
        hourly_raw = raw.get("hourly") or {}

        current = {
            "temperature_c": current_raw.get("temperature_2m"),
            "apparent_temperature_c": current_raw.get("apparent_temperature"),
            "humidity_pct": current_raw.get("relative_humidity_2m"),
            "precipitation_mm": current_raw.get("precipitation"),
            "wind_kmh": current_raw.get("wind_speed_10m"),
            "wind_gusts_kmh": current_raw.get("wind_gusts_10m"),
            "weather_code": current_raw.get("weather_code"),
            "condition": describe_wmo_code(current_raw.get("weather_code")),
        }

        daily_list: list[dict[str, Any]] = []
        times = daily_raw.get("time") or []
        for i, d_str in enumerate(times):
            wcode = _index_or_none(daily_raw.get("weather_code"), i)
            daily_list.append(
                {
                    "date": d_str,
                    "weather_code": wcode,
                    "condition": describe_wmo_code(wcode),
                    "temp_min_c": _index_or_none(daily_raw.get("temperature_2m_min"), i),
                    "temp_max_c": _index_or_none(daily_raw.get("temperature_2m_max"), i),
                    "precipitation_mm": _index_or_none(daily_raw.get("precipitation_sum"), i),
                    "precipitation_prob_max_pct": _index_or_none(
                        daily_raw.get("precipitation_probability_max"), i
                    ),
                    "wind_max_kmh": _index_or_none(daily_raw.get("wind_speed_10m_max"), i),
                    "sunrise": _index_or_none(daily_raw.get("sunrise"), i),
                    "sunset": _index_or_none(daily_raw.get("sunset"), i),
                }
            )

        out: dict[str, Any] = {
            "status": "ok",
            "source": "mock" if self.use_mock else "open-meteo",
            "cached": cached,
            "location": {
                "name": loc["name"],
                "admin1": loc.get("admin1", ""),
                "country": loc.get("country", ""),
                "latitude": loc["latitude"],
                "longitude": loc["longitude"],
                "timezone": raw.get("timezone") or loc.get("timezone") or self.default_timezone,
            },
            "current": current,
            "daily": daily_list,
        }

        if clean_target and _DATE_RE.match(clean_target):
            target_day = next((d for d in daily_list if d["date"] == clean_target), None)
            if target_day is not None:
                out["target_day"] = target_day
            out["target_day_hourly"] = _extract_hourly_slices(hourly_raw, clean_target)

        return out

    def check_outdoor_conditions(
        self,
        location: str,
        date_iso: str = "",
        time_hour: int | None = None,
        activity_type: str = "outdoor",
    ) -> dict[str, Any]:
        """Evaluate outdoor weather suitability for an event or training session."""
        clean_date = (date_iso or "").strip()[:10]
        if not clean_date or not _DATE_RE.match(clean_date):
            clean_date = datetime.now(_safe_tz(self.default_timezone)).date().isoformat()

        forecast = self.get_weather_forecast(location=location, days=7, target_date=clean_date)
        target_day = forecast.get("target_day")
        if target_day is None and forecast["daily"]:
            target_day = forecast["daily"][0]

        chosen_hour_data: dict[str, Any] | None = None
        if time_hour is not None and forecast.get("target_day_hourly"):
            h_clamped = max(0, min(23, int(time_hour)))
            chosen_hour_data = min(
                forecast["target_day_hourly"],
                key=lambda item: abs(int(str(item["time"]).split("T")[1][:2]) - h_clamped),
            )

        temp = (
            chosen_hour_data.get("temperature_c")
            if chosen_hour_data
            else (target_day.get("temp_max_c") if target_day else forecast["current"]["temperature_c"])
        )
        pprob = (
            chosen_hour_data.get("precipitation_prob_pct")
            if chosen_hour_data
            else (target_day.get("precipitation_prob_max_pct") if target_day else 0)
        )
        precip = (
            chosen_hour_data.get("precipitation_mm")
            if chosen_hour_data
            else (target_day.get("precipitation_mm") if target_day else 0.0)
        )
        wind = (
            chosen_hour_data.get("wind_kmh")
            if chosen_hour_data
            else (target_day.get("wind_max_kmh") if target_day else forecast["current"]["wind_kmh"])
        )
        wcode = (
            chosen_hour_data.get("weather_code")
            if chosen_hour_data
            else (target_day.get("weather_code") if target_day else forecast["current"]["weather_code"])
        )
        condition = describe_wmo_code(wcode)

        recommendations: list[str] = []
        suitability = "ideal"

        if wcode is not None and int(wcode) in _STORM_CODES:
            suitability = "desfavorable"
            recommendations.append("Riesgo de tormenta o lluvia fuerte: conviene trasladar la actividad a interior.")
        elif (pprob or 0) >= 60 or (precip or 0) >= 3.0 or (wcode is not None and int(wcode) in _RAINY_CODES):
            suitability = "precaución"
            recommendations.append("Probabilidad alta de lluvia: lleva chubasquero o valora alternativa indoor.")
        elif (pprob or 0) >= 35:
            recommendations.append("Posibilidad moderada de lluvia: revisa el cielo antes de salir.")

        if temp is not None:
            if float(temp) >= 29.0:
                if suitability == "ideal":
                    suitability = "precaución"
                recommendations.append("Calor notable: evita horas centrales, hidrátate y usa protección solar.")
            elif float(temp) <= 7.0:
                recommendations.append("Ambiente frío: lleva capa térmica y calienta bien antes de empezar.")

        if wind is not None and float(wind) >= 32.0:
            if suitability == "ideal":
                suitability = "precaución"
            recommendations.append("Viento fuerte: tenlo en cuenta para bici, series o desplazamientos.")

        if not recommendations:
            recommendations.append("Condiciones muy buenas para actividad al aire libre.")

        return {
            "status": "ok",
            "source": forecast["source"],
            "cached": forecast["cached"],
            "location": forecast["location"],
            "date": clean_date,
            "time_hour": time_hour,
            "activity_type": (activity_type or "outdoor").strip(),
            "suitability": suitability,
            "condition": condition,
            "temperature_c": temp,
            "precipitation_prob_pct": pprob,
            "precipitation_mm": precip,
            "wind_kmh": wind,
            "recommendations": recommendations,
        }

    def get_weather_at_time(
        self,
        location: str,
        target_datetime_iso: str = "",
    ) -> dict[str, Any]:
        """Get exact hourly temperature, apparent temperature, humidity, wind and condition for a timestamp (past up to 5 days or forecast)."""
        loc = self._geocode_city(location)
        tz = _safe_tz(loc.get("timezone") or self.default_timezone)
        now_local = datetime.now(tz)
        raw_dt = (target_datetime_iso or "").strip()

        target_dt = now_local
        if raw_dt:
            try:
                if len(raw_dt) == 10 and _DATE_RE.match(raw_dt):
                    target_dt = datetime.fromisoformat(f"{raw_dt}T12:00:00").replace(tzinfo=tz)
                else:
                    parsed = datetime.fromisoformat(raw_dt.replace("Z", "+00:00"))
                    target_dt = parsed.astimezone(tz) if parsed.tzinfo else parsed.replace(tzinfo=tz)
            except ValueError:
                target_dt = now_local

        day_diff = (target_dt.date() - now_local.date()).days
        past_days = min(5, max(0, -day_diff + 1)) if day_diff <= 0 else 0
        forecast_days = min(14, max(1, day_diff + 2)) if day_diff >= 0 else 2

        raw, cached = self._fetch_forecast_raw(loc, forecast_days, past_days=past_days)
        hourly = raw.get("hourly") or {}
        current = raw.get("current") or {}
        times = hourly.get("time") or []

        rounded_dt = target_dt.replace(minute=0, second=0, microsecond=0)
        if target_dt.minute >= 30:
            rounded_dt = rounded_dt + timedelta(hours=1)
        wanted_key = rounded_dt.strftime("%Y-%m-%dT%H:00")

        idx: int | None = None
        if times:
            try:
                idx = times.index(wanted_key)
            except ValueError:
                # Fallback to nearest timestamp in the returned hourly series
                best_diff: float | None = None
                for i, ts_str in enumerate(times):
                    try:
                        cand = datetime.fromisoformat(str(ts_str)).replace(tzinfo=tz)
                        diff = abs((cand - rounded_dt).total_seconds())
                        if best_diff is None or diff < best_diff:
                            best_diff = diff
                            idx = i
                    except ValueError:
                        continue

        if idx is not None:
            wcode = _index_or_none(hourly.get("weather_code"), idx)
            temp_c = _index_or_none(hourly.get("temperature_2m"), idx)
            feels_c = _index_or_none(hourly.get("apparent_temperature"), idx)
            humidity_pct = _index_or_none(hourly.get("relative_humidity_2m"), idx)
            pprob = _index_or_none(hourly.get("precipitation_probability"), idx)
            precip_mm = _index_or_none(hourly.get("precipitation"), idx)
            wind_kmh = _index_or_none(hourly.get("wind_speed_10m"), idx)
            matched_time = str(_index_or_none(times, idx) or wanted_key)
            granularity = "hourly"
        else:
            wcode = current.get("weather_code")
            temp_c = current.get("temperature_2m")
            feels_c = current.get("apparent_temperature")
            humidity_pct = current.get("relative_humidity_2m")
            pprob = None
            precip_mm = current.get("precipitation")
            wind_kmh = current.get("wind_speed_10m")
            matched_time = str(current.get("time") or now_local.isoformat())
            granularity = "current_fallback"

        return {
            "status": "ok",
            "source": "mock" if self.use_mock else "open-meteo",
            "cached": cached,
            "location": loc,
            "requested_datetime": target_dt.isoformat(),
            "matched_time": matched_time,
            "granularity": granularity,
            "weather_code": wcode,
            "condition": describe_wmo_code(wcode),
            "temperature_c": temp_c,
            "apparent_temperature_c": feels_c,
            "relative_humidity_pct": humidity_pct,
            "precipitation_prob_pct": pprob,
            "precipitation_mm": precip_mm,
            "wind_kmh": wind_kmh,
        }

    def build_tools(self) -> list[ToolSpec]:
        """Return ToolSpecs for weather forecasting and outdoor condition checks."""
        return [
            ToolSpec(
                name="get_weather_forecast",
                description=(
                    "Consulta la previsión meteorológica real (gratuita vía Open-Meteo) para cualquier ciudad o lugar: "
                    "tiempo actual, previsión diaria (1-14 días) y tramos horarios si pasas `target_date` (AAAA-MM-DD)."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "location": {
                            "type": "string",
                            "description": "Ciudad, dirección o coordenadas 'lat,lon' (ej. 'Madrid', 'Valencia', 'Parque del Retiro, Madrid').",
                        },
                        "days": {
                            "type": "integer",
                            "description": "Número de días de previsión (1 a 14, por defecto 3).",
                        },
                        "target_date": {
                            "type": "string",
                            "description": "Fecha concreta opcional AAAA-MM-DD para incluir detalle por tramos horarios.",
                        },
                    },
                    "required": ["location"],
                },
                func=self.get_weather_forecast,
            ),
            ToolSpec(
                name="check_outdoor_conditions",
                description=(
                    "Evalúa si el tiempo es ideal, de precaución o desfavorable para un evento o entreno al aire libre "
                    "(running, Hyrox, bici, paseo) en una fecha y hora concretas."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "location": {"type": "string", "description": "Ciudad o lugar de la actividad."},
                        "date_iso": {"type": "string", "description": "Fecha AAAA-MM-DD (por defecto hoy)."},
                        "time_hour": {"type": "integer", "description": "Hora aproximada (0-23) opcional."},
                        "activity_type": {
                            "type": "string",
                            "description": "Tipo de actividad (ej. 'running', 'ciclismo', 'hyrox', 'evento').",
                        },
                    },
                    "required": ["location"],
                },
                func=self.check_outdoor_conditions,
            ),
            ToolSpec(
                name="get_weather_at_time",
                description=(
                    "Obtiene temperatura, sensación térmica, humedad relativa (%) y viento exactos de una hora pasada "
                    "(hasta 5 días atrás) o futura en un lugar o coordenadas."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "location": {"type": "string", "description": "Ciudad, dirección o coordenadas 'lat,lon'."},
                        "target_datetime_iso": {
                            "type": "string",
                            "description": "Fecha y hora ISO (ej. '2026-12-10T18:30:00+01:00'). Vacío = ahora.",
                        },
                    },
                    "required": ["location"],
                },
                func=self.get_weather_at_time,
            ),
        ]


def _index_or_none(seq: Any, idx: int) -> Any:
    if isinstance(seq, list) and 0 <= idx < len(seq):
        return seq[idx]
    return None


def _extract_hourly_slices(hourly_raw: dict[str, Any], target_date: str) -> list[dict[str, Any]]:
    times = hourly_raw.get("time") or []
    wanted_hours = {"07:00", "10:00", "13:00", "16:00", "19:00", "22:00"}
    slices: list[dict[str, Any]] = []
    for idx, ts in enumerate(times):
        s = str(ts)
        if not s.startswith(f"{target_date}T"):
            continue
        hhmm = s.split("T", 1)[1][:5]
        if hhmm not in wanted_hours:
            continue
        wcode = _index_or_none(hourly_raw.get("weather_code"), idx)
        slices.append(
            {
                "time": s,
                "temperature_c": _index_or_none(hourly_raw.get("temperature_2m"), idx),
                "precipitation_prob_pct": _index_or_none(hourly_raw.get("precipitation_probability"), idx),
                "precipitation_mm": _index_or_none(hourly_raw.get("precipitation"), idx),
                "wind_kmh": _index_or_none(hourly_raw.get("wind_speed_10m"), idx),
                "weather_code": wcode,
                "condition": describe_wmo_code(wcode),
            }
        )
    return slices
