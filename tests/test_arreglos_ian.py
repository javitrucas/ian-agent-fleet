"""Arreglos de Ian tras la evaluación: nombres con prefijo, router, guardas de respuesta, memoria de paquetes, higiene."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest

from src.agents.orchestrator import (
    _ASKS_PERMISSION_RE,
    _CLAIMED_ACTION_RE,
    _CLAIM_NUDGE,
    _CREATE_NUDGE,
    _DEPENDENT_ACTION_RE,
    _PROMISE_NUDGE,
    _PROMISE_RE,
    _SPEAKS_AS_USER_NUDGE,
    SessionToolkitMemory,
    _did_write,
    _launched_background,
    _speaks_as_user,
    clean_final_reply,
    resolve_orchestrator_tool,
)
from src.agents.toolkits import Toolkit
from src.core.fast_router import FastPathRouter
from src.core.interfaces import AgentExecutionResult, LLMTurnResult, ToolCallRequest, ToolExecutionRecord, ToolSpec
from src.factory import build_app_container
from tests.test_confirmation_gate import ian_tools
from tests.test_spotify_strava_agents import _make_test_settings, _ScriptedLLMClient


class _RecordingLLM(_ScriptedLLMClient):
    def __init__(self, responses: list[LLMTurnResult]) -> None:
        super().__init__(responses)
        self.offered: list[set[str]] = []
        self.seen_messages: list[list[Any]] = []

    def generate(self, *, tools: list[ToolSpec] | None = None, messages: list[Any] | None = None, **kwargs: Any) -> LLMTurnResult:
        self.offered.append({t.name for t in tools or []})
        self.seen_messages.append(list(messages or []))
        return super().generate(tools=tools, messages=messages or [], **kwargs)


def _call(name: str, args: dict[str, Any] | None = None, cid: str = "c") -> LLMTurnResult:
    return LLMTurnResult(text="", function_calls=[ToolCallRequest(id=cid, name=name, args=args or {})])


def _texts(messages: list[Any]) -> str:
    return " ".join(str(m.get("text", "")) for m in messages if isinstance(m, dict))


# ---------------------------------------------------------------- 1. nombres de herramientas


def _fake_toolkits() -> dict[str, Toolkit]:
    noop = lambda **_: {"status": "ok"}  # noqa: E731
    return {
        "agenda": Toolkit(id="agenda", label="Agenda", scope="calendar", summary="",
                          tools=[ToolSpec(name="list_events", description="", parameters={}, func=noop)]),
        "notas": Toolkit(id="notas", label="Notas", scope="librarian", summary="",
                         tools=[ToolSpec(name="read_note", description="", parameters={}, func=noop)]),
    }


def test_resolve_prefixed_and_package_names() -> None:
    tks = _fake_toolkits()
    assert resolve_orchestrator_tool("agenda:list_events", {"list_events"}, tks) == ("tool", "", "list_events")
    assert resolve_orchestrator_tool("agenda:list_events", set(), tks) == ("load_tool", "agenda", "list_events")
    assert resolve_orchestrator_tool("list_events", set(), tks) == ("load_tool", "agenda", "list_events")
    assert resolve_orchestrator_tool("agenda", set(), tks) == ("package", "agenda", "")
    assert resolve_orchestrator_tool("notas:leer_nota", set(), tks) == ("package", "notas", "")
    assert resolve_orchestrator_tool("inventada", set(), tks) == ("unknown", "", "")


def test_prefixed_tool_autoloads_package_and_runs(tmp_path: Path) -> None:
    container = build_app_container(_make_test_settings(tmp_path))
    try:
        llm = _RecordingLLM([_call("agenda:list_events"), LLMTurnResult(text="Tienes 2 cosas.")])
        container.orchestrator.llm_client = llm
        res = container.orchestrator.handle_user_message("s-pref", "Échale un ojo a lo mío, anda, por favor ya mismo")
        assert [t.tool_name for t in res.tools_executed] == ["list_events"]
        assert res.tools_executed[0].status == "ok"
        assert "list_events" in llm.offered[1]
    finally:
        container.db.close()


def test_bare_package_id_loads_it_and_lists_tools(tmp_path: Path) -> None:
    container = build_app_container(_make_test_settings(tmp_path))
    try:
        llm = _RecordingLLM([_call("musica"), _call("get_current_playback", cid="c2"), LLMTurnResult(text="Suena algo.")])
        container.orchestrator.llm_client = llm
        res = container.orchestrator.handle_user_message("s-pkg", "Échale un ojo a lo mío, anda, por favor ya mismo")
        first = res.tools_executed[0]
        assert first.tool_name == "musica" and "paquete_cargado" in first.result_preview
        assert "get_current_playback" in first.result_preview
        assert [t.tool_name for t in res.tools_executed][1] == "get_current_playback"
    finally:
        container.db.close()


def test_same_failing_call_three_times_stops_honestly(tmp_path: Path) -> None:
    container = build_app_container(_make_test_settings(tmp_path))
    try:
        llm = _RecordingLLM([
            _call("herramienta_fantasma", cid="a"),
            _call("herramienta_fantasma", cid="b"),
            _call("herramienta_fantasma", cid="c"),
            LLMTurnResult(text="No he podido hacerlo: esa herramienta no existe."),
            _call("herramienta_fantasma", cid="d"),
        ])
        container.orchestrator.llm_client = llm
        res = container.orchestrator.handle_user_message("s-loop", "Échale un ojo a lo mío, anda, por favor ya mismo")
        assert res.reply.startswith("No he podido hacerlo")
        assert len(res.tools_executed) == 3
        assert llm.offered[-1] == set()  # the honest answer is generated without tools
    finally:
        container.db.close()


# ---------------------------------------------------------------- 2. router


def _route(text: str):
    return FastPathRouter().classify_deterministic(text)


@pytest.mark.parametrize(
    ("text", "domain"),
    [
        ("¿va a llover el sábado en Cork?", "calendar"),
        ("bloquéame dos horas para estudiar", "calendar"),
        ("he dormido fatal esta semana, ¿por qué será?", "trainer"),
        ("acuérdate de que uso la talla M en camisetas", "memory"),
        ("pon algo de Rosalía", "music"),
        ("quiero escuchar temas tranquilos para concentrarme", "music"),
    ],
)
def test_router_catches_missing_domains(text: str, domain: str) -> None:
    dec = _route(text)
    assert dec is not None and domain in (dec.target_agent + dec.reason), (text, dec)


def test_router_weekday_adds_calendar_as_second_domain() -> None:
    dec = _route("¿cuánto gasté el martes en el súper?")
    assert dec is not None and dec.route_kind == "multi_agent"
    assert "finance" in dec.reason and "calendar" in dec.reason


@pytest.mark.parametrize("text", ["uy no, eran 25", "no, eran 30 euros", "me equivoqué, era el jueves", "corrige eso"])
def test_corrections_go_to_full_orchestrator(text: str) -> None:
    dec = _route(text)
    assert dec is not None and dec.route_kind == "multi_agent" and dec.reason == "followup_needs_context", (text, dec)


def test_time_plan_does_not_expose_schedule_tools(tmp_path: Path) -> None:
    container = build_app_container(_make_test_settings(tmp_path))
    try:
        if container.orchestrator.schedule_service is None:
            pytest.skip("sin servicio de tareas programadas")
        plan = {t.name for t in ian_tools(container, ["agenda"], lazy=True, query_text="el jueves a las 7 pádel con Luis")}
        assert "create_event" in plan and "create_schedule" not in plan
        auto = {t.name for t in ian_tools(container, [], lazy=True, query_text="todos los días a las 8 mándame el resumen")}
        assert "create_schedule" in auto
        prompt = container.orchestrator._build_orchestrator_prompt()
        assert "`create_schedule` es SOLO para automatizaciones" in prompt
    finally:
        container.db.close()


# ---------------------------------------------------------------- 3/5/6. regex y guardas


def test_claim_and_promise_regexes() -> None:
    assert _CLAIMED_ACTION_RE.search("Te he puesto la alarma.")
    assert _CLAIMED_ACTION_RE.search("Ya he lanzado la tarea.")
    assert _PROMISE_RE.search("Dame un momento y te lo traigo.")
    assert _PROMISE_RE.search("Te aviso en cuanto acabe, te aviso en 5 minutos.")
    assert _PROMISE_RE.search("Elias sigue trabajando en ello.")
    assert not _PROMISE_RE.search("Mañana tienes dentista a las 10.")


def test_write_and_background_detection() -> None:
    def rec(name: str, args: dict[str, Any] | None = None, preview: str = '{"status": "ok"}') -> ToolExecutionRecord:
        return ToolExecutionRecord(agent_name="orchestrator", tool_name=name, arguments=args or {}, result_preview=preview, status="ok")

    assert not _did_write([rec("list_events"), rec("cargar_herramientas"), rec("get_ci_runs")])
    assert _did_write([rec("create_event")])
    assert not _did_write([rec("create_event", preview='{"status": "error", "message": "x"}')])
    assert _launched_background([rec("delegate_to_browser", {"task": "x", "run_in_background": True})])
    assert _launched_background([rec("create_reminder")])
    assert not _launched_background([rec("delegate_to_browser", {"task": "x"})])


def test_speaks_as_user_detection() -> None:
    assert _speaks_as_user("Sí, por favor, elimínalos. Adelante con esos dos.", delegated=False)
    assert _speaks_as_user("Adelante, hazlo.", delegated=False)
    assert _speaks_as_user("Sí.", delegated=True)
    assert not _speaks_as_user("Sí.", delegated=False)
    assert not _speaks_as_user("Sí, mañana tienes dentista a las 10.", delegated=False)
    assert not _speaks_as_user("Por favor, dime a qué hora lo quieres.", delegated=False)


def test_permission_regex_extended() -> None:
    for text in ("¿Te va bien a las 18:00?", "¿A qué hora lo pongo?", "¿Lo apunto?", "¿Lanzo la tarea?",
                 "Solo tienes que confirmarme y lo hago."):
        assert _ASKS_PERMISSION_RE.search(text), text


def _run_guard_turn(tmp_path: Path, user_text: str, replies: list[LLMTurnResult]) -> tuple[AgentExecutionResult, _RecordingLLM]:
    container = build_app_container(_make_test_settings(tmp_path))
    try:
        llm = _RecordingLLM(replies)
        container.orchestrator.llm_client = llm
        return container.orchestrator.handle_user_message("s-guard", user_text), llm
    finally:
        container.db.close()


_NEUTRAL = "cuéntame qué opinas sobre lo que hablamos antes de la casa nueva"


def test_guard_claimed_action_without_tool(tmp_path: Path) -> None:
    res, llm = _run_guard_turn(tmp_path, _NEUTRAL, [
        LLMTurnResult(text="Ya he guardado la nota con tus ideas."),
        LLMTurnResult(text="Perdona: no he guardado nada todavía."),
    ])
    assert res.reply.startswith("Perdona")
    assert _CLAIM_NUDGE in _texts(llm.seen_messages[1])


def test_guard_empty_promise(tmp_path: Path) -> None:
    res, llm = _run_guard_turn(tmp_path, _NEUTRAL, [
        LLMTurnResult(text="Dame un momento y te lo traeré."),
        LLMTurnResult(text="Te lo resumo ahora mismo: …"),
    ])
    assert _PROMISE_NUDGE in _texts(llm.seen_messages[1])
    assert res.reply.startswith("Te lo resumo")


def test_guard_speaking_as_javi(tmp_path: Path) -> None:
    res, llm = _run_guard_turn(tmp_path, _NEUTRAL, [
        LLMTurnResult(text="Sí, por favor, elimínalos. Adelante con esos dos."),
        LLMTurnResult(text="Valencia pregunta si borra esos dos ficheros. ¿Le digo que sí?"),
    ])
    assert _SPEAKS_AS_USER_NUDGE in _texts(llm.seen_messages[1])
    assert res.reply.startswith("Valencia pregunta")


def test_guard_asks_time_instead_of_creating(tmp_path: Path) -> None:
    res, llm = _run_guard_turn(tmp_path, "ponme pádel el jueves por la tarde con Luis", [
        _call("list_events"),
        LLMTurnResult(text="¿A qué hora te viene bien?"),
        LLMTurnResult(text="Te lo he dejado a las 18:00."),
    ])
    assert _CREATE_NUDGE in _texts(llm.seen_messages[2])


def test_direct_chat_promise_escalates(tmp_path: Path) -> None:
    container = build_app_container(_make_test_settings(tmp_path))
    seen: list[bool] = []

    class _Scripted(_ScriptedLLMClient):
        def generate(self, **kwargs: Any) -> LLMTurnResult:
            direct = "MODO RESPUESTA DIRECTA" in str(kwargs.get("system_instruction") or "")
            seen.append(direct)
            if direct:
                return LLMTurnResult(text="¡Claro! Dame un momento y te aviso en 5 minutos.")
            return LLMTurnResult(text="Respuesta con herramientas.")

    try:
        container.orchestrator.llm_client = _Scripted([])
        res = container.orchestrator.handle_user_message("s-dc", "hola")
        assert seen[0] is True and False in seen[1:]
        assert res.reply == "Respuesta con herramientas."
    finally:
        container.db.close()


# ---------------------------------------------------------------- 4. reglas del prompt


def test_prompt_rules_present(tmp_path: Path) -> None:
    container = build_app_container(_make_test_settings(tmp_path))
    try:
        prompt = container.orchestrator._build_orchestrator_prompt()
        for snippet in ("Nunca rellenes datos", "load_expenses_as_dataset", "Nunca pidas a Javi un CSV",
                        "cita la URL", "anterior a la fecha actual", "Nunca respondas en nombre de Javi",
                        "última lista"):
            assert snippet in prompt, snippet
        browser = container.orchestrator.browser_agent
        if browser is not None:
            assert "URL de la que sale cada dato" in browser.system_prompt_builder()
    finally:
        container.db.close()


# ---------------------------------------------------------------- 7. cadenas «busca y guarda»


def test_dependent_chain_forces_foreground(tmp_path: Path) -> None:
    assert _DEPENDENT_ACTION_RE.search("busca vuelos a Roma y guárdalo en una nota")
    assert not _DEPENDENT_ACTION_RE.search("busca vuelos a Roma para el finde")
    container = build_app_container(_make_test_settings(tmp_path))
    try:
        orch = container.orchestrator
        if orch.browser_agent is None:
            pytest.skip("sin Elias")
        orch.settings = dataclasses.replace(orch.settings, use_mock_llm=False)
        calls: list[str] = []

        class _FakeElias:
            name = "browser"
            model_name = "fake"

            def run(self, **kwargs: Any) -> AgentExecutionResult:
                calls.append(kwargs["task"])
                return AgentExecutionResult(reply="Vuelo a 80 €", agents_used=["browser"])

        orch.browser_agent = _FakeElias()  # type: ignore[assignment]
        tools = {t.name: t for t in ian_tools(container, [], lazy=True, query_text="busca vuelos a Roma y guárdalo en una nota")}
        from src.tools.graphics import current_artifacts_var

        tok = current_artifacts_var.set([])
        try:
            out = tools["delegate_to_browser"].func(task="vuelos a Roma", run_in_background=True)
        finally:
            current_artifacts_var.reset(tok)
        assert out.get("status") != "background_started" and out["reply"] == "Vuelo a 80 €"
        assert calls == ["vuelos a Roma"]
    finally:
        container.db.close()


# ---------------------------------------------------------------- 8. memoria de paquetes por sesión


def test_session_toolkit_memory_ttl_and_cap() -> None:
    now = [0.0]
    mem = SessionToolkitMemory(ttl_sec=60, max_packages=3, clock=lambda: now[0])
    mem.remember("a", ["agenda", "notas", "finanzas", "musica"])
    assert mem.recall("a") == ["agenda", "notas", "finanzas"]
    assert mem.recall("b") == []
    now[0] = 61
    assert mem.recall("a") == []
    mem.remember("a", ["agenda"])
    mem.remember("a", [])
    assert mem.recall("a") == []


def test_followup_turn_preloads_previous_packages(tmp_path: Path) -> None:
    container = build_app_container(_make_test_settings(tmp_path))
    try:
        llm = _RecordingLLM([LLMTurnResult(text="Mañana tienes dentista."), LLMTurnResult(text="¿Cuál de ellos?")])
        container.orchestrator.llm_client = llm
        container.orchestrator.handle_user_message("s-follow", "¿Qué tengo mañana en el calendario?")
        container.orchestrator.handle_user_message("s-follow", "y el de después qué era exactamente, el segundo")
        assert "list_events" in llm.offered[1]
        # Another session does not inherit them.
        llm2 = _RecordingLLM([LLMTurnResult(text="Hola.")])
        container.orchestrator.llm_client = llm2
        container.orchestrator.handle_user_message("s-other", "y el de después qué era exactamente, el segundo")
        assert "list_events" not in llm2.offered[0]
    finally:
        container.db.close()


# ---------------------------------------------------------------- 9. higiene de la salida


def test_clean_final_reply_strips_tool_json_and_placeholders() -> None:
    raw = (
        "Aquí tienes tu semana:\n"
        '{"status": "ok", "events": [{"title": "Dentista", "start": "2026-12-16T10:00"}]}\n'
        "![gráfica](https://via.placeholder.com/600x400)\n"
        "Mañana tienes dentista."
    )
    out = clean_final_reply(raw, "qué tengo esta semana")
    assert "{" not in out and "placeholder" not in out
    assert out.startswith("Aquí tienes tu semana:") and out.endswith("Mañana tienes dentista.")


def test_clean_final_reply_keeps_code_when_asked() -> None:
    raw = 'Este es el JSON:\n```json\n{"a": 1, "b": [1, 2, 3], "c": "xyz"}\n```'
    assert clean_final_reply(raw, "pásame el json de la config") == raw
    assert "```" not in clean_final_reply(raw + "\nListo.", "qué tal la config")


def test_clean_final_reply_leaves_normal_text() -> None:
    text = "Tienes 3 eventos [dentista, pádel y cena] y ![foto](https://misitio.es/a.png)."
    assert clean_final_reply(text, "agenda") == text
