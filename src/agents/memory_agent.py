"""Memory / Learning specialist agent that extracts user preferences and updates Obsidian memory."""

from __future__ import annotations

import logging
import re

from src.agents.base import SpecialistAgent, current_datetime_context
from src.config import Settings
from src.core.database import Database
from src.core.interfaces import LLMClient
from src.core.memory import PreferenceMemoryStore

logger = logging.getLogger(__name__)

# Heuristic triggers so background memory extraction only runs when user expresses preferences/feedback
_MEMORY_CUE_RE = re.compile(
    r"\b(prefiero|mejor así|mejor en|a partir de ahora|siempre que|nunca me|recuerda que|"
    r"ten en cuenta|cuenta como|me gusta que|no me gusta|en vez de|cuando pregunte|"
    r"por defecto|de manera general|fricción|friccion|aprendizaje)\b",
    re.IGNORECASE,
)


def should_observe_turn(user_text: str) -> bool:
    """Return True when the user's message likely contains a preference, correction, or style cue."""
    return bool(_MEMORY_CUE_RE.search(user_text or ""))


def build_memory_agent(
    *,
    memory_store: PreferenceMemoryStore,
    llm_client: LLMClient,
    db: Database,
    settings: Settings,
) -> SpecialistAgent:
    """Instantiate the Memory / Continuous Learning specialist agent."""

    def _prompt() -> str:
        return (
            "Eres el Agente de Memoria y Aprendizaje continuo de la flota de agentes.\n"
            f"{current_datetime_context(settings.timezone)}\n\n"
            "Tu misión es analizar mensajes o fragmentos de conversación del usuario y extraer ÚNICAMENTE "
            "preferencias duraderas, correcciones de comportamiento o formatos deseados (por ejemplo: "
            "'cuando pregunte por el calendario de forma general, mostrar vista semanal', "
            "'contar Inversión como ahorro', 'usar tono directo', etc.).\n\n"
            "REGLAS:\n"
            "1. Consulta primero `list_active_preferences` para ver las reglas ya guardadas.\n"
            "2. Si una nueva preferencia actualiza o contradice una anterior, reutiliza exactamente el mismo "
            "`pref_key` con `save_preference` (así la regla más reciente sustituye a la antigua) o llama a "
            "`supersede_preference`.\n"
            "3. NO guardes hechos puntuales de un solo día (ej. 'hoy como pizza'); guarda solo hábitos/preferencias.\n"
            "4. Si no hay ninguna preferencia nueva o cambio que aprender, responde brevemente sin modificar nada.\n"
            "5. Responde en español de forma concisa."
        )

    return SpecialistAgent(
        name="memory",
        description="Observa conversaciones, extrae preferencias duraderas y las guarda/actualiza en Obsidian.",
        system_prompt_builder=_prompt,
        model_name=settings.specialist_model,
        tools=memory_store.build_tools(),
        llm_client=llm_client,
        db=db,
        settings=settings,
    )
