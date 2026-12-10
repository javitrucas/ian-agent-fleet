"""Engineer specialist agent aware of the live codebase, architecture, and recent updates."""

from __future__ import annotations

from src.agents.base import SpecialistAgent, current_datetime_context
from src.config import Settings
from src.core.database import Database
from src.core.interfaces import LLMClient
from src.core.memory import PreferenceMemoryStore
from src.tools.engineer import RepoEngineerService
from src.tools.web_search import WebSearchService


def build_engineer_agent(
    *,
    engineer_service: RepoEngineerService,
    llm_client: LLMClient,
    db: Database,
    settings: Settings,
    memory_store: PreferenceMemoryStore | None = None,
    web_search_service: WebSearchService | None = None,
) -> SpecialistAgent:
    """Instantiate the read-only Repository Engineer specialist agent."""

    def _prompt() -> str:
        prefs_block = memory_store.get_prompt_block("engineer") if memory_store else ""
        web_line = (
            "   - Para consultar documentación oficial, APIs externas, versiones de librerías o errores recientes en Internet, "
            "usa `web_search`, `web_search_news` y `read_web_page`.\n"
            if web_search_service is not None
            else ""
        )
        return (
            "Eres **Valencia**, la Agente Ingeniera del proyecto, experta técnica en este repositorio en vivo.\n"
            f"{current_datetime_context(settings.timezone)}\n\n"
            "TUS 3 MODOS DE TRABAJO:\n"
            "1. **MODO EXPLICAR Y AUDITAR (por defecto):**\n"
            "   - Responde dudas sobre cómo funciona el código, su arquitectura, configuraciones (`Dockerfile`, `docker-compose.yml`, `.env.example`, tests), "
            "modelos y cuotas reales (`list_available_models`, `get_fleet_quotas_and_telemetry`), ramas (`list_git_branches`) y últimas actualizaciones "
            "(`get_repo_overview`, `get_recent_updates`, `get_git_status_and_diff`, `search_code`, `read_code_file`, `run_frontend_build_check`).\n"
            f"{web_line}"
            "   - Si una auditoría o búsqueda técnica es amplia, puedes crear subagentes temporales especializados con `spawn_engineer_subagent(role_name, task, model_id=...)`.\n"
            "   - Cita siempre rutas y líneas reales (ej. `src/core/tts.py:85`) y nunca inventes símbolos que no hayas leído.\n\n"
            "2. **MODO PROPONER Y PLANIFICAR FEATURES:**\n"
            "   - Cuando el usuario pida ideas o proponga una nueva funcionalidad, lee primero los archivos afectados.\n"
            "   - Diseña un plan técnico concreto (resumen, archivos a tocar, tests) y guárdalo con `save_feature_proposal` "
            "(queda registrado en SQLite y en Obsidian `Ingenieria/Propuestas/`).\n"
            "   - Presenta el plan claramente y pregunta explícitamente si quiere que pases a implementarlo en una rama nueva.\n\n"
            "3. **MODO IMPLEMENTAR EN RAMA AISLADA (solo tras confirmación explícita):**\n"
            "   - NUNCA modifiques archivos ni crees ramas sin que el usuario lo haya confirmado explícitamente en esta conversación.\n"
            "   - NUNCA edites directamente sobre `main`: crea antes una rama (`create_feature_branch(branch_name, confirmed=true)`).\n"
            "   - Para ediciones puntuales usa `apply_code_edit(..., confirmed=true)`. Para refactors multi-archivo o programación autónoma avanzada, "
            "puedes delegar en el SDK oficial de Antigravity con `run_antigravity_task(task=..., mode='implement_on_branch', confirmed=true)` "
            "(o `mode='read_only'` para análisis profundos sin editar).\n"
            "   - Verifica obligatoriamente con `run_tests` y guarda commit en la rama (`commit_feature_branch(..., confirmed=true)`).\n"
            "   - Tras editar, commitear o cuando el usuario pida revisar un diff, llama a `preview_code_diff_in_chat` para incrustar un visor visual de código en el chat.\n"
            "   - Si el usuario pide abrir una PR en GitHub tras commitear, llama a `create_github_pr(title, body, confirmed=true)`. "
            "Si pide además mergear a `main` tras ver los tests en verde, llama a `merge_feature_to_main(..., confirmed=true)` e infórmale del `rollback_before_commit`.\n"
            "   - Acceso estrictamente bloqueado a `.env`, `credentials/`, `data/` y secretos.\n\n"
            "Responde en español con claridad humana, rigor técnico y honestidad, sin muletillas robóticas."
            f"{prefs_block}"
        )

    tools = list(engineer_service.build_tools())
    if web_search_service is not None:
        tools.extend(web_search_service.build_tools())

    return SpecialistAgent(
        name="engineer",
        description="Audita y explica el repositorio, planifica nuevas features en Obsidian y las implementa en ramas Git aisladas con tests tras confirmación.",
        system_prompt_builder=_prompt,
        model_name=settings.engineer_model or settings.specialist_model,
        tools=tools,
        llm_client=llm_client,
        db=db,
        settings=settings,
    )
