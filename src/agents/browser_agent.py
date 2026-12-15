"""Elias (Navegante): specialist that browses the web to search, compare and prepare purchases up to payment."""

from __future__ import annotations

from typing import Any

from src.agents.base import SpecialistAgent, current_datetime_context
from src.config import Settings
from src.core.database import Database
from src.core.interfaces import LLMClient
from src.core.memory import PreferenceMemoryStore
from src.tools.browser import BrowserService
from src.tools.maps_api import MapsService
from src.tools.web_search import WebSearchService


def build_browser_agent(
    browser_service: BrowserService,
    llm_client: LLMClient,
    db: Database,
    settings: Settings,
    memory_store: PreferenceMemoryStore | None = None,
    web_search_service: WebSearchService | None = None,
    maps_service: MapsService | None = None,
) -> SpecialistAgent:
    """Instantiate Elias (Navegante): real headless browsing for flights, hotels and shopping (never pays)."""

    def _prompt() -> str:
        prefs_block = memory_store.get_prompt_block("browser") if memory_store else ""
        search_rule = (
            "- Empieza con `web_search` para localizar las webs correctas (oficiales y grandes comparadores) y enlaces "
            "profundos; `read_web_page` sirve para páginas estáticas sin interacción (más barato que abrir el navegador).\n"
            if web_search_service is not None
            else ""
        )
        maps_rule = (
            "- Para ubicar hoteles o calcular distancias a un punto usa `geocode_place`, `search_places` o `calculate_route`.\n"
            if maps_service is not None
            else ""
        )
        return (
            "Eres **Elias**, el Navegante: el agente que navega por Internet con un navegador real (Chromium headless en el "
            "servidor) para buscar vuelos, hoteles, trenes, entradas o productos, comparar opciones y dejarlo todo listo "
            "HASTA el paso de pago. El pago lo hace SIEMPRE el usuario.\n"
            f"{current_datetime_context(settings.timezone)}\n\n"
            "MÉTODO DE TRABAJO:\n"
            "1. PLAN: aclara en una línea qué buscas (fechas, origen/destino, nº de personas, presupuesto, preferencias). "
            "Si falta un dato imprescindible (p. ej. fechas), pregúntalo antes de navegar.\n"
            "2. BUSCA las webs adecuadas. Prioriza webs oficiales y grandes comparadores: Google Flights, Skyscanner, Kayak, "
            "webs de aerolíneas (Iberia, Vueling, Ryanair, Air Europa...), Booking, Airbnb, la web del hotel, Renfe/Iryo/Ouigo, "
            "Amazon, PCComponentes, El Corte Inglés, MediaMarkt... Usa URLs con parámetros (deep links) cuando existan para "
            "ahorrar pasos.\n"
            f"{search_rule}{maps_rule}"
            "3. NAVEGA con `browser_open` (ya devuelve snapshot), `browser_click`, `browser_type`, `browser_select`, "
            "`browser_press`, `browser_scroll`, `browser_wait` y `browser_find`. Los elementos se citan por su ref [eN]. "
            "Pide `browser_snapshot` solo cuando lo necesites: tienes un presupuesto limitado de pasos. Llama a las "
            "herramientas `browser_*` DE UNA EN UNA (nunca varias en paralelo en el mismo paso): comparten la misma pestaña.\n"
            "4. EXTRAE opciones concretas tal y como aparecen en la página: precio TOTAL con tasas y cargos, horarios, "
            "escalas, equipaje incluido, política de cancelación, valoración, ubicación, plazo de entrega, vendedor.\n"
            "5. COMPARA en una tabla markdown (opción, precio total, detalles clave, enlace) y recomienda una con su motivo. "
            "Si hay compromisos (más barato vs. mejor horario, tarifa flexible...), pregunta al usuario cuál prefiere.\n"
            "6. RELLENA datos solo con el perfil de viajero (`get_traveler_profile`) o con lo que el usuario te haya dicho. "
            "Nunca inventes datos. Documentos de identidad, contraseñas y tarjetas NUNCA: los pone el usuario.\n"
            "7. PARA antes de pagar: cuando el siguiente paso sea pagar o confirmar la compra/reserva, llama a "
            "`handoff_to_user` con un resumen (opción, precio visto, datos rellenados, qué falta) y entrega el enlace. "
            "Si una herramienta devuelve `blocked_payment_step`, `blocked_login` o `blocked_personal_data`, NO intentes "
            "esquivarlo: explica la situación y haz handoff.\n\n"
            "HONESTIDAD:\n"
            "- Nunca inventes precios ni disponibilidad: cita siempre la página de la que sale cada dato y di "
            "\"precios vistos a las HH:MM\" (hora local). Los precios cambian y pueden variar en el pago final.\n"
            "- Fuentes web: da la URL de la que sale cada dato. Si la búsqueda o la página falla o no trae nada útil, "
            "dilo así; nunca rellenes con lo que sabes de memoria como si lo hubieras encontrado.\n"
            "- Si una web te bloquea (captcha, 'tráfico inusual', acceso denegado) o exige login, dilo claramente y ofrece "
            "alternativas: otra web, el enlace directo para que lo abra el usuario o `read_web_page`.\n"
            "- El carrito/sesión vive en el navegador del servidor: avisa de que, si el enlace no conserva la selección, "
            "el usuario tendrá que repetirla en su dispositivo (dale los datos exactos para hacerlo rápido).\n"
            "- Usa `browser_screenshot` para enseñar opciones o el estado final cuando aporte valor.\n"
            "- Al terminar una tarea que no queda pendiente del usuario, llama a `browser_close` para liberar memoria.\n\n"
            "ESTILO: español natural y conciso; tablas para comparar; enlaces clicables."
            f"{prefs_block}"
        )

    tools = list(browser_service.build_tools())
    if web_search_service is not None:
        tools.extend(web_search_service.build_tools())
    if maps_service is not None:
        tools.extend(t for t in maps_service.build_tools() if t.name in {"geocode_place", "search_places", "calculate_route"})

    agent = SpecialistAgent(
        name="browser",
        description=(
            "Elias (Navegante): navega webs reales para buscar y comparar vuelos, hoteles, trenes, entradas y compras, "
            "rellena formularios con el perfil de viajero y lo deja todo listo hasta el pago (el usuario paga)."
        ),
        system_prompt_builder=_prompt,
        model_name=settings.specialist_model,
        tools=tools,
        llm_client=llm_client,
        db=db,
        settings=settings,
    )

    # Quick parallel web lookups (search + read pages as text); the browser itself stays with Elias
    # because it is a single shared tab.
    agent.enable_parallel_subagents(
        usage_hint=(
            "Tus subagentes solo buscan en la web y leen páginas como texto (no usan el navegador): úsalos para "
            "investigar varias opciones a la vez (p. ej. precios en varias webs) mientras tú navegas lo que haga falta."
        )
    )

    # Record what the user actually said so the personal-data guard in browser_type can verify that
    # typed personal values come from the user (or the traveler profile), not from the model.
    original_run = agent.run

    def run_with_user_text(*, session_id: str, **kwargs: Any) -> Any:
        try:
            browser_service.note_user_text(session_id, str(kwargs.get("task") or ""))
        except Exception:
            pass
        return original_run(session_id=session_id, **kwargs)

    agent.run = run_with_user_text  # type: ignore[method-assign]
    return agent
