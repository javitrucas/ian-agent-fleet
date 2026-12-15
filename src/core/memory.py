"""State-of-the-art Hybrid Memory Store (Letta Core Blocks + Mem0 ADD/UPDATE + Zep Bi-Temporal + A-MEM Zettelkasten)."""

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
from src.core.vault_provenance import AGENT_ZONE, ORIGIN_AGENT, current_origin, stamp_new_note
from src.tools.obsidian import ObsidianVaultService, _parse_frontmatter, _render_markdown, _slugify

logger = logging.getLogger(__name__)

# Agent-generated memory lives in the agent zone, never among the user's own notes.
PREFERENCES_NOTE_PATH = f"{AGENT_ZONE}/Sistema/Preferencias_Agentes.md"
MEMORY_NOTES_DIR = f"{AGENT_ZONE}/Memoria"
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
    ) -> None:
        self.db = db
        self.vault_service = vault_service
        self.embed_fn = embed_fn
        self._mem_cache: OrderedDict[str, list[float]] = OrderedDict()
        self._mem_cache_lock = threading.Lock()
        self.db.ensure_schema(_EMBEDDING_CACHE_DDL)
        self._ensure_preferences_note()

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
            self._sync_to_obsidian(commit=False)

    def _sync_to_obsidian(self, *, commit: bool = True) -> str | None:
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

    def _write_atomic_obsidian_memory(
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
        rel = f"{MEMORY_NOTES_DIR}/{slug}.md"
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

    def save_preference(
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
        commit_sha = self._sync_to_obsidian(commit=True)
        return {
            "status": "reinforced" if saved.get("reinforced") else "saved",
            "preference": saved,
            "obsidian_note": PREFERENCES_NOTE_PATH,
            "git_commit": commit_sha,
        }

    def save_fact_memory(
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
            obs_path = self._write_atomic_obsidian_memory(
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
        commit_sha = self._sync_to_obsidian(commit=True)
        return {
            "status": "reinforced" if saved.get("reinforced") else "saved",
            "fact": {k: v for k, v in saved.items() if k != "embedding"},
            "obsidian_note": obs_path or PREFERENCES_NOTE_PATH,
            "git_commit": commit_sha,
        }

    def invalidate_memory(self, memory_id_or_key: str, reason: str = "") -> dict[str, Any]:
        """Bi-temporally expire a personal fact (sets valid_until without erasing history)."""
        _ = reason
        count = self.db.invalidate_semantic_memory(memory_id_or_key)
        if count == 0:
            return {"status": "not_found", "key": memory_id_or_key}
        commit_sha = self._sync_to_obsidian(commit=True)
        return {"status": "invalidated", "count": count, "obsidian_note": PREFERENCES_NOTE_PATH, "git_commit": commit_sha}

    def search_memories(self, query: str, top_k: int = 6) -> dict[str, Any]:
        """Hybrid semantic + keyword retrieval over active preferences and Zettelkasten facts."""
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
        """Deactivate an outdated learned preference by key or numeric ID."""
        count = self.db.supersede_preference(pref_key_or_id)
        if count == 0:
            return {"status": "not_found", "key": pref_key_or_id}
        commit_sha = self._sync_to_obsidian(commit=True)
        return {"status": "superseded", "count": count, "obsidian_note": PREFERENCES_NOTE_PATH, "git_commit": commit_sha}

    def get_prompt_block(self, scope: str, query_text: str = "") -> str:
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
        if pairs:
            self._sync_to_obsidian(commit=True)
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
                description="Lista las preferencias activas y hechos personales vigentes antes de guardar o modificar.",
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
                description="Busca por similitud semántica y palabras clave entre todas las preferencias y hechos personales recordados.",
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
                    "Guarda un hecho personal, hábito, rutina u objetivo duradero como recuerdo atómico Zettelkasten "
                    "con vigencia temporal y nota propia en Obsidian (`_ian/Memoria/<clave>.md`)."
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
                    },
                    "required": ["category", "fact_key", "summary"],
                },
                func=self.save_fact_memory,
            ),
            ToolSpec(
                name="invalidate_memory",
                description="Marca un hecho personal como caducado (`valid_until = ahora`) cuando ya no sea cierto, preservando el historial.",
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
