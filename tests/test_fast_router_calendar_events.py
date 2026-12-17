"""«entreno» como título de un evento no debe mandar la agenda al agente de entrenos."""

from __future__ import annotations

import pytest

from src.core.fast_router import FastPathRouter

ROUTER = FastPathRouter()


def _route(text: str):
    decision = ROUTER.classify_deterministic(text)
    assert decision is not None, text
    return decision


@pytest.mark.parametrize(
    "text",
    [
        "Borra Entreno B, tengo dos con ese nombre.",
        "Cancela el entreno del jueves, no toques el compartido.",
        "Mueve mi entreno a las ocho.",
        "Prepara borrar el entreno de mañana.",
        "Mira qué entrenos tengo mañana.",
        "Busca los dos entrenos del calendario.",
        "Crea correr el viernes de 7 a 8.",
        "Bloquéame el gimnasio el martes a las siete.",
    ],
)
def test_sport_word_as_event_title_goes_to_calendar(text: str) -> None:
    decision = _route(text)
    assert (decision.route_kind, decision.target_agent) == ("single_agent", "calendar"), (text, decision)


@pytest.mark.parametrize(
    "text",
    [
        "Cómo fue mi entreno de ayer en Strava?",
        "Cuántos km corrí esta semana según Garmin?",
        "Cómo va mi sueño y mi HRV?",
        "Cuántas sentadillas hice en el último entreno?",
        "Dime mi ritmo medio en las tiradas largas.",
    ],
)
def test_real_sport_data_still_goes_to_trainer(text: str) -> None:
    decision = _route(text)
    assert (decision.route_kind, decision.target_agent) == ("single_agent", "trainer"), (text, decision)


def test_music_for_training_is_not_a_calendar_request() -> None:
    decision = _route("Pon música para entrenar")
    assert decision.target_agent != "calendar"


@pytest.mark.parametrize(
    "text",
    [
        "Abre el acta de la reunión.",
        "Muéstrame el contenido actual.",
        "Revisa los adjuntos de la nota.",
        "Dame los dos importes comparables.",
        "Resume el acuerdo del acta.",
    ],
)
def test_short_data_requests_never_go_to_toolless_direct_chat(text: str) -> None:
    decision = _route(text)
    assert decision.route_kind != "direct_chat", (text, decision)


@pytest.mark.parametrize("text", ["Hola", "Gracias", "Qué tal", "Adiós"])
def test_greetings_stay_direct_chat(text: str) -> None:
    assert _route(text).route_kind == "direct_chat"


def test_distance_to_destination_also_loads_maps_domain() -> None:
    decision = _route("Dame los km al destino.")
    assert "calendar" in decision.reason


@pytest.mark.parametrize(
    "text",
    ["Borra Presupuesto.", "Elimina la nota del presupuesto del viaje", "Mueve el Presupuesto de la reforma a Archivo"],
)
def test_budget_as_note_title_goes_to_librarian(text: str) -> None:
    assert _route(text).target_agent == "librarian"


@pytest.mark.parametrize(
    "text",
    ["Cuánto llevo del presupuesto de este mes?", "Dime mi presupuesto en euros", "Borra los gastos de ayer"],
)
def test_budget_as_money_stays_in_finance(text: str) -> None:
    assert _route(text).target_agent == "finance"
