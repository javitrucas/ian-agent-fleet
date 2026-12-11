"""Charla directa sin herramientas no debe prometer acciones; la ubicación sale del GPS del navegador."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from src.core.client_location import clear_client_locations, set_client_location
from src.core.fast_router import FastPathRouter
from src.core.interfaces import LLMTurnResult
from src.factory import build_app_container
from src.tools.calendar_api import current_session_var
from src.tools.maps_api import MapsService
from tests.test_llm_router import _make_settings


@pytest.mark.parametrize("text", ["preguntale", "pregúntale", "vale, hazlo", "y mañana?", "¿Y el jueves?", "¡Dale!"])
def test_short_followups_are_not_tool_less_chat(text: str) -> None:
    decision = FastPathRouter().classify_deterministic(text)
    assert decision is not None and decision.route_kind != "direct_chat", (text, decision)


@pytest.mark.parametrize("text", ["cual es mi ubicacion actual?", "¿dónde estoy?"])
def test_location_questions_go_to_claudia(text: str) -> None:
    decision = FastPathRouter().classify_deterministic(text)
    assert decision is not None and decision.target_agent == "calendar"


@pytest.mark.parametrize("text", ["hola", "gracias", "¿quién eres?"])
def test_smalltalk_stays_direct(text: str) -> None:
    decision = FastPathRouter().classify_deterministic(text)
    assert decision is not None and decision.route_kind == "direct_chat"


def test_direct_chat_escalates_instead_of_promising(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))
    calls: list[bool] = []

    class _Scripted:
        def make_user_message(self, text: str) -> dict[str, Any]:
            return {"role": "user", "text": text}

        def make_model_message(self, text: str, raw_content: Any = None) -> dict[str, Any]:
            return {"role": "model", "text": text}

        def make_tool_results_message(self, calls_: Any, results: Any) -> dict[str, Any]:
            return {"role": "tool", "results": results}

        def generate(self, **kwargs: Any) -> LLMTurnResult:
            direct = "MODO RESPUESTA DIRECTA" in str(kwargs.get("system_instruction") or "")
            calls.append(direct)
            if direct:
                on_token = kwargs.get("on_token")
                if on_token:
                    on_token("[[ESC")
                    on_token("ALAR]]")
                return LLMTurnResult(text="[[ESCALAR]]")
            return LLMTurnResult(text="Respuesta del orquestador con herramientas.")

    try:
        container.orchestrator.llm_client = _Scripted()
        events: list[dict[str, Any]] = []
        res = container.orchestrator.handle_user_message("web:t", "cuéntame algo", events.append)
        assert calls[0] is True and False in calls[1:], calls
        assert "ESCALAR" not in res.reply
        assert not any("ESCALAR" in str(e.get("delta", "")) for e in events if e.get("type") == "token")
    finally:
        container.db.close()


def test_user_location_tool_uses_browser_gps_only(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_client_locations()
    svc = MapsService(use_mock=True, min_request_interval_sec=0.0)
    token = current_session_var.set("web:loc")
    try:
        assert svc.get_user_current_location()["status"] == "unavailable"
        assert set_client_location("web:loc", {"latitude": 999, "longitude": 0}) is None
        set_client_location("web:loc", {"latitude": 40.4153, "longitude": -3.6844, "accuracy_m": 30})
        res = svc.get_user_current_location()
        assert res["status"] == "ok" and res["place"] == "Parque del Retiro, Madrid"
        assert res["accuracy_m"] == 30
    finally:
        current_session_var.reset(token)
        clear_client_locations()
