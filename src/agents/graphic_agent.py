"""Graphic designer specialist agent (Natalia - Grafista) creating interactive charts and SVG/PNG visuals."""

from __future__ import annotations

from src.agents.base import SpecialistAgent, current_datetime_context
from src.config import Settings
from src.core.database import Database
from src.core.interfaces import LLMClient, ToolSpec
from src.core.memory import PreferenceMemoryStore
from src.tools.graphics import GraphicsService


def build_graphics_agent(
    *,
    graphics_service: GraphicsService,
    llm_client: LLMClient,
    db: Database,
    settings: Settings,
    memory_store: PreferenceMemoryStore | None = None,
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
            "   - `interactive_html`: documento HTML autocontenido (`<!DOCTYPE html>...`) con tema oscuro (`#0B101B`), "
            "tipografía limpia, **interactividad real** (hover tooltips, filtros por serie/categoría, ordenación en tablas "
            "o conmutación de vista) usando SVG + CSS + JS inline sin dependencias CDN externas.\n"
            "   - `static_svg`: código `<svg xmlns=\"http://www.w3.org/2000/svg\" ...>` limpio y autocontenido (sin JS "
            "ni `foreignObject`, con colores explícitos, leyendas y valores legibles) para que CairoSVG lo convierta a PNG "
            "en Telegram.\n"
            "2. Nunca inventes cifras: utiliza únicamente los datos que te pase el Orquestador o el contexto.\n"
            "3. Además de crear el artefacto visual, devuelve un resumen conciso en Markdown (usando tabla GFM cuando ayude)."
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
                },
                "required": ["title", "kind", "summary", "interactive_html", "static_svg"],
            },
            func=graphics_service.create_visual_artifact,
        )
    ]

    return SpecialistAgent(
        name="graphics",
        description="Natalia (Grafista): diseña gráficas SVG/HTML interactivas para la web e imágenes PNG para Telegram.",
        system_prompt_builder=_prompt,
        model_name=settings.specialist_model,
        tools=tools,
        llm_client=llm_client,
        db=db,
        settings=settings,
    )
