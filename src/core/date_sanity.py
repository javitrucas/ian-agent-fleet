"""Detect calendar dates written by the user that do not exist («31 de abril», «30 de febrero»).

Models tend to "fix" them silently (31 de abril → 30 de abril) and then create the event. The
orchestrator adds a warning to the turn so Ian asks instead of guessing.
"""

from __future__ import annotations

import calendar
import re

_MONTHS = {
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6,
    "julio": 7, "agosto": 8, "septiembre": 9, "setiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12,
}
_DATE_RE = re.compile(
    r"\b(\d{1,2})\s+de\s+(" + "|".join(_MONTHS) + r")(?:\s+(?:de|del)\s+(\d{4}))?\b",
    re.IGNORECASE,
)


def find_impossible_dates(text: str) -> list[str]:
    """Dates in ``text`` that never exist (or don't exist in the year given). Without a year,
    only days that no year has (31 de abril, 30 de febrero…) are flagged; 29 de febrero needs a year."""
    out: list[str] = []
    for m in _DATE_RE.finditer(text or ""):
        day, month = int(m.group(1)), _MONTHS[m.group(2).lower()]
        year = int(m.group(3)) if m.group(3) else None
        if day < 1:
            out.append(m.group(0))
            continue
        max_day = calendar.monthrange(year, month)[1] if year else calendar.monthrange(2024, month)[1]
        if day > max_day:
            out.append(m.group(0))
    return list(dict.fromkeys(out))


def impossible_date_notice(text: str) -> str:
    """Prompt line for the turn, or an empty string when every date exists."""
    bad = find_impossible_dates(text)
    if not bad:
        return ""
    names = ", ".join(f"«{b}»" for b in bad)
    return (
        f"\n[AVISO DE FECHA] El mensaje menciona {names}, que NO existe en el calendario. No la sustituyas por otra "
        "(ni «30 de abril», ni el día 1): no crees ni muevas nada con esa fecha; dile que no existe y pregúntale qué fecha quiere.\n"
    )
