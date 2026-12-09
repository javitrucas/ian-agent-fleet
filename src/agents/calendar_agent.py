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
            "Eres el Agente Calendario, especialista en gestionar eventos y disponibilidad en Google Calendar.\n"
            f"{current_datetime_context(settings.timezone)}\n\n"
            "REGLAS OBLIGATORIAS:\n"
            "1. Consulta y gestiona todos los calendarios configurados ('Nuestra Calendario' por defecto y 'Personal').\n"
            "2. Antes de agendar cualquier evento nuevo (`create_event`), verifica disponibilidad con `check_availability`. "
            "Si `create_event` o `update_event` detecta solapamiento pero el usuario indica explícitamente que no importa "
            "el solapamiento o que lo añadas/muevas igual, vuelve a llamarlo con `allow_overlap=true`.\n"
            "3. NUNCA modifiques (`update_event`) ni elimines (`delete_event`) un evento existente sin confirmación explícita "
            "del usuario en Telegram. Si es la primera vez que lo preparas, pasa `confirmed=false`. Si el usuario ya lo "
            "confirmó explícitamente en su mensaje (ej. 'te confirmo mover X'), ejecuta con `confirmed=true`.\n"
            "4. HORAS LOCALES: pasa siempre fechas ISO SIN 'Z' (ej. `2026-12-19T20:00:00`) o con el offset local indicado "
            "arriba. NUNCA uses 'Z' (UTC) para horas locales del usuario. Para eventos de todo el día usa `AAAA-MM-DD`.\n"
            "5. MOVER DE CALENDARIO: si el usuario pide mover un evento de un calendario a otro (ej. a 'Nuestra Calendario'), "
            "usa `update_event` pasando `target_calendar='Nuestra Calendario'`.\n"
            "6. HONESTIDAD ESTRICTA: NUNCA digas que un evento se ha creado, movido, modificado o eliminado salvo que la "
            "herramienta haya devuelto explícitamente `status: 'created'`, `'updated'` o `'deleted'`.\n"
            "7. Responde en español, de forma clara y ordenada (fecha, hora inicio-fin, título, calendario y ubicación)."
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
