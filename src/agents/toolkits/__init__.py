"""Tool packages Ian loads per turn (agenda, notas, finanzas, memoria, música, entreno).

They replace the old single-domain agents (Claudia, Aitor, Jaime, Maia, Sofía, Matías):
instead of a delegation hop, Ian gets the package's tools and rules straight into its own
loop. The fast router preloads the packages a message needs; Ian can load more mid-turn
with ``cargar_herramientas``. Keeping each package small lets light models (flash-lite)
see only 15-25 tools at a time.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from src.core.interfaces import ToolSpec


@dataclass
class Toolkit:
    id: str  # Spanish id the model uses with cargar_herramientas ("agenda")
    label: str  # Human label ("Agenda, correo, tiempo y mapas")
    scope: str  # Router domain + memory scope of the retired agent ("calendar")
    summary: str  # One line for Ian's map of packages
    tools: list[ToolSpec] = field(default_factory=list)
    instructions: Callable[[], str] = lambda: ""

    def prompt_block(self) -> str:
        rules = (self.instructions() or "").strip()
        return f"\n\n## PAQUETE «{self.id}» ({self.label}) — cargado\n{rules}" if rules else ""


# Router domain (old agent id) → toolkit id.
SCOPE_TO_TOOLKIT: dict[str, str] = {
    "calendar": "agenda",
    "librarian": "notas",
    "finance": "finanzas",
    "memory": "memoria",
    "music": "musica",
    "trainer": "entreno",
}
