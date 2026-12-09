"""Obsidian Vault tools with automatic structure initialization and Git backup commits."""

from __future__ import annotations

import logging
import re
import subprocess
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from src.core.interfaces import ToolSpec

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
tags: []
updated: "{{date}}"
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


class ObsidianVaultService:
    """Manages `/app/vault_demo` initialization, Git snapshots, and CRUD tools."""

    def __init__(
        self,
        vault_path: Path,
        git_user_name: str = "Agente Obsidian",
        git_user_email: str = "agente@local.demo",
    ) -> None:
        self.vault_path = Path(vault_path).resolve()
        self.git_user_name = git_user_name
        self.git_user_email = git_user_email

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
        return {"folder": folder or "(todo el vault)", "count": len(notes), "notes": notes}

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
        """Create a new note from `_templates/nota_base.md` after checking `01_Proyectos` and `02_Areas`."""
        folder_clean = folder.strip().strip("/\\")
        if folder_clean not in {"00_Inbox", "01_Proyectos", "02_Areas", "03_Diario"}:
            return {
                "status": "error",
                "message": "La carpeta debe ser una de: 00_Inbox, 01_Proyectos, 02_Areas, 03_Diario.",
            }

        # Mandatory rule: search 01_Proyectos and 02_Areas by title, tags and content before creating
        if not force_new:
            topic_query = " ".join([title, *(tags or [])]).strip()
            existing = self.search_notes(topic_query, folders=["01_Proyectos", "02_Areas"])
            strong_matches = [m for m in existing["matches"] if m["score"] >= 4]
            if strong_matches:
                return {
                    "status": "existing_note_found",
                    "matches": strong_matches[:5],
                    "message": (
                        "Ya existe una nota relacionada en 01_Proyectos o 02_Areas. "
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
        meta["tags"] = tags if tags is not None else []
        meta["updated"] = today
        meta["summary"] = summary or f"Nota sobre {title.strip()}"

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

        return {
            "status": "created",
            "path": rel,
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

        existing_tags = list(meta.get("tags") or [])
        if tags:
            for tag in tags:
                if tag not in existing_tags:
                    existing_tags.append(tag)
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

        return {
            "status": "updated",
            "path": rel,
            "updated": today,
            "pre_edit_backup_commit": pre_commit,
            "commit": post_commit,
        }

    def build_tools(self) -> list[ToolSpec]:
        """Expose the 5 Librarian tools as provider-agnostic ToolSpecs."""
        return [
            ToolSpec(
                name="list_notes",
                description="Lista las notas Markdown del vault de Obsidian o de una carpeta concreta.",
                parameters={
                    "type": "object",
                    "properties": {
                        "folder": {
                            "type": "string",
                            "description": "Carpeta opcional (00_Inbox, 01_Proyectos, 02_Areas, 03_Diario). Vacío = todo el vault.",
                        }
                    },
                },
                func=self.list_notes,
            ),
            ToolSpec(
                name="search_notes",
                description="Busca notas por título, etiquetas YAML, resumen y contenido.",
                parameters={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Palabras clave o tema a buscar."},
                        "folders": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Carpetas opcionales donde restringir la búsqueda (ej: ['01_Proyectos', '02_Areas']).",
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
                            "description": "Ruta relativa dentro del vault, ej: '02_Areas/Finanzas.md'.",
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
                    "Antes comprueba automáticamente si ya existe una nota sobre el tema en 01_Proyectos o 02_Areas."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "folder": {
                            "type": "string",
                            "enum": ["00_Inbox", "01_Proyectos", "02_Areas", "03_Diario"],
                            "description": "Carpeta destino dentro del vault.",
                        },
                        "title": {"type": "string", "description": "Título de la nota (en 03_Diario usa AAAA-MM-DD)."},
                        "content": {"type": "string", "description": "Contenido en Markdown."},
                        "tags": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Lista de etiquetas YAML.",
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
        ]
