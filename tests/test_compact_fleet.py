"""Compact fleet: Ian with tool packages + Natalia, Elias and Valencia, all able to fan out subagents."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

from src.core.interfaces import AgentExecutionResult, LLMTurnResult, ToolCallRequest, ToolSpec
from src.factory import build_app_container
from tests.test_confirmation_gate import ian_tools
from tests.test_spotify_strava_agents import _make_test_settings, _ScriptedLLMClient


class _RecordingLLM(_ScriptedLLMClient):
    """Scripted LLM that also records the tool names offered on each call."""

    def __init__(self, responses: list[LLMTurnResult]) -> None:
        super().__init__(responses)
        self.offered: list[set[str]] = []
        self.prompts: list[str] = []

    def generate(self, *, tools: list[ToolSpec] | None = None, system_instruction: str = "", **kwargs: Any) -> LLMTurnResult:
        self.offered.append({t.name for t in tools or []})
        self.prompts.append(system_instruction)
        return super().generate(tools=tools, system_instruction=system_instruction, **kwargs)


def test_ian_loads_a_package_mid_turn_and_uses_it(tmp_path: Path) -> None:
    container = build_app_container(_make_test_settings(tmp_path))
    try:
        llm = _RecordingLLM(
            [
                LLMTurnResult(
                    text="",
                    function_calls=[ToolCallRequest(id="c1", name="cargar_herramientas", args={"paquetes": ["musica"]})],
                ),
                LLMTurnResult(text="", function_calls=[ToolCallRequest(id="c2", name="get_current_playback", args={})]),
                LLMTurnResult(text="Suena Midnight City."),
            ]
        )
        container.orchestrator.llm_client = llm
        # No domain keywords → nothing preloaded, Ian decides to load «musica» itself.
        res = container.orchestrator.handle_user_message("s-load", "Oye, ponme al día de lo que tengo puesto ahora")
        assert "get_current_playback" not in llm.offered[0]
        assert "get_current_playback" in llm.offered[1]
        assert [t.tool_name for t in res.tools_executed] == ["cargar_herramientas", "get_current_playback"]
        assert res.agents_used == ["orchestrator"]
        assert "Midnight City" in res.reply
    finally:
        container.db.close()


def test_router_preloads_packages_and_their_rules(tmp_path: Path) -> None:
    container = build_app_container(_make_test_settings(tmp_path))
    try:
        llm = _RecordingLLM([LLMTurnResult(text="Tienes 2 eventos.")])
        container.orchestrator.llm_client = llm
        container.orchestrator.handle_user_message("s-pre", "¿Qué tengo mañana en el calendario?")
        assert "list_events" in llm.offered[0]
        assert "summarize_expenses" not in llm.offered[0]  # only what the message needs
        assert "PAQUETE «agenda»" in llm.prompts[0]
        assert "PAQUETE «finanzas»" not in llm.prompts[0]
    finally:
        container.db.close()


def test_unknown_package_is_reported() -> None:
    from tests.test_web_api import _make_settings

    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        container = build_app_container(_make_settings(Path(tmp)))
        try:
            load = next(t for t in ian_tools(container) if t.name == "cargar_herramientas")
            out = load.func(paquetes=["frances"])
            assert out["status"] == "error" and "agenda" in out["disponibles"]
        finally:
            container.db.close()


def test_parallel_subagents_run_concurrently_and_are_capped(tmp_path: Path, monkeypatch) -> None:
    import src.agents.subagents as sub_mod

    running = {"now": 0, "max": 0}
    lock = threading.Lock()

    class SlowAgent:
        def __init__(self, **_kwargs: Any) -> None:
            pass

        def run(self, **_kwargs: Any) -> AgentExecutionResult:
            with lock:
                running["now"] += 1
                running["max"] = max(running["max"], running["now"])
            time.sleep(0.2)
            with lock:
                running["now"] -= 1
            return AgentExecutionResult(reply="hecho")

    monkeypatch.setattr(sub_mod, "SpecialistAgent", SlowAgent)
    container = build_app_container(_make_test_settings(tmp_path))
    try:
        launch = next(t for t in ian_tools(container, lazy=False) if t.name == "lanzar_subagentes")
        out = launch.func(tareas=[{"rol": f"r{i}", "mision": f"m{i}"} for i in range(6)])
        assert len(out["resultados"]) == 4 and "aviso" in out
        assert running["max"] >= 2, "deben ejecutarse a la vez"
    finally:
        container.db.close()


def test_team_agents_can_fan_out_with_their_own_safe_tools(tmp_path: Path, monkeypatch) -> None:
    import src.agents.subagents as sub_mod

    seen: list[set[str]] = []

    class FakeAgent:
        def __init__(self, **kwargs: Any) -> None:
            seen.append({t.name for t in kwargs["tools"]})

        def run(self, **_kwargs: Any) -> AgentExecutionResult:
            return AgentExecutionResult(reply="ok")

    monkeypatch.setattr(sub_mod, "SpecialistAgent", FakeAgent)
    container = build_app_container(_make_test_settings(tmp_path))
    try:
        specs = container.orchestrator.specialists
        for agent_id in ("graphics", "browser", "engineer"):
            assert agent_id in specs

        # Natalia: subagents can analyse and chart (sandboxed), one chart each.
        natalia_launch = specs["graphics"]._tool_map["lanzar_subagentes"]
        natalia_launch.func(tareas=[{"rol": "Gráfica 1", "mision": "barras"}, {"rol": "Gráfica 2", "mision": "líneas"}])
        assert {"run_python_analysis", "analyze_data", "create_visual_artifact"} <= seen[0]
        assert "lanzar_subagentes" not in seen[0]

        # Elias: subagents search and read pages, but never drive the shared browser tab.
        seen.clear()
        if "browser" in specs:
            specs["browser"]._tool_map["lanzar_subagentes"].func(tareas=[{"rol": "Precios", "mision": "busca"}])
            assert {"web_search", "read_web_page"} <= seen[0]
            assert not any(name.startswith("browser_") for name in seen[0])
            assert "handoff_to_user" not in seen[0]
    finally:
        if container.browser_service is not None:
            container.browser_service.shutdown()
        container.db.close()


def test_teacher_is_gone(tmp_path: Path) -> None:
    import importlib.util

    container = build_app_container(_make_test_settings(tmp_path))
    try:
        assert importlib.util.find_spec("src.agents.teacher_agent") is None
        assert importlib.util.find_spec("src.core.flashcards") is None
        names = {t.name for t in ian_tools(container, list(container.orchestrator.toolkits), lazy=False)}
        assert not {"add_flashcards", "get_due_cards", "delete_deck"} & names
    finally:
        container.db.close()
