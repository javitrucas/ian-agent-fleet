"""Validate the arguments a model sends to a tool against the tool's declared schema.

Some models invent parameters (``time_min``, ``time_max``, ``category``…). Without a check the
call dies with a raw ``TypeError: ... unexpected keyword argument`` that tells the model nothing
useful, so it retries blindly. Here we answer with the list of valid parameters instead.
"""

from __future__ import annotations

import inspect
from typing import Any

from src.core.interfaces import ToolSpec

# Accepted even when not in the schema: the confirmation gate strips/ignores it.
_ALWAYS_ALLOWED = frozenset({"confirmed"})


def _accepted_by_function(spec: ToolSpec) -> set[str] | None:
    """Keyword names the function takes, or ``None`` when it takes ``**kwargs`` / can't be inspected."""
    try:
        sig = inspect.signature(spec.func)
    except (TypeError, ValueError):
        return None
    if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()):
        return None
    return {n for n, p in sig.parameters.items() if p.kind in (p.POSITIONAL_OR_KEYWORD, p.KEYWORD_ONLY)}


def unknown_tool_args(spec: ToolSpec, args: dict[str, Any] | None) -> list[str]:
    """Names in ``args`` that neither the schema nor the function accept.

    Only those would crash with ``TypeError``; parameters the function takes but the schema hides
    (internal aliases such as ``reminders``) keep working as before.
    """
    params = spec.parameters if isinstance(spec.parameters, dict) else {}
    props = params.get("properties")
    if not isinstance(props, dict) or params.get("additionalProperties") is True:
        return []
    accepted = _accepted_by_function(spec)
    if accepted is None:
        return []
    return sorted(str(k) for k in (args or {}) if k not in props and k not in accepted and k not in _ALWAYS_ALLOWED)


def check_tool_args(spec: ToolSpec, args: dict[str, Any] | None) -> dict[str, Any] | None:
    """Return an error payload for invented parameters, or ``None`` when the call is well formed."""
    unknown = unknown_tool_args(spec, args)
    if not unknown:
        return None
    valid = sorted(str(k) for k in (spec.parameters.get("properties") or {}))
    return {
        "status": "error",
        "error_type": "unknown_parameters",
        "message": (
            f"`{spec.name}` no tiene el/los parámetro(s) {', '.join(f'`{u}`' for u in unknown)}. "
            f"Parámetros válidos: {', '.join(f'`{v}`' for v in valid) or '(ninguno)'}. "
            "Repite la llamada solo con parámetros válidos; no inventes otros."
        ),
    }
