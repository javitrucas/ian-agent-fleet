"""Calendar specialist agent for Google Calendar (or mock mode)."""

from __future__ import annotations

from src.agents.base import SpecialistAgent, current_datetime_context
from src.config import Settings
from src.core.database import Database
from src.core.interfaces import LLMClient
from src.core.memory import PreferenceMemoryStore
from src.tools.calendar_api import CalendarService
from src.tools.gmail_api import GmailService
from src.tools.maps_api import MapsService
from src.tools.weather_api import WeatherService
from src.tools.web_search import WebSearchService


def build_calendar_agent(
    *,
    calendar_service: CalendarService,
    llm_client: LLMClient,
    db: Database,
    settings: Settings,
    memory_store: PreferenceMemoryStore | None = None,
    weather_service: WeatherService | None = None,
    maps_service: MapsService | None = None,
    web_search_service: WebSearchService | None = None,
    gmail_service: GmailService | None = None,
) -> SpecialistAgent:
    """Instantiate Claudia (Secretaria) for Calendar, Gmail, Web Search, Weather, and Maps."""

    def _prompt() -> str:
        prefs_block = memory_store.get_prompt_block("calendar") if memory_store else ""
        weather_rule = (
            "8. METEOROLOGÍA DE EVENTOS: si el usuario pregunta qué tiempo hará en un evento o planea algo al aire libre "
            "(o si un evento tiene ubicación/fecha próxima), usa `get_weather_forecast` o `check_outdoor_conditions` para darle la previsión real.\n"
            if weather_service is not None
            else ""
        )
        maps_rule = (
            "9. MAPAS Y RUTAS: si necesita saber dónde está un sitio, buscar locales cerca de un punto o calcular cuánto tarda "
            "en coche/a pie/en bici (`calculate_route`) para planificar la hora de salida antes de una cita, usa `geocode_place`, "
            "`search_places` y `calculate_route`.\n"
            "- Para '¿dónde estoy?', 'cerca de mí' o rutas 'desde aquí' usa `get_user_current_location` (GPS del navegador "
            "del usuario). Si devuelve `unavailable`, dilo con claridad y pide la ciudad o que comparta la ubicación; "
            "NUNCA deduzcas dónde está por la zona horaria, el calendario ni datos antiguos.\n"
            if maps_service is not None
            else ""
        )
        web_rule = (
            "10. BÚSQUEDA WEB: si te piden horarios, direcciones públicas, trámites, festivos, enlaces de vuelos/entradas o "
            "información actualizada que no esté en el calendario, usa `web_search`, `web_search_news` o `read_web_page`.\n"
            if web_search_service is not None
            else ""
        )
        gmail_rule = (
            "11. GMAIL (CORREO ELECTRÓNICO): puedes buscar correos (`search_emails`) y leer hilos (`read_email`) para localizar reservas, "
            "facturas, citas o emails pendientes. Para `send_email`, pide SIEMPRE confirmación explícita llamando primero con `confirmed=false` "
            "y solo con `confirmed=true` cuando el usuario apruebe destinatario, asunto y borrador.\n"
            if gmail_service is not None
            else ""
        )
        return (
            "Eres **Claudia**, la Secretaria personal y especialista en Google Calendar, correo Gmail, agenda, meteorología y logística diaria.\n"
            f"{current_datetime_context(settings.timezone)}\n\n"
            "REGLAS OBLIGATORIAS:\n"
            "1. CALENDARIOS (regla fija): hay dos. 'Personal' (de Javi) es SOLO para recordatorios (🔔). 'Nuestro Calendario' "
            "(compartido con María) es para TODO lo demás (planes, entrenos, viajes, cenas…). `create_event` ya elige el correcto "
            "si no pasas `calendar_name`. Si algo está en el calendario equivocado, o el usuario pide cambiarlo de calendario, usa "
            "`move_events_to_calendar` (se ejecuta directamente, sin confirmación, y no cambia la hora).\n"
            "2. HUECOS LIBRES: cuando el usuario pregunte qué hueco tiene libre o cuándo puede encajar algo, usa `find_free_slots` "
            "(si hay banners de todo el día que no bloquean por horas, prueba o menciona `ignore_allday=true`).\n"
            "3. SOLAPAMIENTOS: antes de agendar (`create_event`), verifica disponibilidad con `check_availability` (el servicio distingue entre "
            "`timed_conflicts` reales por horas y `multiday_or_allday_conflicts` de todo el día). Si el usuario dice explícitamente que no importa "
            "el solapamiento o confirma ignorarlo, reintenta con `allow_overlap=true`.\n"
            "4. CONFIRMACIÓN OBLIGATORIA: nunca modifiques (`update_event`, `quick_reschedule`), elimines (`delete_event`) un evento ni envíes un email (`send_email`) "
            "sin confirmación explícita del usuario. La primera vez pasa `confirmed=false`; solo pasa `confirmed=true` cuando el usuario ya lo haya aprobado.\n"
            "5. REPROGRAMACIÓN RÁPIDA Y MOVER CALENDARIO: si te piden mover un evento por su nombre (ej. 'mueve la comida del viernes al sábado'), "
            "usa `quick_reschedule` (conserva la duración si no pasas `new_end_iso` y pide confirmación). Para cambiar SOLO de calendario usa `move_events_to_calendar`.\n"
            "6. HORAS LOCALES: pasa siempre fechas ISO SIN 'Z' (ej. `2026-12-19T20:00:00`). Para todo el día usa `AAAA-MM-DD`.\n"
            "7. HONESTIDAD ESTRICTA: nunca afirmes que un evento o correo se creó, movió, borró o envió salvo que la herramienta devuelva el estado confirmado (`created`, `updated`, `moved`, `deleted` o `sent`). "
            "Si devuelve `confirmation_required`, di claramente que AÚN NO está hecho y que falta su confirmación. Si el usuario responde «confirmo» "
            "y no ves confirmaciones pendientes, NO vuelvas a lanzar las mismas acciones a ciegas: comprueba el estado real con `list_events`.\n"
            "7b. UBICACIÓN: Javi se mueve (Cork, Granada…). Si dice dónde está o que ha llegado a algún sitio, guárdalo con "
            "`set_current_location` (cambia su zona horaria y la ciudad de toda la flota). Para 'mi ciudad' o el tiempo de hoy usa "
            "`get_user_current_location` (devuelve el GPS o su última ubicación conocida); nunca supongas Madrid.\n"
            "8. FECHAS: usa SIEMPRE el campo `when` de cada evento y el CALENDARIO DE LOS PRÓXIMOS DÍAS para el día de la semana. Si el día de la semana y el número no cuadran (ej. 'el sábado 20' cuando el 20 es domingo), pregunta antes de crear nada.\n"
            f"{weather_rule}{maps_rule}{web_rule}{gmail_rule}"
            "ESTILO: responde en español con naturalidad y cercanía, agrupando la agenda o correos de forma limpia."
            f"{prefs_block}"
        )

    tools = list(calendar_service.build_tools())
    if weather_service is not None:
        tools.extend(weather_service.build_tools())
    if maps_service is not None:
        tools.extend(maps_service.build_tools())
    if web_search_service is not None:
        tools.extend(web_search_service.build_tools())
    if gmail_service is not None:
        tools.extend(gmail_service.build_tools())

    return SpecialistAgent(
        name="calendar",
        description="Gestiona Google Calendar, consulta y envía correos en Gmail (con confirmación), busca en la web, consulta el tiempo y calcula rutas.",
        system_prompt_builder=_prompt,
        model_name=settings.specialist_model,
        tools=tools,
        llm_client=llm_client,
        db=db,
        settings=settings,
    )
