"""Deterministic pre-LLM gates for prompt schedules.

A schedule may carry ``params["gate"]``: before spending an LLM call the runner asks a cheap, plain-code
question ("is there anything on the calendar today?"). If the answer is no the run is recorded as
``skipped`` with the reason and the model is never called. ``params["silent_if_nothing"]`` complements it
after the run: when the model answers with the sentinel ``[SIN NOVEDAD]`` the run is stored but nothing is
notified.

Everything fails open: unknown gate, missing provider or a provider that raises means "run".
"""

from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Callable

logger = logging.getLogger(__name__)

SILENT_SENTINEL = "[SIN NOVEDAD]"
GATE_ALWAYS = "siempre"
GATE_CALENDAR_TODAY = "calendario_hoy"
GATE_NEW_EMAIL = "correo_nuevo"
GATE_OPEN_COMMITMENTS = "compromisos_abiertos"
GATES = (GATE_ALWAYS, GATE_CALENDAR_TODAY, GATE_NEW_EMAIL, GATE_OPEN_COMMITMENTS)
# Longest tail allowed after the sentinel ("[SIN NOVEDAD] Nada que reportar hoy.") to still count as silent.
_MAX_SILENT_TAIL = 120

Provider = Callable[[], Any]


@dataclass(frozen=True)
class GateResult:
    run: bool
    reason: str = ""


def _clean(gate: str) -> str:
    raw = unicodedata.normalize("NFKD", str(gate or "")).encode("ascii", "ignore").decode()
    return re.sub(r"[\s\-]+", "_", raw.strip().lower())


def _count(value: Any) -> int:
    """Provider results may be a number, a list of items or a dict with `count`/`events`."""
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, dict):
        for key in ("count", "total"):
            if isinstance(value.get(key), (int, float)):
                return int(value[key])
        for key in ("events", "emails", "items", "commitments", "messages"):
            if isinstance(value.get(key), (list, tuple)):
                return len(value[key])
        return 0
    if isinstance(value, (list, tuple, set)):
        return len(value)
    return 0


def _check(provider: Provider | None, name: str, empty_reason: str) -> GateResult:
    if provider is None:
        return GateResult(True, f"Puerta «{name}» sin proveedor: se ejecuta igualmente.")
    try:
        n = _count(provider())
    except Exception as exc:  # noqa: BLE001 - a flaky service must not silence a schedule
        logger.warning("Puerta %s falló (%s); se ejecuta igualmente.", name, exc)
        return GateResult(True, f"Puerta «{name}» no disponible ({exc.__class__.__name__}): se ejecuta igualmente.")
    return GateResult(True, f"{n} para procesar.") if n > 0 else GateResult(False, empty_reason)


def evaluate_gate(
    gate: str,
    *,
    calendar_events_today: Provider | None = None,
    new_important_emails: Provider | None = None,
    open_commitments: Provider | None = None,
) -> GateResult:
    """Decide whether a prompt schedule should call the LLM now.

    ``calendar_events_today`` -> events (or their count) on today's calendar;
    ``new_important_emails`` -> count/list of new important emails;
    ``open_commitments`` -> open commitments (list or count).
    """
    name = _clean(gate)
    if name in {"", GATE_ALWAYS}:
        return GateResult(True, "")
    if name == GATE_CALENDAR_TODAY:
        return _check(calendar_events_today, name, "Hoy no hay eventos en el calendario.")
    if name == GATE_NEW_EMAIL:
        return _check(new_important_emails, name, "No hay correo nuevo importante.")
    if name == GATE_OPEN_COMMITMENTS:
        return _check(open_commitments, name, "No hay compromisos abiertos.")
    logger.warning("Puerta de programación desconocida: %r (se ejecuta igualmente).", gate)
    return GateResult(True, f"Puerta desconocida «{gate}»: se ejecuta igualmente.")


def is_silent_reply(text: str) -> bool:
    """True when the reply is the ``[SIN NOVEDAD]`` sentinel (optionally with a short remark)."""
    stripped = re.sub(r"^[\s*_`>#-]+", "", str(text or ""))
    if not stripped.upper().startswith(SILENT_SENTINEL):
        return False
    return len(stripped) - len(SILENT_SENTINEL) <= _MAX_SILENT_TAIL
