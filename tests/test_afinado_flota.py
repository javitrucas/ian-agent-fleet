"""Afinado tras eval-v1: el atajo sin herramientas no contesta datos ni acciones, y no se pide permiso en texto."""

from src.agents.orchestrator import _ASKS_PERMISSION_RE, _CLAIMED_ACTION_RE, _GATED_ACTION_REQUEST_RE
from src.core.fast_router import FastPathRouter


def _route(text: str) -> str:
    dec = FastPathRouter(available_specialists={"graphics", "browser", "engineer"}).classify_deterministic(text)
    return dec.route_kind if dec else "llm"


def test_short_data_or_action_requests_skip_direct_chat() -> None:
    for text in ("¿qué tengo hoy?", "añade también tomates", "léeme el primero", "qué hay en la lista ahora?",
                 "bórralo", "tengo algo el jueves?"):
        assert _route(text) == "multi_agent", text


def test_small_talk_still_direct() -> None:
    for text in ("hola", "gracias!", "cuéntame un chiste", "qué opinas de la IA?"):
        assert _route(text) == "direct_chat", text


def test_claimed_action_detected() -> None:
    assert _CLAIMED_ACTION_RE.search("He añadido los tomates a tu lista de la compra.")
    assert _CLAIMED_ACTION_RE.search("Listo, te he apuntado la cita.")
    assert not _CLAIMED_ACTION_RE.search("Hoy hace sol en Cork.")


def test_permission_question_detected() -> None:
    assert _GATED_ACTION_REQUEST_RE.search("borra lo del dentista del martes que al final no voy")
    assert _ASKS_PERMISSION_RE.search("He localizado la cita. ¿Quieres que proceda a borrarla?")
    assert _ASKS_PERMISSION_RE.search("¿Lo borro?")
    assert not _ASKS_PERMISSION_RE.search("Queda pendiente de tu confirmación con el botón.")


def test_training_charts_fetch_data_first() -> None:
    router = FastPathRouter(available_specialists={"graphics", "browser", "engineer", "trainer"})
    for text in ("quiero ver mis kilómetros por semana en una gráfica de barras",
                 "gráfica de dispersión de distancia contra ritmo de mis carreras"):
        dec = router.classify_deterministic(text)
        assert dec is not None and dec.route_kind == "multi_agent" and dec.reason.startswith("data_plus_graphics"), text
