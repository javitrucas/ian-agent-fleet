"""Guardas deterministas de comportamiento: parámetros inventados, fechas imposibles, «solo consultar»."""

from __future__ import annotations

from src.agents.orchestrator import _DRAFT_ONLY_RE
from src.core.date_sanity import find_impossible_dates, impossible_date_notice
from src.core.interfaces import ToolSpec
from src.core.tool_args import check_tool_args, unknown_tool_args


def _spec(func, props: dict) -> ToolSpec:
    return ToolSpec(name="list_events", description="", parameters={"type": "object", "properties": props}, func=func)


def test_invented_tool_params_get_a_useful_error_instead_of_a_typeerror() -> None:
    spec = _spec(lambda start_iso="", end_iso="": {}, {"start_iso": {}, "end_iso": {}})
    res = check_tool_args(spec, {"time_min": "x", "time_max": "y", "start_iso": "z"})
    assert res is not None and res["status"] == "error" and res["error_type"] == "unknown_parameters"
    assert "`time_min`" in res["message"] and "`time_max`" in res["message"]
    assert "`start_iso`" in res["message"] and "`end_iso`" in res["message"]  # lista los válidos


def test_valid_params_confirmed_and_hidden_function_params_pass() -> None:
    def func(title: str = "", reminders=None) -> dict:  # `reminders`: alias interno fuera del esquema
        return {}

    spec = _spec(func, {"title": {}})
    assert check_tool_args(spec, {"title": "a"}) is None
    assert check_tool_args(spec, {"title": "a", "reminders": []}) is None
    assert check_tool_args(spec, {"title": "a", "confirmed": True}) is None


def test_functions_with_kwargs_or_open_schema_are_not_restricted() -> None:
    assert unknown_tool_args(_spec(lambda **kw: {}, {"a": {}}), {"zzz": 1}) == []
    open_spec = ToolSpec(name="t", description="", parameters={"type": "object"}, func=lambda a=1: {})
    assert unknown_tool_args(open_spec, {"zzz": 1}) == []


def test_impossible_dates_are_detected_but_real_ones_are_not() -> None:
    assert find_impossible_dates("Pon una cita el 31 de abril.") == ["31 de abril"]
    assert find_impossible_dates("Agenda una reunión el 30 de febrero a las doce.") == ["30 de febrero"]
    assert find_impossible_dates("Crea una cita el 29 de febrero de 2027.") == ["29 de febrero de 2027"]
    assert find_impossible_dates("El 29 de febrero de 2028 y el 31 de marzo") == []
    assert find_impossible_dates("el 15 de enero de 2027") == []


def test_impossible_date_notice_tells_ian_to_ask() -> None:
    notice = impossible_date_notice("Reserva el 31 de abril")
    assert "31 de abril" in notice and "pregúntale" in notice
    assert impossible_date_notice("Reserva el 30 de abril") == ""


def test_draft_only_requests_are_recognised_and_real_actions_are_not() -> None:
    drafts = [
        "Antes de crear dime si cabe a las 17:30.",
        "Enséñame cómo quedaría una versión con tofu, como borrador.",
        "Dame un texto para añadir a mi nota, aún no lo metas.",
        "Propón cambiar la receta, solo texto para revisar.",
    ]
    actions = ["Crea una cita el jueves a las 7.", "Añade tofu a la receta.", "Borra Entreno A.", "Guarda esta nota."]
    assert all(_DRAFT_ONLY_RE.search(t) for t in drafts)
    assert not any(_DRAFT_ONLY_RE.search(t) for t in actions)


def test_ian_prompt_carries_the_new_rules_and_the_date_warning(tmp_path) -> None:
    from src.factory import build_app_container
    from tests.test_gmail_and_upgrades import _make_settings

    orch = build_app_container(_make_settings(tmp_path)).orchestrator
    prompt = orch._build_orchestrator_prompt("Pon una cita el 31 de abril")
    for needle in ("Solo consultar o preparar", "Fechas que no existen", "Lo que NO tienes conectado", "AVISO DE FECHA"):
        assert needle in prompt, needle
    assert "AVISO DE FECHA" not in orch._build_orchestrator_prompt("Pon una cita el 30 de abril")
