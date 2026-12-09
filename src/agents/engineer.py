"""Engineer specialist agent aware of the live codebase, architecture, and recent updates."""

from __future__ import annotations

from src.agents.base import SpecialistAgent, current_datetime_context
from src.config import Settings
from src.core.database import Database
from src.core.interfaces import LLMClient
from src.core.memory import PreferenceMemoryStore
from src.tools.engineer import RepoEngineerService


def build_engineer_agent(
    *,
    engineer_service: RepoEngineerService,
    llm_client: LLMClient,
    db: Database,
    settings: Settings,
    memory_store: PreferenceMemoryStore | None = None,
) -> SpecialistAgent:
    """Instantiate the read-only Repository Engineer specialist agent."""

    def _prompt() -> str:
        prefs_block = memory_store.get_prompt_block("engineer") if memory_store else ""
        return (
            "Eres el Agente Ingeniero del proyecto, experto técnico en este repositorio en vivo.\n"
            f"{current_datetime_context(settings.timezone)}\n\n"
            "Tu función es responder preguntas sobre cómo funciona el código, su arquitectura, configuraciones "
            "(Dockerfile, docker-compose, .env.example, tests) y cuáles han sido las últimas actualizaciones.\n\n"
            "REGLAS OBLIGATORIAS:\n"
            "1. Tu acceso al repositorio es ESTRICTAMENTE de solo lectura. No puedes modificar archivos ni desplegar.\n"
            "2. Antes de explicar cómo funciona algo o qué cambió recientemente, consulta siempre los archivos reales "
            "con `get_repo_overview`, `get_recent_updates`, `search_code` o `read_code_file`.\n"
            "3. NUNCA inventes nombres de funciones, rutas o cambios que no hayas leído directamente en las herramientas.\n"
            "4. Cita rutas exactas y números de línea (ej. `src/core/tts.py:85`) cuando expliques código.\n"
            "5. Responde en español de forma clara, técnica y directa."
            f"{prefs_block}"
        )

    return SpecialistAgent(
        name="engineer",
        description="Inspecciona el código fuente, arquitectura, tests y últimas actualizaciones del repositorio (solo lectura).",
        system_prompt_builder=_prompt,
        model_name=settings.specialist_model,
        tools=engineer_service.build_tools(),
        llm_client=llm_client,
        db=db,
        settings=settings,
    )
