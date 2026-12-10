"""Ephemeral one-shot subagent runner shared by Ian (Orchestrator) and Valencia (Engineer)."""

from __future__ import annotations

import contextvars
import re
import uuid
from typing import Any, Callable

from src.agents.base import SpecialistAgent, current_datetime_context
from src.config import Settings
from src.core.database import Database
from src.core.interfaces import LLMClient, ToolSpec

_SLUG_RE = re.compile(r"[^a-z0-9_-]+")

# Carries (live_tracker, on_event) across async/thread calls so both Ian and Valencia emit live subagent events
current_subagent_hooks_var: contextvars.ContextVar[tuple[Any, Callable[[dict[str, Any]], None] | None] | None] = (
    contextvars.ContextVar("current_subagent_hooks_var", default=None)
)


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

    hooks = current_subagent_hooks_var.get()
    tracker = hooks[0] if hooks else None
    emit_cb = on_event or (hooks[1] if hooks else None)

    sub_job_id = (
        tracker.start_job(
            session_id=session_id,
            agent_name=creator,
            task=clean_mission,
            mode="subagent",
            parent_agent=creator,
            is_subagent=True,
            role_name=clean_role,
            model_name=model_name,
        )
        if tracker is not None
        else f"sub_{uuid.uuid4().hex[:8]}"
    )

    if emit_cb is not None:
        emit_cb({"type": "tool_call", "agent": creator, "tool": f"subagent:{clean_role}"})
        emit_cb(
            {
                "type": "subagent_start",
                "job_id": sub_job_id,
                "parent_agent": creator,
                "role_name": clean_role,
                "model": model_name,
            }
        )

    def _sub_event(ev: dict[str, Any]) -> None:
        if tracker is not None and ev.get("type") in {"tool_call", "tool_result"}:
            tracker.record_step(
                sub_job_id,
                kind=str(ev.get("type")),
                tool=str(ev.get("tool") or ""),
                status="running" if ev.get("type") == "tool_call" else str(ev.get("status") or "ok"),
            )
        if emit_cb is not None:
            emit_cb({**ev, "subagent_job_id": sub_job_id, "parent_agent": creator})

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
    try:
        res = sub_agent.run(
            session_id=session_id,
            turn_id=sub_turn_id,
            task=clean_mission,
            on_event=_sub_event,
        )
        if tracker is not None:
            tracker.finish_job(sub_job_id, status="done", reply=res.reply)
    except Exception as exc:
        if tracker is not None:
            tracker.finish_job(sub_job_id, status="error", error=str(exc))
        if emit_cb is not None:
            emit_cb({"type": "subagent_done", "job_id": sub_job_id, "parent_agent": creator, "role_name": clean_role})
        raise

    if emit_cb is not None:
        emit_cb({"type": "subagent_done", "job_id": sub_job_id, "parent_agent": creator, "role_name": clean_role})

    return {
        "status": "ok",
        "subagent_id": sub_id,
        "job_id": sub_job_id,
        "role_name": clean_role,
        "model": model_name,
        "reply": res.reply,
        "tools_used": [t.tool_name for t in res.tools_executed],
        "tools_executed_records": res.tools_executed,
        "input_tokens": res.input_tokens,
        "output_tokens": res.output_tokens,
    }
