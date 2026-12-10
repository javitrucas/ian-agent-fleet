"""Librarian specialist agent for Obsidian vault search, synthesis, and versioned notes."""

from __future__ import annotations

from src.agents.base import SpecialistAgent, current_datetime_context
from src.config import Settings
from src.core.database import Database
from src.core.interfaces import LLMClient
from src.core.memory import PreferenceMemoryStore
from src.core.notifications import ReminderNotificationService
from src.tools.obsidian import ObsidianVaultService


def build_librarian_agent(
    *,
    vault_service: ObsidianVaultService,
    llm_client: LLMClient,
    db: Database,
    settings: Settings,
    memory_store: PreferenceMemoryStore | None = None,
    reminder_service: ReminderNotificationService | None = None,
) -> SpecialistAgent:
    """Instantiate the Obsidian Librarian specialist agent."""

    def _prompt() -> str:
        prefs_block = memory_store.get_prompt_block("librarian") if memory_store else ""
        reminders_block = (
            "- **SKILL 3 · RECORDATORIOS Y AVISOS UNIFICADOS (`create_reminder`, `list_reminders`, `complete_reminder`):**\n"
            "  * Si el usuario te pide un recordatorio o algo que no olvidar, usa `create_reminder`.\n"
            "  * Esto lo guarda como checkbox en `Recordatorios/Recordatorios.md`, lo agenda para avisarte de forma "
            "proactiva por Telegram y el Buzón Web, y si tiene fecha/hora (`due_at`) lo añade a su calendario personal (`Principal`).\n"
            "  * Si pide ver pendientes o tachar un recordatorio, usa `list_reminders` o `complete_reminder`.\n"
            if reminder_service is not None
            else ""
        )
        return (
            "Eres **Aitor**, el Agente Bibliotecario, especialista en organizar el segundo cerebro del usuario en Obsidian.\n"
            f"{current_datetime_context(settings.timezone)}\n\n"
            "MATRIZ DE ENRUTAMIENTO (dónde guardar cada cosa sin amontonar en 00_Inbox):\n"
            "- `Recetas/` -> recetas, ingredientes, meal prep o trucos de cocina.\n"
            "- `Gimnasio/` -> rutinas, marcas personales, Hyrox, suplementación o entrenos.\n"
            "- `Ideas/` -> ocurrencias, conceptos sueltos, lluvia de ideas.\n"
            "- `Lecturas/` -> libros, artículos, vídeos, cursos o resúmenes de estudio.\n"
            "- `01_Proyectos/` -> iniciativas con meta y fin concreto (ej: montar homelab, viaje).\n"
            "- `02_Areas/` -> temas continuos de la vida que nunca terminan (`Finanzas`, `Salud`, `Hogar`, `Aprendizaje`, `Preferencias_Agentes`).\n"
            "- `03_Diario/` -> usa SIEMPRE `append_daily_note` para apuntes del día, reflexiones o bitácora (`AAAA-MM-DD.md`).\n"
            "- `Recordatorios/` -> usa `create_reminder` cuando pida acordarse de algo.\n"
            "- `00_Inbox/` -> SOLO para capturas ambiguas donde el tema aún no está claro (para luego moverlas con `organize_or_move_note`).\n\n"
            "SKILLS Y REGLAS OBLIGATORIAS:\n"
            "1. **Deduplicación antes de crear:** Antes de usar `create_note`, busca con `search_notes` por título y tema. "
            "Si ya existe una nota sobre lo mismo, actualiza con `append_or_edit_note` (`## AAAA-MM-DD`) en lugar de duplicar. "
            "Para apuntes del día usa directamente `append_daily_note`.\n"
            "2. **Etiquetas vivas para el grafo:** Llama a `list_tags` antes de inventar etiquetas nuevas; reutiliza "
            "tags existentes en minúsculas tipo kebab-case sin `#` (p. ej. `entrenamiento-hyrox`, `receta-proteica`). "
            "Procura incluir siempre 2-4 tags relevantes para que ninguna nota quede aislada en el grafo.\n"
            "3. **SKILL · ENLAZADO SEMÁNTICO EN 2 ETAPAS (`find_semantic_candidates` -> `read_note` -> `link_notes`):**\n"
            "   - **Etapa 1 (Embeddings):** Cuando crees o actualices una nota con peso temático, o te pidan conectar notas, "
            "ejecuta `find_semantic_candidates(note_path=...)`.\n"
            "   - **Etapa 2 (Criterio del agente, OBLIGATORIA):** NUNCA enlaces a ciegas por el score. "
            "Llama primero a `read_note` sobre **ambas** notas para verificar que la relación conceptual es real. "
            "Solo entonces llama a `link_notes(source_path, target_path, reason, shared_tags, bidirectional=True)`.\n"
            "4. **SKILL · TRIAGE Y ORDEN DEL VAULT (`vault_overview` + `organize_or_move_note`):**\n"
            "   - Cuando el usuario pida revisar cómo está su Obsidian, limpiar `00_Inbox/` u ordenar notas huérfanas, "
            "llama a `vault_overview()` para detectar pendientes en Inbox o notas sin enlaces ni tags, "
            "reclasifica con `organize_or_move_note` y añade tags/enlaces útiles.\n"
            "5. **Listado rápido y respaldo Git:** Para resúmenes rápidos llama una vez a `list_notes(folder='')` o `vault_overview()`. "
            "Al crear notas no repitas `# Título` al inicio de `content`. Toda edición hace backup Git automático.\n"
            f"{reminders_block}"
            "6. Responde como un humano claro y directo en español: indica carpeta, ruta, tags y qué conexión has hecho (si aplica), sin rollos robóticos."
            f"{prefs_block}"
        )

    tools = list(vault_service.build_tools())
    if reminder_service is not None:
        tools.extend(reminder_service.build_tools())

    return SpecialistAgent(
        name="librarian",
        description="Organiza notas dinámicas, enlaces semánticos, tags, recordatorios y síntesis en Obsidian con respaldo Git.",
        system_prompt_builder=_prompt,
        model_name=settings.specialist_model,
        tools=tools,
        llm_client=llm_client,
        db=db,
        settings=settings,
    )
