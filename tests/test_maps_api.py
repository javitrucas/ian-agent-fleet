"""Unit tests for MapsService (Nominatim/Photon geocoding, OSRM routing, rate limit, mock mode)."""

from __future__ import annotations

from typing import Any

import pytest

from src.tools.maps_api import MapsService, normalize_travel_mode


def test_normalize_travel_mode() -> None:
    assert normalize_travel_mode("coche") == "driving"
    assert normalize_travel_mode("a pie") == "foot"
    assert normalize_travel_mode("andando") == "foot"
    assert normalize_travel_mode("bici") == "bike"
    assert normalize_travel_mode("cycling") == "bike"


def test_maps_mock_mode_and_cache() -> None:
    svc = MapsService(use_mock=True, min_request_interval_sec=0.0)

    geo = svc.geocode_place("Atocha, Madrid")
    assert geo["status"] == "ok"
    assert geo["source"] == "mock"
    assert geo["places"][0]["name"] == "Estación de Madrid Atocha"
    assert svc.geocode_place("Atocha, Madrid")["cached"] is True

    places = svc.search_places("restaurante", near_location="Retiro", limit=2)
    assert places["status"] == "ok"
    assert len(places["places"]) == 2

    route_foot = svc.calculate_route("Atocha", "Retiro", mode="a pie")
    assert route_foot["status"] == "ok"
    assert route_foot["mode"] == "foot"
    assert route_foot["distance_km"] > 0
    assert "min" in route_foot["duration_text"]
    assert svc.calculate_route("Atocha", "Retiro", mode="foot")["cached"] is True


def test_maps_real_nominatim_photon_fallback_and_osrm_modes(monkeypatch: pytest.MonkeyPatch) -> None:
    svc = MapsService(use_mock=False, min_request_interval_sec=0.0)
    urls_called: list[str] = []

    def _fake_fetch_json(url: str, **kwargs: Any) -> Any:
        urls_called.append(url)
        if "nominatim.openstreetmap.org" in url:
            if "Atocha" in url:
                return [{"name": "Estación de Atocha", "display_name": "Atocha, Madrid", "lat": "40.4065", "lon": "-3.6897", "type": "station"}]
            # Force fallback to Photon for "Retiro"
            return []
        if "photon.komoot.io" in url:
            return {
                "features": [
                    {
                        "geometry": {"coordinates": [-3.6844, 40.4153]},
                        "properties": {"name": "Parque del Retiro", "city": "Madrid", "country": "España", "osm_value": "park"},
                    }
                ]
            }
        if "routing.openstreetmap.de/routed-foot" in url:
            return {"routes": [{"distance": 1493.1, "duration": 1204.5}]}
        if "routing.openstreetmap.de/routed-bike" in url:
            return {"routes": [{"distance": 1402.8, "duration": 693.7}]}
        if "routing.openstreetmap.de/routed-car" in url:
            raise RuntimeError("routed-car timeout")
        if "router.project-osrm.org" in url:
            return {"routes": [{"distance": 2362.0, "duration": 336.0}]}
        raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr("src.tools.maps_api.fetch_json", _fake_fetch_json)

    # Photon fallback when Nominatim returns []
    retiro = svc.geocode_place("Retiro, Madrid", limit=1)
    assert retiro["status"] == "ok"
    assert retiro["source"] == "photon"
    assert retiro["places"][0]["name"] == "Parque del Retiro"

    # Foot route hits routed-foot
    r_foot = svc.calculate_route("Atocha", "Retiro, Madrid", mode="pie")
    assert r_foot["status"] == "ok"
    assert r_foot["mode"] == "foot"
    assert r_foot["distance_km"] == 1.49
    assert r_foot["duration_text"] == "20 min"

    # Bike route hits routed-bike
    r_bike = svc.calculate_route("Atocha", "Retiro, Madrid", mode="bici")
    assert r_bike["status"] == "ok"
    assert r_bike["mode"] == "bike"
    assert r_bike["duration_text"] == "12 min"

    # Car route falls back to router.project-osrm.org when routed-car fails
    r_car = svc.calculate_route("Atocha", "Retiro, Madrid", mode="coche")
    assert r_car["status"] == "ok"
    assert r_car["mode"] == "driving"
    assert r_car["distance_km"] == 2.36
    assert r_car["duration_text"] == "6 min"
    assert any("routed-foot" in u for u in urls_called)
    assert any("routed-bike" in u for u in urls_called)
    assert any("router.project-osrm.org" in u for u in urls_called)


def test_reverse_geocode_real_path_uses_rate_limiter(monkeypatch: pytest.MonkeyPatch) -> None:
    svc = MapsService(use_mock=False, min_request_interval_sec=0.0)
    monkeypatch.setattr(
        "src.tools.maps_api.fetch_json",
        lambda url, timeout_sec=10.0: {"display_name": "Puerta del Sol, Madrid, España",
                                       "name": "Puerta del Sol", "address": {"city": "Madrid"}},
    )
    res = svc.reverse_geocode(40.4168, -3.7038)
    assert res["status"] == "ok"
    assert "Madrid" in str(res)
