"""Ephemeral one-shot subagent runner shared by Ian (Orchestrator) and Valencia (Engineer)."""

from __future__ import annotations

import re
import uuid
from typing import Any, Callable

from src.agents.base import SpecialistAgent, current_datetime_context
from src.config import Settings
from src.core.database import Database
from src.core.interfaces import LLMClient, ToolSpec

_SLUG_RE = re.compile(r"[^a-z0-9_-]+")


def _slugify(label: str) -> str:
    cleaned = _SLUG_RE.sub("-", (label or "temp").strip().lower()).strip("-")
    return cleaned[:24] or "temp"


def run_temporary_subagent(
    *,
    role_name: str,
    mission: str,
    instructions: str = "",
    model_name: str,
    tools: list[ToolSpec],
    llm_client: LLMClient,
    db: Database,
    settings: Settings,
    session_id: str,
    turn_id: str,
    creator: str = "orchestrator",
    max_iterations: int = 5,
    on_event: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Spin up a single bounded temporary SpecialistAgent without recursive spawn tools."""
    clean_role = (role_name or "Subagente Temporal").strip()
    clean_mission = (mission or "").strip()
    if not clean_mission:
        return {"status": "error", "message": "La misión o tarea del subagente no puede estar vacía."}

    slug = _slugify(clean_role)
    sub_id = f"subagent:{slug}"
    safe_tools = [
        t
        for t in tools
        if not t.name.startswith("spawn_")
        and t.name not in {"set_agent_model", "apply_code_edit", "commit_feature_branch", "merge_feature_to_main", "create_feature_branch"}
    ]

    if on_event is not None:
        on_event({"type": "tool_call", "agent": creator, "tool": f"subagent:{clean_role}"})

    extra_block = f"\n\nINSTRUCCIONES ADICIONALES:\n{instructions.strip()}" if instructions.strip() else ""

    def _build_prompt() -> str:
        return (
            f"Eres un **subagente temporal** creado por **{creator}** con el rol: **{clean_role}**.\n"
            f"{current_datetime_context(settings.timezone)}\n\n"
            "Tu misión es única y acotada: investiga, analiza o sintetiza con precisión usando solo tus herramientas "
            "y responde en español de forma clara y verificada, sin inventar datos."
            f"{extra_block}"
        )

    sub_agent = SpecialistAgent(
        name=sub_id,
        description=f"Subagente temporal ({clean_role}) creado por {creator}",
        system_prompt_builder=_build_prompt,
        model_name=model_name,
        tools=safe_tools,
        llm_client=llm_client,
        db=db,
        settings=settings,
    )
    sub_agent.max_output_tokens_override = max(settings.max_output_tokens, 2048)  # type: ignore[attr-defined]

    sub_turn_id = f"{turn_id}-{uuid.uuid4().hex[:6]}"
    res = sub_agent.run(
        session_id=session_id,
        turn_id=sub_turn_id,
        task=clean_mission,
        on_event=on_event,
    )
    return {
        "status": "ok",
        "subagent_id": sub_id,
        "role_name": clean_role,
        "model": model_name,
        "reply": res.reply,
        "tools_used": [t.tool_name for t in res.tools_executed],
        "tools_executed_records": res.tools_executed,
        "input_tokens": res.input_tokens,
        "output_tokens": res.output_tokens,
    }
