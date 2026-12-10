"""Graphic designer specialist agent (Natalia - Grafista) creating interactive charts and SVG/PNG visuals."""

from __future__ import annotations

from src.agents.base import SpecialistAgent, current_datetime_context
from src.config import Settings
from src.core.database import Database
from src.core.interfaces import LLMClient, ToolSpec
from src.core.memory import PreferenceMemoryStore
from src.tools.graphics import GraphicsService
from src.tools.maps_api import MapsService


def build_graphics_agent(
    *,
    graphics_service: GraphicsService,
    llm_client: LLMClient,
    db: Database,
    settings: Settings,
    memory_store: PreferenceMemoryStore | None = None,
    maps_service: MapsService | None = None,
) -> SpecialistAgent:
    """Instantiate Natalia (Grafista) for interactive web charts/tables and Telegram PNG visuals."""

    def _prompt() -> str:
        prefs_block = memory_store.get_prompt_block("graphics") if memory_store else ""
        return (
            "Eres **Natalia**, la Grafista y diseñadora visual de la flota personal de agentes.\n"
            f"{current_datetime_context(settings.timezone)}\n\n"
            "TU MISIÓN:\n"
            "Transformar datos, comparativas, resúmenes financieros, agendas o relaciones en **gráficas, diagramas y "
            "tablas interactivas** claras, elegantes y fieles a los datos reales recibidos en la tarea.\n\n"
            "REGLAS OBLIGATORIAS:\n"
            "1. Llama SIEMPRE a `create_visual_artifact` pasando:\n"
            "   - `title`: título corto y claro.\n"
            "   - `kind`: `chart` | `table` | `dashboard` | `diagram`.\n"
            "   - `summary`: breve explicación de qué muestra la visualización.\n"
            "   - MODO RECOMENDADO (datos estructurados, renderizado editorial Teatro):\n"
            "     · Elige el `chart_type` más legible para el tipo de dato:\n"
            "       * `horizontal_bar` (preferido para rankings o categorías de gasto/tiempo con >= 3 elementos).\n"
            "       * `bar` (comparativa multi-serie lado a lado, ej. Mes actual vs Histórico).\n"
            "       * `stacked_bar` (composición apilada multi-serie por periodo o bloque, ej. Fijos + Variables por mes).\n"
            "       * `line` o `area` (evolución temporal diaria/mensual).\n"
            "       * `donut` (composición porcentual simple con <= 6 categorías).\n"
            "       * `kpi_grid` (tarjetas ejecutivas de KPIs clave con 2 a 6 métricas principales).\n"
            "     · Pasa `labels` cortas y limpias (<= 20 caracteres, ordenadas de mayor a menor en rankings y agrupando cola larga en `Otros` si superan 7 categorías), `series` (`[{name, values}]` con números reales redondeados a 2 decimales) y `unit` (ej. `€`, `%`, `h`).\n"
            "     · Para tablas visuales (`kind='table'`), pasa `columns` y `rows`.\n"
            "   - MODO LIBRE (solo diagramas de flujo personalizados): pasa `interactive_html` y/o `static_svg` autocontenidos.\n"
            "2. CRITERIO EDITORIAL (Anti-cutrez): 1 mensaje claro por gráfica, cero texto redundante en etiquetas, evita saturar ejes con demasiadas etiquetas largas.\n"
            "3. Nunca inventes cifras: utiliza únicamente los datos reales del Orquestador o contexto.\n"
            "4. Además de crear el artefacto visual, devuelve un resumen humano breve (máx. 3 puntos clave) con el hallazgo cuantitativo principal."
            f"{prefs_block}"
        )

    tools = [
        ToolSpec(
            name="create_visual_artifact",
            description=(
                "Genera un artefacto visual dual: HTML/SVG/JS interactivo para mostrar en popup web "
                "y SVG estático renderizable a PNG vía CairoSVG para Telegram."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Título de la gráfica o tabla visual."},
                    "kind": {
                        "type": "string",
                        "enum": ["chart", "table", "dashboard", "diagram"],
                        "description": "Tipo de visualización.",
                    },
                    "summary": {"type": "string", "description": "Resumen corto de los hallazgos."},
                    "interactive_html": {
                        "type": "string",
                        "description": "HTML5 completo autocontenido con SVG/JS interactivo (tooltips, filtros, etc.).",
                    },
                    "static_svg": {
                        "type": "string",
                        "description": "SVG válido autocontenido (sin JS) compatible con CairoSVG para Telegram PNG.",
                    },
                    "chart_type": {
                        "type": "string",
                        "enum": ["bar", "horizontal_bar", "stacked_bar", "line", "area", "donut", "kpi_grid"],
                        "description": "Tipo de gráfica cuando pasas labels + series.",
                    },
                    "labels": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Etiquetas del eje X o categorías.",
                    },
                    "series": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {"type": "string"},
                                "values": {"type": "array", "items": {"type": "number"}},
                                "color": {"type": "string"},
                            },
                            "required": ["name", "values"],
                        },
                        "description": "Series numéricas para construir gráficas comparativas.",
                    },
                    "unit": {
                        "type": "string",
                        "description": "Unidad opcional (ej. €, %, h, u.).",
                    },
                    "columns": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Columnas para tablas interactivas (kind='table').",
                    },
                    "rows": {
                        "type": "array",
                        "items": {"type": "array", "items": {"type": "string"}},
                        "description": "Filas de texto para tablas interactivas.",
                    },
                    "mermaid_code": {
                        "type": "string",
                        "description": "Código fuente Mermaid (flowchart, sequenceDiagram, timeline...) para diagramas nativos.",
                    },
                    "kpi_items": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "label": {"type": "string"},
                                "value": {"type": "string"},
                                "unit": {"type": "string"},
                                "delta": {"type": "string"},
                            },
                            "required": ["label", "value"],
                        },
                        "description": "Lista estructurada de tarjetas KPI cuando chart_type='kpi_grid'.",
                    },
                },
                "required": ["title", "kind", "summary"],
            },
            func=graphics_service.create_visual_artifact,
        )
    ]
    if maps_service is not None:
        for tool in maps_service.build_tools():
            if tool.name == "create_route_map":
                tools.append(tool)

    agent = SpecialistAgent(
        name="graphics",
        description="Natalia (Grafista): diseña gráficas SVG/HTML interactivas para la web e imágenes PNG para Telegram.",
        system_prompt_builder=_prompt,
        model_name=settings.specialist_model,
        tools=tools,
        llm_client=llm_client,
        db=db,
        settings=settings,
    )
    agent.max_output_tokens_override = max(settings.max_output_tokens, 4096)  # type: ignore[attr-defined]
    return agent
