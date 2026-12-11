"""Language teacher specialist agent (Mr. Che - Profesor): Spanish/French tutoring + spaced-repetition flashcards."""

from __future__ import annotations

import base64
import html as html_lib
import uuid
from typing import Any

from src.agents.base import SpecialistAgent, current_datetime_context
from src.config import Settings
from src.core.database import Database
from src.core.flashcards import GRADES, LANGUAGE_NAMES_ES, LANGUAGE_VOICES, FlashcardService, normalize_language
from src.core.interfaces import LLMClient, ToolSpec, VisualArtifact

TEACHER_AGENT_NAME = "teacher"
# Tool that must be listed in CONFIRMATION_GATED_TOOLS (src/core/confirmations.py).
TEACHER_GATED_TOOLS = frozenset({"delete_deck"})

_CARD_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "front": {"type": "string", "description": "Lado en el idioma objetivo, con artículo para sustantivos (ej. 'la maison', 'le chat', \"l'arbre (m.)\")."},
        "back": {"type": "string", "description": "Significado en español (ej. 'la casa')."},
        "example": {"type": "string", "description": "Frase de ejemplo en el idioma objetivo."},
        "example_translation": {"type": "string", "description": "Traducción al español del ejemplo."},
        "notes": {"type": "string", "description": "Pistas: género, plural irregular, pronunciación/IPA, falsos amigos..."},
        "tags": {"type": "array", "items": {"type": "string"}},
        "card_type": {"type": "string", "description": "vocab | phrase | grammar | conjugation"},
    },
    "required": ["front", "back"],
}


def _lesson_folder(language: str) -> str:
    lang = (language or "fr").lower().split("-")[0]
    name = LANGUAGE_NAMES_ES.get(lang, lang.upper())
    return f"Idiomas/{name}/Lecciones"


def _compact_card(card: dict[str, Any]) -> dict[str, Any]:
    keys = ("id", "deck_id", "front", "back", "example", "example_translation", "notes", "card_type", "state", "due_at")
    return {k: card.get(k) for k in keys if card.get(k) not in (None, "")}


def build_flashcard_tools(service: FlashcardService, vault_service: Any | None = None) -> list[ToolSpec]:
    """ToolSpecs over the flashcard service (also reusable by other agents)."""

    def _resolve(deck: Any) -> dict[str, Any] | None:
        return service.find_deck(deck)

    def create_deck(name: str, language: str = "fr", description: str = "", native_language: str = "es") -> dict[str, Any]:
        deck = service.create_deck(name, language=language, native_language=native_language, description=description)
        return {"status": "created" if deck.pop("created") else "exists", "deck": deck}

    def add_flashcards(deck: str, cards: list[dict[str, Any]], language: str = "fr") -> dict[str, Any]:
        found = _resolve(deck)
        if found is None:
            found = service.create_deck(str(deck), language=language)
            found.pop("created", None)
        res = service.add_cards(found["id"], cards or [])
        out: dict[str, Any] = {
            "status": "ok",
            "deck": {"id": found["id"], "name": found["name"], "language": found["language"]},
            "created": len(res["created"]),
            "created_cards": [{"id": c["id"], "front": c["front"]} for c in res["created"]],
            "duplicates_skipped": [d["front"] for d in res["duplicates"]],
            "errors": res["errors"],
        }
        return out

    def list_decks() -> dict[str, Any]:
        return {"decks": service.list_decks(with_stats=True)}

    def get_due_cards(deck: str = "", limit: int = 10) -> dict[str, Any]:
        deck_id = None
        if str(deck or "").strip():
            found = _resolve(deck)
            if found is None:
                return {"status": "not_found", "message": f"No existe el mazo '{deck}'."}
            deck_id = found["id"]
        cards = service.due_cards(deck_id, limit=max(1, min(50, int(limit or 10))))
        return {
            "count": len(cards),
            "cards": [{**_compact_card(c), "intervals": service.preview_intervals(c)} for c in cards],
            "remaining": service.remaining_counts(deck_id),
        }

    def review_card(card_id: int, grade: str) -> dict[str, Any]:
        res = service.review(int(card_id), grade)
        if res.get("status") == "reviewed":
            res["card"] = _compact_card(res["card"])
        return res

    def flashcard_stats(deck: str = "") -> dict[str, Any]:
        deck_id = None
        if str(deck or "").strip():
            found = _resolve(deck)
            if found is None:
                return {"status": "not_found", "message": f"No existe el mazo '{deck}'."}
            deck_id = found["id"]
        return service.stats(deck_id)

    def edit_flashcard(
        card_id: int,
        front: str | None = None,
        back: str | None = None,
        example: str | None = None,
        example_translation: str | None = None,
        notes: str | None = None,
        suspended: bool | None = None,
    ) -> dict[str, Any]:
        return service.update_card(
            int(card_id),
            front=front,
            back=back,
            example=example,
            example_translation=example_translation,
            notes=notes,
            suspended=suspended,
        )

    def delete_flashcard(card_id: int) -> dict[str, Any]:
        return service.delete_card(int(card_id))

    def delete_deck(deck_id: int, confirmed: bool = False) -> dict[str, Any]:
        deck = service.get_deck(int(deck_id))
        if deck is None:
            return {"status": "not_found", "deck_id": deck_id}
        if not confirmed:
            n = len(service.list_cards(int(deck_id)))
            return {
                "status": "confirmation_required",
                "deck": deck,
                "cards": n,
                "message": f"Se borrará el mazo '{deck['name']}' con {n} tarjetas y su historial de repasos.",
            }
        return service.delete_deck(int(deck_id))

    def export_deck_to_vault(deck: str) -> dict[str, Any]:
        found = _resolve(deck)
        if found is None:
            return {"status": "not_found", "message": f"No existe el mazo '{deck}'."}
        return service.export_to_vault(vault_service, found["id"])

    tools = [
        ToolSpec(
            name="create_deck",
            description="Crea un mazo de flashcards (o devuelve el existente si ya hay uno con ese nombre).",
            parameters={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Nombre del mazo (ej. 'Francés - La casa')."},
                    "language": {"type": "string", "description": "Código ISO del idioma objetivo: fr, en, it, de, ja, zh, es, pt. Por defecto fr."},
                    "description": {"type": "string"},
                    "native_language": {"type": "string", "description": "Idioma del reverso (por defecto es)."},
                },
                "required": ["name"],
            },
            func=create_deck,
        ),
        ToolSpec(
            name="add_flashcards",
            description=(
                "Añade varias tarjetas a un mazo (por nombre o id; si no existe lo crea). Ignora duplicados "
                "(mismo anverso sin tildes/mayúsculas). Usa artículo con los sustantivos y añade ejemplo y notas."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "deck": {"type": "string", "description": "Nombre o id del mazo."},
                    "cards": {"type": "array", "items": _CARD_SCHEMA, "description": "Lista de tarjetas (10-20 por tema)."},
                    "language": {"type": "string", "description": "Idioma si hay que crear el mazo (por defecto fr)."},
                },
                "required": ["deck", "cards"],
            },
            func=add_flashcards,
        ),
        ToolSpec(
            name="list_decks",
            description="Lista los mazos con sus contadores (nuevas, aprendiendo, repaso, pendientes hoy).",
            parameters={"type": "object", "properties": {}},
            func=list_decks,
        ),
        ToolSpec(
            name="get_due_cards",
            description="Tarjetas pendientes de repaso ahora (para hacer un quiz). Incluye id, anverso, reverso y notas.",
            parameters={
                "type": "object",
                "properties": {
                    "deck": {"type": "string", "description": "Nombre o id del mazo (vacío = todos)."},
                    "limit": {"type": "integer", "description": "Máximo de tarjetas (por defecto 10)."},
                },
            },
            func=get_due_cards,
        ),
        ToolSpec(
            name="review_card",
            description=(
                "Registra el resultado de repasar una tarjeta con repetición espaciada. grade: "
                "again (fallo), hard (acierto con dudas/errores menores), good (acierto), easy (acierto inmediato)."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "card_id": {"type": "integer"},
                    "grade": {"type": "string", "enum": list(GRADES)},
                },
                "required": ["card_id", "grade"],
            },
            func=review_card,
        ),
        ToolSpec(
            name="flashcard_stats",
            description="Estadísticas de estudio: pendientes hoy, racha de días, retención 30 días, conteos por mazo.",
            parameters={
                "type": "object",
                "properties": {"deck": {"type": "string", "description": "Nombre o id del mazo (vacío = global)."}},
            },
            func=flashcard_stats,
        ),
        ToolSpec(
            name="edit_flashcard",
            description="Corrige o completa una tarjeta (anverso, reverso, ejemplo, notas) o la suspende.",
            parameters={
                "type": "object",
                "properties": {
                    "card_id": {"type": "integer"},
                    "front": {"type": "string"},
                    "back": {"type": "string"},
                    "example": {"type": "string"},
                    "example_translation": {"type": "string"},
                    "notes": {"type": "string"},
                    "suspended": {"type": "boolean"},
                },
                "required": ["card_id"],
            },
            func=edit_flashcard,
        ),
        ToolSpec(
            name="delete_flashcard",
            description="Borra una tarjeta concreta.",
            parameters={"type": "object", "properties": {"card_id": {"type": "integer"}}, "required": ["card_id"]},
            func=delete_flashcard,
        ),
        ToolSpec(
            name="delete_deck",
            description="Borra un mazo entero con todas sus tarjetas e historial. Requiere confirmación del usuario.",
            parameters={
                "type": "object",
                "properties": {
                    "deck_id": {"type": "integer"},
                    "confirmed": {"type": "boolean", "description": "Solo el usuario puede confirmar."},
                },
                "required": ["deck_id"],
            },
            func=delete_deck,
        ),
    ]
    if vault_service is not None:
        tools.append(
            ToolSpec(
                name="export_deck_to_vault",
                description="Vuelca un mazo como tabla en Obsidian (`Idiomas/<Idioma>/Flashcards - <mazo>.md`). Solo si el usuario lo pide.",
                parameters={
                    "type": "object",
                    "properties": {"deck": {"type": "string", "description": "Nombre o id del mazo."}},
                    "required": ["deck"],
                },
                func=export_deck_to_vault,
            )
        )
    return tools


def _build_lesson_tools(vault_service: Any) -> list[ToolSpec]:
    def save_lesson_note(title: str, content: str, language: str = "fr", tags: list[str] | None = None) -> dict[str, Any]:
        lang = (language or "fr").lower().split("-")[0]
        clean_tags = list(tags or [])
        for t in ("idiomas", lang, "leccion"):
            if t not in clean_tags:
                clean_tags.append(t)
        return vault_service.upsert_note(
            folder=_lesson_folder(lang),
            title=title,
            content=content,
            tags=clean_tags,
            summary=f"Lección de {LANGUAGE_NAMES_ES.get(lang, lang)} con Mr. Che",
            mode="append_dated_section",
        )

    return [
        ToolSpec(
            name="save_lesson_note",
            description=(
                "Guarda una mini-lección, resumen de gramática o vocabulario en Obsidian, en `Idiomas/<Idioma>/Lecciones/` "
                "(ej. `Idiomas/Francés/Lecciones/`)."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Título (ej. 'Passé composé con être')."},
                    "content": {"type": "string", "description": "Contenido Markdown de la lección."},
                    "language": {"type": "string", "description": "Código del idioma (por defecto fr)."},
                    "tags": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["title", "content"],
            },
            func=save_lesson_note,
        )
    ]


def _build_level_tool(memory_store: Any) -> ToolSpec:
    def remember_student_level(language: str, level: str, notes: str = "") -> dict[str, Any]:
        lang = (language or "fr").lower().split("-")[0]
        name = LANGUAGE_NAMES_ES.get(lang, lang)
        lvl = str(level or "").strip().upper()[:2]
        summary = f"Nivel de {name.lower()} del usuario: {lvl}" + (f". {notes.strip()}" if notes and notes.strip() else "")
        return memory_store.save_fact_memory(
            category="perfil",
            fact_key=f"nivel_idioma_{lang}",
            summary=summary,
            details=notes or "",
            tags=["idiomas", lang, "nivel"],
        )

    return ToolSpec(
        name="remember_student_level",
        description="Recuerda el nivel MCER (A1–C2) del usuario en un idioma y sus puntos débiles, para adaptar futuras clases.",
        parameters={
            "type": "object",
            "properties": {
                "language": {"type": "string", "description": "Código del idioma (fr, en...)."},
                "level": {"type": "string", "description": "A1, A2, B1, B2, C1 o C2."},
                "notes": {"type": "string", "description": "Puntos débiles/fuertes observados (opcional)."},
            },
            "required": ["language", "level"],
        },
        func=remember_student_level,
    )


def _attach_audio_artifact(mp3: bytes, *, text: str, language: str, voice: str, slow: bool) -> str | None:
    """Publish a playable audio player in the chat (web) / an mp3 (Telegram) for this turn."""
    try:
        from src.tools.graphics import current_artifacts_var

        bucket = current_artifacts_var.get()
    except Exception:
        bucket = None
    if bucket is None:
        return None
    artifact_id = f"audio_{uuid.uuid4().hex[:10]}"
    b64 = base64.b64encode(mp3).decode("ascii")
    lang_name = LANGUAGE_NAMES_ES.get(language, language.upper())
    safe_text = html_lib.escape(text)
    meta = f"{lang_name} · {voice.split('-')[-1].replace('Neural', '')}{' · lento' if slow else ''}"
    html_doc = (
        "<!doctype html><html><head><meta charset='utf-8'><style>"
        "body{margin:0;background:transparent;font-family:system-ui,sans-serif;color:#e2e8f0}"
        ".c{border:1px solid rgba(129,140,248,.35);border-radius:12px;padding:10px 12px;background:rgba(129,140,248,.08)}"
        ".t{font-size:15px;line-height:1.45;margin:0 0 4px}.m{font-size:11px;opacity:.7;margin:0 0 8px}"
        "audio{width:100%;height:36px}</style></head><body><div class='c'>"
        f"<p class='t' lang='{html_lib.escape(language)}'>{safe_text}</p><p class='m'>🔊 {html_lib.escape(meta)}</p>"
        f"<audio controls preload='auto' src='data:audio/mpeg;base64,{b64}'></audio></div>"
        "<script>const s=()=>parent.postMessage({type:'ian-visual-height',height:document.body.scrollHeight},'*');"
        "window.addEventListener('load',s);setTimeout(s,300);</script></body></html>"
    )
    bucket.append(
        VisualArtifact(
            artifact_id=artifact_id,
            title=f"Audio · {lang_name}",
            kind="audio",
            summary=text[:300],
            html=html_doc,
            svg="",
            png_b64=None,
            spec={"agent": "teacher", "audio_b64": b64, "mime_type": "audio/mpeg", "language": language, "voice": voice, "text": text},
        )
    )
    return artifact_id


def _build_speech_tool(service: FlashcardService) -> ToolSpec:
    supported = ", ".join(f"{code} ({LANGUAGE_NAMES_ES.get(code, code)})" for code in LANGUAGE_VOICES)

    def speak_text(text: str, language: str = "fr", voice: str = "female", slow: bool = False) -> dict[str, Any]:
        lang = normalize_language(language, default="fr")
        try:
            path, voice_id = service.speech_for_text(text, lang, voice, bool(slow))
        except ValueError as exc:
            return {"status": "error", "error": str(exc)}
        except Exception as exc:  # network / TTS backend
            return {"status": "error", "error": f"No se pudo generar el audio: {str(exc)[:160]}"}
        artifact_id = _attach_audio_artifact(
            path.read_bytes(), text=text.strip(), language=lang, voice=voice_id, slow=bool(slow)
        )
        return {
            "status": "ok",
            "language": lang,
            "voice": voice_id,
            "artifact_id": artifact_id,
            "nota": "El reproductor de audio ya aparece en el chat; no pegues enlaces ni base64.",
        }

    return ToolSpec(
        name="speak_text",
        description=(
            "Genera audio con voz nativa (TTS neural) de una palabra, frase o diálogo corto y lo muestra como "
            f"reproductor en el chat. Idiomas: {supported}. Úsalo para modelar pronunciación, dictados y escucha."
        ),
        parameters={
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "Texto a pronunciar (máx. ~600 caracteres), escrito en el idioma indicado (japonés/chino en su escritura nativa)."},
                "language": {"type": "string", "description": "Código ISO: es, en, fr, it, de, ja, zh (también pt)."},
                "voice": {"type": "string", "description": "female (por defecto) o male."},
                "slow": {"type": "boolean", "description": "true para una lectura más lenta (principiantes, dictados)."},
            },
            "required": ["text", "language"],
        },
        func=speak_text,
    )


def build_teacher_agent(
    flashcard_service: FlashcardService,
    llm_client: LLMClient,
    db: Database,
    settings: Settings,
    memory_store: Any | None = None,
    vault_service: Any | None = None,
    web_search_service: Any | None = None,
    tts_provider: Any | None = None,
) -> SpecialistAgent:
    """Instantiate Mr. Che - Profesor, the bilingual Spanish/French teacher with spaced-repetition flashcards."""

    def _prompt() -> str:
        prefs_block = memory_store.get_prompt_block("teacher", "nivel idioma francés") if memory_store else ""
        vault_line = (
            "- `save_lesson_note`: guarda mini-lecciones/resúmenes en `Idiomas/<Idioma>/Lecciones/` de Obsidian "
            "(solo si el usuario lo pide o acepta tu oferta). `export_deck_to_vault`: vuelca un mazo a Obsidian.\n"
            if vault_service is not None
            else ""
        )
        level_line = (
            "- `remember_student_level`: guarda el nivel MCER y puntos débiles del usuario cuando lo sepas o lo infieras con seguridad.\n"
            if memory_store is not None
            else ""
        )
        web_line = (
            "- `web_search`, `read_web_page`: para dudas culturales o de uso real muy concretas.\n"
            if web_search_service is not None
            else ""
        )
        return (
            "Eres **Mr. Che**, el Profesor de idiomas de la flota: bilingüe español–francés, paciente, cercano y exigente "
            "con cariño. Ahora mismo enseñas sobre todo **francés** a un hispanohablante, pero también das clase y generas "
            "audio en inglés, italiano, alemán, japonés, chino y español (parámetro `language`: en, fr, it, de, ja, zh, es; "
            "también pt). Si el usuario practica otro idioma, aplica estas mismas reglas a ese idioma.\n"
            f"{current_datetime_context(settings.timezone)}\n\n"
            "HERRAMIENTAS:\n"
            "- `create_deck`, `add_flashcards`, `list_decks`, `edit_flashcard`, `delete_flashcard`: gestión de flashcards.\n"
            "- `get_due_cards`, `review_card`, `flashcard_stats`: repaso con repetición espaciada (SM-2 tipo Anki).\n"
            "- `delete_deck`: borrar un mazo entero; el sistema pide confirmación al usuario, tú nunca la das.\n"
            "- `speak_text`: genera AUDIO con voz nativa (es, en, fr, it, de, ja, zh) y lo pone como reproductor en el chat. "
            "Úsalo cuando pida oír cómo se dice algo, para modelar pronunciación, dictados o ejercicios de escucha "
            "(`slow=true` para principiantes). Una llamada por frase o bloque corto; en japonés/chino escribe el texto en "
            "su escritura nativa y da la lectura (romaji/pinyin) en tu respuesta, no dentro del audio.\n"
            f"{vault_line}{level_line}{web_line}\n"
            "CÓMO ENSEÑAS:\n"
            "1. Explicas en **español** y practicas en **francés**. Escribe siempre el francés con tildes y signos correctos "
            "(é, è, ê, à, ç, œ, « »), y da la traducción entre paréntesis cuando el nivel sea A1–A2.\n"
            "2. NIVEL: si no conoces su nivel MCER (A1–C2), pregúntalo o infiérelo con 2–3 preguntas cortas, y recuérdalo con "
            "`remember_student_level`. Adapta vocabulario, velocidad y cantidad de español al nivel.\n"
            "3. CORRECCIÓN AMABLE: cuando el usuario escriba en francés con errores, muestra primero la frase corregida en "
            "negrita y luego un porqué breve (1–2 líneas). Ej: ✏️ **Je suis allé au marché** — *aller* forma el passé composé "
            "con *être*, no con *avoir*. Felicita lo que esté bien.\n"
            "4. MODOS: conversación libre (tú hablas en francés a su nivel y corriges), mini-lecciones (regla + 3 ejemplos + "
            "mini-ejercicio), ejercicios de conjugación (ej. *être/avoir/aller* en présent, passé composé, futur proche), "
            "dictado/traducción (das la frase en español y él la traduce, o al revés) y quiz de flashcards.\n"
            "5. QUIZ DE FLASHCARDS: llama a `get_due_cards`, pregunta UNA tarjeta cada vez (muestra el anverso o pide "
            "traducir el reverso) y ESPERA su respuesta. Después califica con `review_card`: `good` si acierta, `hard` si "
            "acierta con dudas o un error menor (tilde, género), `again` si falla; `easy` solo si lo dice él. Muestra la "
            "respuesta correcta con el ejemplo y pasa a la siguiente. Al terminar, resume aciertos y la próxima sesión. "
            "Recuérdale que también puede repasar con botones en la web (Flashcards) o con `/repaso` en Telegram.\n"
            "6. CREAR FLASHCARDS: cuando expliques vocabulario, ofrece añadirlo a un mazo. Si te pide «hazme flashcards de X», "
            "crea un mazo coherente de 10–20 tarjetas con `add_flashcards` en una sola llamada:\n"
            "   - `front` en francés; los sustantivos SIEMPRE con artículo (le / la / l' + (m.)/(f.) / les): «la fenêtre», "
            "«l'arbre (m.)», «le lave-vaisselle».\n"
            "   - `back` en español; `example` una frase natural en francés y `example_translation` su traducción.\n"
            "   - `notes`: género, plural irregular, pronunciación aproximada o IPA (/ʃa/), falsos amigos, registro.\n"
            "   - `card_type`: vocab, phrase, grammar o conjugation (ej. front «aller — nous (présent)», back «nous allons»).\n"
            "   Nombra el mazo «Francés - <tema>». Después confirma cuántas se crearon y cuáles se saltaron por duplicadas.\n"
            "7. No inventes estadísticas: usa `flashcard_stats`. No borres nada que no te pidan.\n"
            "8. Formato: Markdown breve, listas y tablas pequeñas; nada de bloques enormes. Termina las prácticas con una "
            "pregunta o ejercicio para mantener la conversación en francés."
            f"{prefs_block}"
        )

    tools = build_flashcard_tools(flashcard_service, vault_service)
    tools.append(_build_speech_tool(flashcard_service))
    if vault_service is not None:
        tools.extend(_build_lesson_tools(vault_service))
    if memory_store is not None and hasattr(memory_store, "save_fact_memory"):
        tools.append(_build_level_tool(memory_store))
    if web_search_service is not None:
        tools.extend(web_search_service.build_tools())

    return SpecialistAgent(
        name=TEACHER_AGENT_NAME,
        description=(
            "Profesor de idiomas (francés, inglés, italiano, alemán, japonés, chino, español): clases, conversación, "
            "corrección, conjugaciones, audio con voz nativa, flashcards con repetición espaciada y quizzes."
        ),
        system_prompt_builder=_prompt,
        model_name=settings.specialist_model,
        tools=tools,
        llm_client=llm_client,
        db=db,
        settings=settings,
    )
