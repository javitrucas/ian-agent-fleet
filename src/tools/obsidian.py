"""Obsidian Vault tools with automatic structure initialization and Git backup commits."""

from __future__ import annotations

import hashlib
import logging
import re
import shutil
import subprocess
from datetime import date
from pathlib import Path
from typing import Any, Callable

import yaml

from src.core.embeddings import cosine_similarity, local_semantic_vector
from src.core.interfaces import ToolSpec
from src.core.media_staging import MediaStagingService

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

_STOPWORDS = {
    "el", "la", "los", "las", "un", "una", "unos", "unas", "de", "del", "al",
    "en", "con", "por", "para", "sobre", "sobre", "nota", "notas", "proyecto",
    "area", "área", "crea", "crear", "nueva", "nuevo", "añade", "añadir", "que",
    "como", "mis", "mi", "tu", "sus", "sobre", "hoy", "the", "and", "for",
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
    dumped = yaml.safe_dump(meta, allow_unicode=True, sort_keys=False).strip()
    return f"---\n{dumped}\n---\n\n{body.rstrip()}\n"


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
    ) -> None:
        self.vault_path = Path(vault_path).resolve()
        self.git_user_name = git_user_name
        self.git_user_email = git_user_email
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

    def _git_commit_if_dirty(self, message: str) -> str | None:
        """Run `git add . && git commit` inside the vault whenever there are pending changes."""
        self._ensure_git_identity()
        self._run_git("add", ".", check=True)
        status = self._run_git("status", "--porcelain", check=True)
        if not status.stdout.strip():
            return None
        self._run_git("commit", "-m", message, check=True)
        rev = self._run_git("rev-parse", "--short", "HEAD", check=False)
        return rev.stdout.strip() or "committed"

    def _git_backup_before_write(self, action_label: str) -> str | None:
        """Mandatory pre-edit backup commit inside `/app/vault_demo`."""
        return self._git_commit_if_dirty(f"backup: pre-edit snapshot ({action_label})")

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
            meta, _ = _parse_frontmatter(path.read_text(encoding="utf-8", errors="replace"))
            notes.append(
                {
                    "path": rel,
                    "tags": meta.get("tags", []),
                    "updated": str(meta.get("updated", "")),
                    "summary": str(meta.get("summary", "")),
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
        inline_tag_re = re.compile(r"(?:^|\s)#([A-Za-z0-9_áéíóúñÁÉÍÓÚÑ-]+)")
        tag_map: dict[str, list[str]] = {}
        for path in self._iter_markdown_files():
            rel = path.relative_to(self.vault_path).as_posix()
            if rel.startswith("_templates/"):
                continue
            raw_text = path.read_text(encoding="utf-8", errors="replace")
            meta, body = _parse_frontmatter(raw_text)
            fm_tags = [str(t).strip().lower() for t in (meta.get("tags") or []) if str(t).strip()]
            body_tags = [m.group(1).strip().lower() for m in inline_tag_re.finditer(body)]
            for tag in sorted(set(fm_tags) | set(body_tags)):
                tag_map.setdefault(tag, []).append(rel)

        sorted_tags = [
            {"tag": tag, "count": len(paths), "notes": paths}
            for tag, paths in sorted(tag_map.items(), key=lambda kv: (-len(kv[1]), kv[0]))
        ]
        return {"total_tags": len(sorted_tags), "tags": sorted_tags}

    def get_notes_graph(self, folder: str = "") -> dict[str, Any]:
        """Build an Obsidian-style graph linking notes by shared tags and [[wikilinks]]."""
        folders = [folder] if folder.strip() else None
        wikilink_re = re.compile(r"\[\[([^\]|#]+)(?:[|#][^\]]*)?\]\]")
        inline_tag_re = re.compile(r"(?:^|\s)#([A-Za-z0-9_áéíóúñÁÉÍÓÚÑ-]+)")

        raw_nodes: list[dict[str, Any]] = []
        stem_to_id: dict[str, str] = {}
        links_by_note: dict[str, list[str]] = {}
        tag_counts: dict[str, int] = {}

        for path in self._iter_markdown_files(folders):
            rel = path.relative_to(self.vault_path).as_posix()
            if rel.startswith("_templates/"):
                continue
            raw_text = path.read_text(encoding="utf-8", errors="replace")
            meta, body = _parse_frontmatter(raw_text)

            fm_tags = [str(t).strip().lower() for t in (meta.get("tags") or []) if str(t).strip()]
            body_tags = [m.group(1).strip().lower() for m in inline_tag_re.finditer(body)]
            merged_tags = sorted(set(fm_tags) | set(body_tags))
            for t in merged_tags:
                tag_counts[t] = tag_counts.get(t, 0) + 1

            top_folder = rel.split("/")[0] if "/" in rel else "(raíz)"
            title = path.stem.replace("_", " ")
            raw_nodes.append(
                {
                    "id": rel,
                    "title": title,
                    "folder": top_folder,
                    "tags": merged_tags,
                    "updated": str(meta.get("updated", "")),
                    "summary": str(meta.get("summary", "")),
                    "degree": 0,
                }
            )
            stem_to_id[path.stem.strip().lower()] = rel
            stem_to_id[title.strip().lower()] = rel
            stem_to_id[rel.lower()] = rel
            links_by_note[rel] = [m.group(1).strip().lower() for m in wikilink_re.finditer(body)]

        edges: list[dict[str, Any]] = []
        seen_pairs: set[tuple[str, str]] = set()
        degree_map: dict[str, int] = {n["id"]: 0 for n in raw_nodes}

        # 1. Wikilink edges
        for node in raw_nodes:
            src = node["id"]
            for target_key in links_by_note.get(src, []):
                dst = stem_to_id.get(target_key) or stem_to_id.get(f"{target_key}.md")
                if not dst or dst == src:
                    continue
                pair = (min(src, dst), max(src, dst))
                if pair in seen_pairs:
                    continue
                seen_pairs.add(pair)
                shared = sorted(set(node["tags"]) & set(next(n["tags"] for n in raw_nodes if n["id"] == dst)))
                edges.append({"source": pair[0], "target": pair[1], "kind": "wikilink", "shared_tags": shared, "weight": 2})
                degree_map[pair[0]] += 1
                degree_map[pair[1]] += 1

        # 2. Shared-tag edges
        for i in range(len(raw_nodes)):
            a = raw_nodes[i]
            tags_a = set(a["tags"])
            if not tags_a:
                continue
            for j in range(i + 1, len(raw_nodes)):
                b = raw_nodes[j]
                shared = sorted(tags_a & set(b["tags"]))
                if not shared:
                    continue
                pair = (min(a["id"], b["id"]), max(a["id"], b["id"]))
                if pair in seen_pairs:
                    continue
                seen_pairs.add(pair)
                edges.append(
                    {
                        "source": pair[0],
                        "target": pair[1],
                        "kind": "tag",
                        "shared_tags": shared,
                        "weight": len(shared),
                    }
                )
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
        return {
            "status": "ok",
            "path": path.relative_to(self.vault_path).as_posix(),
            "frontmatter": meta,
            "content": body,
        }

    def create_note(
        self,
        folder: str,
        title: str,
        content: str,
        tags: list[str] | None = None,
        summary: str = "",
        force_new: bool = False,
    ) -> dict[str, Any]:
        """Create a new note from `_templates/nota_base.md` in any valid folder after checking duplicates."""
        try:
            folder_clean = _sanitize_folder_path(folder)
        except ValueError as exc:
            return {"status": "error", "message": str(exc)}

        if not folder_clean:
            return {
                "status": "error",
                "message": "Debes indicar una carpeta destino (ej: '00_Inbox', 'Recetas', 'Gimnasio', 'Ideas', '01_Proyectos', '02_Areas', '03_Diario').",
            }

        # Mandatory rule: search 01_Proyectos, 02_Areas, and target folder before creating
        if not force_new:
            topic_query = " ".join([title, *(tags or [])]).strip()
            search_folders = list(dict.fromkeys(["01_Proyectos", "02_Areas", folder_clean]))
            existing = self.search_notes(topic_query, folders=search_folders)
            strong_matches = [m for m in existing["matches"] if m["score"] >= 4]
            if strong_matches:
                return {
                    "status": "existing_note_found",
                    "matches": strong_matches[:5],
                    "message": (
                        "Ya existe una nota relacionada en el vault. "
                        "Usa `append_or_edit_note` para actualizarla añadiendo una sección con fecha "
                        "en lugar de duplicarla (o indica force_new=true solo si es un tema distinto)."
                    ),
                }

        today = date.today().isoformat()
        filename = f"{today}.md" if folder_clean == "03_Diario" and not re.match(r"^\d{4}-\d{2}-\d{2}$", title.strip()) else f"{_slugify(title)}.md"
        target = self._resolve_safe_path(f"{folder_clean}/{filename}")
        if target.exists():
            return {
                "status": "already_exists",
                "path": target.relative_to(self.vault_path).as_posix(),
                "message": "El archivo ya existe; usa `append_or_edit_note` para añadir una sección con fecha.",
            }

        pre_commit = self._git_backup_before_write(f"create {folder_clean}/{filename}")

        template_path = self.vault_path / BASE_TEMPLATE_REL
        template_raw = template_path.read_text(encoding="utf-8") if template_path.exists() else BASE_TEMPLATE_CONTENT
        meta, body_tpl = _parse_frontmatter(template_raw)
        clean_tags = [str(t).strip().lower() for t in (tags or []) if str(t).strip()]
        clean_title_str = title.strip()
        meta["title"] = clean_title_str
        meta.setdefault("created", today)
        meta["tags"] = list(dict.fromkeys(clean_tags))
        meta["updated"] = today
        meta["area"] = folder_clean.split("/", 1)[0]
        meta.setdefault("status", "activo")
        meta["summary"] = summary or f"Nota sobre {clean_title_str}"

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
        post_commit = self._git_commit_if_dirty(f"librarian: create {rel}")
        self._refresh_note_embedding(rel)

        return {
            "status": "created",
            "path": rel,
            "folder": folder_clean,
            "pre_edit_backup_commit": pre_commit,
            "commit": post_commit,
        }

    def append_or_edit_note(
        self,
        relative_path: str,
        section_content: str,
        section_title: str = "",
        mode: str = "append_dated_section",
        tags: list[str] | None = None,
        summary: str | None = None,
    ) -> dict[str, Any]:
        """Update an existing note (default: append a dated section `## YYYY-MM-DD`) after Git backup."""
        target = self._resolve_safe_path(relative_path)
        if not target.exists() or not target.is_file():
            return {"status": "not_found", "path": relative_path}

        pre_commit = self._git_backup_before_write(f"edit {relative_path}")

        raw = target.read_text(encoding="utf-8", errors="replace")
        meta, body = _parse_frontmatter(raw)
        today = date.today().isoformat()

        existing_tags = _normalize_tags(meta.get("tags") or [])
        if tags:
            for cleaned_tag in _normalize_tags(tags):
                if cleaned_tag not in existing_tags:
                    existing_tags.append(cleaned_tag)
        meta["tags"] = existing_tags
        meta["updated"] = today
        if summary:
            meta["summary"] = summary
        elif "summary" not in meta:
            meta["summary"] = ""

        if mode == "replace_body":
            new_body = section_content.strip()
        else:
            heading = f"## {today}" + (f" — {section_title.strip()}" if section_title.strip() else "")
            new_body = f"{body.rstrip()}\n\n{heading}\n\n{section_content.strip()}"

        target.write_text(_render_markdown(meta, new_body), encoding="utf-8")
        rel = target.relative_to(self.vault_path).as_posix()
        post_commit = self._git_commit_if_dirty(f"librarian: update {rel}")
        self._refresh_note_embedding(rel)

        return {
            "status": "updated",
            "path": rel,
            "updated": today,
            "pre_edit_backup_commit": pre_commit,
            "commit": post_commit,
        }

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
        if dst.exists() and dst != src:
            return {
                "status": "already_exists",
                "target_path": dst.relative_to(self.vault_path).as_posix(),
                "message": "Ya existe una nota con ese nombre en la carpeta destino.",
            }

        old_rel = src.relative_to(self.vault_path).as_posix()
        pre_commit = self._git_backup_before_write(f"move {old_rel} -> {folder_clean}")
        dst.parent.mkdir(parents=True, exist_ok=True)
        src.rename(dst)
        new_rel = dst.relative_to(self.vault_path).as_posix()
        post_commit = self._git_commit_if_dirty(f"librarian: move {old_rel} -> {new_rel}")
        self._refresh_note_embedding(new_rel)

        return {
            "status": "moved",
            "old_path": old_rel,
            "new_path": new_rel,
            "folder": folder_clean,
            "pre_edit_backup_commit": pre_commit,
            "commit": post_commit,
        }

    def _compute_embedding(self, text: str) -> list[float]:
        if self.embed_fn is not None:
            try:
                vec = self.embed_fn(text)
                if vec:
                    return [float(x) for x in vec]
            except Exception as exc:
                logger.warning("embed_fn failed; falling back to local semantic vector: %s", exc)
        return local_semantic_vector(text)

    def _get_note_embedding(
        self,
        rel_path: str,
        raw_text: str,
        cached_map: dict[str, tuple[str, list[float]]] | None = None,
    ) -> list[float]:
        content_hash = hashlib.sha256(raw_text.encode("utf-8", errors="replace")).hexdigest()
        if cached_map and rel_path in cached_map:
            old_hash, old_vec = cached_map[rel_path]
            if old_hash == content_hash and old_vec:
                return old_vec
        meta, body = _parse_frontmatter(raw_text)
        tags_text = " ".join(str(t) for t in (meta.get("tags") or []))
        summary_text = str(meta.get("summary") or "")
        stem = Path(rel_path).stem
        embed_input = f"Titulo: {stem}\nTags: {tags_text}\nResumen: {summary_text}\n\n{body[:3000]}"
        vec = self._compute_embedding(embed_input)
        if self.db is not None and hasattr(self.db, "upsert_note_embedding"):
            try:
                self.db.upsert_note_embedding(rel_path, content_hash, vec)
            except Exception as exc:
                logger.debug("Could not cache note embedding for %s: %s", rel_path, exc)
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

    def find_semantic_candidates(
        self,
        note_path: str = "",
        query: str = "",
        top_k: int = 5,
    ) -> dict[str, Any]:
        """Stage 1 of Semantic Linking: rank candidate notes by embedding cosine similarity."""
        if not note_path.strip() and not query.strip():
            return {"status": "error", "message": "Indica `note_path` o `query` para buscar candidatas semánticas."}

        cached_map: dict[str, tuple[str, list[float]]] = {}
        if self.db is not None and hasattr(self.db, "get_note_embeddings_map"):
            try:
                cached_map = self.db.get_note_embeddings_map()
            except Exception as exc:
                logger.debug("Failed loading cached embeddings: %s", exc)

        source_rel = ""
        source_links: set[str] = set()
        wikilink_re = re.compile(r"\[\[([^\]|#]+)(?:[|#][^\]]*)?\]\]")

        if note_path.strip():
            src_path = self._resolve_safe_path(note_path)
            if not src_path.exists() or not src_path.is_file():
                return {"status": "not_found", "path": note_path}
            source_rel = src_path.relative_to(self.vault_path).as_posix()
            src_raw = src_path.read_text(encoding="utf-8", errors="replace")
            _, src_body = _parse_frontmatter(src_raw)
            source_links = {m.group(1).strip().lower() for m in wikilink_re.finditer(src_body)}
            query_vec = self._get_note_embedding(source_rel, src_raw, cached_map)
        else:
            query_vec = self._compute_embedding(query.strip())

        candidates: list[dict[str, Any]] = []
        for path in self._iter_markdown_files():
            rel = path.relative_to(self.vault_path).as_posix()
            if rel.startswith("_templates/") or rel == source_rel:
                continue
            raw_text = path.read_text(encoding="utf-8", errors="replace")
            meta, body = _parse_frontmatter(raw_text)
            vec = self._get_note_embedding(rel, raw_text, cached_map)
            sim = cosine_similarity(query_vec, vec)
            stem_lower = path.stem.strip().lower()
            already_linked = stem_lower in source_links or rel.lower() in source_links
            candidates.append(
                {
                    "path": rel,
                    "title": path.stem.replace("_", " "),
                    "folder": rel.split("/")[0] if "/" in rel else "(raíz)",
                    "tags": meta.get("tags", []),
                    "summary": str(meta.get("summary", "")),
                    "similarity": round(sim, 4),
                    "already_linked": already_linked,
                    "excerpt": body.strip()[:260],
                }
            )

        candidates.sort(key=lambda item: item["similarity"], reverse=True)
        limited = candidates[: max(1, min(int(top_k or 5), 15))]
        return {
            "status": "ok",
            "source_note": source_rel or None,
            "query": query or None,
            "candidates": limited,
            "instruction": (
                "ETAPA 2 OBLIGATORIA: Antes de crear cualquier enlace, llama a `read_note` sobre "
                "la nota origen y sobre las candidatas prometedoras, evalúa si existe relación conceptual "
                "real y solo entonces llama a `link_notes`."
            ),
        }

    def link_notes(
        self,
        source_path: str,
        target_path: str,
        reason: str = "",
        shared_tags: list[str] | None = None,
        bidirectional: bool = True,
    ) -> dict[str, Any]:
        """Stage 2 of Semantic Linking: persist verified [[wikilinks]] and shared tags between two notes."""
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
        pre_commit = self._git_backup_before_write(f"link {src_rel} <-> {dst_rel}")
        today = date.today().isoformat()
        clean_shared = _normalize_tags(shared_tags)

        def _inject_link(note_file: Path, link_stem: str) -> bool:
            raw = note_file.read_text(encoding="utf-8", errors="replace")
            meta, body = _parse_frontmatter(raw)
            changed = False

            existing_tags = _normalize_tags(meta.get("tags") or [])
            for tag in clean_shared:
                if tag not in existing_tags:
                    existing_tags.append(tag)
                    changed = True
            meta["tags"] = existing_tags
            meta["updated"] = today

            link_token = f"[[{link_stem}]]"
            if link_token.lower() not in body.lower():
                bullet = f"- {link_token}" + (f" — {reason.strip()}" if reason.strip() else "")
                if "## Notas relacionadas" in body:
                    pattern = re.compile(r"(## Notas relacionadas\s*\n)", re.IGNORECASE)
                    body = pattern.sub(rf"\1{bullet}\n", body, count=1)
                else:
                    body = f"{body.rstrip()}\n\n## Notas relacionadas\n\n{bullet}\n"
                changed = True

            if changed:
                note_file.write_text(_render_markdown(meta, body), encoding="utf-8")
            return changed

        src_updated = _inject_link(src, dst.stem)
        dst_updated = _inject_link(dst, src.stem) if bidirectional else False
        post_commit = self._git_commit_if_dirty(f"librarian: link {src_rel} <-> {dst_rel}")
        self._refresh_note_embedding(src_rel)
        if bidirectional:
            self._refresh_note_embedding(dst_rel)

        return {
            "status": "linked",
            "source_path": src_rel,
            "target_path": dst_rel,
            "bidirectional": bidirectional,
            "shared_tags_added": clean_shared,
            "source_updated": src_updated,
            "target_updated": dst_updated,
            "pre_edit_backup_commit": pre_commit,
            "commit": post_commit,
        }

    def vault_overview(self) -> dict[str, Any]:
        """Summarize vault folders, pending Inbox notes, orphan notes, and top tags for triage."""
        graph = self.get_notes_graph()
        folder_counts: dict[str, int] = {}
        inbox_notes: list[dict[str, Any]] = []
        orphan_notes: list[dict[str, Any]] = []

        for node in graph["nodes"]:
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
    ) -> dict[str, Any]:
        """Create or update a note atomically in a single tool call (saves 3+ LLM roundtrips)."""
        folder_clean = _sanitize_folder_path(folder) or "00_Inbox"
        clean_title = _slugify(title.removesuffix(".md"))
        clean_tags = _normalize_tags(tags)
        candidate_rel = f"{folder_clean}/{clean_title}.md"
        candidate_path = self._resolve_safe_path(candidate_rel)

        if candidate_path.exists() and candidate_path.is_file():
            return self.append_or_edit_note(
                relative_path=candidate_rel,
                section_content=content,
                section_title="",
                mode=mode if mode in {"append_dated_section", "replace_body"} else "append_dated_section",
                tags=clean_tags,
                summary=summary,
            )

        res = self.create_note(
            folder=folder_clean,
            title=clean_title,
            content=content,
            tags=clean_tags,
            summary=summary,
            force_new=False,
        )
        if res.get("status") == "existing_note_found" and res.get("matches"):
            existing_rel = str(res["matches"][0]["path"])
            return self.append_or_edit_note(
                relative_path=existing_rel,
                section_content=content,
                section_title="",
                mode=mode if mode in {"append_dated_section", "replace_body"} else "append_dated_section",
                tags=clean_tags,
                summary=summary,
            )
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
                    "Crea o actualiza automáticamente una nota en 1 solo paso: si ya existe en la carpeta o por tema "
                    "la actualiza (modo 'append_dated_section' o 'replace_body'), evitando llamadas previas extra."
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
                            "enum": ["append_dated_section", "replace_body"],
                            "description": "Cómo actualizar si la nota ya existe (por defecto append_dated_section; usa replace_body si pides reescribirla limpia).",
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
                        "section_title": {"type": "string", "description": "Subtítulo opcional tras la fecha."},
                        "mode": {
                            "type": "string",
                            "enum": ["append_dated_section", "replace_body"],
                            "description": "Modo de edición (por defecto append_dated_section).",
                        },
                        "tags": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Etiquetas adicionales a fusionar en el frontmatter.",
                        },
                        "summary": {"type": "string", "description": "Nuevo resumen opcional para el frontmatter."},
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
