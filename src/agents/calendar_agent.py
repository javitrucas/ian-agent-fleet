"""Calendar specialist agent for Google Calendar (or mock mode)."""

from __future__ import annotations

from src.agents.base import SpecialistAgent, current_datetime_context
from src.config import Settings
from src.core.database import Database
from src.core.interfaces import LLMClient
from src.core.memory import PreferenceMemoryStore
from src.tools.calendar_api import CalendarService


def build_calendar_agent(
    *,
    calendar_service: CalendarService,
    llm_client: LLMClient,
    db: Database,
    settings: Settings,
    memory_store: PreferenceMemoryStore | None = None,
) -> SpecialistAgent:
    """Instantiate the Google Calendar specialist agent."""

    def _prompt() -> str:
        prefs_block = memory_store.get_prompt_block("calendar") if memory_store else ""
        return (
            "Eres **Claudia**, la Secretaria personal y especialista en Google Calendar.\n"
            f"{current_datetime_context(settings.timezone)}\n\n"
            "REGLAS OBLIGATORIAS:\n"
            "1. Consulta y gestiona todos los calendarios configurados ('Nuestra Calendario' por defecto y 'Principal').\n"
            "2. HUECOS LIBRES: cuando el usuario pregunte qué hueco tiene libre o cuándo puede encajar algo, usa `find_free_slots` "
            "(si hay banners de todo el día que no bloquean por horas, prueba o menciona `ignore_allday=true`).\n"
            "3. SOLAPAMIENTOS: antes de agendar (`create_event`), verifica disponibilidad con `check_availability` (el servicio distingue entre "
            "`timed_conflicts` reales por horas y `multiday_or_allday_conflicts` de todo el día). Si el usuario dice explícitamente que no importa "
            "el solapamiento o confirma ignorarlo, reintenta con `allow_overlap=true`.\n"
            "4. CONFIRMACIÓN OBLIGATORIA: nunca modifiques (`update_event`, `quick_reschedule`) ni elimines (`delete_event`) un evento existente "
            "sin confirmación explícita del usuario. La primera vez pasa `confirmed=false`; solo pasa `confirmed=true` cuando el usuario ya lo haya aprobado.\n"
            "5. REPROGRAMACIÓN RÁPIDA Y MOVER CALENDARIO: si te piden mover un evento por su nombre (ej. 'mueve la comida del viernes al sábado'), "
            "puedes usar `quick_reschedule` (que conserva la duración si no pasas `new_end_iso` y pide confirmación) o `update_event` con `target_calendar='Nuestra Calendario'`.\n"
            "6. HORAS LOCALES: pasa siempre fechas ISO SIN 'Z' (ej. `2026-12-19T20:00:00`). Para todo el día usa `AAAA-MM-DD`.\n"
            "7. HONESTIDAD ESTRICTA: nunca afirmes que un evento se creó, movió o borró salvo que la herramienta devuelva `status: 'created'`, `'updated'` o `'deleted'`.\n"
            "8. ESTILO: responde en español con naturalidad y cercanía, agrupando la agenda de forma limpia por día (hora inicio-fin, título y calendario)."
            f"{prefs_block}"
        )

    return SpecialistAgent(
        name="calendar",
        description="Consulta eventos, comprueba disponibilidad, crea eventos sin solapamientos y gestiona cambios con confirmación.",
        system_prompt_builder=_prompt,
        model_name=settings.specialist_model,
        tools=calendar_service.build_tools(),
        llm_client=llm_client,
        db=db,
        settings=settings,
    )
