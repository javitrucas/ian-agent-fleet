"""Centralized catalog of agent identities, colors, Spain (es-ES) voices, and model pricing."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import yaml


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


FLEET_DEFINITION_PATH = Path(__file__).resolve().parent.parent / "agents" / "fleet.yaml"


@dataclass(frozen=True)
class FleetAgentSpec:
    """Declarative entry of ``src/agents/fleet.yaml`` (identity + how Ian delegates to it)."""

    profile: AgentProfile
    delegate_tool: str = ""
    brief: str = ""


def load_fleet_definition(path: Path | None = None) -> list[FleetAgentSpec]:
    """Load the fleet from YAML, validating the fields every channel relies on."""
    raw = yaml.safe_load((path or FLEET_DEFINITION_PATH).read_text(encoding="utf-8")) or {}
    out: list[FleetAgentSpec] = []
    seen: set[str] = set()
    for item in raw.get("agents") or []:
        missing = [k for k in ("id", "name", "profession", "color", "voice") if not item.get(k)]
        if missing:
            raise ValueError(f"fleet.yaml: al agente {item.get('id', '?')} le falta {', '.join(missing)}")
        agent_id = str(item["id"]).strip()
        if agent_id in seen:
            raise ValueError(f"fleet.yaml: id duplicado {agent_id}")
        seen.add(agent_id)
        voice = item["voice"]
        profile = AgentProfile(
            id=agent_id,
            name=str(item["name"]),
            profession=str(item["profession"]),
            color=str(item["color"]),
            voice=str(voice.get("name", "es-ES-AlvaroNeural")),
            rate=str(voice.get("rate", "+0%")),
            pitch=str(voice.get("pitch", "+0Hz")),
            skills=tuple(str(s) for s in item.get("skills") or ()),
        )
        out.append(
            FleetAgentSpec(
                profile=profile,
                delegate_tool=str(item.get("delegate_tool") or ""),
                brief=str(item.get("brief") or "").rstrip(),
            )
        )
    if "orchestrator" not in seen:
        raise ValueError("fleet.yaml debe definir el agente 'orchestrator'")
    return out


FLEET: list[FleetAgentSpec] = load_fleet_definition()
AGENT_CATALOG: dict[str, AgentProfile] = {spec.profile.id: spec.profile for spec in FLEET}

# Approximate public USD pricing per 1M tokens (used for local cost estimation)
MODEL_PRICING_PER_1M_USD: dict[str, tuple[float, float]] = {
    "auto": (0.0, 0.0),
    "auto-smart": (0.0, 0.0),
    "gemini-flash-lite-latest": (0.075, 0.30),
    "gemini-flash-latest": (0.15, 0.60),
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3.1-flash-lite-preview": (0.075, 0.30),
    "gemma-4-31b-it": (0.0, 0.0),
    "gemma-4-26b-a4b-it": (0.0, 0.0),
    "gemini-3.6-flash": (0.15, 0.60),
    "gemini-3.7-flash": (0.15, 0.60),
    "gemini-3.8-flash": (0.75, 3.75),
    "gemini-4-carbon": (0.20, 0.80),
    "gemini-4-neon": (0.30, 1.50),
    "gemini-3.5-flash": (0.20, 1.20),
    "gemini-3.1-flash-lite": (0.25, 1.50),
    "groq/openai/gpt-oss-120b": (0.0, 0.0),
    "groq/openai/gpt-oss-20b": (0.0, 0.0),
    "groq/qwen/qwen3.8-27b": (0.0, 0.0),
    "openrouter/google/gemma-4-31b-it:free": (0.0, 0.0),
    "openrouter/google/gemma-4-26b-a4b-it:free": (0.0, 0.0),
    "openrouter/google/gemini-2.5-flash-lite": (0.10, 0.40),
    "gemini-3-flash-preview": (0.20, 1.20),
    "gemini-3.1-pro-preview": (1.25, 10.00),
    "gemini-3.1-pro-preview-customtools": (1.25, 10.00),
    "gemini-pro-latest": (1.25, 10.00),
    "gemini-4-hydrogen": (0.50, 3.00),
    "agy-cli/default": (0.0, 0.0),
    "agy-cli/gemini-4-carbon-low": (0.0, 0.0),
    "agy-cli/gemini-4-carbon-medium": (0.0, 0.0),
    "agy-cli/gemini-4-carbon-high": (0.0, 0.0),
    "agy-cli/gemini-4-neon-low": (0.0, 0.0),
    "agy-cli/gemini-4-neon-medium": (0.0, 0.0),
    "agy-cli/gemini-4-neon-high": (0.0, 0.0),
    "agy-cli/gemini-4-neon-xhigh": (0.0, 0.0),
    "agy-cli/gemini-4-hydrogen-low": (0.0, 0.0),
    "agy-cli/gemini-4-hydrogen-medium": (0.0, 0.0),
    "agy-cli/gemini-4-hydrogen-high": (0.0, 0.0),
    "agy-cli/gemini-4-hydrogen-xhigh": (0.0, 0.0),
    "agy-cli/gemini-pro-orchestrator-neon": (0.0, 0.0),
    "agy-cli/gemini-pro-orchestrator": (0.0, 0.0),
    "agy-cli/gemini-pro-orchestrator-argon": (0.0, 0.0),
    "gemini-2.5-flash-lite": (0.10, 0.40),
    "gemini-2.5-flash": (0.30, 2.50),
    "gemini-2.5-pro": (1.25, 10.00),
}

_ALL_AGY_GEMINI_MODELS: list[dict[str, str]] = [
    {"id": "agy-cli/gemini-4-hydrogen-low", "label": "Gemini 4 Hydrogen (Low) · Rápido Pro (~4.3s)", "provider": "agy_gemini"},
    {"id": "agy-cli/gemini-4-hydrogen-medium", "label": "Gemini 4 Hydrogen (Medium) · Pro", "provider": "agy_gemini"},
    {"id": "agy-cli/gemini-4-hydrogen-high", "label": "Gemini 4 Hydrogen (High) · Potente Pro (~5-6s)", "provider": "agy_gemini"},
    {"id": "agy-cli/gemini-4-hydrogen-xhigh", "label": "Gemini 4 Hydrogen (XHigh) · Máximo Pro", "provider": "agy_gemini"},
    {"id": "agy-cli/gemini-4-carbon-low", "label": "Gemini 4 Carbon (Low) · Pro", "provider": "agy_gemini"},
    {"id": "agy-cli/gemini-4-carbon-medium", "label": "Gemini 4 Carbon (Medium) · Pro", "provider": "agy_gemini"},
    {"id": "agy-cli/gemini-4-carbon-high", "label": "Gemini 4 Carbon (High) · Pro", "provider": "agy_gemini"},
    {"id": "agy-cli/gemini-4-neon-low", "label": "Gemini 4 Neon (Low) · Equilibrado Pro", "provider": "agy_gemini"},
    {"id": "agy-cli/gemini-4-neon-medium", "label": "Gemini 4 Neon (Medium) · Pro", "provider": "agy_gemini"},
    {"id": "agy-cli/gemini-4-neon-high", "label": "Gemini 4 Neon (High) · Pro", "provider": "agy_gemini"},
    {"id": "agy-cli/gemini-4-neon-xhigh", "label": "Gemini 4 Neon (XHigh) · Máximo Pro", "provider": "agy_gemini"},
    {"id": "agy-cli/gemini-pro-orchestrator-neon", "label": "Orchestrator (Neon) · agy Pro", "provider": "agy_gemini"},
    {"id": "agy-cli/gemini-pro-orchestrator", "label": "Orchestrator (Carbon) · agy Pro", "provider": "agy_gemini"},
    {"id": "agy-cli/gemini-pro-orchestrator-argon", "label": "Orchestrator (Argon) · agy Pro", "provider": "agy_gemini"},
    {"id": "agy-cli/default", "label": "Antigravity Pro · Default (`agy` Gemini Pro)", "provider": "agy_gemini"},
]

_ALL_API_DIRECT_MODELS: list[dict[str, str]] = [
    {"id": "auto", "label": "Auto equilibrado · chat rápido y reserva según cuota", "provider": "auto"},
    {"id": "auto-smart", "label": "Auto calidad · prioriza razonamiento y herramientas", "provider": "auto"},
    {"id": "gemini-3.1-flash-lite", "label": "Gemini 3.1 Flash Lite (Alta cuota · ~1.3s · AI Studio)", "provider": "api_studio"},
    {"id": "gemini-3.1-flash-lite-preview", "label": "Gemini 3.1 Flash Lite Preview (~0.9s · AI Studio)", "provider": "api_studio"},
    {"id": "gemini-flash-lite-latest", "label": "Gemini Flash-Lite Latest (Ultra rápido · ~400ms · AI Studio)", "provider": "api_studio"},
    {"id": "gemini-3.5-flash-lite", "label": "Gemini 3.5 Flash-Lite (Rápido y estable · AI Studio)", "provider": "api_studio"},
    {"id": "gemini-flash-latest", "label": "Gemini Flash Latest (Inteligente · 20/día Free Tier)", "provider": "api_studio"},
    {"id": "gemini-3.8-flash", "label": "Gemini 3.8 Flash (Inteligente · 20/día Free Tier)", "provider": "api_studio"},
    {"id": "gemma-4-31b-it", "label": "Gemma 4 31B IT (Gratis cuota alta · ~11s · AI Studio)", "provider": "api_studio"},
    {"id": "gemma-4-26b-a4b-it", "label": "Gemma 4 26B A4B (Gratis MoE · AI Studio)", "provider": "api_studio"},
    {"id": "groq/openai/gpt-oss-120b", "label": "Groq · GPT-OSS 120B (Free)", "provider": "groq"},
    {"id": "groq/openai/gpt-oss-20b", "label": "Groq · GPT-OSS 20B (Free)", "provider": "groq"},
    {"id": "groq/qwen/qwen3.8-27b", "label": "Groq · Qwen 3.8 27B (Free)", "provider": "groq"},
    {"id": "openrouter/google/gemma-4-31b-it:free", "label": "OpenRouter · Gemma 4 31B (:free · $0)", "provider": "openrouter"},
    {"id": "openrouter/google/gemma-4-26b-a4b-it:free", "label": "OpenRouter · Gemma 4 26B (:free · $0)", "provider": "openrouter"},
    {"id": "openrouter/google/gemini-2.5-flash-lite", "label": "OpenRouter · Gemini 2.5 Flash-Lite (de pago)", "provider": "openrouter"},
    {"id": "gemini-3-flash-preview", "label": "Gemini 3 Flash Preview (Equilibrado · 20/día Free Tier)", "provider": "api_studio"},
    {"id": "gemini-3.1-flash-lite", "label": "Gemini 3.1 Flash Lite (Fallback · AI Studio)", "provider": "api_studio"},
    {"id": "gemini-3.1-pro-preview", "label": "Gemini 3.1 Pro Preview (Planificación · AI Studio)", "provider": "api_studio"},
    {"id": "gemini-3.1-pro-preview-customtools", "label": "Gemini 3.1 Pro CustomTools (Código · AI Studio)", "provider": "api_studio"},
    {"id": "gemini-pro-latest", "label": "Gemini Pro Latest (AI Studio)", "provider": "api_studio"},
]

_DIRECT_BY_ID: dict[str, dict[str, str]] = {m["id"]: m for m in _ALL_API_DIRECT_MODELS}
_AGY_BY_ID: dict[str, dict[str, str]] = {m["id"]: m for m in _ALL_AGY_GEMINI_MODELS}

AVAILABLE_GEMINI_MODELS: list[dict[str, str]] = [
    _DIRECT_BY_ID["auto"],
    _DIRECT_BY_ID["auto-smart"],
    _DIRECT_BY_ID["gemini-3.1-flash-lite"],
    _DIRECT_BY_ID["gemini-3.1-flash-lite-preview"],
    _DIRECT_BY_ID["gemini-flash-lite-latest"],
    _DIRECT_BY_ID["gemini-3.5-flash-lite"],
    _DIRECT_BY_ID["gemini-flash-latest"],
    _DIRECT_BY_ID["gemini-3.8-flash"],
    _DIRECT_BY_ID["gemma-4-31b-it"],
    _DIRECT_BY_ID["gemma-4-26b-a4b-it"],
    _DIRECT_BY_ID["groq/openai/gpt-oss-120b"],
    _DIRECT_BY_ID["groq/openai/gpt-oss-20b"],
    _DIRECT_BY_ID["openrouter/google/gemma-4-31b-it:free"],
    _DIRECT_BY_ID["openrouter/google/gemma-4-26b-a4b-it:free"],
    _DIRECT_BY_ID["openrouter/google/gemini-2.5-flash-lite"],
    _DIRECT_BY_ID["gemini-3-flash-preview"],
    *_ALL_AGY_GEMINI_MODELS,
    *[
        m
        for m in _ALL_API_DIRECT_MODELS
        if m["id"]
        not in {
            "auto",
            "auto-smart",
            "gemini-3.1-flash-lite",
            "gemini-3.1-flash-lite-preview",
            "gemini-flash-lite-latest",
            "gemini-3.5-flash-lite",
            "gemini-flash-latest",
            "gemini-3.8-flash",
            "gemma-4-31b-it",
            "gemma-4-26b-a4b-it",
            "groq/openai/gpt-oss-120b",
            "groq/openai/gpt-oss-20b",
            "openrouter/google/gemma-4-31b-it:free",
            "openrouter/google/gemma-4-26b-a4b-it:free",
            "openrouter/google/gemini-2.5-flash-lite",
            "gemini-3-flash-preview",
        }
    ],
]

AVAILABLE_ENGINEER_SDK_MODELS: list[dict[str, str]] = [
    _AGY_BY_ID["agy-cli/gemini-4-hydrogen-high"],
    _AGY_BY_ID["agy-cli/gemini-4-hydrogen-xhigh"],
    _AGY_BY_ID["agy-cli/gemini-4-hydrogen-low"],
    *[
        m
        for m in _ALL_AGY_GEMINI_MODELS
        if m["id"] not in {"agy-cli/gemini-4-hydrogen-high", "agy-cli/gemini-4-hydrogen-xhigh", "agy-cli/gemini-4-hydrogen-low"}
    ],
    {"id": "gemini-4-hydrogen", "label": "Gemini 4 Hydrogen · SDK heredado", "provider": "api_studio"},
    _DIRECT_BY_ID["gemini-3.1-pro-preview-customtools"],
    _DIRECT_BY_ID["gemini-3.1-pro-preview"],
    _DIRECT_BY_ID["gemini-3-flash-preview"],
    _DIRECT_BY_ID["gemini-flash-lite-latest"],
    _DIRECT_BY_ID["gemini-3.5-flash-lite"],
    _DIRECT_BY_ID["gemini-3.1-flash-lite"],
]


THINKING_LEVEL_OPTIONS: list[dict[str, Any]] = [
    {"id": "auto", "label": "Auto (según modelo)", "short_label": "Auto", "effort": None, "budget": None},
    {"id": "none", "label": "Sin razonamiento (none)", "short_label": "Off", "effort": "none", "budget": 0},
    {"id": "low", "label": "Bajo (low)", "short_label": "Low", "effort": "low", "budget": 1024},
    {"id": "medium", "label": "Medio (medium)", "short_label": "Med", "effort": "medium", "budget": 4096},
    {"id": "high", "label": "Alto (high)", "short_label": "High", "effort": "high", "budget": 8192},
    {"id": "xhigh", "label": "Muy alto (xhigh)", "short_label": "XHigh", "effort": "xhigh", "budget": 16384},
    {"id": "max", "label": "Máximo (max)", "short_label": "Max", "effort": "max", "budget": 24576},
]

VALID_THINKING_LEVELS: set[str] = {opt["id"] for opt in THINKING_LEVEL_OPTIONS}

_THINKING_LEVEL_ALIASES: dict[str, str] = {
    "auto": "auto",
    "default": "auto",
    "none": "none",
    "off": "none",
    "0": "none",
    "disabled": "none",
    "low": "low",
    "bajo": "low",
    "medium": "medium",
    "med": "medium",
    "medio": "medium",
    "high": "high",
    "alto": "high",
    "xhigh": "xhigh",
    "extra_high": "xhigh",
    "ultra": "xhigh",
    "max": "max",
    "maximo": "max",
    "máximo": "max",
}

_THINKING_BUDGET_MAP: dict[str, int] = {
    "none": 0,
    "low": 1024,
    "medium": 4096,
    "high": 8192,
    "xhigh": 16384,
    "max": 24576,
}


def normalize_thinking_level(level: str | None) -> str:
    """Normalize user/runtime thinking level into a canonical option id."""
    clean = (level or "").strip().lower()
    return _THINKING_LEVEL_ALIASES.get(clean, "auto")


def infer_effort_for_model(model_name: str | None, default: str = "low") -> str:
    """Infer matching `agy --effort` level from model suffix (-low, -medium, -high, -xhigh)."""
    clean = (model_name or "").strip().lower()
    for suffix in ("xhigh", "high", "medium", "low"):
        if clean.endswith(f"-{suffix}"):
            return suffix
    return default


def thinking_level_to_effort(
    level: str | None,
    model_name: str | None,
    default: str = "low",
) -> str:
    """Resolve effective `agy --effort` taking explicit thinking override before model suffix."""
    norm = normalize_thinking_level(level)
    if norm in ("none", "low", "medium", "high", "xhigh", "max"):
        return norm
    return infer_effort_for_model(model_name, default=default)


def thinking_level_to_gemini_budget(
    level: str | None,
    model_name: str | None,
    default_budget: int = 1024,
) -> int:
    """Resolve effective Gemini API thinking_budget from explicit override or model suffix."""
    norm = normalize_thinking_level(level)
    if norm in _THINKING_BUDGET_MAP:
        return _THINKING_BUDGET_MAP[norm]
    inferred = infer_effort_for_model(model_name, default="")
    if inferred in _THINKING_BUDGET_MAP:
        return _THINKING_BUDGET_MAP[inferred]
    return default_budget


def resolve_agent_thinking_level(db: Any, agent_name: str) -> str:
    """Read an agent's persisted thinking level override from runtime_settings."""
    if db is None:
        return "auto"
    saved = db.get_runtime_settings()
    levels = saved.get("agent_thinking_levels") if isinstance(saved, dict) else None
    if isinstance(levels, dict):
        return normalize_thinking_level(levels.get(agent_name))
    return "auto"


def resolve_engineer_sdk_thinking_level(db: Any) -> str:
    """Read Valencia's persisted SDK thinking level override from runtime_settings."""
    if db is None:
        return "auto"
    saved = db.get_runtime_settings()
    return normalize_thinking_level(saved.get("engineer_sdk_effort") if isinstance(saved, dict) else None)


_MODEL_SHORTHAND_ALIASES: dict[str, str] = {
    "auto": "auto",
    "auto-free": "auto",
    "auto-cheap": "auto",
    "auto-smart": "auto-smart",
    "smart": "auto-smart",
    "inteligente": "auto-smart",
    "gratis": "auto",
    "barato": "auto",
    "free": "auto",
    "gemma": "gemma-4-31b-it",
    "gemma-4": "gemma-4-31b-it",
    "groq": "groq/openai/gpt-oss-120b",
    "groq/llama-3.3-70b-versatile": "groq/openai/gpt-oss-120b",
    "groq/qwen/qwen3-32b": "groq/openai/gpt-oss-20b",
    "openrouter": "openrouter/google/gemma-4-31b-it:free",
    "openrouter/meta-llama/llama-3.3-70b-instruct:free": "openrouter/google/gemma-4-31b-it:free",
    "openrouter/google/gemma-3-27b-it:free": "openrouter/google/gemma-4-26b-a4b-it:free",
    "carbon": "agy-cli/gemini-4-carbon-low",
    "neon": "agy-cli/gemini-4-neon-medium",
    "hydrogen-low": "agy-cli/gemini-4-hydrogen-low",
    "hydrogen-medium": "agy-cli/gemini-4-hydrogen-medium",
    "hydrogen-high": "agy-cli/gemini-4-hydrogen-high",
    "hydrogen-xhigh": "agy-cli/gemini-4-hydrogen-xhigh",
    "hydrogen": "agy-cli/gemini-4-hydrogen-low",
    "flash-lite": "gemini-flash-lite-latest",
    "flash-lite-latest": "gemini-flash-lite-latest",
    "flash-3": "gemini-3-flash-preview",
}


def resolve_model_alias(raw_model: str) -> str:
    """Normalize stored model IDs and provider shorthand."""
    clean = (raw_model or "").strip()
    if not clean:
        return ""
    low = clean.lower()
    if low in _MODEL_SHORTHAND_ALIASES:
        return _MODEL_SHORTHAND_ALIASES[low]
    if "claude" in low:
        return "agy-cli/gemini-4-hydrogen-high" if "high" in low else "agy-cli/gemini-4-hydrogen-low"
    if low.startswith("agy-cli/"):
        return clean
    if low.startswith(("gemini-4-carbon", "gemini-4-neon", "gemini-4-hydrogen-", "gemini-pro-orchestrator")):
        return f"agy-cli/{clean}"
    return clean


def get_agent_profile(agent_name: str | None) -> AgentProfile:
    key = (agent_name or "orchestrator").strip().lower()
    return AGENT_CATALOG.get(key, AGENT_CATALOG["orchestrator"])


def estimate_cost_usd(model_name: str, input_tokens: int, output_tokens: int) -> float:
    clean = (model_name or "").replace("models/", "").strip().lower()
    in_rate, out_rate = MODEL_PRICING_PER_1M_USD.get(clean, (0.10, 0.40))
    if clean == "gemini-3.8-flash" and date.today() >= date(2027, 1, 1):
        in_rate, out_rate = 1.50, 7.50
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
