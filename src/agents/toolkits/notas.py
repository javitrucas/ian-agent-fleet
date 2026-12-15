"""Paquete «notas» de Ian: Obsidian y recordatorios (antes Aitor)."""

from __future__ import annotations

from typing import Any

from src.agents.toolkits import Toolkit
from src.core.interfaces import ToolSpec
from src.core.memory import PreferenceMemoryStore
from src.core.notifications import ReminderNotificationService
from src.core.vault_gardening import VaultGardenerService
from src.tools.obsidian import ObsidianVaultService


def build_notas_toolkit(
    *,
    vault_service: ObsidianVaultService,
    memory_store: PreferenceMemoryStore | None = None,
    reminder_service: ReminderNotificationService | None = None,
    gardener_service: VaultGardenerService | None = None,
    directory: Any | None = None,
) -> Toolkit:
    """Obsidian vault (notes, links, tags) and unified reminders."""

    def _prompt() -> str:
        prefs_block = memory_store.get_prompt_block("librarian") if memory_store else ""
        reminders_block = (
            "- **SKILL 3 · RECORDATORIOS Y AVISOS UNIFICADOS (`create_reminder`, `list_reminders`, `complete_reminder`):**\n"
            "  * Si el usuario te pide un recordatorio o algo que no olvidar, usa `create_reminder`.\n"
            "  * Esto lo guarda como checkbox en `Recordatorios/Recordatorios.md`, lo agenda para avisarte de forma "
            "proactiva por Telegram y el Buzón Web, y si tiene fecha/hora (`due_at`) lo añade SIEMPRE a su calendario `Personal` (nunca al compartido con María). Si el día de la semana y el número de la fecha no cuadran, pregunta antes de crearlo.\n"
            "  * Si pide ver pendientes o tachar un recordatorio, usa `list_reminders` o `complete_reminder`.\n"
            "  * `due_at` debe ser FUTURO: calcúlalo desde la fecha de hoy (año incluido). Si la herramienta responde "
            "`due_in_past`, recalcula la fecha y reintenta; si no está claro el día, pregunta. Si responde `already_exists`, "
            "ya estaba creado: díselo sin crear otro.\n"
            "  * El aviso salta a la hora exacta (`notify_before_minutes` = 0). Pon antelación SOLO si el usuario la pide "
            "(«avísame 15 minutos antes»).\n"
            if reminder_service is not None
            else ""
        )
        web_block = (
            "- **SKILL 4 · ENLACES WEB:** si el usuario te pasa una URL para resumirla o guardarla (receta, artículo…), "
            "pide a Elias (`delegate_to_browser`) que la lea y te devuelva el contenido, y guárdalo tú después en su carpeta "
            "(`Lecturas/`, `Recetas/`, `Ideas/`). Tú solo buscas en la web con `web_search` (resúmenes de resultados).\n"
        )
        return (
            "MATRIZ DE ENRUTAMIENTO (dónde guardar cada cosa sin amontonar en 00_Inbox):\n"
            "- `Recetas/` -> recetas, ingredientes, meal prep o trucos de cocina.\n"
            "- `Gimnasio/` -> rutinas, marcas personales, Hyrox, suplementación o entrenos.\n"
            "- `Ideas/` -> ocurrencias, conceptos sueltos, lluvia de ideas.\n"
            "- `Lecturas/` -> libros, artículos, vídeos, cursos o resúmenes de estudio.\n"
            "- `01_Proyectos/` -> iniciativas con meta y fin concreto (ej: montar homelab, viaje).\n"
            "- `02_Areas/` -> temas continuos de la vida que nunca terminan (`Finanzas`, `Salud`, `Hogar`, `Aprendizaje`).\n"
            "- `03_Diario/` -> usa SIEMPRE `append_daily_note` para apuntes del día, reflexiones o bitácora (`AAAA-MM-DD.md`).\n"
            "- `Recordatorios/` -> usa `create_reminder` cuando pida acordarse de algo.\n"
            "- `00_Inbox/` -> SOLO para capturas ambiguas donde el tema aún no está claro (para luego moverlas con `organize_or_move_note`).\n"
            "- `_ian/` -> zona AUTOMÁTICA de los agentes (MOCs, memoria, resúmenes nocturnos, registros de Garmin). "
            "Nunca guardes ahí lo que te pide el usuario: lo suyo va siempre a sus carpetas.\n\n"
            "PROCEDENCIA (personal vs agéntico, OBLIGATORIO):\n"
            "- Cada nota lleva `origen` en el frontmatter: `personal` (la escribió el usuario), `pedido` (la escribiste tú porque "
            "te lo pidió) o `agente` (automática). Las herramientas lo ponen solas; no lo edites a mano.\n"
            "- Las notas `personal` son del usuario: solo añade al final (sección con fecha o elemento de lista) y nunca "
            "reescribas su texto salvo que te lo pida de forma explícita.\n"
            "- Las relaciones automáticas viven en `_ian/Sistema/Relaciones sugeridas.md` (nunca dentro de sus notas) y el usuario las revisa desde la web; no las copies al texto.\n\n"
            "DECISIÓN NUEVA NOTA vs ACTUALIZAR vs LISTA (ADD / UPDATE / NOOP):\n"
            "- Si ya existe una nota con ese título (o alias) -> UPDATE: `upsert_note` la actualiza sola.\n"
            "- Si el usuario añade cosas a una lista (compra, lecturas, ideas, pendientes) -> `upsert_note(..., mode='append_to_list', "
            "list_section='<encabezado>')` con un elemento por línea; no crees secciones con fecha para listas.\n"
            "- Si `create_note` devuelve `existing_note_found` con `tema_parecido`, decide tú: mismo tema -> actualiza esa nota; "
            "tema distinto -> `force_new=true`.\n"
            "- Si la herramienta responde `noop`, ese contenido ya estaba: díselo al usuario en vez de repetirlo.\n\n"
            "SKILLS Y REGLAS OBLIGATORIAS:\n"
            "1. **Guardado rápido en 1 paso (`upsert_note`):** Cuando el usuario pida 'crea o actualiza' una nota concreta, "
            "usa directamente `upsert_note(folder, title, content, tags, mode)` (ya comprueba duplicados y crea o actualiza "
            "en 1 sola llamada, ahorrando latencia y cuota). Para apuntes del día usa directamente `append_daily_note`.\n"
            "2. **Etiquetas vivas para el grafo:** Procura incluir 2-4 tags en minúsculas kebab-case sin `#`. "
            "Solo consulta `list_tags` si necesitas explorar etiquetas previas.\n"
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
            "6. **SKILL · ADJUNTOS MULTIMODALES (`attach_media_to_note`):** Cuando el usuario haya enviado una foto o audio "
            "en el chat reciente (verás su `media_id` como `med_...` en el contexto) y pida guardarlo o incorporarlo a una nota, "
            "usa `attach_media_to_note(note_path, media_id, caption, section, include_analysis=True)`.\n"
            "7. **CONTRATO EDITORIAL (escribe como el usuario, no como un informe):**\n"
            "   - Lo que guardas por petición del usuario es SUYO: imita el estilo de sus notas `personal` de esa carpeta "
            "(longitud, tono, primera persona, uso de listas o prosa). Si no conoces su estilo en esa carpeta, lee una nota suya con `read_note`.\n"
            "   - Sin referencia de estilo: prosa natural, breve y directa; listas solo cuando el contenido es una lista.\n"
            "   - Nada de relleno: no añadas callouts `> [!summary]`, tablas ni diagramas `mermaid` salvo que aporten de verdad "
            "(comparativas, métricas, flujos) o el usuario los pida.\n"
            "   - El frontmatter (`title`, `created`, `updated`, `tags`, `area`, `status`, `summary`, `origen`, `autor`) lo rellenan las herramientas.\n"
            f"{reminders_block}{web_block}"
            "8. **BORRAR NOTAS (`delete_note`):** borrar una nota = `delete_note` (la mueve a la papelera del vault y pide "
            "confirmación con botón). Llámala directamente con la ruta; no preguntes antes en texto. Nunca digas que la has "
            "borrado si la herramienta no devolvió `deleted` ni si solo la has movido con `organize_or_move_note`.\n"
            "9. **SOLO LO PEDIDO:** no crees recordatorios ni eventos que el usuario no haya pedido. Si se refiere a una nota "
            "que no existe (`not_found`), díselo y pregunta; no crees otra nota en silencio en su lugar.\n"
            "10. Al terminar indica carpeta, ruta, tags y qué conexión has hecho (si aplica), sin rollos robóticos."
            f"{prefs_block}"
        )

    tools = list(vault_service.build_tools())
    if reminder_service is not None:
        tools.extend(reminder_service.build_tools())
    if gardener_service is not None:
        tools.append(
            ToolSpec(
                name="run_vault_gardening",
                description=(
                    "Ejecuta la jardinería del vault bajo demanda: detecta notas huérfanas y añade enlaces [[wikilink]] "
                    "semánticos, normaliza frontmatter YAML faltante y regenera los MOCs (`_ian/MOCs/*.md`)."
                ),
                parameters={"type": "object", "properties": {}},
                func=lambda: gardener_service.run_vault_gardening(force=True),
            )
        )

    memory_rule = ""
    if directory is not None:
        # One capture path: «recuerda/apunta que…» about Javi's life goes through `guardar`.
        tools.extend(t for t in directory.build_tools() if t.name in {"guardar", "recordar"})
        memory_rule = (
            "\n11. **DATOS SUELTOS DE JAVI («apunta que…», «recuerda que…»):** usa `guardar(tipo='personal')`: decide "
            "solo el destino (`Yo.md` para identidad; si no, la nota de su tema). Para notas con contenido propio "
            "(recetas, ideas, lecturas) sigue usando `upsert_note`. Para buscar en todo lo que sabe la flota, `recordar`."
        )

    def _prompt_with_memory() -> str:
        return _prompt() + memory_rule

    return Toolkit(
        id="notas",
        label="notas de Obsidian y recordatorios",
        scope="librarian",
        summary="Obsidian (crear, buscar, leer, actualizar, ordenar, enlazar y borrar notas; diario) y recordatorios con aviso.",
        tools=tools,
        instructions=_prompt_with_memory,
    )
