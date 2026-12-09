"""Centralized catalog of agent identities, colors, Spain (es-ES) voices, and model pricing."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class AgentProfile:
    """Visual, vocal, and descriptive identity for an agent in the fleet."""

    id: str
    name: str
    profession: str
    color: str
    voice: str
    rate: str
    pitch: str
    skills: tuple[str, ...]

    @property
    def display_title(self) -> str:
        return f"{self.name} - {self.profession}"


AGENT_CATALOG: dict[str, AgentProfile] = {
    "orchestrator": AgentProfile(
        id="orchestrator",
        name="Ian",
        profession="Orquestador",
        color="#38BDF8",
        voice="es-ES-AlvaroNeural",
        rate="+0%",
        pitch="+0Hz",
        skills=(
            "Coordinación multiagente",
            "Gestión de contexto conversacional",
            "Síntesis de respuestas y tablas",
            "Confirmaciones de seguridad",
        ),
    ),
    "calendar": AgentProfile(
        id="calendar",
        name="Claudia",
        profession="Secretaria",
        color="#60A5FA",
        voice="es-ES-ElviraNeural",
        rate="+4%",
        pitch="+2Hz",
        skills=(
            "Google Calendar multi-calendario",
            "Detección de solapamientos",
            "Confirmación explícita en cambios",
            "Planificación de agenda",
        ),
    ),
    "librarian": AgentProfile(
        id="librarian",
        name="Aitor",
        profession="Bibliotecario",
        color="#FBBF24",
        voice="es-ES-AlvaroNeural",
        rate="-6%",
        pitch="-6Hz",
        skills=(
            "Organización dinámica y tags en Obsidian",
            "Enlazado semántico (embeddings + lectura)",
            "Recordatorios unificados y avisos",
            "Respaldo automático con Git",
        ),
    ),
    "finance": AgentProfile(
        id="finance",
        name="Jaime",
        profession="Economista",
        color="#34D399",
        voice="es-ES-AlvaroNeural",
        rate="+6%",
        pitch="+4Hz",
        skills=(
            "Lectura estricta de Google Sheets (readonly)",
            "Separación consumo vs inversión y fijos vs variables",
            "Comparativa histórica y detección de anomalías/recurrentes",
            "Previsión de cierre de mes y flujo Sankey",
        ),
    ),
    "engineer": AgentProfile(
        id="engineer",
        name="Valencia",
        profession="Ingeniero",
        color="#A78BFA",
        voice="es-ES-XimenaNeural",
        rate="+4%",
        pitch="-3Hz",
        skills=(
            "Inspección y explicación del repositorio",
            "Propuesta y planificación de features en Obsidian",
            "SDK Antigravity + edición en rama aislada y pytest",
            "Merge seguro a main con SHA de rollback",
        ),
    ),
    "graphics": AgentProfile(
        id="graphics",
        name="Natalia",
        profession="Grafista",
        color="#FB7185",
        voice="es-ES-ElviraNeural",
        rate="+6%",
        pitch="+8Hz",
        skills=(
            "Gráficas editoriales interactivas (ranking, curvas y anillos)",
            "Tablas comparativas de lectura limpia",
            "Renderizado SVG/PNG nítido para Telegram",
            "Sincronía automática oscuro y claro",
        ),
    ),
    "memory": AgentProfile(
        id="memory",
        name="Maia",
        profession="Memoria",
        color="#F472B6",
        voice="es-ES-XimenaNeural",
        rate="-6%",
        pitch="+5Hz",
        skills=(
            "Memoria híbrida (Core Blocks + Zettelkasten)",
            "Vigencia bi-temporal (ADD / UPDATE / INVALIDATE)",
            "Recuperación semántica + filtro anti-ruido",
            "Sincronización viva en Obsidian y Web",
        ),
    ),
}

# Approximate public USD pricing per 1M tokens (used for local cost estimation)
MODEL_PRICING_PER_1M_USD: dict[str, tuple[float, float]] = {
    "gemini-3.1-flash-lite": (0.075, 0.30),
    "gemini-3-flash-preview": (0.20, 1.20),
    "gemini-3.1-pro-preview": (1.25, 10.00),
    "gemini-3.1-pro-preview-customtools": (1.25, 10.00),
    "gemini-pro-latest": (1.25, 10.00),
    "gemini-4-hydrogen": (0.50, 3.00),
    "agy-cli/default": (0.0, 0.0),
    "agy-cli/gemini-4-carbon-low": (0.0, 0.0),
    "agy-cli/gemini-4-neon-low": (0.0, 0.0),
    "agy-cli/gemini-4-hydrogen-low": (0.0, 0.0),
    "agy-cli/gemini-4-hydrogen-high": (0.0, 0.0),
    "agy-cli/gemini-4-neon-high": (0.0, 0.0),
    "gemini-2.5-flash-lite": (0.10, 0.40),
    "gemini-2.5-flash": (0.30, 2.50),
    "gemini-2.5-pro": (1.25, 10.00),
}

AVAILABLE_GEMINI_MODELS: list[dict[str, str]] = [
    {"id": "gemini-3.1-flash-lite", "label": "Gemini 3.1 Flash Lite (Ultra rápido · AI Studio)"},
    {"id": "gemini-3-flash-preview", "label": "Gemini 3 Flash Preview (Rápido y equilibrado)"},
    {"id": "agy-cli/gemini-4-carbon-low", "label": "Antigravity Pro · Carbon Low (Rápido · Tu cuenta 97%)"},
    {"id": "agy-cli/gemini-4-neon-low", "label": "Antigravity Pro · Neon Low (Equilibrado · Tu cuenta 97%)"},
    {"id": "agy-cli/gemini-4-hydrogen-low", "label": "Antigravity Pro · Hydrogen Low (Potente · Tu cuenta 97%)"},
    {"id": "agy-cli/default", "label": "Antigravity Pro · Default (`agy` cuenta Pro)"},
    {"id": "gemini-3.1-pro-preview", "label": "Gemini 3.1 Pro Preview (Planificación avanzada)"},
    {"id": "gemini-3.1-pro-preview-customtools", "label": "Gemini 3.1 Pro CustomTools (Herramientas & Código)"},
    {"id": "gemini-pro-latest", "label": "Gemini Pro Latest"},
    {"id": "gemini-4-hydrogen", "label": "Gemini 4 Hydrogen (AI Studio SDK · 20/día Free Tier)"},
]

AVAILABLE_ENGINEER_SDK_MODELS: list[dict[str, str]] = [
    {"id": "agy-cli/gemini-4-hydrogen-high", "label": "Antigravity Pro · Hydrogen High (`agy` cuenta Pro)"},
    {"id": "agy-cli/gemini-4-neon-high", "label": "Antigravity Pro · Neon High (`agy` cuenta Pro)"},
    {"id": "agy-cli/gemini-4-carbon-low", "label": "Antigravity Pro · Carbon Low (`agy` rápido)"},
    {"id": "gemini-4-hydrogen", "label": "Gemini 4 Hydrogen (AI Studio Antigravity SDK)"},
    {"id": "gemini-3.1-pro-preview-customtools", "label": "Gemini 3.1 Pro CustomTools (Especialista código)"},
    {"id": "gemini-3.1-pro-preview", "label": "Gemini 3.1 Pro Preview (Razonamiento avanzado)"},
    {"id": "gemini-3-flash-preview", "label": "Gemini 3 Flash Preview (Rápido)"},
    {"id": "gemini-3.1-flash-lite", "label": "Gemini 3.1 Flash Lite (Muy económico)"},
]


def get_agent_profile(agent_name: str | None) -> AgentProfile:
    key = (agent_name or "orchestrator").strip().lower()
    return AGENT_CATALOG.get(key, AGENT_CATALOG["orchestrator"])


def estimate_cost_usd(model_name: str, input_tokens: int, output_tokens: int) -> float:
    clean = (model_name or "").replace("models/", "").strip().lower()
    in_rate, out_rate = MODEL_PRICING_PER_1M_USD.get(clean, (0.10, 0.40))
    cost = (max(0, input_tokens) / 1_000_000.0) * in_rate + (max(0, output_tokens) / 1_000_000.0) * out_rate
    return round(cost, 6)


def catalog_as_dicts() -> list[dict[str, Any]]:
    return [
        {
            "id": p.id,
            "name": p.name,
            "profession": p.profession,
            "color": p.color,
            "voice": p.voice,
            "rate": p.rate,
            "pitch": p.pitch,
            "skills": list(p.skills),
        }
        for p in AGENT_CATALOG.values()
    ]
