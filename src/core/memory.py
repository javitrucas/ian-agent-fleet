"""Agentic memory store: rules and pistas as vault notes, indexed in SQLite.

Two memories (see ``docs/memoria.md``):

* **Personal** — Javi's own notes (his folders). Agents only write there when he asks.
* **Agentic** (``_ian/``) — what the agents produce on their own. This store owns two kinds:
  rules of behaviour (``_ian/Reglas/``) and *pistas*, deductions about Javi that are not
  confirmed (``_ian/Pistas/``). The notes are the truth; the SQLite tables are an index that
  ``sync_from_vault`` keeps in line with them (edits and deletions made in Obsidian included).
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
from collections import OrderedDict
from datetime import date
from typing import Any, Callable

from src.core.database import Database
from src.core.embeddings import cosine_similarity, local_semantic_vector
from src.core.interfaces import ToolSpec
from src.core.memoria_notas import (
    LEGACY_MEMORY_DIR,
    NOTES_TRACKING_DDL,
    PISTAS_DIR,
    REGLAS_DIR,
    folder_signature,
    pista_path,
    regla_path,
    render_pista,
    render_regla,
    scan_notes,
    scope_label,
)
from src.core.vault_provenance import (
    AGENT_ZONE,
    ORIGIN_AGENT,
    autonomous_writer,
    current_origin,
    is_agent_zone,
    stamp_new_note,
)
from src.tools.obsidian import ObsidianVaultService, _parse_frontmatter, _render_markdown, _slugify

logger = logging.getLogger(__name__)

# Agent-generated memory lives in the agent zone, never among the user's own notes.
PREFERENCES_NOTE_PATH = f"{AGENT_ZONE}/Sistema/Preferencias_Agentes.md"
MEMORY_NOTES_DIR = PISTAS_DIR  # kept for callers of the old name
# memory_mode: "legacy" keeps main's behaviour before the transactive memory (to compare arms);
# "transactiva" (alias "personal+agentica+directorio") turns on notes-as-truth, pistas and the directory.
MEMORY_MODE_LEGACY = "legacy"
MEMORY_MODE_TRANSACTIVE = "transactiva"
_MODE_ALIASES = {"personal+agentica+directorio": MEMORY_MODE_TRANSACTIVE, "transactive": MEMORY_MODE_TRANSACTIVE}


def normalize_memory_mode(value: str | None) -> str:
    raw = (value or "").strip().lower()
    raw = _MODE_ALIASES.get(raw, raw)
    return raw if raw in {MEMORY_MODE_LEGACY, MEMORY_MODE_TRANSACTIVE} else MEMORY_MODE_LEGACY


# Pistas are deductions, so they start below the confidence of something Javi stated.
DEFAULT_PISTA_CONFIDENCE = 0.6
VALID_SCOPES = ("global", "orchestrator", "calendar", "finance", "librarian", "engineer", "graphics", "memory", "music", "trainer", "teacher", "browser")
VALID_FACT_CATEGORIES = ("perfil", "rutina", "objetivo", "salud", "gusto", "contexto")

# Upper bound for facts scanned per search. High enough to cover a personal fleet's whole
# history (the old limit of 80 silently hid older memories), low enough to stay O(ms).
MAX_FACTS_SCANNED = 5000

# Semantic facts injected into prompts (`get_prompt_block`) must be actually related to the question.
# Before, the top-3 were injected whatever their score, so unrelated facts leaked into answers.
# Relevance = cosine similarity + FACT_KEYWORD_BONUS per shared content word (>= 4 letters).
# Two scales because the spaces differ: provider embeddings (gemini-embedding-001, 768-d,
# SEMANTIC_SIMILARITY) put unrelated Spanish sentences around 0.55-0.65 and related ones >= 0.72;
# the 96-d local hashed fallback is noisier (unrelated ~0.05-0.33, related ~0.28-0.5).
MAX_PROMPT_FACTS = 3
FACT_MIN_SIMILARITY = 0.70
FACT_MIN_SIMILARITY_LOCAL = 0.36
FACT_KEYWORD_BONUS = 0.12
_LOCAL_EMBEDDING_DIM = len(local_semantic_vector(""))
_CONTENT_WORD_RE = re.compile(r"[a-záéíóúüñ0-9]{4,}", re.IGNORECASE)
_STOPWORDS = {
    "para", "pero", "como", "cómo", "este", "esta", "esto", "estos", "estas", "tengo", "tiene", "hace", "hacer",
    "sobre", "cuando", "cuándo", "donde", "dónde", "desde", "hasta", "todo", "toda", "todos", "todas", "algo",
    "mañana", "hoy", "ahora", "dame", "dime", "quiero", "puedes", "porque", "entre", "cual", "cuál", "qué",
    "javi", "ian",
}


def _section_text(body: str, title: str) -> str:
    m = re.search(rf"^## {re.escape(title)}\s*\n(.*?)(?=^## |\Z)", body or "", flags=re.MULTILINE | re.DOTALL)
    return m.group(1) if m else ""


def _content_words(text: str) -> set[str]:
    return {w for w in _CONTENT_WORD_RE.findall((text or "").lower()) if w not in _STOPWORDS}

_EMBEDDING_CACHE_DDL = """
CREATE TABLE IF NOT EXISTS embedding_cache (
    text_hash TEXT PRIMARY KEY,
    dim INTEGER NOT NULL,
    vector_json TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
"""

_NOISE_EXACT = {
    "hola",
    "buenos dias",
    "buenos días",
    "buenas tardes",
    "buenas noches",
    "ok",
    "okay",
    "vale",
    "si",
    "sí",
    "no",
    "gracias",
    "genial",
    "perfecto",
    "entendido",
    "de acuerdo",
}
_EPHEMERAL_RE = re.compile(
    r"^(hola|vale|ok|gracias|buen[ao]s\s+(d[ií]as|tardes|noches)|qué tal|que tal|jaja+|jajaja+)\b",
    re.IGNORECASE,
)


def is_noisy_memory(text: str) -> str | None:
    """Reject trivial greetings or ultra-short non-actionable noise (Mem0 anti-noise filter)."""
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    if len(cleaned) < 10:
        return "Demasiado corto o trivial para ser memoria duradera."
    low = cleaned.lower().strip("!¡?. ")
    if low in _NOISE_EXACT or (_EPHEMERAL_RE.match(low) and len(cleaned.split()) <= 4):
        return "Saludo o confirmación puntual sin valor duradero."
    return None


class PreferenceMemoryStore:
    """Manages active Core Blocks, bi-temporal semantic facts, and Obsidian Zettelkasten notes."""

    def __init__(
        self,
        db: Database,
        vault_service: ObsidianVaultService,
        embed_fn: Callable[[str], list[float]] | None = None,
        mode: str = MEMORY_MODE_LEGACY,
    ) -> None:
        self.mode = normalize_memory_mode(mode)
        self.db = db
        self.vault_service = vault_service
        self.embed_fn = embed_fn
        self._mem_cache: OrderedDict[str, list[float]] = OrderedDict()
        self._mem_cache_lock = threading.Lock()
        self._sync_lock = threading.RLock()
        self._vault_sig: tuple | None = None
        # Set by the factory: the transactive directory («quién sabe qué»).
        self.directory: Any | None = None
        self.db.ensure_schema(_EMBEDDING_CACHE_DDL)
        self.db.ensure_schema(NOTES_TRACKING_DDL)
        # Converting existing memory into notes is an explicit, backed-up migration
        # (`python -m src.core.memoria_migracion`), never a side effect of starting up.
        self._ensure_preferences_note()

    @property
    def legacy(self) -> bool:
        return self.mode == MEMORY_MODE_LEGACY

    @staticmethod
    def _text_hash(text: str) -> str:
        return hashlib.sha256((text or "").strip().encode("utf-8")).hexdigest()

    def _cache_get(self, key: str) -> list[float] | None:
        with self._mem_cache_lock:
            vec = self._mem_cache.get(key)
            if vec is not None:
                self._mem_cache.move_to_end(key)
                return vec
        with self.db.transaction() as conn:
            row = conn.execute("SELECT vector_json FROM embedding_cache WHERE text_hash = ?", (key,)).fetchone()
        if row is None:
            return None
        try:
            vec = [float(x) for x in json.loads(row["vector_json"])]
        except (ValueError, TypeError):
            return None
        self._cache_put_mem(key, vec)
        return vec

    def _cache_put_mem(self, key: str, vec: list[float]) -> None:
        with self._mem_cache_lock:
            self._mem_cache[key] = vec
            self._mem_cache.move_to_end(key)
            while len(self._mem_cache) > 2048:
                self._mem_cache.popitem(last=False)

    def _cache_put(self, key: str, vec: list[float]) -> None:
        self._cache_put_mem(key, vec)
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO embedding_cache (text_hash, dim, vector_json) VALUES (?, ?, ?)",
                (key, len(vec), json.dumps(vec)),
            )

    def _compute_embedding(self, text: str) -> list[float]:
        """Embed ``text`` with the provider, cached by content hash (memory + SQLite).

        Only provider embeddings are cached: the local fallback is free to recompute and
        must not poison the cache while the API is temporarily down.
        """
        if self.embed_fn is None:
            return local_semantic_vector(text)
        key = self._text_hash(text)
        cached = self._cache_get(key)
        if cached is not None:
            return cached
        try:
            vec = self.embed_fn(text)
            if vec:
                out = [float(x) for x in vec]
                if len(out) != len(local_semantic_vector("")):
                    self._cache_put(key, out)
                return out
        except Exception as exc:
            logger.debug("embed_fn failed inside PreferenceMemoryStore: %s", exc)
        return local_semantic_vector(text)

    def _similarity(self, q_text: str, q_vec: list[float], doc_text: str, doc_vec: list[float] | None) -> float:
        """Cosine similarity that survives mixed embedding spaces.

        Stored vectors may come from the provider (e.g. 768-d) or from the 96-d local
        fallback when the API was down. Comparing vectors of different sizes used to
        return 0 silently; now the document is re-embedded (cached) and, if the spaces
        still differ, both sides fall back to the local vector.
        """
        if not q_vec:
            return 0.0
        vec = doc_vec or []
        if len(vec) != len(q_vec):
            vec = self._compute_embedding(doc_text)
        if len(vec) != len(q_vec):
            return cosine_similarity(local_semantic_vector(q_text), local_semantic_vector(doc_text))
        return cosine_similarity(q_vec, vec)

    def _ensure_preferences_note(self) -> None:
        target = self.vault_service.vault_path / PREFERENCES_NOTE_PATH
        if not target.exists():
            if self.legacy:
                self._legacy__sync_to_obsidian(commit=False)
            else:
                self._sync_to_obsidian(commit=False)

    def _sync_to_obsidian(self, *, commit: bool = True) -> str | None:
        """Regenerate the index note `_ian/Sistema/Preferencias_Agentes.md` (links to rules and pistas)."""
        active_prefs = self.db.get_active_preferences()
        active_facts = self.db.list_semantic_memories(status="active", limit=200)
        today = date.today().isoformat()

        meta = {
            "title": "Memoria agéntica · índice",
            "tags": ["memoria", "reglas", "pistas"],
            "updated": today,
            "summary": "Índice de las reglas de los agentes y de las pistas que Ian ha deducido sobre Javi.",
        }
        stamp_new_note(meta, origin=ORIGIN_AGENT, author="memory", sources=[REGLAS_DIR, PISTAS_DIR])

        lines = [
            "# Memoria agéntica",
            "",
            "Índice generado. Cada regla y cada pista es una nota propia: ábrela para corregirla o bórrala para "
            "que Ian la olvide. Tu memoria personal (tus carpetas) no aparece aquí.",
            "",
            f"## Reglas de los agentes ({len(active_prefs)})",
            "",
        ]
        if not active_prefs:
            lines.append("*(Ninguna todavía).*")
        for p in active_prefs:
            rule = str(p["rule_text"]).replace("\n", " ")
            lines.append(f"- [[{regla_path(p['pref_key'])[:-3]}|{p['pref_key']}]] ({scope_label(p['scope'])}): {rule}")
        lines += ["", f"## Pistas sobre Javi ({len(active_facts)})", "", "Deducciones de los agentes, sin confirmar.", ""]
        if not active_facts:
            lines.append("*(Ninguna todavía).*")
        for f in active_facts:
            conf = int(round(float(f.get("confidence") or DEFAULT_PISTA_CONFIDENCE) * 100))
            lines.append(f"- [[{pista_path(f['fact_key'])[:-3]}|{f['summary']}]] · {f['category']} · {conf} %")

        # No backup snapshot here: callers snapshot Javi's pending edits *before* writing their
        # own notes, so this commit only contains the memory process's changes.
        target = self.vault_service.vault_path / PREFERENCES_NOTE_PATH
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(_render_markdown(meta, "\n".join(lines)), encoding="utf-8")
        if commit:
            return self.vault_service._git_commit_if_dirty(
                f"memory: índice {PREFERENCES_NOTE_PATH}", origin=ORIGIN_AGENT, author="memory"
            )
        return None

    # ------------------------------------------------------------------ notes ⇄ index

    def _track_note(self, kind: str, key: str, rel_path: str) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO memoria_notas (kind, key, path, updated_at) VALUES (?, ?, ?, datetime('now'))",
                (kind, key, rel_path),
            )

    def _tracked_notes(self, kind: str) -> dict[str, str]:
        with self.db.transaction() as conn:
            rows = conn.execute("SELECT key, path FROM memoria_notas WHERE kind = ?", (kind,)).fetchall()
        return {str(r["key"]): str(r["path"]) for r in rows}

    def _related_personal_notes(self, text: str, limit: int = 2) -> list[dict[str, Any]]:
        """Javi's own notes about the same thing (graph edges from the agentic side)."""
        try:
            res = self.vault_service.find_semantic_candidates(query=text, top_k=limit + 2)
        except Exception as exc:  # noqa: BLE001
            logger.debug("Sin candidatas semánticas para la pista: %s", exc)
            return []
        threshold = float(res.get("threshold") or 1.0)
        out = []
        for cand in res.get("candidates") or []:
            path = str(cand.get("path") or "")
            if not path or is_agent_zone(path) or float(cand.get("similarity") or 0) < threshold:
                continue
            out.append({"path": path, "title": str(cand.get("title") or "")})
        return out[:limit]

    def _pista_member(self, fact: dict[str, Any]) -> tuple[str, str]:
        directory = self.directory
        if directory is None:
            return "", ""
        try:
            return directory.owner_for_text(f"{fact.get('summary', '')} {fact.get('details', '')} {' '.join(fact.get('tags') or [])}")
        except Exception:  # noqa: BLE001
            return "", ""

    def _write_pista_note(self, fact_key: str, *, evidence: list[str] | None = None, link_related: bool = True) -> str:
        """(Re)write the note of a pista from its newest version in the index."""
        versions = self.db.semantic_memory_versions(fact_key)
        if not versions:
            return ""
        current = versions[0]
        rel = pista_path(str(current["fact_key"]))
        target = self.vault_service._resolve_safe_path(rel)
        old_meta: dict[str, Any] = {}
        old_body = ""
        if target.exists():
            old_meta, old_body = _parse_frontmatter(target.read_text(encoding="utf-8", errors="replace"))
        related: list[dict[str, Any]] = []
        if link_related and str(current.get("status")) == "active":
            related = self._related_personal_notes(str(current.get("summary") or ""))
        if not related and old_body:
            # Keep the links the note already had (including ones Javi added by hand).
            related = [
                {"path": m.group(1) + ".md", "title": m.group(2) or ""}
                for m in re.finditer(r"^- \[\[([^\]|]+)(?:\|([^\]]*))?\]\]", _section_text(old_body, "Relacionado"), re.MULTILINE)
            ]
        old_evidence = [ln[2:].strip() for ln in _section_text(old_body, "Evidencia").splitlines() if ln.startswith("- ")]
        merged_evidence = list(dict.fromkeys([*old_evidence, *(evidence or [])]))[-8:]
        member, member_path = self._pista_member(current)
        if not member and old_meta.get("miembro"):
            member = str(old_meta.get("miembro"))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            render_pista(
                current,
                miembro=member,
                miembro_path=member_path,
                related=related,
                history=[v for v in versions[1:4]],
                evidence=merged_evidence,
            ),
            encoding="utf-8",
        )
        self._track_note("pista", str(current["fact_key"]), rel)
        return rel

    def _write_rule_note(self, pref_key: str) -> str:
        versions = self.db.preference_versions(pref_key)
        if not versions:
            return ""
        rel = regla_path(str(versions[0]["pref_key"]))
        target = self.vault_service._resolve_safe_path(rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(render_regla(versions[0], history=versions[1:4]), encoding="utf-8")
        self._track_note("regla", str(versions[0]["pref_key"]), rel)
        return rel

    def bootstrap_notes(self) -> dict[str, Any]:
        """Give every active rule and pista its note (once), and retire the old `_ian/Memoria/` notes.

        Only rows that never had a note get one: a tracked note that is missing was deleted by
        Javi and is retired by ``sync_from_vault`` instead of being written back.
        """
        with self._sync_lock:
            written: list[str] = []
            tracked_p = self._tracked_notes("pista")
            tracked_r = self._tracked_notes("regla")
            self.vault_service._git_backup_before_write("memoria: reglas y pistas como notas")
            with autonomous_writer("memory"):
                for f in self.db.list_semantic_memories(status="active", limit=MAX_FACTS_SCANNED):
                    if f["fact_key"] not in tracked_p:
                        written.append(self._write_pista_note(str(f["fact_key"]), link_related=False))
                for p in self.db.get_active_preferences():
                    if p["pref_key"] not in tracked_r:
                        written.append(self._write_rule_note(str(p["pref_key"])))
                legacy = self.vault_service.vault_path / LEGACY_MEMORY_DIR
                removed = []
                if legacy.is_dir():
                    for path in legacy.glob("*.md"):
                        path.unlink()
                        removed.append(path.name)
                    if not any(legacy.iterdir()):
                        legacy.rmdir()
            written = [w for w in written if w]
            if written or removed:
                self._sync_to_obsidian(commit=False)
                self.vault_service._git_commit_if_dirty(
                    "memoria: reglas y pistas como notas en _ian/", origin=ORIGIN_AGENT, author="memory"
                )
            self._vault_sig = None
            return {"written": written, "legacy_removed": removed}

    def sync_from_vault(self, *, force: bool = False) -> dict[str, int]:
        """Bring the SQLite index in line with the notes (edits, `estado` changes and deletions)."""
        if self.legacy:
            return {"updated": 0, "retired": 0, "added": 0}
        vault = self.vault_service.vault_path
        sig = folder_signature(vault, [PISTAS_DIR, REGLAS_DIR])
        if not force and sig == self._vault_sig:
            return {"updated": 0, "retired": 0, "added": 0}
        with self._sync_lock:
            stats = {"updated": 0, "retired": 0, "added": 0}
            pistas = scan_notes(vault, PISTAS_DIR)
            reglas = scan_notes(vault, REGLAS_DIR)
            tracked_p = self._tracked_notes("pista")
            tracked_r = self._tracked_notes("regla")

            active_facts = {f["fact_key"]: f for f in self.db.list_semantic_memories(status="active", limit=MAX_FACTS_SCANNED)}
            for key, fact in active_facts.items():
                note = pistas.get(key)
                if note is None:
                    if key in tracked_p:
                        stats["retired"] += self.db.invalidate_semantic_memory(key)
                    continue
                if not note.active:
                    stats["retired"] += self.db.invalidate_semantic_memory(key)
                    continue
                changed = (
                    note.text != str(fact.get("summary") or "").strip()
                    or note.details != str(fact.get("details") or "").strip()
                    or note.category != str(fact.get("category") or "")
                    or (note.confidence is not None and abs(note.confidence - float(fact.get("confidence") or 0)) > 0.005)
                )
                if changed:
                    emb = self._compute_embedding(f"{note.category} {key} {note.text} {note.details}")
                    self.db.update_semantic_memory_from_note(
                        int(fact["id"]),
                        summary=note.text,
                        details=note.details,
                        category=note.category,
                        tags=note.tags,
                        confidence=note.confidence,
                        embedding=emb,
                        obsidian_path=note.path,
                    )
                    stats["updated"] += 1
            for key, note in pistas.items():
                if note.active and key not in active_facts:
                    # A pista Javi created or revived by hand in Obsidian.
                    self.db.upsert_semantic_memory(
                        category=note.category,
                        fact_key=key,
                        summary=note.text,
                        details=note.details,
                        tags=note.tags,
                        confidence=note.confidence or DEFAULT_PISTA_CONFIDENCE,
                        obsidian_path=note.path,
                        embedding=self._compute_embedding(f"{note.category} {key} {note.text} {note.details}"),
                    )
                    self._track_note("pista", key, note.path)
                    stats["added"] += 1

            active_prefs = {p["pref_key"]: p for p in self.db.get_active_preferences()}
            for key, pref in active_prefs.items():
                note = reglas.get(key)
                if note is None:
                    if key in tracked_r:
                        stats["retired"] += self.db.supersede_preference(key)
                    continue
                if not note.active:
                    stats["retired"] += self.db.supersede_preference(key)
                    continue
                if (
                    note.text != str(pref.get("rule_text") or "").strip()
                    or note.scope != str(pref.get("scope") or "")
                    or (note.reason and note.reason != str(pref.get("reason") or "").strip())
                ):
                    self.db.update_preference_from_note(
                        int(pref["id"]), scope=note.scope, rule_text=note.text, reason=note.reason, confidence=note.confidence
                    )
                    stats["updated"] += 1
            for key, note in reglas.items():
                if note.active and key not in active_prefs:
                    self.db.upsert_preference(
                        scope=note.scope, pref_key=key, rule_text=note.text, reason=note.reason,
                        confidence=note.confidence or 0.9,
                    )
                    self._track_note("regla", key, note.path)
                    stats["added"] += 1

            self._vault_sig = folder_signature(vault, [PISTAS_DIR, REGLAS_DIR])
            if any(stats.values()):
                logger.info("Memoria resincronizada desde el vault: %s", stats)
            return stats

    def _safe_sync(self) -> None:
        try:
            self.sync_from_vault()
        except Exception:  # noqa: BLE001 - a malformed note must not break a chat turn
            logger.exception("No se pudo resincronizar la memoria desde el vault")

    def save_preference(
        self,
        scope: str,
        pref_key: str,
        rule_text: str,
        reason: str = "",
        kind: str = "preference",
        confidence: float = 0.9,
    ) -> dict[str, Any]:
        """Save, reinforce or replace a rule of behaviour; its note lives in `_ian/Reglas/`."""
        if self.legacy:
            return self._legacy_save_preference(scope, pref_key, rule_text, reason, kind, confidence)
        noise_reason = is_noisy_memory(rule_text)
        if noise_reason:
            return {"status": "rejected_noise", "reason": noise_reason}

        clean_scope = scope.strip().lower()
        if clean_scope not in VALID_SCOPES:
            clean_scope = "global"

        self._safe_sync()
        with self._sync_lock:
            saved = self.db.upsert_preference(
                scope=clean_scope,
                pref_key=pref_key,
                rule_text=rule_text,
                reason=reason,
                kind=kind,
                confidence=confidence,
            )
            self.vault_service._git_backup_before_write(f"memoria: regla {saved['pref_key']}")
            with autonomous_writer("memory"):
                rel = self._write_rule_note(saved["pref_key"])
                commit_sha = self._sync_to_obsidian(commit=True)
            self._vault_sig = None
        return {
            "status": "reinforced" if saved.get("reinforced") else "saved",
            "preference": saved,
            "obsidian_note": rel or PREFERENCES_NOTE_PATH,
            "git_commit": commit_sha,
        }

    def save_fact_memory(
        self,
        category: str,
        fact_key: str,
        summary: str,
        details: str = "",
        tags: list[str] | None = None,
        confidence: float = DEFAULT_PISTA_CONFIDENCE,
        sync_obsidian_note: bool = True,
        evidence: str = "",
    ) -> dict[str, Any]:
        """Store or update a *pista* (agent deduction about Javi) as a note in `_ian/Pistas/`.

        Pistas are agentic memory: never written into Javi's own notes. What Javi explicitly asks
        to remember goes to his personal memory instead (`guardar(tipo="personal")`).
        """
        if self.legacy:
            return self._legacy_save_fact_memory(
                category, fact_key, summary, details, tags, 0.9 if confidence == DEFAULT_PISTA_CONFIDENCE else confidence, sync_obsidian_note
            )
        noise_reason = is_noisy_memory(summary)
        if noise_reason:
            return {"status": "rejected_noise", "reason": noise_reason}

        clean_cat = category.strip().lower()
        if clean_cat not in VALID_FACT_CATEGORIES:
            clean_cat = "contexto"

        clean_tags = [str(t).strip().lower() for t in (tags or []) if str(t).strip()]
        emb = self._compute_embedding(f"{clean_cat} {fact_key} {summary} {details}")

        self._safe_sync()
        with self._sync_lock:
            saved = self.db.upsert_semantic_memory(
                category=clean_cat,
                fact_key=fact_key,
                summary=summary,
                details=details,
                tags=clean_tags,
                confidence=confidence,
                obsidian_path=pista_path(fact_key.strip().lower().replace(" ", "_")) if sync_obsidian_note else "",
                embedding=emb,
            )
            obs_path = ""
            commit_sha = None
            if sync_obsidian_note:
                self.vault_service._git_backup_before_write(f"memoria: pista {saved['fact_key']}")
                ev = [f"{date.today().isoformat()} · {evidence.strip()}"] if evidence.strip() else None
                with autonomous_writer("memory"):
                    obs_path = self._write_pista_note(saved["fact_key"], evidence=ev)
                    commit_sha = self._sync_to_obsidian(commit=True)
            self._vault_sig = None
        return {
            "status": "reinforced" if saved.get("reinforced") else "saved",
            "fact": {k: v for k, v in saved.items() if k != "embedding"},
            "obsidian_note": obs_path or PREFERENCES_NOTE_PATH,
            "git_commit": commit_sha,
            "nota": "Guardado como pista (memoria agéntica, sin confirmar), no en las notas de Javi.",
        }

    def invalidate_memory(self, memory_id_or_key: str, reason: str = "") -> dict[str, Any]:
        """Retire a pista (keeps the history; its note is marked `estado: caducada`)."""
        if self.legacy:
            return self._legacy_invalidate_memory(memory_id_or_key, reason)
        _ = reason
        self._safe_sync()
        with self._sync_lock:
            count = self.db.invalidate_semantic_memory(memory_id_or_key)
            if count == 0:
                return {"status": "not_found", "key": memory_id_or_key}
            versions = self.db.semantic_memory_versions(memory_id_or_key)
            self.vault_service._git_backup_before_write("memoria: caducar pista")
            with autonomous_writer("memory"):
                if versions and self._tracked_notes("pista").get(str(versions[0]["fact_key"])):
                    target = self.vault_service.vault_path / pista_path(str(versions[0]["fact_key"]))
                    if target.exists():
                        self._write_pista_note(str(versions[0]["fact_key"]), link_related=False)
                commit_sha = self._sync_to_obsidian(commit=True)
            self._vault_sig = None
        return {"status": "invalidated", "count": count, "obsidian_note": PREFERENCES_NOTE_PATH, "git_commit": commit_sha}

    def search_memories(self, query: str, top_k: int = 6) -> dict[str, Any]:
        """Hybrid semantic + keyword retrieval over active preferences and Zettelkasten facts."""
        self._safe_sync()
        q_clean = (query or "").strip()
        q_vec = self._compute_embedding(q_clean) if q_clean else []
        q_words = {w for w in re.findall(r"[a-zA-Záéíóúüñ0-9_-]{3,}", q_clean.lower())}

        matches: list[dict[str, Any]] = []
        for p in self.db.get_active_preferences():
            text = f"{p['scope']} {p['pref_key']} {p['rule_text']}"
            sim = self._similarity(q_clean, q_vec, text, None) if q_vec else 0.0
            kw_hits = len(q_words & set(re.findall(r"[a-zA-Záéíóúüñ0-9_-]{3,}", text.lower())))
            score = sim + (0.12 * kw_hits)
            matches.append(
                {
                    "memory_type": "preference",
                    "id": p["id"],
                    "scope": p["scope"],
                    "key": p["pref_key"],
                    "text": p["rule_text"],
                    "evidence_count": p.get("evidence_count", 1),
                    "valid_from": p.get("valid_from") or p.get("created_at"),
                    "score": round(score, 4),
                }
            )

        for f in self.db.list_semantic_memories(status="active", limit=MAX_FACTS_SCANNED, include_embeddings=True):
            f_text = f"{f['category']} {f['fact_key']} {f['summary']} {f.get('details') or ''}"
            sim = self._similarity(q_clean, q_vec, f_text, f.get("embedding")) if q_vec else 0.0
            kw_hits = len(q_words & set(re.findall(r"[a-zA-Záéíóúüñ0-9_-]{3,}", f"{f['summary']} {f['details']}".lower())))
            score = sim + (0.12 * kw_hits)
            matches.append(
                {
                    "memory_type": "fact",
                    "id": f["id"],
                    "category": f["category"],
                    "key": f["fact_key"],
                    "text": f["summary"],
                    "details": f["details"],
                    "tags": f.get("tags", []),
                    "obsidian_path": f.get("obsidian_path", ""),
                    "evidence_count": f.get("evidence_count", 1),
                    "valid_from": f.get("valid_from"),
                    "score": round(score, 4),
                }
            )

        matches.sort(key=lambda m: m["score"], reverse=True)
        return {
            "query": q_clean,
            "count": min(len(matches), max(1, int(top_k))),
            "matches": matches[: max(1, min(int(top_k), 15))],
        }

    def list_active_preferences(self, scope: str = "") -> dict[str, Any]:
        """List active learned preferences and semantic facts for tools & Web API."""
        self._safe_sync()
        scopes = [scope.strip().lower()] if scope.strip() else None
        prefs = self.db.get_active_preferences(scopes=scopes)
        facts = self.db.list_semantic_memories(status="active", limit=60)
        return {
            "count": len(prefs),
            "preferences": prefs,
            "facts_count": len(facts),
            "facts": facts,
            "obsidian_note": PREFERENCES_NOTE_PATH,
        }

    def get_full_memory_snapshot(self) -> dict[str, Any]:
        """Return active and historical bi-temporal memory for the Web UI."""
        self._safe_sync()
        active_prefs = self.db.get_active_preferences()
        all_prefs = self.db.list_all_preferences(limit=50)
        superseded_prefs = [p for p in all_prefs if p.get("status") == "superseded"]
        active_facts = self.db.list_semantic_memories(status="active", limit=60)
        superseded_facts = self.db.list_semantic_memories(status="superseded", limit=30)
        return {
            "count": len(active_prefs),
            "preferences": active_prefs,
            "history_preferences": superseded_prefs,
            "facts_count": len(active_facts),
            "facts": active_facts,
            "history_facts": superseded_facts,
            "obsidian_note": PREFERENCES_NOTE_PATH,
        }

    def supersede_preference(self, pref_key_or_id: str) -> dict[str, Any]:
        """Retire a rule (keeps the history; its note is marked `estado: sustituida`)."""
        if self.legacy:
            return self._legacy_supersede_preference(pref_key_or_id)
        self._safe_sync()
        with self._sync_lock:
            count = self.db.supersede_preference(pref_key_or_id)
            if count == 0:
                return {"status": "not_found", "key": pref_key_or_id}
            versions = self.db.preference_versions(pref_key_or_id)
            self.vault_service._git_backup_before_write("memoria: retirar regla")
            with autonomous_writer("memory"):
                if versions and (self.vault_service.vault_path / regla_path(str(versions[0]["pref_key"]))).exists():
                    self._write_rule_note(str(versions[0]["pref_key"]))
                commit_sha = self._sync_to_obsidian(commit=True)
            self._vault_sig = None
        return {"status": "superseded", "count": count, "obsidian_note": PREFERENCES_NOTE_PATH, "git_commit": commit_sha}

    def get_prompt_block(self, scope: str, query_text: str = "") -> str:
        """Rules for `scope`, pistas relevant to the question, and who knows about it («dónde mirar»)."""
        if self.legacy:
            return self._legacy_get_prompt_block(scope, query_text)
        self._safe_sync()
        scopes = ["global"] if scope == "global" else ["global", scope]
        prefs = self.db.get_active_preferences(scopes=scopes)
        facts = (
            self.db.list_semantic_memories(status="active", limit=MAX_FACTS_SCANNED, include_embeddings=True)
            if query_text.strip()
            else []
        )

        sections: list[str] = []
        # Javi's own profile (Yo.md › Sobre mí): few facts, confirmed by him, always on.
        if self.directory is not None:
            try:
                profile = self.directory.profile_facts()
            except Exception:  # noqa: BLE001
                logger.debug("No se pudo leer Yo.md para el prompt", exc_info=True)
                profile = []
            if profile:
                sections.append(
                    "\nSOBRE JAVI (de su nota Yo.md; lo ha confirmado él, úsalo como hecho):\n"
                    + "\n".join(f"- {item}" for item in profile)
                )
        if prefs:
            lines = ["\nREGLAS APRENDIDAS (aplícalas siempre; las más recientes prevalecen):"]
            for p in prefs[-12:]:
                lines.append(f"- [{p['scope']}:{p['pref_key']}] {p['rule_text']}")
            sections.append("\n".join(lines))

        # Pistas are contextual: only those relevant to the current question (above the threshold).
        # Without a question there is nothing to match against, so none are injected (they are still
        # reachable on demand through `recordar`). Rules above are always on.
        ranked = self._relevant_facts(query_text, facts) if facts else []
        if ranked:
            fact_lines = [
                "\nPISTAS SOBRE JAVI (deducidas por los agentes, NO confirmadas por él). Si respondes con una "
                "pista, dilo como suposición («creo que…», «tengo apuntado que…, ¿sigue siendo así?»), nunca "
                "como un hecho:"
            ]
            for f in ranked:
                fact_lines.append(f"- [{f['category']}:{f['fact_key']}] {f['summary']}")
            sections.append("\n".join(fact_lines))

        if query_text.strip() and self.directory is not None:
            try:
                hint = self.directory.prompt_hint(query_text)
            except Exception:  # noqa: BLE001
                logger.debug("Directorio transactivo no disponible para el prompt", exc_info=True)
                hint = ""
            if hint:
                sections.append(hint)

        return "\n".join(sections)

    def _relevant_facts(self, query_text: str, facts: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Top facts for ``query_text`` whose relevance passes the similarity threshold."""
        q_vec = self._compute_embedding(query_text)
        threshold = FACT_MIN_SIMILARITY_LOCAL if len(q_vec) == _LOCAL_EMBEDDING_DIM else FACT_MIN_SIMILARITY
        q_words = _content_words(query_text)
        scored: list[tuple[float, dict[str, Any]]] = []
        for f in facts:
            doc = f"{f['category']} {f['fact_key']} {f['summary']} {f.get('details') or ''}"
            sim = self._similarity(query_text, q_vec, doc, f.get("embedding"))
            hits = len(q_words & _content_words(f"{f['summary']} {f.get('details') or ''} {f.get('fact_key') or ''}"))
            score = sim + FACT_KEYWORD_BONUS * hits
            if score >= threshold:
                scored.append((score, f))
        scored.sort(key=lambda item: item[0], reverse=True)
        return [f for _, f in scored[:MAX_PROMPT_FACTS]]

    def dedupe_facts(self, threshold: float = 0.93) -> dict[str, Any]:
        """Nightly consolidation: retire near-duplicate active facts of the same category.

        Keeps the fact with more evidence (ties → the most recently updated) and expires
        the other bi-temporally (history is preserved, nothing is deleted).
        """
        self._safe_sync()
        facts = self.db.list_semantic_memories(status="active", limit=MAX_FACTS_SCANNED, include_embeddings=True)
        by_cat: dict[str, list[dict[str, Any]]] = {}
        for f in facts:
            by_cat.setdefault(str(f["category"]), []).append(f)

        retired: set[int] = set()
        pairs: list[dict[str, Any]] = []
        for group in by_cat.values():
            texts = [f"{f['category']} {f['fact_key']} {f['summary']} {f.get('details') or ''}" for f in group]
            vecs = [self._compute_embedding(t) for t in texts]
            for i in range(len(group)):
                if int(group[i]["id"]) in retired:
                    continue
                for j in range(i + 1, len(group)):
                    if int(group[j]["id"]) in retired:
                        continue
                    sim = self._similarity(texts[i], vecs[i], texts[j], vecs[j])
                    if sim < threshold:
                        continue
                    a, b = group[i], group[j]
                    key_a = (int(a.get("evidence_count") or 1), str(a.get("updated_at") or ""))
                    key_b = (int(b.get("evidence_count") or 1), str(b.get("updated_at") or ""))
                    keep, drop = (a, b) if key_a >= key_b else (b, a)
                    self.db.invalidate_semantic_memory(int(drop["id"]))
                    retired.add(int(drop["id"]))
                    pairs.append({"kept": keep["fact_key"], "retired": drop["fact_key"], "similarity": round(sim, 3)})
                    if drop is a:
                        break
        if pairs and self.legacy:
            self._legacy__sync_to_obsidian(commit=True)
        elif pairs:
            self.vault_service._git_backup_before_write("memoria: fusionar pistas")
            with autonomous_writer("memory"):
                for pair in pairs:
                    if (self.vault_service.vault_path / pista_path(pair["retired"])).exists():
                        self._write_pista_note(pair["retired"], link_related=False)
                self._sync_to_obsidian(commit=True)
            self._vault_sig = None
        return {"merged": len(pairs), "pairs": pairs[:20]}

    def recall_recent_days(self, days: int = 7, query: str = "") -> dict[str, Any]:
        """Episodic memory: what happened on recent days, from Ian's nightly diary notes."""
        days = max(1, min(60, int(days or 7)))
        diary_dir = self.vault_service.vault_path / AGENT_ZONE / "Diario"
        if not diary_dir.is_dir():
            return {"status": "empty", "days": [], "message": "Aún no hay resúmenes nocturnos (se crean cada noche)."}
        q_words = {w for w in re.findall(r"[a-záéíóúüñ0-9]{3,}", (query or "").lower())}
        out: list[dict[str, Any]] = []
        for path in sorted(diary_dir.glob("*.md"), reverse=True)[:days]:
            raw = path.read_text(encoding="utf-8", errors="replace")
            meta, body = _parse_frontmatter(raw)
            if q_words and not (q_words & set(re.findall(r"[a-záéíóúüñ0-9]{3,}", raw.lower()))):
                continue
            out.append(
                {
                    "date": path.stem,
                    "summary": str(meta.get("summary") or ""),
                    "details": re.sub(r"\n{3,}", "\n\n", body.strip())[:1500],
                    "path": str(path.relative_to(self.vault_service.vault_path)),
                }
            )
        return {"status": "ok", "count": len(out), "days": out}


    # ------------------------------------------------------------------ memory_mode="legacy"
    # The behaviour of main before the transactive memory, kept verbatim so both arms can be compared.

    def _legacy__sync_to_obsidian(self, *, commit: bool = True) -> str | None:
        """Render Letta-style Core Blocks + Bi-Temporal Facts into `_ian/Sistema/Preferencias_Agentes.md`."""
        active_prefs = self.db.get_active_preferences()
        all_prefs = self.db.list_all_preferences(limit=50)
        active_facts = self.db.list_semantic_memories(status="active", limit=60)
        history_facts = self.db.list_semantic_memories(status="superseded", limit=30)
        today = date.today().isoformat()

        meta = {
            "title": "Preferencias y memoria de los agentes",
            "tags": ["memoria", "preferencias", "aprendizaje"],
            "updated": today,
            "summary": "Core Blocks de preferencias, hechos personales bi-temporales e historial evolutivo.",
        }
        stamp_new_note(meta, origin=ORIGIN_AGENT, author="memory", sources=["sqlite:learned_preferences", "sqlite:semantic_memories"])

        lines = [
            "# Preferencias y Memoria Dinámica de los Agentes",
            "",
            "Documento vivo mantenido por **Ian (memoria)**. Combina reglas activas de comportamiento (Core Blocks), "
            "hechos personales duraderos (Zettelkasten) e historial bi-temporal sin pérdida de contexto.",
            "",
            "## Reglas activas actuales (Core Blocks)",
            "",
        ]
        if not active_prefs:
            lines.append("*(Todavía no se han guardado preferencias personalizadas).*")
        else:
            lines.append("| Ámbito | Clave | Regla aprendida | Evidencia | Desde |")
            lines.append("| :--- | :--- | :--- | :---: | :--- |")
            for p in active_prefs:
                rule_clean = str(p["rule_text"]).replace("|", "/").replace("\n", " ")
                ev = int(p.get("evidence_count") or 1)
                vfrom = str(p.get("valid_from") or p.get("updated_at") or "")[:10]
                lines.append(f"| `{p['scope']}` | `{p['pref_key']}` | {rule_clean} | x{ev} | {vfrom} |")

        lines.extend(["", "## Hechos personales y contexto activo (Zettelkasten)", ""])
        if not active_facts:
            lines.append("*(Sin hechos personales atómicos registrados todavía).*")
        else:
            lines.append("| Categoría | Clave | Hecho / Contexto | Confianza | Desde |")
            lines.append("| :--- | :--- | :--- | :---: | :--- |")
            for f in active_facts:
                sum_clean = str(f["summary"]).replace("|", "/").replace("\n", " ")
                conf_pct = f"{int(round(float(f.get('confidence') or 0.9) * 100))}%"
                vfrom = str(f.get("valid_from") or f.get("created_at") or "")[:10]
                lines.append(f"| `{f['category']}` | `{f['fact_key']}` | {sum_clean} | {conf_pct} | {vfrom} |")

        superseded_prefs = [h for h in all_prefs if h["status"] == "superseded"]
        if superseded_prefs or history_facts:
            lines.extend(["", "## Historial de reglas reemplazadas", ""])
            for item in superseded_prefs[:15]:
                vuntil = str(item.get("valid_until") or item.get("updated_at") or "")[:10]
                lines.append(
                    f"- ~~[{item['scope']} / `{item['pref_key']}`] {item['rule_text']}~~ "
                    f"*(reemplazada el {vuntil})*"
                )
            for item in history_facts[:15]:
                vuntil = str(item.get("valid_until") or item.get("updated_at") or "")[:10]
                lines.append(
                    f"- ~~[hecho:{item['category']} / `{item['fact_key']}`] {item['summary']}~~ "
                    f"*(caducada el {vuntil})*"
                )

        if commit:
            self.vault_service._git_backup_before_write("sync preferences memory")

        target = self.vault_service.vault_path / PREFERENCES_NOTE_PATH
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(_render_markdown(meta, "\n".join(lines)), encoding="utf-8")

        if commit:
            return self.vault_service._git_commit_if_dirty(
                f"memory: sync {PREFERENCES_NOTE_PATH}", origin=ORIGIN_AGENT, author="memory"
            )
        return None

    def _legacy__write_atomic_obsidian_memory(
        self,
        *,
        category: str,
        fact_key: str,
        summary: str,
        details: str,
        tags: list[str],
    ) -> str:
        """Create or update an atomic Zettelkasten note under `_ian/Memoria/` with Git backup."""
        slug = _slugify(fact_key.replace("_", " ").title())
        rel = f"{LEGACY_MEMORY_DIR}/{slug}.md"
        target = self.vault_service._resolve_safe_path(rel)
        today = date.today().isoformat()
        clean_tags = sorted(set(["memoria", category.lower(), *(t.lower() for t in tags if t.strip())]))

        self.vault_service._git_backup_before_write(f"memory atomic note {rel}")
        target.parent.mkdir(parents=True, exist_ok=True)

        body_parts = [f"# {summary.strip()}", "", f"- **Categoría:** `{category}`", f"- **Clave:** `{fact_key}`", f"- **Vigente desde:** {today}"]
        if details.strip():
            body_parts.extend(["", "## Detalles", "", details.strip()])

        meta = {
            "title": summary.strip()[:90],
            "tags": clean_tags,
            "updated": today,
            "summary": summary.strip(),
        }
        # "pedido" when the user said "recuerda que…" in chat; "agente" when inferred.
        origin = current_origin()
        stamp_new_note(meta, origin=origin, author="memory", confidence=0.9 if origin != ORIGIN_AGENT else 0.6)
        target.write_text(_render_markdown(meta, "\n".join(body_parts)), encoding="utf-8")
        self.vault_service._git_commit_if_dirty(f"memory: atomic note {rel}", author="memory")
        return rel

    def _legacy_save_preference(
        self,
        scope: str,
        pref_key: str,
        rule_text: str,
        reason: str = "",
        kind: str = "preference",
        confidence: float = 0.9,
    ) -> dict[str, Any]:
        """Save or update a learned preference rule (reinforcing identical rules or superseding same key)."""
        noise_reason = is_noisy_memory(rule_text)
        if noise_reason:
            return {"status": "rejected_noise", "reason": noise_reason}

        clean_scope = scope.strip().lower()
        if clean_scope not in VALID_SCOPES:
            clean_scope = "global"

        saved = self.db.upsert_preference(
            scope=clean_scope,
            pref_key=pref_key,
            rule_text=rule_text,
            reason=reason,
            kind=kind,
            confidence=confidence,
        )
        commit_sha = self._legacy__sync_to_obsidian(commit=True)
        return {
            "status": "reinforced" if saved.get("reinforced") else "saved",
            "preference": saved,
            "obsidian_note": PREFERENCES_NOTE_PATH,
            "git_commit": commit_sha,
        }

    def _legacy_save_fact_memory(
        self,
        category: str,
        fact_key: str,
        summary: str,
        details: str = "",
        tags: list[str] | None = None,
        confidence: float = 0.9,
        sync_obsidian_note: bool = True,
    ) -> dict[str, Any]:
        """Store or bi-temporally update an atomic Zettelkasten personal fact (A-MEM + Mem0 + Zep)."""
        noise_reason = is_noisy_memory(summary)
        if noise_reason:
            return {"status": "rejected_noise", "reason": noise_reason}

        clean_cat = category.strip().lower()
        if clean_cat not in VALID_FACT_CATEGORIES:
            clean_cat = "contexto"

        clean_tags = [str(t).strip().lower() for t in (tags or []) if str(t).strip()]
        emb = self._compute_embedding(f"{clean_cat} {fact_key} {summary} {details}")

        obs_path = ""
        if sync_obsidian_note:
            obs_path = self._legacy__write_atomic_obsidian_memory(
                category=clean_cat,
                fact_key=fact_key,
                summary=summary,
                details=details,
                tags=clean_tags,
            )

        saved = self.db.upsert_semantic_memory(
            category=clean_cat,
            fact_key=fact_key,
            summary=summary,
            details=details,
            tags=clean_tags,
            confidence=confidence,
            obsidian_path=obs_path,
            embedding=emb,
        )
        commit_sha = self._legacy__sync_to_obsidian(commit=True)
        return {
            "status": "reinforced" if saved.get("reinforced") else "saved",
            "fact": {k: v for k, v in saved.items() if k != "embedding"},
            "obsidian_note": obs_path or PREFERENCES_NOTE_PATH,
            "git_commit": commit_sha,
        }

    def _legacy_invalidate_memory(self, memory_id_or_key: str, reason: str = "") -> dict[str, Any]:
        """Bi-temporally expire a personal fact (sets valid_until without erasing history)."""
        _ = reason
        count = self.db.invalidate_semantic_memory(memory_id_or_key)
        if count == 0:
            return {"status": "not_found", "key": memory_id_or_key}
        commit_sha = self._legacy__sync_to_obsidian(commit=True)
        return {"status": "invalidated", "count": count, "obsidian_note": PREFERENCES_NOTE_PATH, "git_commit": commit_sha}

    def _legacy_supersede_preference(self, pref_key_or_id: str) -> dict[str, Any]:
        """Deactivate an outdated learned preference by key or numeric ID."""
        count = self.db.supersede_preference(pref_key_or_id)
        if count == 0:
            return {"status": "not_found", "key": pref_key_or_id}
        commit_sha = self._legacy__sync_to_obsidian(commit=True)
        return {"status": "superseded", "count": count, "obsidian_note": PREFERENCES_NOTE_PATH, "git_commit": commit_sha}

    def _legacy_get_prompt_block(self, scope: str, query_text: str = "") -> str:
        """Build a compact Letta-style Core Block + relevant semantic facts for `scope`."""
        scopes = ["global"] if scope == "global" else ["global", scope]
        prefs = self.db.get_active_preferences(scopes=scopes)
        facts = (
            self.db.list_semantic_memories(status="active", limit=MAX_FACTS_SCANNED, include_embeddings=True)
            if query_text.strip()
            else []
        )

        sections: list[str] = []
        if prefs:
            lines = ["\nPREFERENCIAS APRENDIDAS DEL USUARIO (aplícalas siempre; las más recientes prevalecen):"]
            for p in prefs[-12:]:
                lines.append(f"- [{p['scope']}:{p['pref_key']}] {p['rule_text']}")
            sections.append("\n".join(lines))

        # Facts are contextual: only those relevant to the current question (above the threshold).
        # Without a question there is nothing to match against, so none are injected (they are still
        # reachable on demand through `search_memories`). Core preferences above are always on.
        ranked = self._relevant_facts(query_text, facts) if facts else []
        if ranked:
            fact_lines = ["\nCONTEXTO PERSONAL RECORDADO (Memoria activa vigente):"]
            for f in ranked:
                fact_lines.append(f"- [{f['category']}:{f['fact_key']}] {f['summary']}")
            sections.append("\n".join(fact_lines))

        return "\n".join(sections)

    def build_tools(self) -> list[ToolSpec]:
        """Expose Hybrid Memory Store tools (Ian's «memoria» package and the background learner)."""
        return [
            ToolSpec(
                name="recall_recent_days",
                description=(
                    "Memoria episódica: qué pasó en los últimos días (chats, agenda, salud, finanzas, proyectos), "
                    "a partir de los resúmenes nocturnos. Úsala para '¿qué hicimos la semana pasada?' o '¿cuándo hablamos de X?'."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "days": {"type": "integer", "description": "Cuántos días hacia atrás (1-60, por defecto 7)."},
                        "query": {"type": "string", "description": "Tema opcional para filtrar los días que lo mencionan."},
                    },
                },
                func=self.recall_recent_days,
            ),
            ToolSpec(
                name="list_active_preferences",
                description="Lista las reglas activas de los agentes y las pistas vigentes sobre Javi antes de guardar o modificar.",
                parameters={
                    "type": "object",
                    "properties": {
                        "scope": {
                            "type": "string",
                            "enum": list(VALID_SCOPES),
                            "description": "Ámbito opcional a filtrar (si quieres ver todos, omite este campo).",
                        }
                    },
                },
                func=self.list_active_preferences,
            ),
            ToolSpec(
                name="search_memories",
                description="Busca entre las reglas de los agentes y las pistas sobre Javi (memoria agéntica). Para buscar en todo (también sus notas), usa `recordar`.",
                parameters={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Tema o pregunta a buscar en la memoria."},
                        "top_k": {"type": "integer", "description": "Número máximo de recuerdos (por defecto 6)."},
                    },
                    "required": ["query"],
                },
                func=self.search_memories,
            ),
            ToolSpec(
                name="save_preference",
                description=(
                    "Guarda, refuerza o actualiza una preferencia/regla de comportamiento en SQLite Core Blocks y Obsidian. "
                    "Reutiliza `pref_key` para sustituir bi-temporalmente la versión anterior sin borrar historial."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "scope": {
                            "type": "string",
                            "enum": list(VALID_SCOPES),
                            "description": "Agente al que aplica la regla.",
                        },
                        "pref_key": {
                            "type": "string",
                            "description": "Identificador estable snake_case (ej: calendar_default_range, finance_investment_as_savings).",
                        },
                        "rule_text": {
                            "type": "string",
                            "description": "Instrucción concreta y accionable en español para ese agente.",
                        },
                        "reason": {
                            "type": "string",
                            "description": "Frase o contexto del usuario que originó este aprendizaje.",
                        },
                    },
                    "required": ["scope", "pref_key", "rule_text"],
                },
                func=self.save_preference,
            ),
            ToolSpec(
                name="supersede_preference",
                description="Caduca/desactiva una regla de comportamiento antigua cuando el usuario la contradice o pide olvidarla.",
                parameters={
                    "type": "object",
                    "properties": {
                        "pref_key_or_id": {"type": "string", "description": "Clave `pref_key` o ID numérico a desactivar."}
                    },
                    "required": ["pref_key_or_id"],
                },
                func=self.supersede_preference,
            ),
            ToolSpec(
                name="save_fact_memory",
                description=(
                    "Guarda una PISTA: algo que deduces sobre Javi (dónde vive, trabajo, gustos, rutinas) sin que él "
                    "te haya pedido guardarlo. Va a la memoria agéntica (`_ian/Pistas/<clave>.md`), nunca a sus notas, "
                    "y cuenta como indicio sin confirmar. Lo que Javi pide recordar va a `guardar(tipo='personal')`."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "category": {
                            "type": "string",
                            "enum": list(VALID_FACT_CATEGORIES),
                            "description": "Categoría del hecho (perfil, rutina, objetivo, salud, gusto, contexto).",
                        },
                        "fact_key": {
                            "type": "string",
                            "description": "Identificador snake_case único y estable (ej: ciudad_residencia, rutina_hyrox).",
                        },
                        "summary": {
                            "type": "string",
                            "description": "Afirmación clara y autocontenida del hecho en español.",
                        },
                        "details": {"type": "string", "description": "Matices o contexto adicional opcional."},
                        "tags": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Etiquetas en minúsculas para enlazar en el grafo de Obsidian.",
                        },
                        "evidence": {
                            "type": "string",
                            "description": "De dónde sale la pista, breve (ej: «chat: dijo que sale a correr por el Lee»).",
                        },
                    },
                    "required": ["category", "fact_key", "summary"],
                },
                func=self.save_fact_memory,
            ),
            ToolSpec(
                name="invalidate_memory",
                description="Caduca una pista que ya no es cierta (su nota queda como `estado: caducada`, con historial).",
                parameters={
                    "type": "object",
                    "properties": {
                        "memory_id_or_key": {"type": "string", "description": "ID numérico o `fact_key` a caducar."},
                        "reason": {"type": "string", "description": "Motivo del cambio temporal."},
                    },
                    "required": ["memory_id_or_key"],
                },
                func=self.invalidate_memory,
            ),
        ]
