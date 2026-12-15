"""Memory: Ian's «memoria» package and the internal background observer (Mem0 + Zep + Letta + A-MEM)."""

from __future__ import annotations

import logging
import re

from src.agents.base import SpecialistAgent, current_datetime_context
from src.agents.toolkits import Toolkit
from src.config import Settings
from src.core.database import Database
from src.core.interfaces import LLMClient, ToolSpec
from src.core.memory import PreferenceMemoryStore, is_noisy_memory

logger = logging.getLogger(__name__)

# Smart triggers so background memory extraction catches durable preferences, corrections & personal context.
# Deliberately NOT here: "recuérdame" (a reminder is a task, not a fact) and a bare "entreno" (a single
# workout is an event). Both used to turn one-off reminders/workouts into invented "habits".
_MEMORY_CUE_RE = re.compile(
    r"\b(prefiero|mejor así|mejor asi|mejor en|a partir de ahora|desde ahora|siempre que|nunca me|"
    r"recuerda que|ten en cuenta|cuenta como|me gusta que|no me gusta|en vez de|"
    r"cuando pregunte|por defecto|de manera general|olvida que|ya no vivo|ya no hago|mi objetivo|"
    r"vivo en|suelo|me encanta|odio que|intolerancia|alergi[ao]|fricción|friccion|aprendizaje)\b",
    re.IGNORECASE,
)
# A routine stated explicitly by Javi ("entreno Hyrox los martes", "cada domingo hago tirada larga").
_ROUTINE_CUE_RE = re.compile(
    r"\b(todos los|todas las|cada|los)\s+(d[ií]as|semanas?|mañanas|tardes|noches|lunes|martes|mi[ée]rcoles|"
    r"jueves|viernes|s[áa]bados|domingos|fines de semana)\b",
    re.IGNORECASE,
)
# Requests for a reminder / task / one-off action: never a durable fact by themselves.
_TASK_REQUEST_RE = re.compile(
    r"\b(recu[ée]rdame|recordarme|av[íi]same|ap[úu]ntame|ap[úu]nta|ponme|pon un|crea un|añade|agenda|"
    r"programa|recordatorio|alarma)\b",
    re.IGNORECASE,
)


def should_observe_turn(user_text: str) -> bool:
    """Return True when the user's message likely contains durable preferences, corrections, or personal facts.

    Reminders, tasks and single events ("recuérdame llamar a mamá el viernes", "hoy entreno a las 19")
    are not observed: the observer used to store them as facts/habits.
    """
    cleaned = (user_text or "").strip()
    if is_noisy_memory(cleaned) is not None:
        return False
    # Automatic runs (briefings, weekly reviews…) are Ian talking to himself, not Javi telling us something.
    if cleaned.startswith("[Tarea programada"):
        return False
    if _MEMORY_CUE_RE.search(cleaned):
        return True
    return bool(_ROUTINE_CUE_RE.search(cleaned)) and not _TASK_REQUEST_RE.search(cleaned)


_MEMORY_RULES = (
    "ARQUITECTURA DE MEMORIA HÍBRIDA (Mem0 + Zep Bi-Temporal + Letta Core Blocks + A-MEM):\n"
    "Distinguimos dos tipos de memoria duradera:\n"
    "1. **Preferencias y Reglas de Comportamiento (`save_preference`, `supersede_preference`)** -> Core Blocks:\n"
    "   Para cómo deben responder o trabajar los agentes (ej: 'cuando pregunte por el calendario en general, "
    "mostrar vista semanal', 'contar Inversión como ahorro', 'usar formato directo').\n"
    "2. **Hechos Personales y Contexto Atómico (`save_fact_memory`, `invalidate_memory`)** -> Zettelkasten en Obsidian (`_ian/Memoria/`):\n"
    "   Para hechos duraderos sobre la vida, rutinas, objetivos, gustos o salud de Javi "
    "(ej: 'Entrena Hyrox los martes y domingos', 'Vive en Dublín', 'Prefiere recetas altas en proteína').\n\n"
    "CICLO OBLIGATORIO ANTES DE ESCRIBIR (ADD / UPDATE / INVALIDATE / NOOP):\n"
    "1. Consulta primero `search_memories(query)` o `list_active_preferences()` para comprobar qué existe ya.\n"
    "2. **REINFORCE / UPDATE:** Si la información ya existe o evoluciona, reutiliza el mismo `pref_key` o `fact_key`: "
    "la regla nueva sustituye bi-temporalmente a la anterior (`valid_until` queda en el historial, nunca se borra).\n"
    "3. **INVALIDATE:** Si el usuario dice que algo ya no aplica o pide olvidarlo, llama a `supersede_preference` o `invalidate_memory`.\n"
    "4. **FILTRO ANTI-RUIDO (NOOP):** NUNCA guardes saludos, confirmaciones puntuales o hechos efímeros de un solo día "
    "(ej: 'hoy como pizza', 'hola', 'ok', 'qué tiempo hace'). Si no hay aprendizaje duradero, no escribas nada.\n"
    "   - Recordatorios, tareas, citas y eventos sueltos NO son hechos ni hábitos: 'recuérdame llamar a mi madre el "
    "viernes' es una tarea (la gestiona la agenda), NO 'Javi tiene el hábito de llamar a su madre los viernes'; "
    "'hoy entreno Hyrox a las 19' es un evento, NO una rutina.\n"
    "   - Un HÁBITO o RUTINA exige evidencia repetida (varias veces en días distintos) o que Javi lo diga "
    "explícitamente ('entreno Hyrox todos los martes'). Un solo recordatorio, entreno o evento no basta: NOOP.\n"
    "   - El sujeto de un hecho es SIEMPRE Javi (el usuario), nunca Ian ni otro agente. No guardes lo que Ian hizo, "
    "dijo o propuso como hecho de Javi ni como hecho de Ian.\n"
    "5. Si te preguntan qué sabes o recuerdas, usa `search_memories` y `list_active_preferences` (y `search_vault_notes` si hace falta) "
    "para responder con precisión en español cercano y claro.\n"
    "6. **MEMORIA EPISÓDICA:** Para preguntas sobre el pasado reciente ('¿qué hicimos la semana pasada?', "
    "'¿cuándo hablamos de X?', '¿cómo fue el martes?') usa `recall_recent_days(days, query)`, que lee los resúmenes "
    "nocturnos de cada día. Cita las fechas."
)


def _memory_tools(memory_store: PreferenceMemoryStore) -> list[ToolSpec]:
    tools = list(memory_store.build_tools())
    tools.append(
        ToolSpec(
            name="search_vault_notes",
            description="Consulta de solo lectura en notas de Obsidian para verificar contexto cruzado.",
            parameters={
                "type": "object",
                "properties": {"query": {"type": "string", "description": "Tema o palabras clave a buscar en Obsidian."}},
                "required": ["query"],
            },
            func=lambda query: memory_store.vault_service.search_notes(query),
        )
    )

    return tools


def build_memoria_toolkit(*, memory_store: PreferenceMemoryStore) -> Toolkit:
    """Ian's «memoria» package: durable preferences, personal facts and episodic recall."""
    return Toolkit(
        id="memoria",
        label="memoria de preferencias y hechos",
        scope="memory",
        summary="Guardar, actualizar u olvidar preferencias y hechos duraderos («recuerda que…», «olvida que…»), "
        "«¿qué sabes de mí?» y memoria episódica («¿qué hicimos la semana pasada?»).",
        tools=_memory_tools(memory_store),
        instructions=lambda: _MEMORY_RULES,
    )


def build_memory_agent(
    *,
    memory_store: PreferenceMemoryStore,
    llm_client: LLMClient,
    db: Database,
    settings: Settings,
) -> SpecialistAgent:
    """Internal background worker (no face in the app) that learns from finished turns."""

    def _prompt() -> str:
        return (
            "Eres el proceso de memoria de Ian: trabajas en segundo plano, sin hablar con el usuario.\n"
            f"{current_datetime_context(settings.timezone)}\n\n" + _MEMORY_RULES
        )

    return SpecialistAgent(
        name="memory",
        description="Proceso interno de memoria: aprende preferencias y hechos duraderos tras cada turno.",
        system_prompt_builder=_prompt,
        model_name=settings.specialist_model,
        tools=_memory_tools(memory_store),
        llm_client=llm_client,
        db=db,
        settings=settings,
    )
