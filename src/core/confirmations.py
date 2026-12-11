"""Server-side confirmation gate for destructive / outward-facing tools.

The LLM must never be able to approve its own actions. Tools listed in
``CONFIRMATION_GATED_TOOLS`` are always executed with ``confirmed=False`` when the
model calls them: the tool validates its arguments and returns a preview, and this
module stores a pending confirmation row with the exact arguments. The action only
runs (with ``confirmed=True``) when the *user* approves that row via the Telegram /
web button or by replying "sí" (see ``Orchestrator.resolve_confirmation``).
"""

from __future__ import annotations

import copy
import functools
import inspect
import logging
from typing import Any, Callable

from src.core.database import Database
from src.core.interfaces import ToolSpec

logger = logging.getLogger(__name__)

# Tools whose `confirmed` argument is ignored when it comes from the model.
CONFIRMATION_GATED_TOOLS: frozenset[str] = frozenset(
    {
        # Calendar (create their own `update_event` / `delete_event` rows)
        "update_event",
        "delete_event",
        "quick_reschedule",
        # Gmail
        "send_email",
        # Strava
        "create_activity",
        # Engineer / Taller (launch autonomous work, merge to main via GitHub, discard branches)
        "start_engineering_task",
        "merge_engineering_task",
        "discard_engineering_task",
        # Flashcards (whole deck) and schedules
        "delete_deck",
        "delete_schedule",
    }
)

# Tools that only read data. Temporary "read-only" subagents get nothing else
# (allowlist, so new write tools are excluded by default).
READ_ONLY_TOOLS: frozenset[str] = frozenset(
    {
        # Calendar / Gmail
        "list_events", "check_availability", "find_free_slots", "search_emails", "read_email",
        # Engineer (inspection + tests, no writes)
        "get_repo_overview", "list_repo_files", "search_code", "read_code_file", "get_recent_updates",
        "get_git_status_and_diff", "list_available_models", "list_feature_plans", "list_git_branches",
        "get_fleet_quotas_and_telemetry", "preview_code_diff_in_chat", "run_tests", "run_frontend_build_check",
        "list_engineering_tasks", "get_engineering_task",
        # Finance
        "get_sheet_metadata", "read_expense_rows", "summarize_expenses", "compare_periods",
        "detect_anomalies_and_recurring", "forecast_month_end",
        # Garmin / Strava / Spotify
        "get_garmin_activities", "get_garmin_activity_detail", "get_garmin_health_stats",
        "get_garmin_training_summary", "list_activities", "get_activity_detail", "get_training_summary",
        "search_spotify", "get_current_playback", "list_playlists", "get_top_tracks", "get_recently_played",
        # Maps / weather / web
        "geocode_place", "search_places", "calculate_route", "reverse_geocode", "get_user_current_location",
        "get_weather_forecast", "check_outdoor_conditions", "get_weather_at_time",
        "web_search", "web_search_news", "read_web_page",
        # Obsidian (read)
        "vault_overview", "list_notes", "list_tags", "search_notes", "read_note", "find_semantic_candidates",
        # Memory / reminders (read)
        "list_active_preferences", "search_memories", "list_reminders",
        # Flashcards / schedules (read)
        "list_decks", "get_due_cards", "flashcard_stats", "list_schedules",
    }
)

GENERIC_ACTION_PREFIX = "tool:"

# action_type -> executor(payload) registered when a gated tool creates a confirmation.
_EXECUTORS: dict[str, Callable[[dict[str, Any]], Any]] = {}


def _summarize(tool_name: str, args: dict[str, Any]) -> str:
    if tool_name == "delete_deck":
        return f"Borrar el mazo de flashcards {args.get('deck_id') or args.get('deck') or '?'} y todas sus tarjetas"
    if tool_name == "delete_schedule":
        return f"Borrar la tarea programada {args.get('schedule_id', '?')}"
    if tool_name == "send_email":
        return f"Enviar correo a {args.get('to', '?')} — Asunto: '{args.get('subject', '')}'"
    if tool_name == "create_activity":
        return f"Registrar entreno en Strava: {args.get('name') or args.get('sport_type') or 'actividad'}"
    if tool_name == "start_engineering_task":
        base = args.get("base_branch") or "main"
        return (
            f"Lanzar tarea en el Taller: «{str(args.get('title', ''))[:100]}» "
            f"(rama aislada desde {base}; tests, commit, PR y CI)"
        )
    if tool_name == "merge_engineering_task":
        forced = " FORZANDO con checks en rojo" if args.get("force") else ""
        return (
            f"Mergear la PR de la tarea {args.get('task_id', '?')} en main{forced} "
            "(dispara CI y despliegue en el VPS)"
        )
    if tool_name == "discard_engineering_task":
        return f"Descartar la tarea {args.get('task_id', '?')}: cerrar PR, borrar rama y worktree"
    return f"Ejecutar {tool_name}"


def run_gated_tool(tool: ToolSpec, args: dict[str, Any], *, db: Database, session_id: str) -> Any:
    """Run a gated tool in preview mode and register a user-approvable confirmation."""
    clean_args = {k: v for k, v in (args or {}).items() if k != "confirmed"}
    if args and args.get("confirmed"):
        logger.warning("Ignorando confirmed=true enviado por el modelo en %s", tool.name)

    result = tool.func(**clean_args, confirmed=False)
    if not isinstance(result, dict) or result.get("status") != "confirmation_required":
        return result
    if "confirmation_id" in result:
        # The tool created its own row (calendar update/delete); it has its own executor.
        return result

    action_type = f"{GENERIC_ACTION_PREFIX}{tool.name}"
    func = tool.func
    _EXECUTORS[action_type] = lambda payload: func(**payload, confirmed=True)
    conf_id = db.create_pending_confirmation(
        session_id=session_id,
        action_type=action_type,
        payload=clean_args,
        summary_text=_summarize(tool.name, clean_args),
    )
    out = dict(result)
    out["confirmation_id"] = conf_id
    out["message"] = (
        "He creado una solicitud de confirmación. Muestra al usuario qué se va a hacer y dile que lo apruebe "
        "con el botón ✅ o respondiendo 'sí'. Tú NO puedes confirmarla ni volver a llamar a la herramienta para ejecutarla."
    )
    return out


def is_generic_action(action_type: str) -> bool:
    return action_type.startswith(GENERIC_ACTION_PREFIX)


def execute_generic_confirmation(db: Database, row: dict[str, Any]) -> dict[str, Any]:
    """Execute an approved generic confirmation row exactly once."""
    action_type = str(row["action_type"])
    executor = _EXECUTORS.get(action_type)
    if executor is None:
        return {
            "status": "error",
            "message": "La acción ya no se puede ejecutar (el servicio se reinició). Pídela de nuevo.",
        }
    # Mark as resolved *before* executing so a double click can never run it twice.
    db.resolve_pending_confirmation(int(row["id"]), "confirmed")
    try:
        result = executor(dict(row["payload"]))
    except Exception as exc:  # noqa: BLE001 - surface the error to the user
        logger.exception("Error ejecutando confirmación %s", action_type)
        return {"status": "error", "message": str(exc)}
    return result if isinstance(result, dict) else {"status": "ok", "result": result}


def _current_session_id() -> str:
    from src.tools.calendar_api import current_session_var  # local import: avoid cycles

    return current_session_var.get()


def guard_tool(spec: ToolSpec, db: Database) -> ToolSpec:
    """Return a copy of ``spec`` whose func can never be self-confirmed by the model.

    Applied when an agent is built, so every execution path (native loop, Antigravity
    SDK adapter, agy bridge) goes through the gate. ``confirmed`` is also removed from
    the JSON schema the model sees.
    """
    if spec.name not in CONFIRMATION_GATED_TOOLS or getattr(spec.func, "_confirmation_gated", False):
        return spec
    original = spec

    @functools.wraps(original.func)
    def gated(**kwargs: Any) -> Any:
        return run_gated_tool(original, kwargs, db=db, session_id=_current_session_id())

    try:
        sig = inspect.signature(original.func)
        gated.__signature__ = sig.replace(  # type: ignore[attr-defined]
            parameters=[p for name, p in sig.parameters.items() if name != "confirmed"]
        )
    except (TypeError, ValueError):
        pass
    gated.__annotations__ = {k: v for k, v in getattr(original.func, "__annotations__", {}).items() if k != "confirmed"}
    gated._confirmation_gated = True  # type: ignore[attr-defined]

    params = copy.deepcopy(spec.parameters)
    props = params.get("properties")
    if isinstance(props, dict):
        props.pop("confirmed", None)
    if isinstance(params.get("required"), list):
        params["required"] = [r for r in params["required"] if r != "confirmed"]
    description = (
        f"{spec.description} El sistema pedirá confirmación al usuario automáticamente; "
        "no existe forma de confirmar desde la herramienta."
    )
    return ToolSpec(name=spec.name, description=description, parameters=params, func=gated)


def guard_tools(tools: list[ToolSpec], db: Database) -> list[ToolSpec]:
    return [guard_tool(t, db) for t in tools]
