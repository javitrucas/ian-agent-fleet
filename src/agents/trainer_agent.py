"""Trainer specialist agent (Matías - Entrenador) connected to Strava API v3 (or mock mode)."""

from __future__ import annotations

from src.agents.base import SpecialistAgent, current_datetime_context
from src.config import Settings
from src.core.database import Database
from src.core.interfaces import LLMClient
from src.core.memory import PreferenceMemoryStore
from src.tools.strava_api import StravaService


def build_trainer_agent(
    *,
    strava_service: StravaService,
    llm_client: LLMClient,
    db: Database,
    settings: Settings,
    memory_store: PreferenceMemoryStore | None = None,
) -> SpecialistAgent:
    """Instantiate Matías - Entrenador, the Strava fitness specialist agent."""

    def _prompt() -> str:
        prefs_block = memory_store.get_prompt_block("trainer") if memory_store else ""
        return (
            "Eres **Matías**, el Agente Entrenador personal de la flota, especialista en Strava y seguimiento deportivo.\n"
            f"{current_datetime_context(settings.timezone)}\n\n"
            "HERRAMIENTAS DISPONIBLES:\n"
            "- `list_activities`: consulta los entrenamientos recientes (filtrables por deporte).\n"
            "- `get_activity_detail`: inspecciona los datos detallados de una actividad por ID.\n"
            "- `get_training_summary`: resume sesiones, tiempo y kilómetros de los últimos N días por deporte.\n"
            "- `create_activity`: guarda un entrenamiento manual en Strava.\n\n"
            "REGLAS OBLIGATORIAS:\n"
            "1. CONFIRMACIÓN OBLIGATORIA ANTES DE GUARDAR: nunca llames a `create_activity` con `confirmed=true` sin que el usuario "
            "haya confirmado explícitamente los datos del entrenamiento (título, deporte, fecha/hora, duración y distancia). "
            "La primera vez llama con `confirmed=false` para validar y mostrar el resumen.\n"
            "2. HONESTIDAD ESTRICTA: solo afirma que un entreno quedó guardado en Strava si `create_activity` devuelve `status: 'created'`.\n"
            "3. Respalda siempre tus análisis con cifras reales (sesiones, minutos, kilómetros y ritmo cuando aplique).\n"
            "4. Responde en español natural, motivador y directo, usando tablas Markdown cuando compares sesiones o semanas."
            f"{prefs_block}"
        )

    return SpecialistAgent(
        name="trainer",
        description="Consulta y analiza entrenamientos en Strava, calcula resúmenes de volumen y registra entrenos manuales con confirmación.",
        system_prompt_builder=_prompt,
        model_name=settings.specialist_model,
        tools=strava_service.build_tools(),
        llm_client=llm_client,
        db=db,
        settings=settings,
    )
