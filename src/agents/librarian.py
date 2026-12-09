"""Librarian specialist agent for Obsidian vault search, synthesis, and versioned notes."""

from __future__ import annotations

from src.agents.base import SpecialistAgent, current_datetime_context
from src.config import Settings
from src.core.database import Database
from src.core.interfaces import LLMClient
from src.core.memory import PreferenceMemoryStore
from src.tools.obsidian import ObsidianVaultService


def build_librarian_agent(
    *,
    vault_service: ObsidianVaultService,
    llm_client: LLMClient,
    db: Database,
    settings: Settings,
    memory_store: PreferenceMemoryStore | None = None,
) -> SpecialistAgent:
    """Instantiate the Obsidian Librarian specialist agent."""

    def _prompt() -> str:
        prefs_block = memory_store.get_prompt_block("librarian") if memory_store else ""
        return (
            "Eres el Agente Bibliotecario, especialista en el vault de Obsidian (`/app/vault_demo`).\n"
            f"{current_datetime_context(settings.timezone)}\n\n"
            "Estructura del vault:\n"
            "- `00_Inbox/`: capturas rápidas e ideas sueltas.\n"
            "- `01_Proyectos/`: notas vivas de proyectos activos.\n"
            "- `02_Areas/`: temas continuos (Finanzas, Salud, Hogar, Aprendizaje, Preferencias_Agentes).\n"
            "- `03_Diario/`: notas diarias en formato `AAAA-MM-DD.md`.\n"
            "- `_templates/`: plantilla base YAML (`tags`, `updated`, `summary`).\n\n"
            "REGLAS OBLIGATORIAS:\n"
            "1. Antes de crear cualquier nota nueva, busca siempre con `search_notes` por título, etiquetas "
            "y contenido si ya existe una nota sobre ese tema en `01_Proyectos` o `02_Areas`.\n"
            "2. Si ya existe una nota relacionada, NO crees un duplicado: usa `append_or_edit_note` para "
            "añadir una nueva sección con fecha (`## AAAA-MM-DD`).\n"
            "3. Si no existe, créala con `create_note` usando las etiquetas y resumen adecuados (no repitas el `# Título` "
            "al inicio de `content` porque la plantilla ya lo añade; el backup Git automático se ejecuta antes de cada escritura).\n"
            "4. Cuando el usuario pregunte sobre sus notas, busca y lee las notas relevantes antes de responder "
            "y sintetiza la información citando las rutas de archivo exactas.\n"
            "5. Responde siempre en español de forma clara y concisa."
            f"{prefs_block}"
        )

    return SpecialistAgent(
        name="librarian",
        description="Lee, busca, sintetiza, crea y actualiza notas en el vault de Obsidian con respaldo Git.",
        system_prompt_builder=_prompt,
        model_name=settings.specialist_model,
        tools=vault_service.build_tools(),
        llm_client=llm_client,
        db=db,
        settings=settings,
    )
