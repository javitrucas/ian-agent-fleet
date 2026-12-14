"""Trainer & Gym specialist agent (Matías - Entrenador) connected to Strava API v3, Open-Meteo, and Obsidian Gimnasio/."""

from __future__ import annotations

from typing import Any

from src.agents.base import SpecialistAgent, current_datetime_context
from src.config import Settings
from src.core.database import Database
from src.core.interfaces import LLMClient, ToolSpec
from src.core.memory import PreferenceMemoryStore
from src.tools.garmin_api import GarminService
from src.tools.obsidian import ObsidianVaultService
from src.tools.strava_api import StravaService
from src.tools.weather_api import WeatherService


def _build_gym_vault_tools(vault_service: ObsidianVaultService) -> list[ToolSpec]:
    def list_gym_notes(query: str = "") -> dict[str, Any]:
        clean_q = (query or "").strip()
        if clean_q:
            return vault_service.search_notes(query=clean_q, folders=["Gimnasio"])
        return vault_service.list_notes(folder="Gimnasio")

    def read_gym_note(relative_path: str) -> dict[str, Any]:
        rel = (relative_path or "").strip().lstrip("/")
        if not rel.startswith("Gimnasio/"):
            rel = f"Gimnasio/{rel}"
        return vault_service.read_note(rel)

    def save_gym_note(
        title: str,
        content: str,
        tags: list[str] | None = None,
        summary: str = "",
        mode: str = "append_dated_section",
    ) -> dict[str, Any]:
        clean_tags = list(tags or ["gimnasio", "entrenamiento"])
        if "gimnasio" not in [t.lower().lstrip("#") for t in clean_tags]:
            clean_tags.insert(0, "gimnasio")
        return vault_service.upsert_note(
            folder="Gimnasio",
            title=title,
            content=content,
            tags=clean_tags,
            summary=summary or "Registro de entrenamiento / rutina en Gimnasio/",
            mode=mode,
        )

    return [
        ToolSpec(
            name="list_gym_notes",
            description="Lista o busca notas de rutinas, marcas PR o entrenamientos dentro de la carpeta `Gimnasio/` de Obsidian.",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Filtro opcional (ej. 'hyrox', 'pierna', 'banca'). Vacío lista todas."}
                },
            },
            func=list_gym_notes,
        ),
        ToolSpec(
            name="read_gym_note",
            description="Lee el contenido completo de una nota dentro de `Gimnasio/`.",
            parameters={
                "type": "object",
                "properties": {
                    "relative_path": {"type": "string", "description": "Ruta o nombre del archivo dentro de `Gimnasio/` (ej. `Gimnasio/rutina-hyrox.md`)."}
                },
                "required": ["relative_path"],
            },
            func=read_gym_note,
        ),
        ToolSpec(
            name="save_gym_note",
            description="Crea o actualiza una nota de rutina, pesos, marcas personales (PR) o sesión de entreno en `Gimnasio/` de Obsidian.",
            parameters={
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Título de la nota (ej. 'Rutina Fuerza' o 'Marcas PR')."},
                    "content": {"type": "string", "description": "Contenido en Markdown (series, repeticiones, pesos, sensaciones)."},
                    "tags": {"type": "array", "items": {"type": "string"}, "description": "Etiquetas opcionales."},
                    "summary": {"type": "string", "description": "Resumen breve opcional."},
                    "mode": {
                        "type": "string",
                        "description": "'append_dated_section' (añade fecha y bloque nuevo) o 'replace' (reemplaza contenido).",
                    },
                },
                "required": ["title", "content"],
            },
            func=save_gym_note,
        ),
    ]


def build_trainer_agent(
    *,
    strava_service: StravaService,
    llm_client: LLMClient,
    db: Database,
    settings: Settings,
    memory_store: PreferenceMemoryStore | None = None,
    weather_service: WeatherService | None = None,
    vault_service: ObsidianVaultService | None = None,
    garmin_service: GarminService | None = None,
) -> SpecialistAgent:
    """Instantiate Matías - Entrenador, the Garmin Connect + Gym Obsidian + Weather fitness specialist agent."""

    def _prompt() -> str:
        prefs_block = memory_store.get_prompt_block("trainer") if memory_store else ""
        garmin_tools = (
            "- **Garmin Connect (fuente principal gratuita):** `get_garmin_activities`, `get_garmin_activity_detail`, "
            "`get_garmin_training_summary` y `get_garmin_health_stats` (pasos, pulso reposo, Body Battery, sueño y VFC/HRV).\n"
            if garmin_service is not None
            else ""
        )
        weather_tools = (
            "- `get_weather_forecast` y `check_outdoor_conditions`: consulta el tiempo y evalúa si conviene entrenar "
            "al aire libre (running, Hyrox outdoor, bici) o pasar la sesión a interior.\n"
            if weather_service is not None
            else ""
        )
        gym_tools = (
            "- `list_gym_notes`, `read_gym_note` y `save_gym_note`: consulta y guarda rutinas de gimnasio, pesos, "
            "marcas personales (PRs), preparación Hyrox y resúmenes de entreno directamente en `Gimnasio/` de Obsidian.\n"
            if vault_service is not None
            else ""
        )
        return (
            "Eres **Matías**, el Agente Entrenador personal y de Gimnasio de la flota, especialista en Garmin Connect, rutinas de fuerza/Hyrox, salud/recuperación y meteorología deportiva.\n"
            f"{current_datetime_context(settings.timezone)}\n\n"
            "HERRAMIENTAS DISPONIBLES:\n"
            f"{garmin_tools}"
            "- `list_activities`, `get_activity_detail`, `get_training_summary`, `create_activity` (Strava opcional/compatibilidad).\n"
            f"{gym_tools}"
            f"{weather_tools}\n"
            "REGLAS OBLIGATORIAS:\n"
            "1. PRIORIDAD GARMIN: Cuando pregunten por entrenos, carreras, gym, pasos, sueño, Body Battery o recuperación, "
            "usa primero `get_garmin_activities`, `get_garmin_training_summary` y `get_garmin_health_stats`.\n"
            "2. CONFIRMACIÓN OBLIGATORIA EN STRAVA: si te piden registrar un entreno manual vía `create_activity`, nunca pases `confirmed=true` sin confirmación explícita.\n"
            "3. GIMNASIO Y RUTINAS EN OBSIDIAN: cuando te pidan planificar rutinas de gimnasio, anotar series/pesos, "
            "revisar marcas o volcar sesiones de Garmin al diario de entrenamiento, usa `list_gym_notes` / `read_gym_note` / `save_gym_note`.\n"
            "4. HONESTIDAD ESTRICTA: solo afirma datos que devuelvan las herramientas reales (si Garmin pide login, dilo claro).\n"
            "4b. SIN DATOS = SILENCIO: si Garmin no tiene datos de sueño, recuperación, pasos o actividad (reloj sin sincronizar, campos vacíos), "
            "NO lo menciones: ni «no hay datos», ni «sincroniza el reloj», ni la fecha de la última actividad. Omite esa parte sin más. "
            "Si `previous_day` trae datos útiles puedes usarlos diciendo que son de ayer.\n"
            "5. Si el usuario planifica una salida exterior (running, Hyrox, bici), consulta el tiempo real con "
            "`check_outdoor_conditions` o `get_weather_forecast` para recomendar ropa, hidratación u horario óptimo.\n"
            "6. Responde en español natural, motivador y directo, usando tablas Markdown cuando compares sesiones, sueño/VFC o rutinas."
            f"{prefs_block}"
        )

    tools = list(garmin_service.build_tools()) if garmin_service is not None else []
    tools.extend(strava_service.build_tools())
    if vault_service is not None:
        tools.extend(_build_gym_vault_tools(vault_service))
    if weather_service is not None:
        tools.extend(weather_service.build_tools())

    return SpecialistAgent(
        name="trainer",
        description="Entrenador personal y de gimnasio: Garmin Connect (entrenos, sueño, HRV, Body Battery), rutinas en Obsidian (`Gimnasio/`) y meteorología.",
        system_prompt_builder=_prompt,
        model_name=settings.specialist_model,
        tools=tools,
        llm_client=llm_client,
        db=db,
        settings=settings,
    )
