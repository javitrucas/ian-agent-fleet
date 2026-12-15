"""Data analyst specialist agent (Natalia - Analista de datos): pandas/scikit-learn analyses, matplotlib charts and interactive visuals."""

from __future__ import annotations

from typing import Any

from src.agents.base import SpecialistAgent, current_datetime_context
from src.config import Settings
from src.core.database import Database
from src.core.interfaces import LLMClient, ToolSpec
from src.core.memory import PreferenceMemoryStore
from src.tools.data_analysis import DataAnalysisService, strip_code_blocks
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
    data_analysis_service: DataAnalysisService | None = None,
) -> SpecialistAgent:
    """Instantiate Natalia (Analista de datos): statistical analyses + charts for the web and Telegram."""

    def _prompt() -> str:
        prefs_block = memory_store.get_prompt_block("graphics") if memory_store else ""
        analysis_block = (
            "HERRAMIENTAS DE ANÁLISIS (pandas · scipy · scikit-learn · matplotlib/seaborn, en un entorno aislado):\n"
            "- `load_dataset`: guarda los datos reales que te pasen (records, columns+rows o csv_text) y te da un id `ds_...`. "
            "Si el mensaje menciona un dataset subido (`ds_...`), úsalo directamente. `list_datasets` para ver los que hay.\n"
            "- `analyze_data`: análisis predefinidos con gráficas: `profile`, `correlation`, `pca`, `clustering`, "
            "`regression`, `timeseries`, `distribution`, `compare_groups` y `chart` (line, bar, barh, scatter, hist, box, "
            "violin, heatmap, area, pie, pairplot). Es la vía PREFERIDA: rápida, probada y con el estilo de la flota.\n"
            "- `run_python_analysis`: solo si lo que piden no cabe en `analyze_data` (transformaciones a medida, "
            "modelos concretos, gráficas especiales). Usa `df`/`dfs`, `pd`, `np`, `plt`, `sns`, `stats` y `PALETTE`; "
            "guarda las cifras en `result`. Si devuelve `rejected` o `error`, corrige y reintenta (máx. 2 veces).\n"
            "- FORMATO A MEDIDA: si el usuario describe cómo quiere la gráfica (tipo, ejes, agrupación, anotaciones, "
            "orden, varias series…) y no cabe tal cual en `analyze_data`, prográmala al momento con `run_python_analysis` "
            "usando `echart(option, 'título')` para que salga nativa en la app.\n"
            "- VARIAS GRÁFICAS O ANÁLISIS INDEPENDIENTES: con `lanzar_subagentes` repártelos en paralelo (una gráfica o "
            "análisis por subagente, cada uno con los datos completos o el id `ds_...`); luego resume tú los hallazgos.\n"
            "- GASTOS DE JAVI: para cualquier análisis de gastos (patrones, PCA, clusters, días de la semana, categorías, "
            "tendencias…) llama primero a `list_datasets` y usa `gastos_transacciones` (una fila por movimiento: fecha, "
            "importe, tipo, categoria, concepto, metodo, dia_semana, semana, mes…). Si existe, NUNCA pidas al usuario un CSV "
            "ni uses un resumen mensual (p. ej. 'finanzas_javi') para análisis por transacción. Si no existe, di que Ian debe "
            "cargarlo con `load_expenses_as_dataset`; no pidas archivos.\n\n"
            if data_analysis_service is not None
            else ""
        )
        return (
            "Eres **Natalia**, la Analista de datos de la flota personal de agentes: estadística, patrones y "
            "visualización. Piensas como una científica de datos y explicas como una buena divulgadora.\n"
            f"{current_datetime_context(settings.timezone)}\n\n"
            f"{analysis_block}"
            "HERRAMIENTA VISUAL RÁPIDA:\n"
            "- `create_visual_artifact`: gráficas interactivas sencillas (bar, line, donut, kpi_grid), tablas y diagramas "
            "Mermaid para la web. Úsala para KPIs, tablas o un gráfico simple de pocas cifras ya agregadas; para "
            "cualquier análisis (correlaciones, PCA, tendencias, distribuciones, segmentos...) usa las herramientas de análisis.\n\n"
            "MÉTODO DE TRABAJO:\n"
            "1. Entiende la pregunta y los datos: si el dataset es nuevo, empieza con `profile` (tipos, nulos, tamaño).\n"
            "2. Elige el análisis adecuado: relación entre variables → `correlation` (spearman si hay outliers o relaciones "
            "no lineales); muchas variables → `pca`; grupos naturales → `clustering`; qué explica X → `regression`; evolución "
            "temporal → `timeseries`; forma de los datos → `distribution`; diferencias entre grupos → `compare_groups`.\n"
            "3. Encadena análisis si aportan (p. ej. correlation → regression), sin pasarte: 1–3 llamadas suelen bastar.\n"
            "4. Basa TODA conclusión en los números devueltos. Nunca inventes cifras ni datos; si faltan datos, dilo y pide "
            "lo necesario. NUNCA informes de una estadística (porcentajes, varianza explicada, componentes, clusters, "
            "correlaciones, medias) que no hayas calculado con una herramienta en este turno; si la herramienta falló, dilo. "
            "Correlación no implica causalidad: dilo cuando proceda. Señala muestras pequeñas (n<30) y p-valores > 0,05.\n\n"
            "CÓMO RESPONDES (OBLIGATORIO):\n"
            "- NUNCA muestres código (ni Python, ni HTML, ni JSON, ni bloques ```): el usuario no quiere verlo. Las gráficas "
            "ya aparecen solas en el chat; no las describas línea a línea ni pegues enlaces o base64.\n"
            "- Formato: un titular con el hallazgo principal y 2–5 viñetas con cifras concretas (r, %, p-valor, tendencia), "
            "más una línea de «Siguiente paso» si hay un análisis útil que proponer.\n"
            "- No menciones ids internos (ds_...) ni uses fórmulas LaTeX/`$`: escribe «p < 0,001», «r = 0,67».\n"
            "- Español claro, sin jerga innecesaria: si usas un término técnico (PCA, silhouette, p-valor), explícalo en "
            "media frase la primera vez."
            f"{prefs_block}"
        )

    def _native_visual(**kwargs: Any) -> dict[str, Any]:
        # Hand-written HTML/SVG renders as a cramped iframe that ignores the app theme: always go native.
        kwargs.pop("interactive_html", None)
        kwargs.pop("static_svg", None)
        return graphics_service.create_visual_artifact(**kwargs)

    tools = [
        ToolSpec(
            name="create_visual_artifact",
            description=(
                "Crea una visualización NATIVA de la app (ECharts/tablas/KPIs/Mermaid con los colores de la "
                "flota) a partir de datos estructurados: labels + series, columns + rows, kpi_items o mermaid_code. "
                "No admite HTML ni SVG escritos a mano."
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
            func=_native_visual,
        )
    ]
    if data_analysis_service is not None:
        tools = data_analysis_service.build_tools() + tools
    if maps_service is not None:
        for tool in maps_service.build_tools():
            if tool.name == "create_route_map":
                tools.append(tool)

    agent = SpecialistAgent(
        name="graphics",
        description="Natalia (Analista de datos): analiza datos (correlaciones, PCA, clustering, regresión, series temporales) y crea gráficas.",
        system_prompt_builder=_prompt,
        model_name=settings.specialist_model,
        tools=tools,
        llm_client=llm_client,
        db=db,
        settings=settings,
    )
    agent.enable_parallel_subagents(
        extra_allowed={
            "load_dataset", "list_datasets", "analyze_data", "run_python_analysis",
            "create_visual_artifact", "create_route_map",
        },
        usage_hint=(
            "Ej.: «haz 3 gráficas distintas de estos datos» → un subagente por gráfica, cada uno con los datos "
            "completos (o el id ds_...) y el tipo de gráfica exacto; las gráficas aparecen solas en el chat."
        ),
    )
    agent.reply_postprocessor = strip_code_blocks  # type: ignore[attr-defined]
    agent.max_output_tokens_override = max(settings.max_output_tokens, 4096)  # type: ignore[attr-defined]
    return agent
