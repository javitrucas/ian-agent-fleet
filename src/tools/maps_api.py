"""Free OpenStreetMap (Nominatim/Photon) geocoding + OSRM routing with rate limit and TTL cache."""

from __future__ import annotations

import re
import urllib.parse
from typing import Any

from src.core.interfaces import ToolSpec
from src.tools._http_cache import RateLimiter, TTLCache, fetch_json

NOMINATIM_SEARCH_URL = "https://nominatim.openstreetmap.org/search"
PHOTON_SEARCH_URL = "https://photon.komoot.io/api/"
OSRM_ROUTED_BASE = "https://routing.openstreetmap.de"
OSRM_FALLBACK_CAR_BASE = "https://router.project-osrm.org"

_LAT_LON_RE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")

_MODE_ALIASES: dict[str, str] = {
    "driving": "driving",
    "car": "driving",
    "coche": "driving",
    "auto": "driving",
    "foot": "foot",
    "walk": "foot",
    "walking": "foot",
    "pie": "foot",
    "apie": "foot",
    "a pie": "foot",
    "andando": "foot",
    "caminando": "foot",
    "bike": "bike",
    "bicycle": "bike",
    "cycling": "bike",
    "bici": "bike",
    "bicicleta": "bike",
}

_OSRM_SERVICE_MAP: dict[str, tuple[str, str]] = {
    "driving": ("routed-car", "car"),
    "foot": ("routed-foot", "foot"),
    "bike": ("routed-bike", "bicycle"),
}


def normalize_travel_mode(mode: str) -> str:
    """Normalize Spanish/English travel modes into `driving`, `foot`, or `bike`."""
    clean = (mode or "driving").strip().lower()
    return _MODE_ALIASES.get(clean, "driving")


def _format_duration_es(seconds: float) -> str:
    mins = max(1, round(float(seconds) / 60.0))
    if mins < 60:
        return f"{mins} min"
    hours, rem = divmod(mins, 60)
    return f"{hours} h {rem} min" if rem else f"{hours} h"


class MapsService:
    """OSM Nominatim/Photon geocoding + OSRM routing with ~1 req/s rate limit and TTL cache."""

    def __init__(
        self,
        *,
        use_mock: bool = False,
        geocode_ttl_sec: float = 21600.0,
        route_ttl_sec: float = 900.0,
        min_request_interval_sec: float = 1.05,
        timeout_sec: float = 10.0,
    ) -> None:
        self.use_mock = bool(use_mock)
        self.geocode_ttl_sec = float(geocode_ttl_sec)
        self.route_ttl_sec = float(route_ttl_sec)
        self.timeout_sec = float(timeout_sec)
        self._cache = TTLCache(max_entries=256)
        self._limiter = RateLimiter(min_interval_sec=min_request_interval_sec)

    def _query_nominatim(self, query: str, country_codes: str, limit: int) -> list[dict[str, Any]]:
        params: dict[str, Any] = {
            "q": query,
            "format": "jsonv2",
            "limit": limit,
            "accept-language": "es",
        }
        if country_codes:
            params["countrycodes"] = country_codes
        url = f"{NOMINATIM_SEARCH_URL}?{urllib.parse.urlencode(params)}"
        self._limiter.wait()
        raw = fetch_json(url, timeout_sec=self.timeout_sec)
        if not isinstance(raw, list):
            return []
        out: list[dict[str, Any]] = []
        for item in raw[:limit]:
            if not isinstance(item, dict) or "lat" not in item or "lon" not in item:
                continue
            lat, lon = float(item["lat"]), float(item["lon"])
            out.append(
                {
                    "name": str(item.get("name") or item.get("display_name") or query).split(",")[0].strip(),
                    "display_name": str(item.get("display_name") or query),
                    "latitude": lat,
                    "longitude": lon,
                    "place_type": str(item.get("type") or item.get("class") or "place"),
                    "osm_url": f"https://www.openstreetmap.org/?mlat={lat:.6f}&mlon={lon:.6f}#map=16/{lat:.6f}/{lon:.6f}",
                    "provider": "nominatim",
                }
            )
        return out

    def _query_photon(
        self,
        query: str,
        limit: int,
        bias_lat: float | None = None,
        bias_lon: float | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"q": query, "limit": limit}
        if bias_lat is not None and bias_lon is not None:
            params["lat"] = f"{bias_lat:.5f}"
            params["lon"] = f"{bias_lon:.5f}"
        url = f"{PHOTON_SEARCH_URL}?{urllib.parse.urlencode(params)}"
        self._limiter.wait()
        raw = fetch_json(url, timeout_sec=self.timeout_sec)
        features = raw.get("features") if isinstance(raw, dict) else None
        if not isinstance(features, list):
            return []
        out: list[dict[str, Any]] = []
        for feat in features[:limit]:
            if not isinstance(feat, dict):
                continue
            coords = ((feat.get("geometry") or {}).get("coordinates")) or []
            props = feat.get("properties") or {}
            if len(coords) < 2:
                continue
            lon, lat = float(coords[0]), float(coords[1])
            parts = [
                str(props.get(k) or "").strip()
                for k in ("name", "street", "city", "state", "country")
                if props.get(k)
            ]
            display_name = ", ".join(dict.fromkeys(parts)) or query
            out.append(
                {
                    "name": str(props.get("name") or display_name.split(",")[0]).strip(),
                    "display_name": display_name,
                    "latitude": lat,
                    "longitude": lon,
                    "place_type": str(props.get("osm_value") or props.get("type") or "place"),
                    "osm_url": f"https://www.openstreetmap.org/?mlat={lat:.6f}&mlon={lon:.6f}#map=16/{lat:.6f}/{lon:.6f}",
                    "provider": "photon",
                }
            )
        return out

    def _mock_places(self, query: str, limit: int) -> list[dict[str, Any]]:
        low = query.lower()
        presets = [
            ("atocha", "Estación de Madrid Atocha", "Estación de Madrid-Puerta de Atocha, Madrid, España", 40.4065, -3.6897, "station"),
            ("retiro", "Parque del Retiro", "Parque del Buen Retiro, Madrid, España", 40.4153, -3.6844, "park"),
            ("sol", "Puerta del Sol", "Puerta del Sol, Centro, Madrid, España", 40.4168, -3.7038, "square"),
            ("valencia", "Valencia", "Valencia, Comunidad Valenciana, España", 39.4699, -0.3763, "city"),
            ("madrid", "Madrid", "Madrid, Comunidad de Madrid, España", 40.4168, -3.7038, "city"),
        ]
        matches = [
            {
                "name": name,
                "display_name": disp,
                "latitude": lat,
                "longitude": lon,
                "place_type": ptype,
                "osm_url": f"https://www.openstreetmap.org/?mlat={lat:.6f}&mlon={lon:.6f}#map=16/{lat:.6f}/{lon:.6f}",
                "provider": "mock",
            }
            for key, name, disp, lat, lon, ptype in presets
            if key in low
        ]
        if not matches:
            matches = [
                {
                    "name": query.strip().title(),
                    "display_name": f"{query.strip().title()}, Madrid, España",
                    "latitude": 40.4200,
                    "longitude": -3.6950,
                    "place_type": "place",
                    "osm_url": "https://www.openstreetmap.org/?mlat=40.420000&mlon=-3.695000#map=16/40.420000/-3.695000",
                    "provider": "mock",
                }
            ]
        return matches[:limit]

    def geocode_place(
        self,
        query: str,
        country_codes: str = "es",
        limit: int = 3,
    ) -> dict[str, Any]:
        """Geocode an address, venue, or city using Nominatim with Photon fallback."""
        clean = (query or "").strip()
        if not clean:
            raise ValueError("Debes indicar una dirección o lugar (`query`).")
        lim = max(1, min(10, int(limit or 3)))
        cc = (country_codes or "").strip().lower()

        m = _LAT_LON_RE.match(clean)
        if m:
            lat, lon = float(m.group(1)), float(m.group(2))
            place = {
                "name": f"{lat:.5f}, {lon:.5f}",
                "display_name": f"{lat:.5f}, {lon:.5f}",
                "latitude": lat,
                "longitude": lon,
                "place_type": "coordinates",
                "osm_url": f"https://www.openstreetmap.org/?mlat={lat:.6f}&mlon={lon:.6f}#map=16/{lat:.6f}/{lon:.6f}",
                "provider": "coordinates",
            }
            return {"status": "ok", "cached": False, "query": clean, "count": 1, "places": [place]}

        cache_key = f"geo:{cc}:{lim}:{clean.lower()}"
        hit, cached = self._cache.get(cache_key)
        if hit:
            return {**cached, "cached": True}

        if self.use_mock:
            places = self._mock_places(clean, lim)
            payload = {"status": "ok", "source": "mock", "cached": False, "query": clean, "count": len(places), "places": places}
            self._cache.set(cache_key, payload, ttl_sec=self.geocode_ttl_sec)
            return payload

        places: list[dict[str, Any]] = []
        source = "nominatim"
        try:
            places = self._query_nominatim(clean, cc, lim)
        except Exception:
            places = []

        if not places:
            source = "photon"
            try:
                places = self._query_photon(clean, lim)
            except Exception as exc:
                return {"status": "error", "query": clean, "message": f"No se pudo geocodificar '{clean}': {exc}", "places": []}

        if not places:
            return {"status": "not_found", "query": clean, "message": f"No se encontraron resultados para '{clean}'.", "places": []}

        payload = {"status": "ok", "source": source, "cached": False, "query": clean, "count": len(places), "places": places}
        self._cache.set(cache_key, payload, ttl_sec=self.geocode_ttl_sec)
        return payload

    def reverse_geocode(self, latitude: float, longitude: float) -> dict[str, Any]:
        """Convert GPS coordinates (`lat`, `lon`) into a readable human place name via Nominatim."""
        lat = float(latitude)
        lon = float(longitude)
        cache_key = f"rev:{round(lat, 4)}:{round(lon, 4)}"
        hit, cached = self._cache.get(cache_key)
        if hit and cached is not None:
            return {**cached, "cached": True}

        osm_url = f"https://www.openstreetmap.org/?mlat={lat:.6f}&mlon={lon:.6f}#map=16/{lat:.6f}/{lon:.6f}"
        if self.use_mock:
            short = (
                "Parque del Retiro, Madrid"
                if abs(lat - 40.4153) < 0.05 and abs(lon + 3.6844) < 0.05
                else f"Zona {lat:.3f}, {lon:.3f}"
            )
            payload = {
                "status": "ok",
                "source": "mock",
                "cached": False,
                "latitude": lat,
                "longitude": lon,
                "short_location": short,
                "display_name": short,
                "osm_url": osm_url,
            }
            self._cache.set(cache_key, payload, ttl_sec=self.geocode_ttl_sec)
            return payload

        try:
            self._rate_limiter.wait()
            qs = urllib.parse.urlencode(
                {
                    "format": "jsonv2",
                    "lat": f"{lat:.6f}",
                    "lon": f"{lon:.6f}",
                    "zoom": 16,
                    "addressdetails": 1,
                }
            )
            raw = fetch_json(f"https://nominatim.openstreetmap.org/reverse?{qs}", timeout_sec=self.timeout_sec)
            addr = raw.get("address") if isinstance(raw.get("address"), dict) else {}
            locality = (
                addr.get("leisure")
                or addr.get("park")
                or addr.get("suburb")
                or addr.get("neighbourhood")
                or addr.get("quarter")
                or addr.get("road")
                or raw.get("name")
                or ""
            )
            city = addr.get("city") or addr.get("town") or addr.get("village") or addr.get("municipality") or ""
            short_parts = [p for p in (str(locality).strip(), str(city).strip()) if p]
            short_location = ", ".join(dict.fromkeys(short_parts)) or str(raw.get("display_name") or f"{lat:.4f}, {lon:.4f}")
            payload = {
                "status": "ok",
                "source": "nominatim",
                "cached": False,
                "latitude": lat,
                "longitude": lon,
                "short_location": short_location,
                "display_name": str(raw.get("display_name") or short_location),
                "osm_url": osm_url,
            }
            self._cache.set(cache_key, payload, ttl_sec=self.geocode_ttl_sec)
            return payload
        except Exception as exc:
            return {
                "status": "error",
                "latitude": lat,
                "longitude": lon,
                "short_location": f"{lat:.4f}, {lon:.4f}",
                "osm_url": osm_url,
                "message": str(exc),
            }

    def search_places(
        self,
        query: str,
        near_location: str = "",
        limit: int = 5,
    ) -> dict[str, Any]:
        """Search POIs or venues (e.g. restaurants, gyms) optionally near a reference location."""
        clean_q = (query or "").strip()
        if not clean_q:
            raise ValueError("Debes indicar qué tipo de sitio buscar (`query`).")
        lim = max(1, min(10, int(limit or 5)))
        near = (near_location or "").strip()

        cache_key = f"places:{lim}:{near.lower()}:{clean_q.lower()}"
        hit, cached = self._cache.get(cache_key)
        if hit:
            return {**cached, "cached": True}

        if self.use_mock:
            places = [
                {
                    "name": f"{clean_q.title()} Centro",
                    "display_name": f"{clean_q.title()} Centro, {near or 'Madrid'}, España",
                    "latitude": 40.4175,
                    "longitude": -3.7021,
                    "place_type": "poi",
                    "osm_url": "https://www.openstreetmap.org/?mlat=40.417500&mlon=-3.702100#map=16/40.417500/-3.702100",
                    "provider": "mock",
                },
                {
                    "name": f"{clean_q.title()} Norte",
                    "display_name": f"{clean_q.title()} Norte, {near or 'Madrid'}, España",
                    "latitude": 40.4310,
                    "longitude": -3.6910,
                    "place_type": "poi",
                    "osm_url": "https://www.openstreetmap.org/?mlat=40.431000&mlon=-3.691000#map=16/40.431000/-3.691000",
                    "provider": "mock",
                },
            ][:lim]
            payload = {"status": "ok", "source": "mock", "cached": False, "query": clean_q, "near": near, "count": len(places), "places": places}
            self._cache.set(cache_key, payload, ttl_sec=self.geocode_ttl_sec)
            return payload

        bias_lat: float | None = None
        bias_lon: float | None = None
        if near:
            geo = self.geocode_place(near, country_codes="", limit=1)
            if geo.get("places"):
                bias_lat = float(geo["places"][0]["latitude"])
                bias_lon = float(geo["places"][0]["longitude"])

        full_q = f"{clean_q} {near}".strip() if (near and bias_lat is None) else clean_q
        places: list[dict[str, Any]] = []
        source = "photon"
        try:
            places = self._query_photon(full_q, lim, bias_lat=bias_lat, bias_lon=bias_lon)
        except Exception:
            places = []

        if not places:
            source = "nominatim"
            try:
                places = self._query_nominatim(f"{clean_q} {near}".strip(), "", lim)
            except Exception as exc:
                return {"status": "error", "query": clean_q, "message": f"Error buscando sitios: {exc}", "places": []}

        payload = {
            "status": "ok" if places else "not_found",
            "source": source,
            "cached": False,
            "query": clean_q,
            "near": near,
            "count": len(places),
            "places": places,
        }
        if places:
            self._cache.set(cache_key, payload, ttl_sec=self.geocode_ttl_sec)
        return payload

    def _resolve_point(self, value: str) -> dict[str, Any]:
        geo = self.geocode_place(value, country_codes="", limit=1)
        places = geo.get("places") or []
        if not places:
            raise ValueError(f"No se pudo localizar el punto '{value}'.")
        return places[0]

    def calculate_route(
        self,
        origin: str,
        destination: str,
        mode: str = "driving",
    ) -> dict[str, Any]:
        """Calculate distance and travel time between two places via OSRM (driving/foot/bike)."""
        norm_mode = normalize_travel_mode(mode)
        orig_pt = self._resolve_point(origin)
        dest_pt = self._resolve_point(destination)

        lat1, lon1 = float(orig_pt["latitude"]), float(orig_pt["longitude"])
        lat2, lon2 = float(dest_pt["latitude"]), float(dest_pt["longitude"])
        cache_key = f"route:{norm_mode}:{lat1:.4f},{lon1:.4f}->{lat2:.4f},{lon2:.4f}"
        hit, cached = self._cache.get(cache_key)
        if hit:
            return {**cached, "cached": True}

        routed_service, osm_engine = _OSRM_SERVICE_MAP[norm_mode]
        osm_directions_url = (
            f"https://www.openstreetmap.org/directions?engine=fossgis_osrm_{osm_engine}"
            f"&route={lat1:.5f}%2C{lon1:.5f}%3B{lat2:.5f}%2C{lon2:.5f}"
        )

        if self.use_mock:
            base_km = max(1.2, round((abs(lat1 - lat2) + abs(lon1 - lon2)) * 111.0, 2))
            if base_km <= 1.25:
                base_km = 2.4
            speeds_kmh = {"driving": 28.0, "bike": 15.0, "foot": 4.8}
            dur_sec = (base_km / speeds_kmh[norm_mode]) * 3600.0
            payload = {
                "status": "ok",
                "source": "mock",
                "cached": False,
                "mode": norm_mode,
                "origin": orig_pt,
                "destination": dest_pt,
                "distance_m": round(base_km * 1000.0),
                "distance_km": base_km,
                "duration_sec": round(dur_sec),
                "duration_min": round(dur_sec / 60.0, 1),
                "duration_text": _format_duration_es(dur_sec),
                "map_url": osm_directions_url,
            }
            self._cache.set(cache_key, payload, ttl_sec=self.route_ttl_sec)
            return payload

        coords = f"{lon1:.6f},{lat1:.6f};{lon2:.6f},{lat2:.6f}"
        urls = [f"{OSRM_ROUTED_BASE}/{routed_service}/route/v1/driving/{coords}?overview=false&steps=false"]
        if norm_mode == "driving":
            urls.append(f"{OSRM_FALLBACK_CAR_BASE}/route/v1/driving/{coords}?overview=false&steps=false")

        last_err: Exception | None = None
        data: dict[str, Any] | None = None
        for u in urls:
            try:
                self._limiter.wait()
                candidate = fetch_json(u, timeout_sec=self.timeout_sec)
                if isinstance(candidate, dict) and candidate.get("routes"):
                    data = candidate
                    break
            except Exception as exc:
                last_err = exc

        if data is None:
            return {
                "status": "error",
                "mode": norm_mode,
                "origin": orig_pt,
                "destination": dest_pt,
                "message": f"No se pudo calcular la ruta en OSRM: {last_err or 'sin rutas'}",
            }

        route0 = data["routes"][0]
        dist_m = float(route0.get("distance") or 0.0)
        dur_sec = float(route0.get("duration") or 0.0)
        payload = {
            "status": "ok",
            "source": "osrm",
            "cached": False,
            "mode": norm_mode,
            "origin": orig_pt,
            "destination": dest_pt,
            "distance_m": round(dist_m),
            "distance_km": round(dist_m / 1000.0, 2),
            "duration_sec": round(dur_sec),
            "duration_min": round(dur_sec / 60.0, 1),
            "duration_text": _format_duration_es(dur_sec),
            "map_url": osm_directions_url,
        }
        self._cache.set(cache_key, payload, ttl_sec=self.route_ttl_sec)
        return payload

    def build_tools(self) -> list[ToolSpec]:
        """Return ToolSpecs for geocoding, place search, and OSRM route calculation."""
        return [
            ToolSpec(
                name="geocode_place",
                description=(
                    "Convierte una dirección, local o ciudad en coordenadas reales (OSM Nominatim / Photon) "
                    "y devuelve su enlace en OpenStreetMap."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Dirección, lugar o ciudad (ej. 'Calle Alcalá 45, Madrid')."},
                        "country_codes": {"type": "string", "description": "Código ISO de país opcional (defecto 'es'; vacío = global)."},
                        "limit": {"type": "integer", "description": "Máximo de resultados (1-10, defecto 3)."},
                    },
                    "required": ["query"],
                },
                func=self.geocode_place,
            ),
            ToolSpec(
                name="search_places",
                description="Busca sitios o puntos de interés (restaurantes, gimnasios, parkings, hoteles) cerca de una ubicación.",
                parameters={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Qué buscar (ej. 'restaurante italiano', 'gimnasio', 'parking')."},
                        "near_location": {"type": "string", "description": "Zona o dirección de referencia opcional (ej. 'Atocha, Madrid')."},
                        "limit": {"type": "integer", "description": "Máximo de sitios (1-10, defecto 5)."},
                    },
                    "required": ["query"],
                },
                func=self.search_places,
            ),
            ToolSpec(
                name="calculate_route",
                description=(
                    "Calcula distancia y tiempo real de desplazamiento entre origen y destino usando OSRM gratis "
                    "en coche (`driving`), a pie (`foot`) o en bici (`bike`)."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "origin": {"type": "string", "description": "Origen (dirección, lugar o 'lat,lon')."},
                        "destination": {"type": "string", "description": "Destino (dirección, lugar o 'lat,lon')."},
                        "mode": {
                            "type": "string",
                            "description": "Modo de transporte: 'driving' (coche), 'foot' (a pie) o 'bike' (bici).",
                        },
                    },
                    "required": ["origin", "destination"],
                },
                func=self.calculate_route,
            ),
            ToolSpec(
                name="reverse_geocode",
                description="Convierte coordenadas GPS (`latitude`, `longitude`) en un nombre de lugar o barrio legible.",
                parameters={
                    "type": "object",
                    "properties": {
                        "latitude": {"type": "number", "description": "Latitud GPS."},
                        "longitude": {"type": "number", "description": "Longitud GPS."},
                    },
                    "required": ["latitude", "longitude"],
                },
                func=self.reverse_geocode,
            ),
        ]
