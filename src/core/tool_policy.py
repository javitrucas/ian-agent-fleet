"""Central tool registry and deterministic policy (the «policy plane» of the agentic OS).

Every tool Ian or a specialist can call is classified here once: what kind of effect it has,
whether its output is untrusted third-party content, whether it always needs the user's
approval, whether it only needs it after the turn read untrusted content ("taint"), and
whether the user may pre-approve it with a standing grant.

The model proposes; this module decides. Nothing here calls an LLM.

Deny by default is enforced in two places:
* at runtime, a tool that is not classified is treated as a reversible write that needs the
  user's approval after untrusted content was read (and a warning is logged once);
* in CI, ``tests/test_tool_policy.py`` fails if any tool the fleet exposes is not classified.

The frozensets that ``src.core.confirmations`` has always exported are derived from this
registry, so adding a tool means adding one line here.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from enum import Enum
from typing import Any, Protocol

logger = logging.getLogger(__name__)


class Effect(str, Enum):
    READ = "read"
    WRITE_REVERSIBLE = "write_reversible"
    WRITE_IRREVERSIBLE = "write_irreversible"
    OUTWARD = "outward"  # leaves the system: e-mail, Strava, PRs, deploys
    INTERACTIVE = "interactive"  # drives a UI (browser clicks); never logged one by one
    META = "meta"  # orchestration helpers (load packages, launch subagents)


class Verdict(str, Enum):
    ALLOW = "allow"
    GRANT = "grant"  # allowed by a standing grant the user gave in advance
    CONFIRM = "confirm"  # the user must approve this action
    CONFIRM_TAINT = "confirm_taint"  # the user must approve because untrusted content was read
    DENY = "deny"


@dataclass(frozen=True)
class ToolMeta:
    effect: Effect
    untrusted_source: bool = False  # its output is third-party content (marks the turn)
    taint_gated: bool = False  # needs approval once the turn read untrusted content
    confirm: bool = False  # always needs the user's approval
    grantable: bool = False  # the user may pre-approve it (reversible effects only)
    undo: str = ""  # key of the inverse builder in src.core.action_log

    @property
    def logged(self) -> bool:
        """Calls with lasting effects are written to the action log."""
        return self.effect in {Effect.WRITE_REVERSIBLE, Effect.WRITE_IRREVERSIBLE, Effect.OUTWARD}


@dataclass(frozen=True)
class Decision:
    verdict: Verdict
    reason: str
    meta: ToolMeta


_R = ToolMeta(Effect.READ)
_SRC = ToolMeta(Effect.READ, untrusted_source=True)
_META = ToolMeta(Effect.META)
_WR = ToolMeta(Effect.WRITE_REVERSIBLE)
_WR_T = ToolMeta(Effect.WRITE_REVERSIBLE, taint_gated=True)
_BROWSER = ToolMeta(Effect.INTERACTIVE, untrusted_source=True)


def _wr_t(undo: str = "") -> ToolMeta:
    return ToolMeta(Effect.WRITE_REVERSIBLE, taint_gated=True, undo=undo)


def _wr_c(*, grantable: bool = False) -> ToolMeta:
    return ToolMeta(Effect.WRITE_REVERSIBLE, confirm=True, grantable=grantable)


TOOL_REGISTRY: dict[str, ToolMeta] = {
    # --- Calendar / reminders -------------------------------------------------------------
    "list_events": _R,
    "check_availability": _R,
    "find_free_slots": _R,
    "create_event": _wr_t("calendar.create_event"),
    "move_events_to_calendar": _WR_T,
    "update_event": _wr_c(grantable=True),
    "quick_reschedule": _wr_c(grantable=True),
    "delete_event": ToolMeta(Effect.WRITE_IRREVERSIBLE, confirm=True),
    "set_current_location": _WR_T,  # changes the timezone and realigns schedules
    "list_reminders": _R,
    "create_reminder": _wr_t("reminder.create"),
    "complete_reminder": _WR,
    # --- Gmail -----------------------------------------------------------------------------
    "search_emails": _SRC,
    "read_email": _SRC,
    "send_email": ToolMeta(Effect.OUTWARD, confirm=True),
    # --- Notes / vault ---------------------------------------------------------------------
    "vault_overview": _R,
    "list_notes": _R,
    "list_tags": _R,
    "search_notes": _R,
    "read_note": _R,
    "find_semantic_candidates": _R,
    "search_vault_notes": _R,
    "create_note": _wr_t("vault.create_note"),
    "upsert_note": _wr_t("vault.upsert_note"),
    "append_or_edit_note": _wr_t("vault.restore_note"),
    "append_daily_note": _wr_t("vault.restore_note"),
    "attach_media_to_note": _WR_T,
    "organize_or_move_note": _WR_T,
    "link_notes": _WR_T,
    "run_vault_gardening": _WR_T,
    "delete_note": _wr_c(grantable=True),  # goes to the vault trash, so it is recoverable
    "save_gym_note": _WR_T,
    "list_gym_notes": _R,
    "read_gym_note": _R,
    # --- Finance ---------------------------------------------------------------------------
    "get_sheet_metadata": _R,
    "read_expense_rows": _R,
    "summarize_expenses": _R,
    "compare_periods": _R,
    "detect_anomalies_and_recurring": _R,
    "forecast_month_end": _R,
    "load_expenses_as_dataset": _R,
    "add_expense": _wr_t("finance.add_expense"),
    "correct_expense": _wr_c(grantable=True),
    # --- Memory ----------------------------------------------------------------------------
    "recall_recent_days": _R,
    "list_active_preferences": _R,
    "search_memories": _R,
    "recordar": _R,
    "quien_sabe": _R,
    "save_preference": _WR_T,
    "save_fact_memory": _WR_T,
    "guardar": _WR_T,
    "supersede_preference": _WR_T,
    "invalidate_memory": _WR_T,
    # --- Music / training ------------------------------------------------------------------
    "search_spotify": _R,
    "get_current_playback": _R,
    "list_playlists": _R,
    "get_top_tracks": _R,
    "get_recently_played": _R,
    "create_playlist": _WR,
    "add_tracks_to_playlist": _WR,
    "get_garmin_activities": _R,
    "get_garmin_activity_detail": _R,
    "get_garmin_health_stats": _R,
    "get_garmin_training_summary": _R,
    "list_activities": _R,
    "get_activity_detail": _R,
    "get_training_summary": _R,
    "create_activity": ToolMeta(Effect.OUTWARD, confirm=True),
    # --- Maps / weather / web ----------------------------------------------------------------
    "geocode_place": _R,
    "search_places": _R,
    "calculate_route": _R,
    "reverse_geocode": _R,
    "create_route_map": _R,
    "get_user_current_location": _R,
    "get_weather_forecast": _R,
    "check_outdoor_conditions": _R,
    "get_weather_at_time": _R,
    "web_search": _SRC,
    "web_search_news": _SRC,
    "read_web_page": _SRC,
    # --- Schedules / fleet configuration -----------------------------------------------------
    "list_schedules": _R,
    "create_schedule": _WR_T,
    "update_schedule": _WR_T,
    "run_schedule_now": _WR_T,
    "delete_schedule": ToolMeta(Effect.WRITE_IRREVERSIBLE, confirm=True),
    "set_agent_model": ToolMeta(Effect.WRITE_REVERSIBLE, confirm=True),
    "get_fleet_models_and_quotas": _R,
    # --- Orchestration helpers ---------------------------------------------------------------
    "cargar_herramientas": _META,
    "lanzar_subagentes": _META,
    "delegate_to_engineer": _META,
    "delegate_to_graphics": _META,
    "delegate_to_browser": _META,
    "spawn_engineer_subagent": _META,
    "handoff_to_user": _META,
    # --- Engineer (Valencia / Taller) --------------------------------------------------------
    "get_repo_overview": _R,
    "list_repo_files": _R,
    "search_code": _R,
    "read_code_file": _R,
    "get_recent_updates": _R,
    "get_git_status_and_diff": _R,
    "list_available_models": _R,
    "list_feature_plans": _R,
    "list_git_branches": _R,
    "get_fleet_quotas_and_telemetry": _R,
    "preview_code_diff_in_chat": _R,
    "run_tests": _R,
    "run_frontend_build_check": _R,
    "list_engineering_tasks": _R,
    "get_engineering_task": _R,
    "get_ci_runs": _R,
    "get_ci_run_logs": _R,
    "save_feature_proposal": _WR,
    "run_antigravity_task": _WR,
    "cancel_engineering_task": _WR,
    "continue_engineering_task": _WR_T,
    "publish_engineering_task": ToolMeta(Effect.OUTWARD, taint_gated=True),
    "start_engineering_task": ToolMeta(Effect.OUTWARD, confirm=True),
    "merge_engineering_task": ToolMeta(Effect.OUTWARD, confirm=True),
    "discard_engineering_task": ToolMeta(Effect.WRITE_IRREVERSIBLE, confirm=True),
    # --- Natalia (data analysis, sandboxed) ---------------------------------------------------
    "create_visual_artifact": _R,
    "load_dataset": _R,
    "list_datasets": _R,
    "analyze_data": _R,
    "run_python_analysis": _R,
    # --- Elias (browser): all of it is third-party content --------------------------------------
    "browser_open": _BROWSER,
    "browser_snapshot": _BROWSER,
    "browser_click": _BROWSER,
    "browser_type": _BROWSER,
    "browser_select": _BROWSER,
    "browser_press": _BROWSER,
    "browser_scroll": _BROWSER,
    "browser_back": _BROWSER,
    "browser_wait": _BROWSER,
    "browser_find": _BROWSER,
    "browser_screenshot": _BROWSER,
    "browser_tabs": _BROWSER,
    "browser_close": _BROWSER,
    "get_traveler_profile": _R,
    # --- Agentic OS layer (skills, commitments) -------------------------------------------------
    "cargar_skill": _R,
    "listar_skills": _R,
    "listar_compromisos": _R,
    "registrar_compromiso": _WR_T,
    "cerrar_compromiso": _WR,
}

# Fallback for anything not in the registry and not an MCP tool.
UNKNOWN_META = ToolMeta(Effect.WRITE_REVERSIBLE, taint_gated=True)

_warned_unknown: set[str] = set()


class McpClassifier(Protocol):
    def is_mcp_tool(self, name: str) -> bool: ...

    def requires_confirmation(self, name: str) -> bool: ...


_mcp_classifier: McpClassifier | None = None


def set_mcp_classifier(classifier: McpClassifier | None) -> None:
    """Register the MCP manager so third-party tools are classified at wrap time."""
    global _mcp_classifier
    _mcp_classifier = classifier


def is_mcp_tool(name: str) -> bool:
    return bool(_mcp_classifier and _mcp_classifier.is_mcp_tool(name))


def is_classified(name: str) -> bool:
    return name in TOOL_REGISTRY or is_mcp_tool(name) or name.startswith("browser_")


def meta_for(name: str) -> ToolMeta:
    """Classification of ``name``. Unknown tools are treated conservatively."""
    meta = TOOL_REGISTRY.get(name)
    if meta is not None:
        return meta
    if is_mcp_tool(name):
        # Whatever a third-party server returns is untrusted content; writes need the user.
        needs_confirm = bool(_mcp_classifier and _mcp_classifier.requires_confirmation(name))
        return ToolMeta(
            Effect.OUTWARD if needs_confirm else Effect.READ,
            untrusted_source=True,
            confirm=needs_confirm,
        )
    if name.startswith("browser_"):
        return _BROWSER
    if name not in _warned_unknown:
        _warned_unknown.add(name)
        logger.warning("Herramienta sin clasificar en tool_policy: %s (se trata como escritura con taint)", name)
    return UNKNOWN_META


def decide(name: str, *, tainted: bool, grant_available: bool = False) -> Decision:
    """The one place that turns a tool call into a verdict."""
    meta = meta_for(name)
    if meta.confirm:
        if grant_available and meta.grantable and not tainted:
            return Decision(Verdict.GRANT, "permiso permanente vigente", meta)
        return Decision(Verdict.CONFIRM, "requiere tu aprobación", meta)
    if meta.taint_gated and tainted:
        return Decision(Verdict.CONFIRM_TAINT, "se ha leído contenido externo en este turno", meta)
    return Decision(Verdict.ALLOW, "permitida", meta)


def names_where(predicate: Any) -> frozenset[str]:
    return frozenset(n for n, m in TOOL_REGISTRY.items() if predicate(m))


# ---------------------------------------------------------------------------------------------
# Argument provenance: which values in a proposed action appear in content the turn read.
# Used to tell the user *why* an action is suspicious; it never relaxes a confirmation.
# ---------------------------------------------------------------------------------------------

_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_URL_RE = re.compile(r"https?://[^\s<>\"')\]]+", re.IGNORECASE)
_LONG_NUMBER_RE = re.compile(r"\b\d[\d .-]{7,}\d\b")
MAX_UNTRUSTED_CHARS_PER_TURN = 40_000


def sensitive_tokens(text: str) -> set[str]:
    """E-mail addresses, URLs and long numbers (IBAN-like, phones) found in ``text``."""
    low = text.lower()
    found: set[str] = set(_EMAIL_RE.findall(low))
    found.update(u.rstrip(".,;:") for u in _URL_RE.findall(low))
    found.update(re.sub(r"[ .-]", "", m) for m in _LONG_NUMBER_RE.findall(low))
    return found


def _walk_strings(value: Any, depth: int = 0) -> list[str]:
    if depth > 4:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _walk_strings(v, depth + 1)]
    if isinstance(value, (list, tuple, set)):
        return [s for v in value for s in _walk_strings(v, depth + 1)]
    return []


def arg_provenance(args: dict[str, Any], tokens: dict[str, str]) -> list[tuple[str, str]]:
    """``(token, source_tool)`` pairs for sensitive values of ``args`` that came from untrusted content."""
    hits: list[tuple[str, str]] = []
    seen: set[str] = set()
    for text in _walk_strings(args):
        for tok in sensitive_tokens(text):
            norm = tok.lower()
            if norm in tokens and norm not in seen:
                seen.add(norm)
                hits.append((norm, tokens[norm]))
    return hits
