"""Obsidian Vault tools with automatic structure initialization and Git backup commits."""

from __future__ import annotations

import hashlib
import logging
import re
import shutil
import subprocess
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable

import yaml

from src.core.confirmations import mark_note_read, note_read_this_turn
from src.core.embeddings import cosine_similarity, local_semantic_vector
from src.core.interfaces import ToolSpec
from src.core.media_staging import MediaStagingService
from src.core.vault_provenance import (
    AGENT_ZONE,
    ORIGIN_AGENT,
    ORIGIN_PERSONAL,
    ORIGIN_REQUESTED,
    append_list_items,
    append_to_managed_block,
    extract_managed_blocks,
    author_display,
    current_author,
    current_origin,
    is_agent_zone,
    note_origin,
    read_managed_block,
    stamp_edit,
    stamp_new_note,
    strip_managed_blocks,
    write_managed_block,
)

logger = logging.getLogger(__name__)

VAULT_FOLDERS = (
    "00_Inbox",
    "01_Proyectos",
    "02_Areas",
    "03_Diario",
    "_templates",
)

AREA_SEED_FILES = (
    "Finanzas.md",
    "Salud.md",
    "Hogar.md",
    "Aprendizaje.md",
)

BASE_TEMPLATE_REL = Path("_templates") / "nota_base.md"
BASE_TEMPLATE_CONTENT = """---
title: "{{title}}"
created: "{{date}}"
updated: "{{date}}"
tags: []
area: "Personal"
status: "activo"
summary: "{{summary}}"
---

# {{title}}

{{content}}
"""

# Embedding signature: bump when the model/dimension/input recipe changes so cached
# vectors are recomputed instead of being compared across incompatible spaces.
EMBED_SIGNATURE = "gemini-embedding-001:768:v2"
LOCAL_VECTOR_DIM = 96
# Cosine thresholds per vector family. Measured on a real vault with gemini-embedding-001
# (768-d, SEMANTIC_SIMILARITY): similarities are compressed — the median pair sits ~0.77 and
# genuinely related notes ~0.83–0.89 — so 0.82 is the floor; the hashing fallback is sparser.
AUTO_LINK_MIN_SIMILARITY = {"model": 0.82, "local": 0.6}
# Near-empty notes (templates, stubs) all look alike to an embedding model: never auto-link them.
AUTO_LINK_MIN_WORDS = 15
# Obsidian's own trash folder ("Mover a la papelera de Obsidian"): hidden, so the agents'
# listings/search ignore it, and the user can still recover the note from Obsidian or Git.
VAULT_TRASH_DIR = ".trash"
AUTO_LINK_EXCLUDED_FOLDERS = ("Papelera", "Trash", "Archivo", "_templates", "_assets")
# A candidate must also stand out from the note's typical similarity (mean + k·std), which
# filters "everything looks a bit alike" vaults where a fixed threshold alone links hubs.
AUTO_LINK_OUTLIER_K = 1.5
AUTO_LINK_MAX_PER_NOTE = 4
# Ian never writes inside Javi's notes on his own: suggested relations and automatic annotations
# live in the agentic zone and point at his notes with wikilinks (so Obsidian's graph shows them).
AGENT_RELATIONS_NOTE = f"{AGENT_ZONE}/Sistema/Relaciones sugeridas.md"
AGENT_ANNOTATIONS_DIR = f"{AGENT_ZONE}/Anotaciones"

WIKILINK_RE = re.compile(r"\[\[([^\]|#]+)(?:[|#][^\]]*)?\]\]")
INLINE_TAG_RE = re.compile(r"(?:^|\s)#([A-Za-z_áéíóúñÁÉÍÓÚÑ][A-Za-z0-9_áéíóúñÁÉÍÓÚÑ-]*)")

_STOPWORDS = {
    "el", "la", "los", "las", "un", "una", "unos", "unas", "de", "del", "al",
    "en", "con", "por", "para", "sobre", "sobre", "nota", "notas", "proyecto",
    "area", "área", "crea", "crear", "nueva", "nuevo", "añade", "añadir", "que",
    "como", "mis", "mi", "tu", "sus", "sobre", "hoy", "the", "and", "for",
}


# Words that say nothing about *why* two notes are related.
_EXPLAIN_STOPWORDS = {
    "antes", "después", "despues", "nunca", "siempre", "mejor", "cada", "desde", "hasta", "entre", "porque",
    "también", "tambien", "todos", "todas", "tiene", "tengo", "hacer", "puede", "primero", "semana", "semanas",
    "mañana", "manana", "noche", "pendiente", "pendientes", "cosas", "parte", "veces", "mucho", "poco", "menos",
    "ahora", "luego", "bien", "tres", "dos", "días", "dias", "minutos", "horas", "medio", "nota", "notas",
}


def _slugify(title: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|]+', "", title).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned[:90] or "Nota_sin_titulo"


def _parse_frontmatter(raw: str) -> tuple[dict[str, Any], str]:
    """Extract YAML frontmatter dict and Markdown body."""
    if raw.startswith("---\n") or raw.startswith("---\r\n"):
        lines = raw.splitlines(keepends=True)
        for idx in range(1, len(lines)):
            if lines[idx].strip() == "---":
                yaml_block = "".join(lines[1:idx])
                body = "".join(lines[idx + 1 :]).lstrip("\r\n")
                try:
                    data = yaml.safe_load(yaml_block) or {}
                    if not isinstance(data, dict):
                        data = {}
                except yaml.YAMLError:
                    data = {}
                return data, body
    return {}, raw


def _render_markdown(meta: dict[str, Any], body: str) -> str:
    if not meta:
        # Notes the user wrote without frontmatter stay without frontmatter.
        return f"{body.rstrip()}\n"
    dumped = yaml.safe_dump(meta, allow_unicode=True, sort_keys=False).strip()
    return f"---\n{dumped}\n---\n\n{body.rstrip()}\n"


def _title_key(text: str) -> str:
    """Normalized title used for exact entity matching (case/accents/separators-insensitive)."""
    import unicodedata

    cleaned = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode("ascii")
    cleaned = re.sub(r"[_\-.]+", " ", cleaned.lower())
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", "", cleaned)).strip()


def _excerpt(body: str, limit: int = 160) -> str:
    """First readable words of a note (no headings, marks, callouts or managed blocks)."""
    text = strip_managed_blocks(body)
    text = re.sub(r"%%.*?%%", " ", text, flags=re.DOTALL)
    lines = []
    for line in text.splitlines():
        t = line.strip()
        if not t or t.startswith("#") or re.match(r"^>\s*\[!", t) or t.startswith("|") or t.startswith("```"):
            continue
        t = re.sub(r"^[>\-*+]\s*(\[[ xX]\]\s*)?|^\d+[.)]\s*", "", t)
        t = re.sub(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]", lambda m: m.group(2) or m.group(1), t)
        t = re.sub(r"[*_`~]+", "", t)
        if t:
            lines.append(t)
        if sum(len(x) for x in lines) > limit:
            break
    out = " ".join(lines)
    return out[:limit].rstrip() + ("…" if len(out) > limit else "")


def _text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _note_tags(meta: dict[str, Any], body: str) -> list[str]:
    fm_tags = [str(t).strip().lower() for t in (meta.get("tags") or []) if str(t).strip()]
    clean_body = re.sub(r"```.*?```", " ", strip_managed_blocks(body), flags=re.DOTALL)
    body_tags = [m.group(1).strip().lower() for m in INLINE_TAG_RE.finditer(clean_body)]
    return sorted(set(fm_tags) | set(body_tags))


def _split_links(body: str) -> tuple[list[str], list[str]]:
    """Return (human wikilinks, agent wikilinks) — agent links live in the `ian:enlaces` block."""
    agent_lines = read_managed_block(body, "enlaces")
    agent = [m.group(1).strip() for ln in agent_lines for m in WIKILINK_RE.finditer(ln)]
    human_body = strip_managed_blocks(body)
    human = [m.group(1).strip() for m in WIKILINK_RE.finditer(human_body)]
    return human, agent


def _tokenize(text: str) -> list[str]:
    tokens = re.findall(r"[a-zA-ZáéíóúüñÁÉÍÓÚÜÑ0-9_-]{3,}", text.lower())
    return [t for t in tokens if t not in _STOPWORDS]


_CANONICAL_FOLDER_ALIASES: dict[str, str] = {
    "inbox": "00_Inbox",
    "00_inbox": "00_Inbox",
    "bandeja": "00_Inbox",
    "captura": "00_Inbox",
    "proyectos": "01_Proyectos",
    "proyecto": "01_Proyectos",
    "01_proyectos": "01_Proyectos",
    "projects": "01_Proyectos",
    "areas": "02_Areas",
    "area": "02_Areas",
    "áreas": "02_Areas",
    "área": "02_Areas",
    "02_areas": "02_Areas",
    "diario": "03_Diario",
    "03_diario": "03_Diario",
    "daily": "03_Diario",
    "journal": "03_Diario",
    "receta": "Recetas",
    "recetas": "Recetas",
    "cocina": "Recetas",
    "gimnasio": "Gimnasio",
    "gym": "Gimnasio",
    "entreno": "Gimnasio",
    "entrenos": "Gimnasio",
    "fitness": "Gimnasio",
    "idea": "Ideas",
    "ideas": "Ideas",
    "recordatorio": "Recordatorios",
    "recordatorios": "Recordatorios",
    "lectura": "Lecturas",
    "lecturas": "Lecturas",
    "libros": "Lecturas",
    "memoria": "Memoria",
}


def _normalize_tags(tags: list[str] | None) -> list[str]:
    """Normalize Obsidian tags into lowercase kebab-style tokens without leading #."""
    cleaned: list[str] = []
    for raw in tags or []:
        tok = str(raw).strip().lstrip("#").lower()
        tok = re.sub(r"\s+", "-", tok)
        tok = re.sub(r"[^a-z0-9_áéíóúüñ-]+", "", tok).strip("-")
        if tok and tok not in cleaned:
            cleaned.append(tok)
    return cleaned


def _sanitize_folder_path(folder: str) -> str:
    """Normalize dynamic vault folder paths while blocking traversal or hidden dirs."""
    raw = folder.strip().replace("\\", "/").strip("/")
    if not raw:
        return ""
    parts: list[str] = []
    for idx, segment in enumerate(raw.split("/")):
        cleaned = re.sub(r'[<>:"|?*]+', "", segment).strip()
        if not cleaned or cleaned in {".", ".."} or cleaned.startswith("."):
            raise ValueError(f"Nombre de carpeta no válido: {folder}")
        if cleaned == "_templates":
            raise ValueError("La carpeta _templates está reservada para plantillas.")
        if idx == 0:
            alias = _CANONICAL_FOLDER_ALIASES.get(cleaned.lower())
            if alias:
                cleaned = alias
        parts.append(cleaned)
    return "/".join(parts)


class ObsidianVaultService:
    """Manages `/app/vault_demo` initialization, Git snapshots, and CRUD tools."""

    def __init__(
        self,
        vault_path: Path,
        git_user_name: str = "Agente Obsidian",
        git_user_email: str = "agente@local.demo",
        db: Any | None = None,
        embed_fn: Callable[[str], list[float]] | None = None,
        media_staging: MediaStagingService | None = None,
        agent_git_name: str = "Ian (agente)",
        agent_git_email: str = "ian-agente@local",
        auto_link_min_similarity: float | None = None,
    ) -> None:
        self.vault_path = Path(vault_path).resolve()
        self.git_user_name = git_user_name
        self.git_user_email = git_user_email
        self.agent_git_name = agent_git_name
        self.agent_git_email = agent_git_email
        self.auto_link_min_similarity = auto_link_min_similarity
        self.db = db
        self.embed_fn = embed_fn
        self.media_staging = media_staging

    def _run_git(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *args],
            cwd=str(self.vault_path),
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=check,
        )

    def _ensure_git_identity(self) -> None:
        self._run_git("config", "user.name", self.git_user_name, check=False)
        self._run_git("config", "user.email", self.git_user_email, check=False)

    def initialize_vault(self) -> dict[str, Any]:
        """Create default PARA-like Obsidian folders, base template, and initialize Git if empty."""
        self.vault_path.mkdir(parents=True, exist_ok=True)
        was_empty = not any(self.vault_path.iterdir())

        for folder in VAULT_FOLDERS:
            folder_path = self.vault_path / folder
            folder_path.mkdir(parents=True, exist_ok=True)
            if folder != "_templates" and not any(folder_path.iterdir()):
                (folder_path / ".gitkeep").write_text("", encoding="utf-8")

        template_path = self.vault_path / BASE_TEMPLATE_REL
        if not template_path.exists():
            template_path.write_text(BASE_TEMPLATE_CONTENT, encoding="utf-8")

        if was_empty:
            today = date.today().isoformat()
            areas_dir = self.vault_path / "02_Areas"
            for area_file in AREA_SEED_FILES:
                area_name = area_file.replace(".md", "")
                area_path = areas_dir / area_file
                if not area_path.exists():
                    meta = {
                        "tags": ["area", area_name.lower()],
                        "updated": today,
                        "summary": f"Nota continua del área {area_name}.",
                    }
                    area_path.write_text(
                        _render_markdown(meta, f"# {area_name}\n\nNotas y seguimiento continuo sobre {area_name}."),
                        encoding="utf-8",
                    )

        git_dir = self.vault_path / ".git"
        git_initialized = False
        if not git_dir.exists():
            self._run_git("init", "-b", "main", check=False)
            if not git_dir.exists():
                self._run_git("init", check=True)
            git_initialized = True

        self._ensure_git_identity()

        has_commits = self._run_git("rev-parse", "--verify", "HEAD", check=False).returncode == 0
        if not has_commits:
            self._run_git("add", "-A", check=True)
            status = self._run_git("status", "--porcelain", check=True)
            if status.stdout.strip():
                self._run_git("commit", "-m", "chore: initialize obsidian demo vault", check=True)

        return {"vault_path": str(self.vault_path), "was_empty": was_empty, "git_initialized": git_initialized}

    def _git_commit_if_dirty(self, message: str, *, origin: str | None = None, author: str | None = None) -> str | None:
        """Commit pending vault changes with provenance.

        * ``agente``: authored by the bot identity (``Ian (agente)``) so `git log --author`
          separates autonomous changes from the user's history.
        * ``pedido``: committer identity, plus trailers naming the agent that wrote it.
        * ``personal``: plain snapshot of the user's own manual edits.
        Every commit carries an ``Origen:`` trailer (``git log --format=%(trailers)``).
        """
        self._ensure_git_identity()
        self._run_git("add", ".", check=True)
        status = self._run_git("status", "--porcelain", check=True)
        if not status.stdout.strip():
            return None
        origin = origin or current_origin()
        author = author or current_author()
        trailers = [f"Origen: {origin}"]
        if origin != ORIGIN_PERSONAL:
            trailers.append(f"Agente: {author_display(author)}")
        args = ["commit", "-m", message, "-m", "\n".join(trailers)]
        if origin == ORIGIN_AGENT:
            args.extend(["--author", f"{self.agent_git_name} <{self.agent_git_email}>"])
        self._run_git(*args, check=True)
        rev = self._run_git("rev-parse", "--short", "HEAD", check=False)
        return rev.stdout.strip() or "committed"

    def _git_backup_before_write(self, action_label: str) -> str | None:
        """Snapshot any manual (user) edits before an agent writes, attributed to the user."""
        return self._git_commit_if_dirty(
            f"backup: cambios manuales antes de {action_label}", origin=ORIGIN_PERSONAL
        )

    def _skills_write_block(self, target: Path) -> dict[str, Any] | None:
        """Skills are instructions Ian loads: only Javi edits `_ian/Skills/` (a note tool must never write there)."""
        try:
            rel = target.relative_to(self.vault_path).parts
        except ValueError:
            return None
        if len(rel) >= 2 and rel[0] == "_ian" and rel[1].lower() == "skills":
            return {
                "status": "error",
                "message": "`_ian/Skills/` solo lo edita Javi a mano: las skills son instrucciones para Ian.",
            }
        return None

    def _resolve_safe_path(self, relative_path: str) -> Path:
        clean_rel = relative_path.strip().lstrip("/\\")
        target = (self.vault_path / clean_rel).resolve()
        if target != self.vault_path and self.vault_path not in target.parents:
            raise ValueError(f"Ruta fuera del vault no permitida: {relative_path}")
        return target

    def _iter_markdown_files(self, folders: list[str] | None = None) -> list[Path]:
        if folders:
            roots = [self._resolve_safe_path(f) for f in folders]
        else:
            roots = [self.vault_path]

        files: list[Path] = []
        for root in roots:
            if not root.exists():
                continue
            for md in root.rglob("*.md"):
                rel_parts = md.relative_to(self.vault_path).parts
                if any(part.startswith(".") for part in rel_parts):
                    continue
                files.append(md)
        return sorted(set(files))

    def list_folders(self) -> list[str]:
        """List non-hidden top-level and nested folders inside the vault."""
        discovered: set[str] = set()
        if self.vault_path.exists():
            for child in self.vault_path.iterdir():
                if child.is_dir() and not child.name.startswith(".") and child.name != "_templates":
                    discovered.add(child.name)
            for md in self._iter_markdown_files():
                rel = md.relative_to(self.vault_path).as_posix()
                if rel.startswith("_templates/"):
                    continue
                if "/" in rel:
                    parent = rel.rsplit("/", 1)[0]
                    discovered.add(parent)
        return sorted(discovered)

    def list_notes(self, folder: str = "") -> dict[str, Any]:
        """List markdown notes in the vault or inside a specific folder."""
        folders = [folder] if folder.strip() else None
        notes = []
        for path in self._iter_markdown_files(folders):
            rel = path.relative_to(self.vault_path).as_posix()
            if rel.startswith("_templates/"):
                continue
            meta, body = _parse_frontmatter(path.read_text(encoding="utf-8", errors="replace"))
            notes.append(
                {
                    "path": rel,
                    "title": str(meta.get("title") or path.stem.replace("_", " ")),
                    "tags": meta.get("tags", []),
                    "updated": str(meta.get("updated", "")),
                    "summary": str(meta.get("summary", "")),
                    "origin": note_origin(meta, rel),
                    "author": str(meta.get("autor") or ""),
                    "mtime": path.stat().st_mtime,
                    "excerpt": _excerpt(body),
                    "aliases": [str(a) for a in (meta.get("aliases") or []) if str(a).strip()],
                }
            )
        return {
            "folder": folder or "(todo el vault)",
            "available_folders": self.list_folders(),
            "count": len(notes),
            "notes": notes,
        }

    def list_tags(self) -> dict[str, Any]:
        """Aggregate YAML and inline #tags across all notes in the vault."""
        tag_map: dict[str, list[str]] = {}
        for path in self._iter_markdown_files():
            rel = path.relative_to(self.vault_path).as_posix()
            if rel.startswith("_templates/"):
                continue
            meta, body = _parse_frontmatter(path.read_text(encoding="utf-8", errors="replace"))
            for tag in _note_tags(meta, body):
                tag_map.setdefault(tag, []).append(rel)

        sorted_tags = [
            {"tag": tag, "count": len(paths), "notes": paths}
            for tag, paths in sorted(tag_map.items(), key=lambda kv: (-len(kv[1]), kv[0]))
        ]
        return {"total_tags": len(sorted_tags), "tags": sorted_tags}

    def _resolve_link_target(
        self, key: str, source_rel: str, index: dict[str, list[str]]
    ) -> str | None:
        """Resolve a wikilink like Obsidian: exact path, else same-folder stem, else shortest path."""
        k = key.strip().lower().removesuffix(".md")
        candidates = index.get(k) or index.get(_title_key(k)) or []
        if not candidates:
            return None
        if len(candidates) == 1:
            return candidates[0]
        src_folder = source_rel.rsplit("/", 1)[0] if "/" in source_rel else ""
        same = [c for c in candidates if (c.rsplit("/", 1)[0] if "/" in c else "") == src_folder]
        return (same or sorted(candidates, key=lambda c: (c.count("/"), c)))[0]

    def _scan_vault(self, folders: list[str] | None = None) -> list[dict[str, Any]]:
        notes: list[dict[str, Any]] = []
        agent_map = self._agent_link_map()
        for path in self._iter_markdown_files(folders):
            rel = path.relative_to(self.vault_path).as_posix()
            if rel.startswith("_templates/"):
                continue
            raw_text = path.read_text(encoding="utf-8", errors="replace")
            meta, body = _parse_frontmatter(raw_text)
            human, agent = _split_links(body)
            extra = [stem for stem in agent_map.get(rel, []) if stem not in agent]
            notes.append({"path": path, "rel": rel, "meta": meta, "body": body, "human": human, "agent": agent + extra})
        return notes

    def _agent_link_map(self) -> dict[str, list[str]]:
        """Active automatic relations (``note_links``), by note path → linked stems."""
        if self.db is None or not hasattr(self.db, "list_note_links"):
            return {}
        out: dict[str, list[str]] = {}
        try:
            rows = self.db.list_note_links(status="active")
        except Exception:  # noqa: BLE001
            return {}
        for row in rows:
            src, dst = str(row["source"]), str(row["target"])
            out.setdefault(src, []).append(Path(dst).stem)
            out.setdefault(dst, []).append(Path(src).stem)
        return out

    @staticmethod
    def _build_link_index(rels: list[str]) -> dict[str, list[str]]:
        index: dict[str, list[str]] = {}
        for rel in rels:
            stem = Path(rel).stem
            for key in {stem.strip().lower(), _title_key(stem), rel.lower().removesuffix(".md")}:
                index.setdefault(key, [])
                if rel not in index[key]:
                    index[key].append(rel)
        return index

    def get_notes_graph(self, folder: str = "", include_agent_zone: bool = True) -> dict[str, Any]:
        """Build the vault graph from explicit links only (no tag-pair hairball).

        Edge kinds: ``wikilink`` (written by a person or on request, solid) and ``agente``
        (automatic relations from ``note_links``, dashed and reviewable; never written in the note).
        """
        scanned = self._scan_vault([folder] if folder.strip() else None)
        if not include_agent_zone:
            scanned = [n for n in scanned if not is_agent_zone(n["rel"])]
        # Resolve against the whole vault so links into other folders still count.
        all_rels = [n["rel"] for n in scanned] if not folder.strip() else [
            p.relative_to(self.vault_path).as_posix() for p in self._iter_markdown_files()
        ]
        index = self._build_link_index(all_rels)
        present = {n["rel"] for n in scanned}

        raw_nodes: list[dict[str, Any]] = []
        tag_counts: dict[str, int] = {}
        for n in scanned:
            meta, rel = n["meta"], n["rel"]
            tags = _note_tags(meta, n["body"])
            for t in tags:
                tag_counts[t] = tag_counts.get(t, 0) + 1
            parts = rel.split("/")
            top_folder = parts[0] if len(parts) > 1 else "(raíz)"
            if top_folder == AGENT_ZONE and len(parts) > 2:
                top_folder = f"{AGENT_ZONE}/{parts[1]}"
            raw_nodes.append(
                {
                    "id": rel,
                    "title": str(meta.get("title") or n["path"].stem.replace("_", " ")),
                    "folder": top_folder,
                    "tags": tags,
                    "updated": str(meta.get("updated", "")),
                    "summary": str(meta.get("summary", "")),
                    "origin": note_origin(meta, rel),
                    "author": str(meta.get("autor") or ""),
                    "degree": 0,
                }
            )

        edges: list[dict[str, Any]] = []
        seen: dict[tuple[str, str], dict[str, Any]] = {}
        degree_map: dict[str, int] = {n["id"]: 0 for n in raw_nodes}
        reasons: dict[tuple[str, str], dict[str, Any]] = {}
        if self.db is not None and hasattr(self.db, "list_note_links"):
            try:
                for row in self.db.list_note_links(status="active"):
                    reasons[(row["source"], row["target"])] = row
            except Exception:
                reasons = {}

        for n in scanned:
            src = n["rel"]
            # Links written inside an autonomous note (MOCs, nightly summaries) are agent edges too.
            body_kind = "agente" if note_origin(n["meta"], src) == ORIGIN_AGENT else "wikilink"
            for kind, keys in ((body_kind, n["human"]), ("agente", n["agent"])):
                for key in keys:
                    dst = self._resolve_link_target(key, src, index)
                    if not dst or dst == src or dst not in present:
                        continue
                    pair = (min(src, dst), max(src, dst))
                    existing = seen.get(pair)
                    if existing is not None:
                        # A human link always wins over an agent suggestion for the same pair.
                        if kind == "wikilink" and existing["kind"] == "agente":
                            existing["kind"] = "wikilink"
                            existing["weight"] = 2
                        continue
                    edge = {"source": pair[0], "target": pair[1], "kind": kind, "weight": 2 if kind == "wikilink" else 1}
                    if kind == "agente" and pair in reasons:
                        edge["reason"] = reasons[pair].get("reason", "")
                        edge["score"] = round(float(reasons[pair].get("score") or 0), 3)
                    seen[pair] = edge
                    edges.append(edge)
                    degree_map[pair[0]] += 1
                    degree_map[pair[1]] += 1

        for node in raw_nodes:
            node["degree"] = degree_map.get(node["id"], 0)

        sorted_tags = [
            {"tag": t, "count": c}
            for t, c in sorted(tag_counts.items(), key=lambda kv: (-kv[1], kv[0]))
        ]
        return {
            "folder": folder or "(todo el vault)",
            "nodes": raw_nodes,
            "edges": edges,
            "tags": sorted_tags,
        }

    def search_notes(self, query: str, folders: list[str] | None = None) -> dict[str, Any]:
        """Search notes by title, YAML tags, summary, and body content."""
        tokens = _tokenize(query)
        raw_lower = query.strip().lower()
        matches: list[dict[str, Any]] = []

        for path in self._iter_markdown_files(folders):
            rel = path.relative_to(self.vault_path).as_posix()
            if rel.startswith("_templates/"):
                continue
            raw_text = path.read_text(encoding="utf-8", errors="replace")
            meta, body = _parse_frontmatter(raw_text)
            title = path.stem.lower()
            tags_list = [str(t).lower() for t in (meta.get("tags") or [])]
            summary = str(meta.get("summary", "")).lower()
            body_lower = body.lower()

            score = 0
            if raw_lower and (raw_lower in title or raw_lower in summary or raw_lower in body_lower):
                score += 5
            for tok in tokens:
                if tok in title:
                    score += 4
                if any(tok in tag for tag in tags_list):
                    score += 3
                if tok in summary:
                    score += 2
                if tok in body_lower:
                    score += 1

            if score > 0:
                snippet = body.strip().replace("\n", " ")[:240]
                matches.append(
                    {
                        "path": rel,
                        "title": path.stem,
                        "origin": note_origin(meta, rel),
                        "tags": meta.get("tags", []),
                        "updated": str(meta.get("updated", "")),
                        "summary": str(meta.get("summary", "")),
                        "score": score,
                        "snippet": snippet,
                    }
                )

        matches.sort(key=lambda m: m["score"], reverse=True)
        return {"query": query, "count": len(matches), "matches": matches[:15]}

    def read_note(self, relative_path: str) -> dict[str, Any]:
        """Read full content and metadata of a markdown note."""
        path = self._resolve_safe_path(relative_path)
        if not path.exists() or not path.is_file():
            return {"status": "not_found", "path": relative_path}
        raw = path.read_text(encoding="utf-8", errors="replace")
        meta, body = _parse_frontmatter(raw)
        rel = path.relative_to(self.vault_path).as_posix()
        mark_note_read(rel)
        return {
            "status": "ok",
            "path": rel,
            "origin": note_origin(meta, rel),
            "author": str(meta.get("autor") or ""),
            "frontmatter": meta,
            "content": body,
            # The exact file, for the web editor (it edits text, never re-serialises Markdown).
            "raw": raw,
            "hash": _text_hash(raw),
            "mtime": path.stat().st_mtime,
        }

    # ------------------------------------------------------------------
    # Direct edits from the web editor (the user's own hand)
    # ------------------------------------------------------------------

    def _editable_note_path(self, relative_path: str) -> Path:
        rel = relative_path.strip().lstrip("/\\")
        if not rel.lower().endswith(".md"):
            raise ValueError("Solo se pueden editar notas Markdown (.md).")
        target = self._resolve_safe_path(rel)
        parts = target.relative_to(self.vault_path).parts
        if any(p.startswith(".") for p in parts) or parts[0] == "_templates":
            raise ValueError("Esa ruta no es una nota editable.")
        return target

    def save_note_text(self, relative_path: str, text: str, *, base_hash: str = "") -> dict[str, Any]:
        """Write the note exactly as given (the editor sends the whole file).

        ``base_hash`` is the hash the editor loaded; if the file changed underneath (an edit in
        Obsidian synced meanwhile), nothing is written and the current version is returned.
        """
        target = self._editable_note_path(relative_path)
        rel = target.relative_to(self.vault_path).as_posix()
        if not target.exists():
            return {"status": "not_found", "path": rel}
        current = target.read_text(encoding="utf-8", errors="replace")
        if base_hash and _text_hash(current) != base_hash:
            return {"status": "conflict", "path": rel, "raw": current, "hash": _text_hash(current)}
        if current == text:
            return {"status": "noop", "path": rel, "hash": _text_hash(current)}
        pre_commit = self._git_backup_before_write(f"editar {rel}")
        target.write_text(text, encoding="utf-8")
        commit = self._git_commit_if_dirty(f"{current_author()}: editar {rel}")
        self._refresh_note_embedding(rel)
        return {"status": "saved", "path": rel, "hash": _text_hash(text), "pre_edit_backup_commit": pre_commit, "commit": commit}

    def create_blank_note(self, folder: str, title: str) -> dict[str, Any]:
        """New empty note from the web: minimal frontmatter, the way Obsidian users keep them."""
        clean_title = re.sub(r"\s+", " ", re.sub(r'[\\/:*?"<>|#^\[\]]+', " ", title or "")).strip() or "Sin título"
        clean_folder = (folder or "00_Inbox").strip().strip("/") or "00_Inbox"
        target = self._editable_note_path(f"{clean_folder}/{clean_title}.md")
        n = 2
        while target.exists():
            target = self._editable_note_path(f"{clean_folder}/{clean_title} {n}.md")
            n += 1
        origin = ORIGIN_AGENT if is_agent_zone(clean_folder) else ORIGIN_PERSONAL
        text = f"---\norigen: {origin}\ncreated: '{date.today().isoformat()}'\n---\n\n# {target.stem}\n\n"
        pre_commit = self._git_backup_before_write(f"crear {target.name}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        rel = target.relative_to(self.vault_path).as_posix()
        commit = self._git_commit_if_dirty(f"{current_author()}: crear {rel}")
        return {"status": "created", "path": rel, "raw": text, "hash": _text_hash(text), "pre_edit_backup_commit": pre_commit, "commit": commit}

    def _find_entity(self, title: str, folder: str = "", *, include_agent_zone: bool = False) -> list[str]:
        """Exact entity match: same normalized title or alias anywhere in the vault.

        Same-folder hits come first. This is the deterministic half of the
        ADD/UPDATE/NOOP decision; fuzzy/semantic hits are only *suggested* to the LLM.
        """
        key = _title_key(title)
        if not key:
            return []
        hits: list[str] = []
        for path in self._iter_markdown_files():
            rel = path.relative_to(self.vault_path).as_posix()
            if rel.startswith("_templates/") or (is_agent_zone(rel) and not include_agent_zone):
                continue
            if _title_key(path.stem) == key:
                hits.append(rel)
                continue
            head = path.read_text(encoding="utf-8", errors="replace")[:1500]
            if "aliases" not in head and "title" not in head:
                continue
            meta, _ = _parse_frontmatter(head if head.count("---") >= 2 else "")
            names = [meta.get("title") or ""] + list(meta.get("aliases") or [])
            if any(_title_key(str(n)) == key for n in names if n):
                hits.append(rel)
        hits.sort(key=lambda r: (0 if r.rsplit("/", 1)[0] == folder else 1, r))
        return hits

    def create_note(
        self,
        folder: str,
        title: str,
        content: str,
        tags: list[str] | None = None,
        summary: str = "",
        force_new: bool = False,
        confidence: float | None = None,
        sources: list[str] | None = None,
    ) -> dict[str, Any]:
        """Create a new note from `_templates/nota_base.md` after an entity/duplicate check.

        Provenance comes from the writing context: chat tool calls are ``pedido`` (user's
        folders); background jobs are ``agente`` and are always redirected into `_ian/`.
        """
        try:
            folder_clean = _sanitize_folder_path(folder)
        except ValueError as exc:
            return {"status": "error", "message": str(exc)}

        if not folder_clean:
            return {
                "status": "error",
                "message": "Debes indicar una carpeta destino (ej: '00_Inbox', 'Recetas', 'Gimnasio', 'Ideas', '01_Proyectos', '02_Areas', '03_Diario').",
            }

        origin = current_origin()
        author = current_author()
        if origin == ORIGIN_AGENT and not is_agent_zone(folder_clean):
            folder_clean = f"{AGENT_ZONE}/{folder_clean}"
        elif origin != ORIGIN_AGENT and is_agent_zone(folder_clean):
            return {
                "status": "error",
                "message": f"La carpeta {AGENT_ZONE}/ es la zona automática de Ian; guarda lo que pide el usuario en sus carpetas.",
            }

        if not force_new:
            exact = self._find_entity(title, folder_clean, include_agent_zone=origin == ORIGIN_AGENT)
            if exact:
                return {
                    "status": "existing_note_found",
                    "decision_hint": "UPDATE",
                    "match_type": "titulo_exacto",
                    "matches": [{"path": r, "title": Path(r).stem} for r in exact[:5]],
                    "message": (
                        "Ya existe una nota con ese título. Actualízala con `append_or_edit_note` "
                        "(o `upsert_note`), usando mode='append_to_list' si es una lista."
                    ),
                }
            topic_query = " ".join([title, *(tags or [])]).strip()
            search_folders = list(dict.fromkeys(["01_Proyectos", "02_Areas", folder_clean]))
            existing = self.search_notes(topic_query, folders=search_folders)
            title_tokens = set(_tokenize(title))
            strong_matches = []
            for m in existing["matches"]:
                overlap = len(title_tokens & set(_tokenize(Path(m["path"]).stem))) / max(1, len(title_tokens))
                if m["score"] >= 8 and overlap >= 0.6:
                    strong_matches.append({**m, "title_overlap": round(overlap, 2)})
            if strong_matches:
                return {
                    "status": "existing_note_found",
                    "decision_hint": "UPDATE_OR_ADD",
                    "match_type": "tema_parecido",
                    "matches": strong_matches[:5],
                    "message": (
                        "Hay notas con un título muy parecido. Si es el mismo tema, actualiza esa nota "
                        "(append_or_edit_note); si es un tema distinto, repite con force_new=true."
                    ),
                }

        today = date.today().isoformat()
        is_daily = folder_clean.split("/")[-1] == "03_Diario"
        filename = f"{today}.md" if is_daily and not re.match(r"^\d{4}-\d{2}-\d{2}$", title.strip()) else f"{_slugify(title)}.md"
        target = self._resolve_safe_path(f"{folder_clean}/{filename}")
        if (blocked := self._skills_write_block(target)) is not None:
            return blocked
        if target.exists():
            return {
                "status": "already_exists",
                "path": target.relative_to(self.vault_path).as_posix(),
                "message": "El archivo ya existe; usa `append_or_edit_note` para añadir una sección con fecha.",
            }

        pre_commit = self._git_backup_before_write(f"crear {folder_clean}/{filename}")

        template_path = self.vault_path / BASE_TEMPLATE_REL
        template_raw = template_path.read_text(encoding="utf-8") if template_path.exists() else BASE_TEMPLATE_CONTENT
        meta, body_tpl = _parse_frontmatter(template_raw)
        # Template placeholders must never leak into frontmatter values (`created: '{{date}}'`).
        meta = {k: v for k, v in meta.items() if not (isinstance(v, str) and "{{" in v)}
        clean_tags = _normalize_tags(tags)
        clean_title_str = title.strip()
        meta["title"] = clean_title_str
        meta["created"] = today
        meta["updated"] = today
        meta["tags"] = clean_tags
        meta["area"] = folder_clean.split("/", 1)[0] if not is_agent_zone(folder_clean) else folder_clean.split("/")[1]
        meta.setdefault("status", "activo")
        meta["summary"] = summary or f"Nota sobre {clean_title_str}"
        stamp_new_note(meta, origin=origin, author=author, confidence=confidence, sources=sources)

        cleaned_content = content.strip()
        heading_line = f"# {title.strip()}"
        if cleaned_content.lower().startswith(heading_line.lower()):
            cleaned_content = cleaned_content[len(heading_line) :].lstrip("\r\n ")

        rendered_body = (
            body_tpl.replace("{{title}}", title.strip())
            .replace("{{content}}", cleaned_content)
            .replace("{{date}}", today)
            .replace("{{summary}}", str(meta["summary"]))
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(_render_markdown(meta, rendered_body), encoding="utf-8")

        rel = target.relative_to(self.vault_path).as_posix()
        post_commit = self._git_commit_if_dirty(f"{author}: crear {rel}")
        self._refresh_note_embedding(rel)

        return {
            "status": "created",
            "path": rel,
            "folder": folder_clean,
            "origin": origin,
            "pre_edit_backup_commit": pre_commit,
            "commit": post_commit,
        }

    _HEADING_RE = re.compile(r"^#{2,6}\s+\S", re.MULTILINE)  # el H1 es el título: no cuenta

    def _replace_body_guard(self, rel: str, body: str, new_content: str, *, accept_loss: bool) -> dict[str, Any] | None:
        """Refuse a ``replace_body`` that would silently wipe a user's note.

        Two checks: the note must have been read in this turn (when a turn scope is active),
        and the rewrite must not shrink the note a lot or drop headings unless the user has
        already seen the preview (``accept_loss=True``). The Git backup still allows recovery.
        """
        old = strip_managed_blocks(body).strip()
        new = strip_managed_blocks(new_content).strip()
        if len(old) < 80:
            return None
        if note_read_this_turn(rel) is False:
            return {
                "status": "read_required",
                "path": rel,
                "message": (
                    "Antes de reescribir una nota con replace_body léela con `read_note` y conserva su contenido. "
                    "Para añadir algo usa `append_dated_section` o `append_to_list`. AÚN NO se ha modificado."
                ),
            }
        old_heads = len(self._HEADING_RE.findall(old))
        new_heads = len(self._HEADING_RE.findall(new))
        shrinks = len(new) < 0.6 * len(old)
        loses_headings = old_heads >= 2 and new_heads < old_heads
        if (shrinks or loses_headings) and not accept_loss:
            return {
                "status": "replace_blocked",
                "path": rel,
                "old_chars": len(old),
                "new_chars": len(new),
                "headings_before": old_heads,
                "headings_after": new_heads,
                "old_preview": old[:300],
                "message": (
                    "Esta reescritura borraría gran parte de la nota (se encoge o pierde secciones). AÚN NO se ha "
                    "modificado. Enséñale al usuario qué se perdería y repite con accept_loss=true solo si él "
                    "lo aprueba; si solo quería añadir o cambiar un trozo, usa append_dated_section/append_to_list."
                ),
            }
        return None

    def append_or_edit_note(
        self,
        relative_path: str,
        section_content: str,
        section_title: str = "",
        mode: str = "append_dated_section",
        tags: list[str] | None = None,
        summary: str | None = None,
        accept_loss: bool = False,
    ) -> dict[str, Any]:
        """Update an existing note after a Git backup.

        Modes: ``append_dated_section`` (``## AAAA-MM-DD — título``), ``append_to_list``
        (insert items into the list under ``## section_title`` without duplicates) and
        ``replace_body``. Autonomous writers never touch personal or requested notes: what they
        want to add goes to ``_ian/Anotaciones/<nota>.md``, which links back to the note.
        """
        target = self._resolve_safe_path(relative_path)
        if (blocked := self._skills_write_block(target)) is not None:
            return blocked
        if not target.exists() or not target.is_file():
            return {"status": "not_found", "path": relative_path}

        rel = target.relative_to(self.vault_path).as_posix()
        raw = target.read_text(encoding="utf-8", errors="replace")
        meta, body = _parse_frontmatter(raw)
        today = date.today().isoformat()
        origin = current_origin()
        author = current_author()
        owner = note_origin(meta, rel)
        content = section_content.strip()

        if content and content in body and mode != "replace_body":
            return {"status": "noop", "path": rel, "message": "Ese contenido ya estaba en la nota; no se ha duplicado."}

        if origin == ORIGIN_AGENT and owner != ORIGIN_AGENT:
            heading = today + (f" — {section_title.strip()}" if section_title.strip() else "")
            return self._append_agent_annotation(rel, heading, content)

        added_items: list[str] | None = None
        if mode == "replace_body":
            if origin != ORIGIN_AGENT:
                blocked = self._replace_body_guard(rel, body, content, accept_loss=accept_loss)
                if blocked is not None:
                    return blocked
            # Keep agent-managed blocks (relations/log) when the body is rewritten.
            blocks = extract_managed_blocks(body)
            new_body = strip_managed_blocks(content).rstrip()
            if blocks:
                new_body = f"{new_body}\n\n" + "\n\n".join(blocks) + "\n"
        elif mode == "append_to_list":
            items = [ln for ln in content.splitlines() if ln.strip()]
            # A heading line in `content` names the list; it is never a list item ("- ## Notas").
            headings = [ln for ln in items if ln.lstrip().startswith("#")]
            if headings and not section_title.strip():
                section_title = headings[0].lstrip().lstrip("#").strip()
            items = [ln for ln in items if not ln.lstrip().startswith("#")]
            if not items:
                return {"status": "error", "path": rel, "message": "No hay elementos que añadir a la lista."}
            new_body, added_items = append_list_items(body, section_title, items)
            if not added_items:
                return {"status": "noop", "path": rel, "message": "Todos esos elementos ya estaban en la lista."}
        else:
            heading = f"## {today}" + (f" — {section_title.strip()}" if section_title.strip() else "")
            human = strip_managed_blocks(body).rstrip()
            blocks = extract_managed_blocks(body)
            new_body = f"{human}\n\n{heading}\n\n{content}"
            if blocks:
                new_body = f"{new_body}\n\n" + "\n\n".join(blocks) + "\n"

        existing_tags = _normalize_tags(meta.get("tags") or [])
        for cleaned_tag in _normalize_tags(tags):
            if cleaned_tag not in existing_tags:
                existing_tags.append(cleaned_tag)
        if existing_tags or "tags" in meta:
            meta["tags"] = existing_tags
        meta["updated"] = today
        if summary:
            meta["summary"] = summary
        if owner != ORIGIN_AGENT or origin != ORIGIN_AGENT:
            stamp_edit(meta, rel_path=rel, author=author)

        pre_commit = self._git_backup_before_write(f"editar {rel}")
        target.write_text(_render_markdown(meta, new_body), encoding="utf-8")
        post_commit = self._git_commit_if_dirty(f"{author}: actualizar {rel}")
        self._refresh_note_embedding(rel)

        result: dict[str, Any] = {
            "status": "updated",
            "path": rel,
            "mode": mode,
            "updated": today,
            "pre_edit_backup_commit": pre_commit,
            "commit": post_commit,
        }
        if added_items is not None:
            result["items_added"] = added_items
        return result

    def organize_or_move_note(
        self,
        source_path: str,
        target_folder: str,
        new_title: str = "",
    ) -> dict[str, Any]:
        """Move or reclassify an existing note into another folder (creating the folder if needed)."""
        src = self._resolve_safe_path(source_path)
        if not src.exists() or not src.is_file():
            return {"status": "not_found", "path": source_path}

        try:
            folder_clean = _sanitize_folder_path(target_folder)
        except ValueError as exc:
            return {"status": "error", "message": str(exc)}
        if not folder_clean:
            return {"status": "error", "message": "La carpeta destino no puede estar vacía."}

        filename = f"{_slugify(new_title)}.md" if new_title.strip() else src.name
        dst = self._resolve_safe_path(f"{folder_clean}/{filename}")
        if (blocked := self._skills_write_block(dst)) is not None or (
            blocked := self._skills_write_block(src)
        ) is not None:
            return blocked
        if dst.exists() and dst != src:
            return {
                "status": "already_exists",
                "target_path": dst.relative_to(self.vault_path).as_posix(),
                "message": "Ya existe una nota con ese nombre en la carpeta destino.",
            }

        old_rel = src.relative_to(self.vault_path).as_posix()
        if is_agent_zone(folder_clean) != is_agent_zone(old_rel) and current_origin() != ORIGIN_AGENT:
            return {
                "status": "error",
                "message": f"No se mueven notas entre tu zona y la zona automática {AGENT_ZONE}/ desde el chat.",
            }
        pre_commit = self._git_backup_before_write(f"mover {old_rel}")
        dst.parent.mkdir(parents=True, exist_ok=True)
        src.rename(dst)
        new_rel = dst.relative_to(self.vault_path).as_posix()
        post_commit = self._git_commit_if_dirty(f"{current_author()}: mover {old_rel} -> {new_rel}")
        if self.db is not None and hasattr(self.db, "rename_note_links"):
            try:
                self.db.rename_note_links(old_rel, new_rel)
            except Exception as exc:
                logger.debug("Could not rename note links for %s: %s", old_rel, exc)
        self._refresh_note_embedding(new_rel)

        return {
            "status": "moved",
            "old_path": old_rel,
            "new_path": new_rel,
            "folder": folder_clean,
            "pre_edit_backup_commit": pre_commit,
            "commit": post_commit,
        }

    def delete_note(self, relative_path: str, confirmed: bool = False) -> dict[str, Any]:
        """Delete a note by moving it to the vault trash (`.trash/`). Gated: preview first.

        `confirmed=False` returns a preview (path, title, first lines); `confirmed=True`
        moves the file to `.trash/<same path>` (recoverable) with Git snapshots and returns
        ``status='deleted'`` plus `trash_path`.
        """
        raw_ref = (relative_path or "").strip()
        if not raw_ref:
            return {"status": "error", "message": "Indica la ruta de la nota a borrar (de list_notes o search_notes)."}
        try:
            src = self._resolve_safe_path(raw_ref)
            if not src.exists() and not raw_ref.lower().endswith(".md"):
                src = self._resolve_safe_path(f"{raw_ref}.md")
        except ValueError as exc:
            return {"status": "error", "message": str(exc)}
        if not src.exists():
            hits = self._find_entity(Path(raw_ref).stem.replace("_", " "))
            if len(hits) == 1:
                src = self._resolve_safe_path(hits[0])
            elif len(hits) > 1:
                return {
                    "status": "ambiguous",
                    "query": raw_ref,
                    "matches": hits[:8],
                    "message": "Hay varias notas con ese nombre: pregunta al usuario cuál quiere borrar.",
                }
        if not src.exists() or not src.is_file() or src.suffix.lower() != ".md":
            return {
                "status": "not_found",
                "path": raw_ref,
                "message": "Esa nota no existe en el vault. Díselo al usuario; no borres ni crees otra en su lugar.",
            }
        rel = src.relative_to(self.vault_path).as_posix()
        if rel.split("/", 1)[0] in {VAULT_TRASH_DIR, ".git", "_templates"}:
            return {"status": "error", "message": f"No se borran notas de {rel.split('/', 1)[0]}/."}

        raw = src.read_text(encoding="utf-8", errors="replace")
        meta, body = _parse_frontmatter(raw)
        preview_lines = [ln for ln in body.strip().splitlines() if ln.strip()][:8]
        info = {
            "path": rel,
            "title": str(meta.get("title") or src.stem.replace("_", " ")),
            "origin": note_origin(meta, rel),
            "first_lines": preview_lines,
            "size_chars": len(body),
        }
        if not confirmed:
            return {
                "status": "confirmation_required",
                "note": info,
                "message": (
                    "Borrar esta nota requiere la confirmación del usuario. Muéstrale la ruta y las primeras líneas; "
                    "AÚN NO está borrada."
                ),
            }

        trash_rel = f"{VAULT_TRASH_DIR}/{rel}"
        dst = self._resolve_safe_path(trash_rel)
        if dst.exists():
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            trash_rel = f"{VAULT_TRASH_DIR}/{rel[:-3]}.{stamp}.md"
            dst = self._resolve_safe_path(trash_rel)
        pre_commit = self._git_backup_before_write(f"borrar {rel}")
        dst.parent.mkdir(parents=True, exist_ok=True)
        src.rename(dst)
        post_commit = self._git_commit_if_dirty(f"{current_author()}: borrar {rel} (a la papelera {trash_rel})")
        if self.db is not None and hasattr(self.db, "rename_note_links"):
            try:
                self.db.rename_note_links(rel, trash_rel)
            except Exception as exc:  # noqa: BLE001
                logger.debug("Could not update note links for deleted %s: %s", rel, exc)
        return {
            "status": "deleted",
            "path": rel,
            "trash_path": trash_rel,
            "title": info["title"],
            "pre_edit_backup_commit": pre_commit,
            "commit": post_commit,
            "message": f"Nota borrada: movida a la papelera del vault ({trash_rel}); se puede recuperar.",
        }

    def restore_note_from_commit(self, relative_path: str, post_commit: str) -> dict[str, Any]:
        """Undo an agent edit: put the note back as it was just before ``post_commit``.

        Safe by construction: it refuses when the note changed after that commit (the user
        or another agent edited it since), so an undo never wipes newer work.
        """
        try:
            target = self._resolve_safe_path(relative_path)
        except ValueError as exc:
            return {"status": "error", "message": str(exc)}
        rel = target.relative_to(self.vault_path).as_posix()
        commit = (post_commit or "").strip()
        if not commit or not re.fullmatch(r"[0-9a-fA-F]{7,40}", commit):
            return {"status": "error", "message": "No hay un commit válido para deshacer esta edición."}

        def _blob(ref: str) -> str | None:
            res = self._run_git("show", f"{ref}:{rel}", check=False)
            return res.stdout if res.returncode == 0 else None

        after = _blob(commit)
        before = _blob(f"{commit}^")
        if after is None:
            return {"status": "error", "message": f"La nota {rel} no estaba en ese commit."}
        current = target.read_text(encoding="utf-8", errors="replace") if target.is_file() else None
        if current is None or current.replace("\r\n", "\n") != after.replace("\r\n", "\n"):
            return {
                "status": "changed_since",
                "path": rel,
                "message": f"{rel} se ha modificado después; no la restauro para no perder esos cambios.",
            }
        if before is None:
            # The commit created the note: undoing means moving it to the trash.
            return self.delete_note(rel, confirmed=True)
        self._git_backup_before_write(f"deshacer {rel}")
        target.write_text(before, encoding="utf-8")
        new_commit = self._git_commit_if_dirty(f"{current_author()}: deshacer edición de {rel}")
        self._refresh_note_embedding(rel)
        return {"status": "restored", "path": rel, "commit": new_commit}

    # ------------------------------------------------------------------
    # Web editor: restore a version, rename and move (the user's own hand)
    # ------------------------------------------------------------------

    def restore_note_version(self, relative_path: str, commit: str) -> dict[str, Any]:
        """Put a note back as it was at ``commit`` (an id from :meth:`note_history`).

        Unlike :meth:`restore_note_from_commit` (agent undo) this is the user's explicit choice,
        so it overwrites the current text; the current text stays recoverable in Git (a backup
        commit of manual edits is made first, then the restore is committed).
        """
        target = self._editable_note_path(relative_path)
        rel = target.relative_to(self.vault_path).as_posix()
        if (blocked := self._skills_write_block(target)) is not None:
            return blocked
        sha = (commit or "").strip()
        if not re.fullmatch(r"[0-9a-fA-F]{7,40}", sha):
            raise ValueError("Identificador de versión no válido.")
        res = self._run_git("show", f"{sha}:{rel}", check=False)
        if res.returncode != 0:
            return {"status": "error", "message": f"La nota {rel} no existe en la versión {sha}."}
        old_text = res.stdout
        if not target.is_file():
            return {"status": "not_found", "path": rel}
        current = target.read_text(encoding="utf-8", errors="replace")
        if current == old_text:
            return {"status": "noop", "path": rel, "hash": _text_hash(current)}
        pre_commit = self._git_backup_before_write(f"restaurar {rel}")
        target.write_text(old_text, encoding="utf-8")
        commit_new = self._git_commit_if_dirty(f"{current_author()}: restaurar {rel} a {sha}")
        self._refresh_note_embedding(rel)
        return {
            "status": "restored",
            "path": rel,
            "restored_from": sha,
            "hash": _text_hash(old_text),
            "raw": old_text,
            "pre_edit_backup_commit": pre_commit,
            "commit": commit_new,
        }

    def rename_note(self, relative_path: str, new_title: str) -> dict[str, Any]:
        """Rename a note in place (same folder) through :meth:`organize_or_move_note`."""
        src = self._editable_note_path(relative_path)
        rel = src.relative_to(self.vault_path).as_posix()
        if (blocked := self._skills_write_block(src)) is not None:
            return blocked
        title = re.sub(r"\s+", " ", re.sub(r'[\\/:*?"<>|#^\[\]]+', " ", new_title or "")).strip()
        if title.lower().endswith(".md"):
            title = title[:-3].strip()
        if not title:
            raise ValueError("El título no puede estar vacío.")
        if not src.is_file():
            return {"status": "not_found", "path": rel}
        folder = rel.rsplit("/", 1)[0] if "/" in rel else ""
        if not folder:
            return {"status": "error", "message": "Las notas sueltas en la raíz del vault no se renombran desde aquí."}
        if _sanitize_folder_path(folder) != folder:
            return {"status": "error", "message": "Esta carpeta tiene un alias canónico; mueve la nota en vez de renombrarla."}
        return self.organize_or_move_note(rel, folder, new_title=title)

    def move_note(self, relative_path: str, folder: str) -> dict[str, Any]:
        """Move a note to another folder keeping its file name (through :meth:`organize_or_move_note`)."""
        src = self._editable_note_path(relative_path)
        rel = src.relative_to(self.vault_path).as_posix()
        if (blocked := self._skills_write_block(src)) is not None:
            return blocked
        return self.organize_or_move_note(rel, folder)

    def _compute_embedding(self, text: str) -> list[float]:
        if self.embed_fn is not None:
            try:
                vec = self.embed_fn(text)
                if vec:
                    return [float(x) for x in vec]
            except Exception as exc:
                logger.warning("embed_fn failed; falling back to local semantic vector: %s", exc)
        return local_semantic_vector(text)

    @staticmethod
    def _embedding_hash(raw_text: str) -> str:
        return hashlib.sha256(f"{EMBED_SIGNATURE}\n{raw_text}".encode("utf-8", errors="replace")).hexdigest()

    def _get_note_embedding(
        self,
        rel_path: str,
        raw_text: str,
        cached_map: dict[str, tuple[str, list[float]]] | None = None,
        *,
        allow_compute: bool = True,
    ) -> list[float]:
        content_hash = self._embedding_hash(raw_text)
        if cached_map and rel_path in cached_map:
            old_hash, old_vec = cached_map[rel_path]
            if old_hash == content_hash and old_vec:
                return old_vec
        if not allow_compute:
            return []
        meta, body = _parse_frontmatter(raw_text)
        tags_text = " ".join(str(t) for t in (meta.get("tags") or []))
        summary_text = str(meta.get("summary") or "")
        title = str(meta.get("title") or Path(rel_path).stem.replace("_", " "))
        # Agent-managed blocks (relations, logs) must not pull similar notes together.
        human_body = strip_managed_blocks(body)
        embed_input = f"Titulo: {title}\nTags: {tags_text}\nResumen: {summary_text}\n\n{human_body[:3000]}"
        vec = [round(x, 5) for x in self._compute_embedding(embed_input)]
        if self.db is not None and hasattr(self.db, "upsert_note_embedding"):
            try:
                self.db.upsert_note_embedding(rel_path, content_hash, vec)
            except Exception as exc:
                logger.debug("Could not cache note embedding for %s: %s", rel_path, exc)
        if cached_map is not None:
            cached_map[rel_path] = (content_hash, vec)
        return vec

    def _refresh_note_embedding(self, rel_path: str) -> None:
        if self.db is None:
            return
        try:
            target = self._resolve_safe_path(rel_path)
            if target.exists() and target.is_file():
                raw_text = target.read_text(encoding="utf-8", errors="replace")
                self._get_note_embedding(rel_path, raw_text, cached_map=None)
        except Exception:
            pass

    def _load_embedding_cache(self) -> dict[str, tuple[str, list[float]]]:
        if self.db is not None and hasattr(self.db, "get_note_embeddings_map"):
            try:
                return self.db.get_note_embeddings_map()
            except Exception as exc:
                logger.debug("Failed loading cached embeddings: %s", exc)
        return {}

    def _min_similarity(self, vec: list[float]) -> float:
        if self.auto_link_min_similarity is not None:
            return float(self.auto_link_min_similarity)
        family = "local" if len(vec) == LOCAL_VECTOR_DIM else "model"
        return AUTO_LINK_MIN_SIMILARITY[family]

    def find_semantic_candidates(
        self,
        note_path: str = "",
        query: str = "",
        top_k: int = 5,
        *,
        allow_compute: bool = True,
        include_agent_zone: bool = False,
    ) -> dict[str, Any]:
        """Stage 1 of Semantic Linking: rank candidate notes by embedding cosine similarity."""
        if not note_path.strip() and not query.strip():
            return {"status": "error", "message": "Indica `note_path` o `query` para buscar candidatas semánticas."}

        cached_map = self._load_embedding_cache()
        source_rel = ""
        source_links: set[str] = set()

        if note_path.strip():
            src_path = self._resolve_safe_path(note_path)
            if not src_path.exists() or not src_path.is_file():
                return {"status": "not_found", "path": note_path}
            source_rel = src_path.relative_to(self.vault_path).as_posix()
            src_raw = src_path.read_text(encoding="utf-8", errors="replace")
            _, src_body = _parse_frontmatter(src_raw)
            human, agent = _split_links(src_body)
            source_links = {k.lower() for k in [*human, *agent]}
            query_vec = self._get_note_embedding(source_rel, src_raw, cached_map, allow_compute=allow_compute)
        else:
            query_vec = self._compute_embedding(query.strip())
        if not query_vec:
            return {"status": "ok", "source_note": source_rel or None, "candidates": [], "threshold": None}

        candidates: list[dict[str, Any]] = []
        live_paths: set[str] = set()
        for path in self._iter_markdown_files():
            rel = path.relative_to(self.vault_path).as_posix()
            live_paths.add(rel)
            if rel.startswith("_templates/") or rel == source_rel:
                continue
            if is_agent_zone(rel) and not include_agent_zone:
                continue
            raw_text = path.read_text(encoding="utf-8", errors="replace")
            vec = self._get_note_embedding(rel, raw_text, cached_map, allow_compute=allow_compute)
            if not vec or len(vec) != len(query_vec):
                continue
            meta, body = _parse_frontmatter(raw_text)
            sim = cosine_similarity(query_vec, vec)
            stem_lower = path.stem.strip().lower()
            # Linked in either direction counts (A→B is already a connection for B).
            if source_rel:
                back_links = {k.lower() for k in [*_split_links(body)[0], *_split_links(body)[1]]}
                src_stem = Path(source_rel).stem.lower()
                if src_stem in back_links or source_rel.lower().removesuffix(".md") in back_links:
                    source_links.add(stem_lower)
            candidates.append(
                {
                    "path": rel,
                    "title": str(meta.get("title") or path.stem.replace("_", " ")),
                    "folder": rel.split("/")[0] if "/" in rel else "(raíz)",
                    "origin": note_origin(meta, rel),
                    "tags": _normalize_tags(meta.get("tags") or []),
                    "summary": str(meta.get("summary", "")),
                    "similarity": round(sim, 4),
                    "already_linked": stem_lower in source_links or rel.lower().removesuffix(".md") in source_links,
                    "excerpt": strip_managed_blocks(body).strip()[:260],
                }
            )

        if allow_compute and self.db is not None and hasattr(self.db, "prune_note_embeddings"):
            try:
                self.db.prune_note_embeddings(live_paths)
            except Exception:
                pass

        candidates.sort(key=lambda item: item["similarity"], reverse=True)
        limited = candidates[: max(1, min(int(top_k or 5), 15))]
        sims = [c["similarity"] for c in candidates]
        mean = sum(sims) / len(sims) if sims else 0.0
        std = (sum((x - mean) ** 2 for x in sims) / len(sims)) ** 0.5 if sims else 0.0
        return {
            "status": "ok",
            "source_note": source_rel or None,
            "query": query or None,
            "threshold": round(self._min_similarity(query_vec), 3),
            "baseline": round(mean, 4),
            "outlier_cut": round(mean + AUTO_LINK_OUTLIER_K * std, 4) if len(sims) >= 4 else None,
            "candidates": limited,
            "instruction": (
                "ETAPA 2 OBLIGATORIA: Antes de crear cualquier enlace, llama a `read_note` sobre "
                "la nota origen y sobre las candidatas prometedoras, evalúa si existe relación conceptual "
                "real y solo entonces llama a `link_notes`. Ignora candidatas por debajo de `threshold`."
            ),
        }

    @staticmethod
    def _add_related_link(body: str, link_stem: str, reason: str) -> tuple[str, bool]:
        """Add `- [[stem]] — reason` under `## Notas relacionadas` (human-visible section)."""
        human = strip_managed_blocks(body)
        if f"[[{link_stem}]]".lower() in human.lower():
            return body, False
        bullet = f"- [[{link_stem}]]" + (f" — {reason.strip()}" if reason.strip() else "")
        heading = re.search(r"^## Notas relacionadas[ \t]*$", body, flags=re.MULTILINE | re.IGNORECASE)
        if heading:
            insert_at = heading.end()
            return body[:insert_at] + "\n" + bullet + body[insert_at:], True
        blocks = extract_managed_blocks(body)
        new_body = f"{human.rstrip()}\n\n## Notas relacionadas\n\n{bullet}\n"
        if blocks:
            new_body += "\n" + "\n\n".join(blocks) + "\n"
        return new_body, True

    def link_notes(
        self,
        source_path: str,
        target_path: str,
        reason: str = "",
        shared_tags: list[str] | None = None,
        bidirectional: bool = True,
        score: float = 0.0,
    ) -> dict[str, Any]:
        """Stage 2 of Semantic Linking.

        On request (chat) it writes a normal `[[wikilink]]` under `## Notas relacionadas`.
        Autonomous callers get a reviewable agent relation instead (`note_links` row, listed in
        `_ian/Sistema/Relaciones sugeridas.md`); relations the user rejected are never re-created.
        """
        src = self._resolve_safe_path(source_path)
        dst = self._resolve_safe_path(target_path)
        if not src.exists() or not src.is_file():
            return {"status": "not_found", "path": source_path}
        if not dst.exists() or not dst.is_file():
            return {"status": "not_found", "path": target_path}
        if src == dst:
            return {"status": "error", "message": "No puedes enlazar una nota consigo misma."}

        src_rel = src.relative_to(self.vault_path).as_posix()
        dst_rel = dst.relative_to(self.vault_path).as_posix()
        if current_origin() == ORIGIN_AGENT:
            return self.add_agent_link(src_rel, dst_rel, reason=reason, score=score)

        pre_commit = self._git_backup_before_write(f"enlazar {src_rel} <-> {dst_rel}")
        today = date.today().isoformat()
        clean_shared = _normalize_tags(shared_tags)

        def _inject_link(note_file: Path, link_stem: str) -> bool:
            raw = note_file.read_text(encoding="utf-8", errors="replace")
            meta, body = _parse_frontmatter(raw)
            existing_tags = _normalize_tags(meta.get("tags") or [])
            tags_changed = False
            for tag in clean_shared:
                if tag not in existing_tags:
                    existing_tags.append(tag)
                    tags_changed = True
            body, link_changed = self._add_related_link(body, link_stem, reason)
            if not (tags_changed or link_changed):
                return False
            meta["tags"] = existing_tags
            meta["updated"] = today
            note_file.write_text(_render_markdown(meta, body), encoding="utf-8")
            return True

        src_updated = _inject_link(src, dst.stem)
        dst_updated = _inject_link(dst, src.stem) if bidirectional else False
        post_commit = self._git_commit_if_dirty(f"{current_author()}: enlazar {src_rel} <-> {dst_rel}")
        if self.db is not None and hasattr(self.db, "get_note_link"):
            # A link the user asked for supersedes any pending agent suggestion for the pair.
            try:
                if self.db.get_note_link(src_rel, dst_rel):
                    self.db.upsert_note_link(src_rel, dst_rel, status="accepted", kind="pedido")
                    for rel_path in (src_rel, dst_rel):
                        self._render_agent_links(rel_path)
                    self._git_commit_if_dirty(f"{current_author()}: limpiar sugerencia ya enlazada")
            except Exception as exc:
                logger.debug("Could not reconcile agent link: %s", exc)
        self._refresh_note_embedding(src_rel)
        if bidirectional:
            self._refresh_note_embedding(dst_rel)

        return {
            "status": "linked",
            "kind": "wikilink",
            "source_path": src_rel,
            "target_path": dst_rel,
            "bidirectional": bidirectional,
            "shared_tags_added": clean_shared,
            "source_updated": src_updated,
            "target_updated": dst_updated,
            "pre_edit_backup_commit": pre_commit,
            "commit": post_commit,
        }

    # ------------------------------------------------------------------
    # Agent relations: automatic, explained, capped and reviewable
    # ------------------------------------------------------------------

    def _render_agent_links(self, rel_path: str) -> bool:
        """Keep automatic relations out of the note itself and refresh the agentic relations note.

        Older versions wrote them inside the note (``%% ian:enlaces %%``); that block is removed
        here. The relations live in ``note_links`` and in ``_ian/Sistema/Relaciones sugeridas.md``.
        """
        changed = False
        target = self._resolve_safe_path(rel_path)
        if target.exists() and target.is_file():
            raw = target.read_text(encoding="utf-8", errors="replace")
            meta, body = _parse_frontmatter(raw)
            if read_managed_block(body, "enlaces"):
                target.write_text(_render_markdown(meta, write_managed_block(body, "enlaces", [])), encoding="utf-8")
                changed = True
        return self._render_agent_relations_note() or changed

    def _render_agent_relations_note(self) -> bool:
        """``_ian/Sistema/Relaciones sugeridas.md``: every active automatic relation, as wikilinks."""
        if self.db is None or not hasattr(self.db, "list_note_links"):
            return False
        lines: list[str] = []
        for row in sorted(self.db.list_note_links(status="active"), key=lambda r: (r["source"], r["target"])):
            a, b = str(row["source"]), str(row["target"])
            if not (self.vault_path / a).exists() or not (self.vault_path / b).exists():
                continue
            pct = f"{round(float(row.get('score') or 0) * 100)}%"
            reason = str(row.get("reason") or "relación temática").strip()
            lines.append(f"- [[{Path(a).stem}]] ↔ [[{Path(b).stem}]] — {reason} · {pct}")
        target = self.vault_path / AGENT_RELATIONS_NOTE
        if not lines and not target.exists():
            return False
        meta = {
            "title": "Relaciones sugeridas",
            "tags": ["sistema", "relaciones"],
            "summary": "Notas tuyas que Ian cree relacionadas. Ian no escribe nada dentro de tus notas.",
            "origen": ORIGIN_AGENT,
            "autor": "librarian",
        }
        body = (
            "# Relaciones sugeridas\n\n"
            "Ian cree que estas notas tuyas están relacionadas. No escribe nada dentro de ellas: si una relación "
            "te sirve, acéptala desde la web (añade el enlace en las dos notas) o descártala para que no vuelva.\n\n"
            + ("\n".join(lines) if lines else "_Ahora mismo no hay ninguna sugerencia pendiente._")
            + "\n"
        )
        if target.exists():
            old_meta, old_body = _parse_frontmatter(target.read_text(encoding="utf-8", errors="replace"))
            if old_body.strip() == body.strip():
                return False
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(_render_markdown(meta, body), encoding="utf-8")
        return True

    def _append_agent_annotation(self, rel: str, heading: str, content: str) -> dict[str, Any]:
        """Automatic note about one of Javi's notes, written in ``_ian/Anotaciones/`` (never inside his note)."""
        stem = Path(rel).stem
        target = self.vault_path / AGENT_ANNOTATIONS_DIR / f"{stem}.md"
        today = date.today().isoformat()
        if target.exists():
            meta, body = _parse_frontmatter(target.read_text(encoding="utf-8", errors="replace"))
        else:
            meta = {
                "title": f"Anotaciones · {stem}",
                "tags": ["anotaciones"],
                "created": today,
                "summary": f"Lo que Ian ha ido anotando por su cuenta sobre [[{stem}]].",
                "origen": ORIGIN_AGENT,
                "autor": current_author(),
                "sobre": f"[[{stem}]]",
            }
            body = f"# Anotaciones sobre [[{stem}]]\n\nIan apunta aquí lo que quiere añadir a tu nota sin tocarla.\n"
        meta["updated"] = today
        body = f"{body.rstrip()}\n\n## {heading}\n\n{content.strip()}\n"
        pre_commit = self._git_backup_before_write(f"anotar sobre {rel}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(_render_markdown(meta, body), encoding="utf-8")
        ann_rel = target.relative_to(self.vault_path).as_posix()
        post_commit = self._git_commit_if_dirty(f"{current_author()}: anotación sobre {rel} en {ann_rel}")
        return {
            "status": "updated",
            "path": ann_rel,
            "about": rel,
            "mode": "agent_annotation",
            "message": f"Nota personal: Ian no la toca; lo ha apuntado en {ann_rel}.",
            "pre_edit_backup_commit": pre_commit,
            "commit": post_commit,
        }

    def _linkable(self, rel_path: str) -> bool:
        if is_agent_zone(rel_path) or rel_path.split("/", 1)[0] in AUTO_LINK_EXCLUDED_FOLDERS:
            return False
        try:
            _, body = _parse_frontmatter((self.vault_path / rel_path).read_text(encoding="utf-8", errors="replace"))
        except OSError:
            return False
        return len(re.findall(r"\w+", strip_managed_blocks(body))) >= AUTO_LINK_MIN_WORDS

    def _explain_relation(self, a_rel: str, b_rel: str) -> str:
        """Human reason for an automatic relation, from the strongest evidence available:
        a note both already link to, shared tags, shared title words, then shared key terms."""
        texts, tags, titles, links = [], [], [], []
        for rel in (a_rel, b_rel):
            meta, body = _parse_frontmatter((self.vault_path / rel).read_text(encoding="utf-8", errors="replace"))
            human = strip_managed_blocks(body)
            tags.append(set(_normalize_tags(meta.get("tags") or [])))
            titles.append(set(_tokenize(str(meta.get("title") or Path(rel).stem))))
            links.append({k.strip().lower() for k in _split_links(body)[0]})
            texts.append(f"{meta.get('title') or Path(rel).stem} {meta.get('summary') or ''} {human[:1500]}")
        common_links = sorted(links[0] & links[1])
        if common_links:
            return f"Las dos enlazan a [[{common_links[0]}]]" if len(common_links) == 1 else (
                "Las dos enlazan a " + ", ".join(f"[[{c}]]" for c in common_links[:2])
            )
        shared_tags = sorted((tags[0] & tags[1]) - {"diario", "nota", "moc", "indice", "memoria", "area"})
        if shared_tags:
            return "Comparten " + ", ".join(f"#{t}" for t in shared_tags[:3])
        toks = [_tokenize(t) for t in texts]
        title_hits = sorted(
            t for t in ((titles[0] | titles[1]) & set(toks[0]) & set(toks[1])) - _EXPLAIN_STOPWORDS if not t.isdigit()
        )
        counts_a: dict[str, int] = {}
        for tok in toks[0]:
            if len(tok) >= 5 and not tok.isdigit() and tok not in _EXPLAIN_STOPWORDS:
                counts_a[tok] = counts_a.get(tok, 0) + 1
        common = title_hits + sorted((t for t in counts_a if t in set(toks[1]) and t not in title_hits), key=lambda t: -counts_a[t])
        if common:
            return "Hablan de " + ", ".join(common[:3])
        return "Contenido muy parecido"

    def add_agent_link(self, a_rel: str, b_rel: str, *, reason: str = "", score: float = 0.0) -> dict[str, Any]:
        if self.db is None or not hasattr(self.db, "upsert_note_link"):
            return {"status": "error", "message": "Sin base de datos para registrar relaciones."}
        existing = self.db.get_note_link(a_rel, b_rel)
        if existing and existing.get("status") == "rejected":
            return {"status": "skipped_rejected", "source_path": a_rel, "target_path": b_rel}
        if existing and existing.get("status") in {"active", "accepted"}:
            return {"status": "already_linked", "source_path": a_rel, "target_path": b_rel}
        for rel in (a_rel, b_rel):
            if len(self.db.list_note_links(rel, status="active")) >= AUTO_LINK_MAX_PER_NOTE:
                return {"status": "skipped_cap", "path": rel, "max_per_note": AUTO_LINK_MAX_PER_NOTE}
        pre_commit = self._git_backup_before_write(f"relacionar {a_rel} <-> {b_rel}")
        self.db.upsert_note_link(
            a_rel, b_rel, status="active", reason=(reason or self._explain_relation(a_rel, b_rel))[:160],
            score=score, kind="agente", created_by=current_author(),
        )
        changed = [self._render_agent_links(a_rel), self._render_agent_links(b_rel)]
        commit = self._git_commit_if_dirty(f"{current_author()}: relación sugerida {a_rel} <-> {b_rel}", origin=ORIGIN_AGENT)
        return {
            "status": "linked",
            "kind": "agente",
            "source_path": a_rel,
            "target_path": b_rel,
            "source_updated": changed[0],
            "target_updated": changed[1],
            "pre_edit_backup_commit": pre_commit,
            "commit": commit,
        }

    def auto_link_note(self, rel_path: str, *, max_new: int = 2) -> dict[str, Any]:
        """Create up to `max_new` explained agent relations for a note above the model threshold.

        A candidate qualifies only if it clears the threshold, is not already linked, was
        never rejected, and the note is also among the candidate's own top-5 (mutual kNN),
        which removes most hub/noise links before they reach the graph.
        """
        if not self._linkable(rel_path):
            return {"status": "skipped", "path": rel_path, "created": [], "reason": "nota demasiado corta o en carpeta excluida"}
        res = self.find_semantic_candidates(note_path=rel_path, top_k=6)
        if res.get("status") != "ok":
            return {"status": res.get("status"), "created": []}
        threshold = float(res.get("threshold") or 1.0)
        cut = max(threshold, float(res.get("outlier_cut") or 0.0))
        created: list[dict[str, Any]] = []
        for cand in res.get("candidates") or []:
            if len(created) >= max_new:
                break
            if cand["already_linked"] or float(cand["similarity"]) < cut:
                continue
            if not self._linkable(cand["path"]):
                continue
            back = self.find_semantic_candidates(note_path=cand["path"], top_k=5)
            if rel_path not in {c["path"] for c in back.get("candidates") or []}:
                continue
            out = self.add_agent_link(rel_path, cand["path"], score=float(cand["similarity"]))
            if out.get("status") == "linked":
                created.append({"target": cand["path"], "score": cand["similarity"]})
        return {"status": "ok", "path": rel_path, "threshold": cut, "created": created}

    def reject_agent_link(self, a_rel: str, b_rel: str) -> dict[str, Any]:
        """User review: drop an automatic relation and remember it so it is never re-created."""
        if self.db is None:
            return {"status": "error", "message": "Sin base de datos."}
        a_rel = self._resolve_safe_path(a_rel).relative_to(self.vault_path).as_posix()
        b_rel = self._resolve_safe_path(b_rel).relative_to(self.vault_path).as_posix()
        self._git_backup_before_write(f"descartar relación {a_rel} <-> {b_rel}")
        self.db.upsert_note_link(a_rel, b_rel, status="rejected", kind="agente")
        for rel in (a_rel, b_rel):
            self._render_agent_links(rel)
        commit = self._git_commit_if_dirty(f"usuario: descarta relación {a_rel} <-> {b_rel}", origin=ORIGIN_PERSONAL)
        return {"status": "rejected", "source_path": a_rel, "target_path": b_rel, "commit": commit}

    def accept_agent_link(self, a_rel: str, b_rel: str) -> dict[str, Any]:
        """User review: promote an automatic relation to a normal wikilink in both notes."""
        if self.db is None:
            return {"status": "error", "message": "Sin base de datos."}
        a_rel = self._resolve_safe_path(a_rel).relative_to(self.vault_path).as_posix()
        b_rel = self._resolve_safe_path(b_rel).relative_to(self.vault_path).as_posix()
        row = self.db.get_note_link(a_rel, b_rel) or {}
        reason = str(row.get("reason") or "")
        self._git_backup_before_write(f"aceptar relación {a_rel} <-> {b_rel}")
        self.db.upsert_note_link(a_rel, b_rel, status="accepted", kind="agente")
        for rel, other in ((a_rel, b_rel), (b_rel, a_rel)):
            path = self.vault_path / rel
            meta, body = _parse_frontmatter(path.read_text(encoding="utf-8", errors="replace"))
            body, changed = self._add_related_link(body, Path(other).stem, reason)
            if changed:
                path.write_text(_render_markdown(meta, body), encoding="utf-8")
            self._render_agent_links(rel)
        commit = self._git_commit_if_dirty(f"usuario: acepta relación {a_rel} <-> {b_rel}", origin=ORIGIN_PERSONAL)
        return {"status": "accepted", "source_path": a_rel, "target_path": b_rel, "commit": commit}

    def clean_managed_blocks(self) -> dict[str, Any]:
        """One-off cleanup: take every ``%% ian:… %%`` block out of Javi's notes.

        Relations stay in ``note_links`` (and the relations note); automatic annotations move to
        ``_ian/Anotaciones/``. His own text is not touched.
        """
        cleaned: list[str] = []
        moved: list[str] = []
        pre_commit = self._git_backup_before_write("quitar bloques de Ian de tus notas")
        for path in self._iter_markdown_files():
            rel = path.relative_to(self.vault_path).as_posix()
            if is_agent_zone(rel) or rel.startswith("_templates/"):
                continue
            raw = path.read_text(encoding="utf-8", errors="replace")
            if "%% ian:" not in raw:
                continue
            meta, body = _parse_frontmatter(raw)
            log = [ln for ln in read_managed_block(body, "registro")]
            if any(ln.strip() for ln in log):
                text = "\n".join(ln[2:-2] if ln.startswith("**") and ln.endswith("**") else ln for ln in log).strip()
                ann = self._append_agent_annotation(rel, "Anotaciones anteriores (estaban dentro de tu nota)", text)
                moved.append(ann["path"])
            new_body = strip_managed_blocks(body)
            path.write_text(_render_markdown(meta, new_body), encoding="utf-8")
            cleaned.append(rel)
        self._render_agent_relations_note()
        commit = self._git_commit_if_dirty("memoria: quita los bloques de Ian de tus notas (ahora viven en _ian/)", origin=ORIGIN_AGENT)
        return {"status": "ok", "notas_limpias": cleaned, "anotaciones": moved, "pre_edit_backup_commit": pre_commit, "commit": commit}

    def get_note_relations(self, rel_path: str) -> dict[str, Any]:
        """Everything the context panel needs: outgoing links, backlinks, agent relations,
        unlinked mentions and cached-only semantic suggestions (no embedding API calls)."""
        target = self._resolve_safe_path(rel_path)
        if not target.exists() or not target.is_file():
            return {"status": "not_found", "path": rel_path}
        rel = target.relative_to(self.vault_path).as_posix()
        scanned = self._scan_vault()
        index = self._build_link_index([n["rel"] for n in scanned])
        by_rel = {n["rel"]: n for n in scanned}

        def _card(path: str, **extra: Any) -> dict[str, Any]:
            n = by_rel.get(path)
            meta = n["meta"] if n else {}
            return {
                "path": path,
                "title": str(meta.get("title") or Path(path).stem.replace("_", " ")),
                "origin": note_origin(meta, path),
                "summary": str(meta.get("summary") or ""),
                **extra,
            }

        me = by_rel[rel]
        outgoing: list[dict[str, Any]] = []
        for key in dict.fromkeys(me["human"]):
            dst = self._resolve_link_target(key, rel, index)
            outgoing.append(_card(dst) if dst else {"path": None, "title": key, "missing": True})

        backlinks: list[dict[str, Any]] = []
        mentions: list[dict[str, Any]] = []
        my_title = str(me["meta"].get("title") or target.stem.replace("_", " "))
        mention_re = re.compile(rf"(?<![\[\w]){re.escape(my_title)}(?![\w\]])", re.IGNORECASE) if len(my_title) >= 4 else None
        for n in scanned:
            if n["rel"] == rel:
                continue
            if any(self._resolve_link_target(k, n["rel"], index) == rel for k in n["human"]):
                backlinks.append(_card(n["rel"]))
            elif mention_re and mention_re.search(strip_managed_blocks(n["body"])):
                mentions.append(_card(n["rel"]))

        agent_links: list[dict[str, Any]] = []
        if self.db is not None and hasattr(self.db, "list_note_links"):
            for row in self.db.list_note_links(rel, status="active"):
                other = row["target"] if row["source"] == rel else row["source"]
                if other in by_rel:
                    agent_links.append(_card(other, reason=row.get("reason", ""), score=round(float(row.get("score") or 0), 3)))

        suggestions: list[dict[str, Any]] = []
        try:
            cand = self.find_semantic_candidates(note_path=rel, top_k=8, allow_compute=False)
            linked = {c["path"] for c in [*outgoing, *backlinks, *agent_links] if c.get("path")}
            rejected = set()
            if self.db is not None and hasattr(self.db, "list_note_links"):
                for row in self.db.list_note_links(rel, status="rejected"):
                    rejected.add(row["target"] if row["source"] == rel else row["source"])
            # Slightly below the auto-link floor: "worth a look", still never template noise.
            thr = max(float(cand.get("threshold") or 1.0) - 0.02, float(cand.get("outlier_cut") or 0.0) - 0.02)
            for c in cand.get("candidates") or []:
                if c["path"] in linked or c["path"] in rejected or float(c["similarity"]) < thr:
                    continue
                if not self._linkable(c["path"]):
                    continue
                suggestions.append(_card(c["path"], score=c["similarity"]))
                if len(suggestions) >= 4:
                    break
        except Exception as exc:
            logger.debug("Suggestions unavailable for %s: %s", rel, exc)

        return {
            "status": "ok",
            "path": rel,
            "origin": note_origin(me["meta"], rel),
            "outgoing": outgoing,
            "backlinks": backlinks,
            "agent_links": agent_links,
            "unlinked_mentions": mentions[:8],
            "suggestions": suggestions,
        }

    def suggest_link(self, a_rel: str, b_rel: str) -> dict[str, Any]:
        """User accepted a suggestion from the panel: write it as a normal wikilink."""
        return self.link_notes(a_rel, b_rel, reason="", bidirectional=True)

    def note_history(self, rel_path: str, limit: int = 12) -> dict[str, Any]:
        """Git history of a note with provenance (author + `Origen:` trailer)."""
        target = self._resolve_safe_path(rel_path)
        rel = target.relative_to(self.vault_path).as_posix()
        fmt = "%h%x1f%an%x1f%aI%x1f%s%x1f%(trailers:key=Origen,valueonly,separator=)%x1f%(trailers:key=Agente,valueonly,separator=)%x1e"
        res = self._run_git("log", f"-n{int(limit)}", "--follow", f"--format={fmt}", "--", rel, check=False)
        entries = []
        for chunk in res.stdout.split("\x1e"):
            parts = chunk.strip("\n").split("\x1f")
            if len(parts) < 6:
                continue
            sha, author, when, subject, origin, agent = [p.strip() for p in parts[:6]]
            if not origin:
                # Commits from before provenance trailers existed.
                if author == self.agent_git_name:
                    origin = ORIGIN_AGENT
                elif author == self.git_user_name and not subject.startswith("backup:"):
                    origin = ORIGIN_REQUESTED
                else:
                    origin = ORIGIN_PERSONAL  # the user's own commits (Obsidian Git, laptop…)
            entries.append({"sha": sha, "author": author, "date": when, "subject": subject, "origin": origin, "agent": agent})
        return {"status": "ok", "path": rel, "history": entries}

    def vault_overview(self) -> dict[str, Any]:
        """Summarize vault folders, pending Inbox notes, orphan notes, and top tags for triage."""
        graph = self.get_notes_graph()
        folder_counts: dict[str, int] = {}
        inbox_notes: list[dict[str, Any]] = []
        orphan_notes: list[dict[str, Any]] = []

        for node in graph["nodes"]:
            if is_agent_zone(node["id"]):
                continue
            folder = node["folder"]
            folder_counts[folder] = folder_counts.get(folder, 0) + 1
            if folder == "00_Inbox":
                inbox_notes.append(
                    {
                        "path": node["id"],
                        "title": node["title"],
                        "tags": node["tags"],
                        "summary": node["summary"],
                        "updated": node["updated"],
                    }
                )
            if node["degree"] == 0 or not node["tags"]:
                orphan_notes.append(
                    {
                        "path": node["id"],
                        "title": node["title"],
                        "folder": folder,
                        "tags": node["tags"],
                        "degree": node["degree"],
                    }
                )

        return {
            "total_notes": len(graph["nodes"]),
            "total_edges": len(graph["edges"]),
            "folders": dict(sorted(folder_counts.items())),
            "inbox_pending_count": len(inbox_notes),
            "inbox_pending": inbox_notes,
            "orphan_notes_count": len(orphan_notes),
            "orphan_notes": orphan_notes[:20],
            "top_tags": graph["tags"][:15],
        }

    def append_daily_note(
        self,
        entry: str,
        section_title: str = "",
        tags: list[str] | None = None,
        note_date: str = "",
    ) -> dict[str, Any]:
        """Create or append a dated entry inside `03_Diario/YYYY-MM-DD.md` without duplicates."""
        target_day = (note_date or "").strip() or date.today().isoformat()
        rel_path = f"03_Diario/{_slugify(target_day)}.md"
        clean_tags = _normalize_tags(["diario", *(tags or [])])
        target = self._resolve_safe_path(rel_path)

        if target.exists() and target.is_file():
            return self.append_or_edit_note(
                relative_path=rel_path,
                section_content=entry,
                section_title=section_title,
                mode="append_dated_section",
                tags=clean_tags,
            )

        heading = f"## {section_title.strip()}\n\n" if section_title.strip() else ""
        return self.create_note(
            folder="03_Diario",
            title=target_day,
            content=f"{heading}{entry.strip()}",
            tags=clean_tags,
            summary=f"Bitácora diaria del {target_day}.",
            force_new=True,
        )

    def upsert_note(
        self,
        folder: str,
        title: str,
        content: str,
        tags: list[str] | None = None,
        summary: str = "",
        mode: str = "append_dated_section",
        list_section: str = "",
        accept_loss: bool = False,
    ) -> dict[str, Any]:
        """Create or update a note in one call with a deterministic ADD/UPDATE/NOOP decision.

        UPDATE only on an exact entity match (same path, or same normalized title/alias —
        preferring the requested folder). Anything fuzzy is a new note: a fuzzy merge is
        how `Entrenos_2026-12` used to end up inside `Entrenos_2026-11`.
        """
        folder_clean = _sanitize_folder_path(folder) or "00_Inbox"
        if current_origin() == ORIGIN_AGENT and not is_agent_zone(folder_clean):
            folder_clean = f"{AGENT_ZONE}/{folder_clean}"
        clean_title = _slugify(title.removesuffix(".md"))
        clean_tags = _normalize_tags(tags)
        mode = mode if mode in {"append_dated_section", "replace_body", "append_to_list"} else "append_dated_section"

        candidate_rel = f"{folder_clean}/{clean_title}.md"
        candidate_path = self._resolve_safe_path(candidate_rel)
        if (blocked := self._skills_write_block(candidate_path)) is not None:
            return blocked
        existing_rel = candidate_rel if candidate_path.is_file() else None
        if existing_rel is None:
            hits = self._find_entity(clean_title, folder_clean, include_agent_zone=current_origin() == ORIGIN_AGENT)
            same_folder = [h for h in hits if h.rsplit("/", 1)[0] == folder_clean]
            if same_folder or (len(hits) == 1 and mode == "append_to_list"):
                existing_rel = (same_folder or hits)[0]
                if mode == "replace_body" and existing_rel != candidate_rel:
                    mode = "append_dated_section"  # never wipe a note we only matched by title

        if existing_rel is not None:
            res = self.append_or_edit_note(
                relative_path=existing_rel,
                section_content=content,
                section_title=list_section,
                mode=mode,
                tags=clean_tags,
                summary=summary or None,
                accept_loss=accept_loss,
            )
            res.setdefault("decision", "NOOP" if res.get("status") == "noop" else "UPDATE")
            return res

        if mode == "append_to_list":
            items = [ln for ln in content.splitlines() if ln.strip()]
            body, _ = append_list_items("", list_section or "Lista", items)
            content = body
        res = self.create_note(
            folder=folder_clean,
            title=clean_title,
            content=content,
            tags=clean_tags,
            summary=summary,
            force_new=True,
        )
        res.setdefault("decision", "ADD")
        return res

    _ALLOWED_ASSET_EXTS = frozenset({".webp", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".ogg", ".mp3", ".m4a", ".wav"})

    def resolve_asset_file(self, asset_path: str) -> Path | None:
        """Resolve a safe vault asset path (relative path or Obsidian bare filename inside `_assets/`)."""
        cleaned = (asset_path or "").strip().lstrip("/").replace("\\", "/")
        if not cleaned or ".." in Path(cleaned).parts:
            raise ValueError("Ruta de recurso no permitida.")

        candidate = (self.vault_path / cleaned).resolve()
        if candidate.is_file() and candidate.suffix.lower() in self._ALLOWED_ASSET_EXTS:
            if candidate == self.vault_path or self.vault_path not in candidate.parents:
                raise ValueError("Ruta fuera del vault.")
            return candidate

        # Support bare Obsidian wikilink embed names like ![[2026-12-10-pizarra.webp]]
        assets_dir = (self.vault_path / "_assets").resolve()
        if "/" not in cleaned and assets_dir.exists():
            matches = [
                p.resolve()
                for p in assets_dir.rglob(cleaned)
                if p.is_file() and p.suffix.lower() in self._ALLOWED_ASSET_EXTS
            ]
            if matches:
                resolved = matches[0]
                if self.vault_path in resolved.parents:
                    return resolved
        return None

    def _compress_image_to_webp(self, src_path: Path, dest_dir: Path, base_name: str) -> Path:
        from PIL import Image, ImageOps

        dest = dest_dir / f"{base_name}.webp"
        with Image.open(src_path) as img:
            transposed = ImageOps.exif_transpose(img)
            if transposed.mode not in ("RGB", "RGBA"):
                transposed = transposed.convert("RGB")
            transposed.thumbnail((1200, 1200), Image.Resampling.LANCZOS)
            stripped = Image.new(transposed.mode, transposed.size)
            stripped.paste(transposed)
            stripped.save(dest, format="WEBP", quality=80, method=4)
        return dest

    def _compress_audio_to_ogg(self, src_path: Path, dest_dir: Path, base_name: str) -> Path:
        ogg_dest = dest_dir / f"{base_name}.ogg"
        res = subprocess.run(
            ["ffmpeg", "-y", "-i", str(src_path), "-c:a", "libopus", "-b:a", "56k", "-vn", str(ogg_dest)],
            capture_output=True,
            text=True,
            timeout=45,
        )
        if res.returncode == 0 and ogg_dest.exists() and ogg_dest.stat().st_size > 0:
            return ogg_dest

        m4a_dest = dest_dir / f"{base_name}.m4a"
        res_m4a = subprocess.run(
            ["ffmpeg", "-y", "-i", str(src_path), "-c:a", "aac", "-b:a", "64k", "-vn", str(m4a_dest)],
            capture_output=True,
            text=True,
            timeout=45,
        )
        if res_m4a.returncode == 0 and m4a_dest.exists() and m4a_dest.stat().st_size > 0:
            return m4a_dest

        if src_path.suffix.lower() in {".ogg", ".m4a", ".mp3"}:
            fallback = dest_dir / f"{base_name}{src_path.suffix.lower()}"
            shutil.copy2(src_path, fallback)
            return fallback
        raise RuntimeError(f"No se pudo comprimir el audio con ffmpeg: {res.stderr[-250:]}")

    def _resolve_existing_or_new_note_path(self, note_path: str) -> tuple[str, bool]:
        raw = (note_path or "").strip().replace("\\", "/").lstrip("/")
        if not raw:
            raise ValueError("Debes indicar la nota destino (`note_path`).")
        with_ext = raw if raw.lower().endswith(".md") else f"{raw}.md"
        candidate = self._resolve_safe_path(with_ext)
        if candidate.exists() and candidate.is_file():
            return candidate.relative_to(self.vault_path).as_posix(), True

        stem_target = Path(with_ext).stem.lower()
        slug_target = _slugify(Path(with_ext).stem)
        for existing in self._iter_markdown_files():
            rel_lower = existing.relative_to(self.vault_path).as_posix().lower()
            if rel_lower == with_ext.lower() or existing.stem.lower() == stem_target or _slugify(existing.stem) == slug_target:
                return existing.relative_to(self.vault_path).as_posix(), True

        if "/" not in with_ext:
            with_ext = f"00_Inbox/{with_ext}"
        return with_ext, False

    def attach_media_to_note(
        self,
        note_path: str,
        media_id: str,
        caption: str = "",
        section: str = "",
        include_analysis: bool = True,
    ) -> dict[str, Any]:
        """Compress a staged image/audio into `_assets/YYYY-MM/` and embed `![[...]]` + callout inside a note."""
        if self.media_staging is None:
            return {"status": "error", "message": "El buzón temporal media_staging no está habilitado."}

        item = self.media_staging.get_media(media_id)
        if item is None:
            return {"status": "not_found", "message": f"No encontré el adjunto `{media_id}` o ha caducado (>24h)."}

        today = date.today()
        month_dir = (self.vault_path / "_assets" / today.strftime("%Y-%m")).resolve()
        month_dir.mkdir(parents=True, exist_ok=True)

        desc_hint = caption or Path(item.original_name).stem or item.kind
        slug = _slugify(desc_hint)[:40].strip("-") or item.kind
        base_name = f"{today.isoformat()}-{slug}"
        # Avoid filename collision if same slug is attached twice on the same day
        suffix_idx = 1
        candidate_stem = base_name
        while any((month_dir / f"{candidate_stem}{ext}").exists() for ext in (".webp", ".ogg", ".m4a", ".mp3")):
            suffix_idx += 1
            candidate_stem = f"{base_name}-{suffix_idx}"

        src_path = Path(item.temp_path)
        if item.kind == "image":
            saved_asset = self._compress_image_to_webp(src_path, month_dir, candidate_stem)
        else:
            saved_asset = self._compress_audio_to_ogg(src_path, month_dir, candidate_stem)

        asset_rel = saved_asset.relative_to(self.vault_path).as_posix()
        asset_name = saved_asset.name

        embed_lines = [f"![[{asset_name}]]"]
        if (caption or "").strip():
            embed_lines.append(f"*{caption.strip()}*")
        if include_analysis and item.ai_summary_or_transcript.strip():
            label = "Transcripción" if item.kind == "audio" else "Análisis visual"
            quoted = "\n".join(f"> {line}" if line.strip() else ">" for line in item.ai_summary_or_transcript.strip().splitlines())
            embed_lines.append(f"> [!note]- {label}\n{quoted}")
        block = "\n".join(embed_lines)

        resolved_note_rel, exists = self._resolve_existing_or_new_note_path(note_path)
        if not exists:
            folder_part = Path(resolved_note_rel).parent.as_posix()
            title_part = Path(resolved_note_rel).stem.replace("-", " ").title()
            heading = f"## {section.strip()}\n\n" if section.strip() else ""
            res = self.create_note(
                folder="" if folder_part == "." else folder_part,
                title=title_part,
                content=f"{heading}{block}",
                tags=[item.kind, "adjunto"],
                summary=caption.strip() or f"Adjunto {item.kind} incorporado",
                force_new=True,
            )
            final_note = str(res.get("path") or resolved_note_rel)
        else:
            target = self._resolve_safe_path(resolved_note_rel)
            pre_commit = self._git_backup_before_write(f"attach media {asset_name} -> {resolved_note_rel}")
            raw = target.read_text(encoding="utf-8", errors="replace")
            meta, body = _parse_frontmatter(raw)
            meta["updated"] = today.isoformat()
            clean_section = (section or "").strip()
            inserted_under_existing = False
            if clean_section:
                sec_pat = re.compile(rf"(^##\s+{re.escape(clean_section)}\b[^\n]*$)", re.IGNORECASE | re.MULTILINE)
                match = sec_pat.search(body)
                if match:
                    pos = match.end()
                    body = f"{body[:pos]}\n\n{block}{body[pos:]}"
                    inserted_under_existing = True
            if not inserted_under_existing:
                heading = f"## {today.isoformat()}" + (f" — {clean_section}" if clean_section else "")
                body = f"{body.rstrip()}\n\n{heading}\n\n{block}"
            target.write_text(_render_markdown(meta, body), encoding="utf-8")
            self._git_commit_if_dirty(f"librarian: attach {asset_name} to {resolved_note_rel}")
            self._refresh_note_embedding(resolved_note_rel)
            final_note = resolved_note_rel
            _ = pre_commit

        return {
            "status": "attached",
            "note_path": final_note,
            "asset_path": asset_rel,
            "asset_filename": asset_name,
            "media_id": item.media_id,
            "kind": item.kind,
            "compressed_bytes": saved_asset.stat().st_size,
            "embed_markdown": f"![[{asset_name}]]",
        }

    def build_tools(self) -> list[ToolSpec]:
        """Expose Librarian + Semantic Linking tools as provider-agnostic ToolSpecs."""
        return [
            ToolSpec(
                name="upsert_note",
                description=(
                    "Crea o actualiza una nota en 1 paso. Actualiza solo si ya existe una nota con ese mismo título "
                    "(en esa carpeta o con alias); si no, crea una nueva. Para añadir elementos a una lista existente usa "
                    "mode='append_to_list'. Lo que escribes por petición del usuario queda marcado como origen 'pedido'."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "folder": {
                            "type": "string",
                            "description": "Carpeta destino (ej: 'Ideas', 'Recetas', 'Gimnasio', '01_Proyectos', '02_Areas', '00_Inbox').",
                        },
                        "title": {"type": "string", "description": "Título de la nota (sin .md)."},
                        "content": {"type": "string", "description": "Contenido Markdown a guardar o actualizar."},
                        "tags": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Etiquetas YAML en minúsculas para el grafo.",
                        },
                        "summary": {"type": "string", "description": "Resumen corto opcional para frontmatter."},
                        "mode": {
                            "type": "string",
                            "enum": ["append_dated_section", "append_to_list", "replace_body"],
                            "description": (
                                "Cómo actualizar si la nota ya existe: append_dated_section (por defecto, sección '## fecha'), "
                                "append_to_list (añade cada línea de `content` como elemento de la lista `list_section` sin duplicar: "
                                "listas de la compra, lecturas, ideas…) o replace_body (solo si el usuario pide reescribirla)."
                            ),
                        },
                        "list_section": {
                            "type": "string",
                            "description": "Encabezado de la lista donde insertar con append_to_list (ej. 'Pendientes'). Vacío = la última lista de la nota.",
                        },
                        "accept_loss": {
                            "type": "boolean",
                            "description": (
                                "Solo con replace_body: true únicamente si el usuario ya vio qué se perdería y lo aprobó. "
                                "Sin esto, una reescritura que encoge la nota o quita secciones se bloquea."
                            ),
                        },
                    },
                    "required": ["folder", "title", "content"],
                },
                func=self.upsert_note,
            ),
            ToolSpec(
                name="vault_overview",
                description=(
                    "Devuelve un mapa rápido del vault: conteo por carpeta, notas pendientes en 00_Inbox/, "
                    "notas huérfanas sin enlaces/tags y top de etiquetas."
                ),
                parameters={"type": "object", "properties": {}},
                func=self.vault_overview,
            ),
            ToolSpec(
                name="append_daily_note",
                description=(
                    "Añade una entrada en el diario de hoy (03_Diario/AAAA-MM-DD.md), creándolo si no existe "
                    "o añadiendo sección si ya existe, sin duplicar archivos."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "entry": {"type": "string", "description": "Texto Markdown de la entrada diaria."},
                        "section_title": {"type": "string", "description": "Subtítulo opcional de la entrada."},
                        "tags": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Etiquetas opcionales en minúsculas.",
                        },
                        "note_date": {"type": "string", "description": "Fecha AAAA-MM-DD opcional (por defecto hoy)."},
                    },
                    "required": ["entry"],
                },
                func=self.append_daily_note,
            ),
            ToolSpec(
                name="list_notes",
                description="Lista las notas Markdown del vault de Obsidian, sus carpetas disponibles o una carpeta concreta.",
                parameters={
                    "type": "object",
                    "properties": {
                        "folder": {
                            "type": "string",
                            "description": "Carpeta opcional (ej: 'Recetas', 'Gimnasio', '01_Proyectos', '02_Areas', '03_Diario'). Vacío = todo el vault.",
                        }
                    },
                },
                func=self.list_notes,
            ),
            ToolSpec(
                name="list_tags",
                description="Lista todas las etiquetas (#tags y YAML tags) usadas en el vault y cuántas notas tiene cada una.",
                parameters={"type": "object", "properties": {}},
                func=self.list_tags,
            ),
            ToolSpec(
                name="search_notes",
                description="Busca notas por palabras clave, título, etiquetas YAML, resumen y contenido.",
                parameters={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Palabras clave o tema a buscar."},
                        "folders": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Carpetas opcionales donde restringir la búsqueda (ej: ['Recetas', '01_Proyectos']).",
                        },
                    },
                    "required": ["query"],
                },
                func=self.search_notes,
            ),
            ToolSpec(
                name="read_note",
                description="Lee el contenido completo y frontmatter YAML de una nota por su ruta relativa.",
                parameters={
                    "type": "object",
                    "properties": {
                        "relative_path": {
                            "type": "string",
                            "description": "Ruta relativa dentro del vault, ej: 'Recetas/Pollo al curry.md'.",
                        }
                    },
                    "required": ["relative_path"],
                },
                func=self.read_note,
            ),
            ToolSpec(
                name="create_note",
                description=(
                    "Crea una nota nueva usando la plantilla YAML (_templates/nota_base.md) tras backup Git. "
                    "Acepta carpetas dinámicas por tema ('Recetas', 'Gimnasio', 'Ideas', 'Recordatorios', etc.) "
                    "o las clásicas ('00_Inbox', '01_Proyectos', '02_Areas', '03_Diario')."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "folder": {
                            "type": "string",
                            "description": "Carpeta destino dinámica o clásica (ej: 'Recetas', 'Gimnasio', 'Ideas', '01_Proyectos', '02_Areas', '03_Diario', '00_Inbox').",
                        },
                        "title": {"type": "string", "description": "Título de la nota (en 03_Diario usa AAAA-MM-DD)."},
                        "content": {"type": "string", "description": "Contenido en Markdown."},
                        "tags": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Lista de etiquetas YAML en minúsculas para conectar en el grafo.",
                        },
                        "summary": {"type": "string", "description": "Resumen breve para el frontmatter YAML."},
                        "force_new": {
                            "type": "boolean",
                            "description": "Solo true si el usuario pide explícitamente crear un archivo nuevo distinto a los existentes.",
                        },
                    },
                    "required": ["folder", "title", "content"],
                },
                func=self.create_note,
            ),
            ToolSpec(
                name="append_or_edit_note",
                description=(
                    "Actualiza una nota existente añadiendo una sección con la fecha actual (## AAAA-MM-DD) "
                    "o editando su contenido tras ejecutar backup automático en Git."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "relative_path": {"type": "string", "description": "Ruta relativa de la nota existente."},
                        "section_content": {"type": "string", "description": "Contenido Markdown a añadir o reemplazar."},
                        "section_title": {"type": "string", "description": "Subtítulo tras la fecha, o encabezado de la lista en append_to_list."},
                        "mode": {
                            "type": "string",
                            "enum": ["append_dated_section", "append_to_list", "replace_body"],
                            "description": (
                                "append_dated_section (por defecto), append_to_list (cada línea es un elemento nuevo de la lista "
                                "bajo `section_title`, sin duplicados) o replace_body (reescritura completa, solo si el usuario lo pide)."
                            ),
                        },
                        "tags": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Etiquetas adicionales a fusionar en el frontmatter.",
                        },
                        "summary": {"type": "string", "description": "Nuevo resumen opcional para el frontmatter."},
                        "accept_loss": {
                            "type": "boolean",
                            "description": (
                                "Solo con replace_body: true únicamente si el usuario ya vio qué se perdería y lo aprobó. "
                                "Sin esto, una reescritura que encoge la nota o quita secciones se bloquea."
                            ),
                        },
                    },
                    "required": ["relative_path", "section_content"],
                },
                func=self.append_or_edit_note,
            ),
            ToolSpec(
                name="organize_or_move_note",
                description="Mueve o reclasifica una nota a otra carpeta (ej: de 00_Inbox a Recetas o Gimnasio) con backup Git.",
                parameters={
                    "type": "object",
                    "properties": {
                        "source_path": {"type": "string", "description": "Ruta relativa actual de la nota."},
                        "target_folder": {"type": "string", "description": "Carpeta destino (ej: 'Recetas', 'Gimnasio', '01_Proyectos')."},
                        "new_title": {"type": "string", "description": "Nuevo título opcional del archivo sin .md."},
                    },
                    "required": ["source_path", "target_folder"],
                },
                func=self.organize_or_move_note,
            ),
            ToolSpec(
                name="delete_note",
                description=(
                    "Borra una nota del vault: la mueve a la papelera de Obsidian (`.trash/`), recuperable. Úsala cuando "
                    "el usuario pida borrar/eliminar una nota (no la muevas con organize_or_move_note). Pide confirmación: "
                    "primero devuelve una vista previa (ruta y primeras líneas) y solo se borra cuando el usuario aprueba."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "relative_path": {"type": "string", "description": "Ruta relativa de la nota (ej. 'Ideas/app-recetas.md')."},
                        "confirmed": {"type": "boolean", "description": "False para pedir confirmación; true solo si el usuario ya aprobó."},
                    },
                    "required": ["relative_path"],
                },
                func=self.delete_note,
            ),
            ToolSpec(
                name="find_semantic_candidates",
                description=(
                    "Etapa 1 del enlazado semántico: calcula similitud por embeddings y devuelve las notas más afines "
                    "a una nota o consulta. Tras llamarla, debes leer ambas notas con read_note para juzgar si enlazarlas."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "note_path": {"type": "string", "description": "Ruta relativa de la nota base a comparar."},
                        "query": {"type": "string", "description": "Texto alternativo si aún no tienes ruta de nota."},
                        "top_k": {"type": "integer", "description": "Número máximo de candidatas a devolver (por defecto 5)."},
                    },
                },
                func=self.find_semantic_candidates,
            ),
            ToolSpec(
                name="link_notes",
                description=(
                    "Etapa 2 del enlazado semántico: crea enlaces [[wikilink]] (por defecto bidireccionales) "
                    "y añade etiquetas compartidas entre dos notas después de haber leído y verificado ambas."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "source_path": {"type": "string", "description": "Ruta relativa de la primera nota."},
                        "target_path": {"type": "string", "description": "Ruta relativa de la segunda nota."},
                        "reason": {"type": "string", "description": "Motivo breve de la conexión conceptual."},
                        "shared_tags": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Etiquetas comunes opcionales para reforzar la conexión en el grafo.",
                        },
                        "bidirectional": {
                            "type": "boolean",
                            "description": "Si true (por defecto), añade [[wikilink]] en ambos sentidos.",
                        },
                    },
                    "required": ["source_path", "target_path"],
                },
                func=self.link_notes,
            ),
            ToolSpec(
                name="attach_media_to_note",
                description=(
                    "Comprime una imagen (WebP máx 1200px) o audio (OGG Opus) del buzón temporal (`media_id`), "
                    "lo guarda en `_assets/YYYY-MM/` e incrusta `![[archivo]]` + análisis/transcripción en la nota."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "note_path": {"type": "string", "description": "Ruta o nombre de la nota de Obsidian (ej. '01_Proyectos/Reforma.md' o 'Gimnasio')."},
                        "media_id": {"type": "string", "description": "Identificador `med_...` del adjunto reciente en media_staging."},
                        "caption": {"type": "string", "description": "Pie descriptivo opcional (usado también para nombrar el archivo)."},
                        "section": {"type": "string", "description": "Sección opcional (ej. 'Adjuntos' o 'Pizarra') donde insertarlo."},
                        "include_analysis": {"type": "boolean", "description": "Si true (defecto), añade callout plegable con el análisis visual o transcripción."},
                    },
                    "required": ["note_path", "media_id"],
                },
                func=self.attach_media_to_note,
            ),
        ]
