"""Ephemeral subagents: one-shot runner plus the parallel `lanzar_subagentes` tool (Ian, Natalia, Elias, Valencia)."""

from __future__ import annotations

import contextvars
import re
import uuid
from typing import Any, Callable

from src.agents.base import SpecialistAgent, current_datetime_context
from src.config import Settings
from src.core import job_executor
from src.core.confirmations import READ_ONLY_TOOLS
from src.core.database import Database
from src.core.interfaces import LLMClient, ToolSpec
from src.core.parallel import run_parallel_sync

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
    allowed_tools: frozenset[str] | set[str] | None = None,
) -> dict[str, Any]:
    """Spin up a single bounded temporary SpecialistAgent without recursive spawn tools."""
    clean_role = (role_name or "Subagente Temporal").strip()
    clean_mission = (mission or "").strip()
    if not clean_mission:
        return {"status": "error", "message": "La misión o tarea del subagente no puede estar vacía."}

    slug = _slugify(clean_role)
    sub_id = f"subagent:{slug}"
    # Temporary subagents are read-only by default (allowlist, so new write tools are excluded);
    # a parent may widen it with side-effect-free producers (sandboxed analysis, charts).
    allow = READ_ONLY_TOOLS | frozenset(allowed_tools or ())
    safe_tools: list[ToolSpec] = []
    seen_names: set[str] = set()
    for t in tools:  # dedupe: providers reject duplicate function declarations
        if t.name in allow and t.name != PARALLEL_SUBAGENTS_TOOL and t.name not in seen_names:
            seen_names.add(t.name)
            safe_tools.append(t)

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
            "y responde en español de forma clara y verificada, sin inventar datos. Si usas la web, cita la URL de "
            "cada dato; si la búsqueda falla o no trae nada útil, dilo en vez de responder de memoria."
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
        # Process-wide cap so several turns cannot start dozens of subagents on a small VPS.
        with job_executor.subagent_slot() as got_slot:
            if not got_slot:
                raise RuntimeError("Hay demasiados subagentes en marcha; inténtalo en un minuto.")
            job_token = job_executor.current_job_var.set(sub_job_id)
            try:
                res = sub_agent.run(
                    session_id=session_id,
                    turn_id=sub_turn_id,
                    task=clean_mission,
                    on_event=_sub_event,
                )
            finally:
                job_executor.current_job_var.reset(job_token)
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


# ---------------------------------------------------------------------------
# Parallel subagents (one level deep: subagents never get this tool)
# ---------------------------------------------------------------------------

PARALLEL_SUBAGENTS_TOOL = "lanzar_subagentes"
MAX_PARALLEL_SUBAGENTS = 4


def build_parallel_subagents_tool(
    *,
    creator: str,
    tools_provider: Callable[[], list[ToolSpec]],
    model_provider: Callable[[], str],
    llm_client: LLMClient,
    db: Database,
    settings: Settings,
    extra_allowed: frozenset[str] | set[str] = frozenset(),
    usage_hint: str = "",
    on_result: Callable[[dict[str, Any]], None] | None = None,
) -> ToolSpec:
    """`lanzar_subagentes`: run up to 4 bounded subagents at once with the caller's safe tools.

    Each subagent gets its own context, works on one sub-task and returns only its answer, so
    the caller's conversation stays small. They read (plus ``extra_allowed`` producers such as
    Natalia's sandboxed analysis) but never write, send or delete, and cannot spawn more.
    """

    def _launch(tareas: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        from src.tools.calendar_api import current_session_var

        jobs = [t for t in (tareas or []) if isinstance(t, dict) and str(t.get("mision") or "").strip()]
        if not jobs:
            return {"status": "error", "message": "Pasa al menos una tarea con `mision`."}
        dropped = max(0, len(jobs) - MAX_PARALLEL_SUBAGENTS)
        jobs = jobs[:MAX_PARALLEL_SUBAGENTS]
        session_id = current_session_var.get() or "web:default"
        turn_id = f"sub-{uuid.uuid4().hex[:8]}"
        tools = list(tools_provider())
        model_name = model_provider()

        def _runner(job: dict[str, Any]) -> Callable[[], dict[str, Any]]:
            def _run() -> dict[str, Any]:
                return run_temporary_subagent(
                    role_name=str(job.get("rol") or "Subagente"),
                    mission=str(job.get("mision") or ""),
                    instructions=str(job.get("instrucciones") or ""),
                    model_name=model_name,
                    tools=tools,
                    llm_client=llm_client,
                    db=db,
                    settings=settings,
                    session_id=session_id,
                    turn_id=turn_id,
                    creator=creator,
                    allowed_tools=extra_allowed,
                )

            return _run

        outcomes = run_parallel_sync([_runner(j) for j in jobs])
        results: list[dict[str, Any]] = []
        for job, out in zip(jobs, outcomes, strict=True):
            role = str(job.get("rol") or "Subagente")
            if isinstance(out, BaseException):
                results.append({"rol": role, "status": "error", "message": str(out)[:300]})
                continue
            if on_result is not None:
                on_result(out)
            results.append(
                {
                    "rol": role,
                    "status": out.get("status", "ok"),
                    "respuesta": out.get("reply", "") if out.get("status") == "ok" else out.get("message", ""),
                    "herramientas": out.get("tools_used", []),
                }
            )
        payload: dict[str, Any] = {"status": "ok", "resultados": results}
        if dropped:
            payload["aviso"] = f"Máximo {MAX_PARALLEL_SUBAGENTS} subagentes a la vez: se ignoraron {dropped} tareas."
        return payload

    return ToolSpec(
        name=PARALLEL_SUBAGENTS_TOOL,
        description=(
            f"Lanza de 1 a {MAX_PARALLEL_SUBAGENTS} subagentes temporales EN PARALELO, cada uno con su propia tarea y "
            "contexto, y devuelve sus respuestas juntas. Úsalo solo cuando haya partes independientes y largas que "
            "ganen haciéndose a la vez (varias búsquedas, varias gráficas del mismo dato, comparar opciones); para "
            "algo corto hazlo tú directamente. Los subagentes usan tus herramientas de lectura"
            + (" y de análisis" if extra_allowed else "")
            + ", nunca escriben, envían ni borran, y no pueden crear más subagentes."
            + (f" {usage_hint}" if usage_hint else "")
        ),
        parameters={
            "type": "object",
            "properties": {
                "tareas": {
                    "type": "array",
                    "description": f"Entre 1 y {MAX_PARALLEL_SUBAGENTS} tareas independientes.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "rol": {"type": "string", "description": "Rol corto (ej. 'Buscador de hoteles en Lisboa')."},
                            "mision": {"type": "string", "description": "Tarea completa y autosuficiente, con todos los datos que necesita."},
                            "instrucciones": {"type": "string", "description": "Opcional: formato o criterio de la respuesta."},
                        },
                        "required": ["rol", "mision"],
                    },
                },
            },
            "required": ["tareas"],
        },
        func=_launch,
    )
