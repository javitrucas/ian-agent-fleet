"""Skills: user-written procedures Ian loads on demand (Agent Skills format).

Layout inside the vault (``root`` = ``<vault>/_ian/Skills``)::

    <root>/<name>/SKILL.md        YAML frontmatter + Markdown body
    <root>/<name>/references/     optional, extra documents the body points to
    <root>/<name>/scripts/        optional, reference only (Ian never executes them)
    <root>/<name>/assets/         optional

``SKILL.md`` frontmatter follows https://agentskills.io/specification: ``name`` (<= 64 chars,
lowercase letters, digits and single hyphens, equal to the folder name) and ``description``
(<= 1024 chars). Other keys (``allowed-tools``, ``license``, ``metadata``...) are ignored: a skill
can never grant permissions.

Progressive disclosure keeps the prompt small: the system prompt only carries ``index_block()``
(name + short description per skill); the body is fetched by the model with ``cargar_skill`` when a
request matches. Invalid skills are skipped with a warning and never crash anything; parsed skills
are cached per file by (mtime, size) so editing a file in Obsidian takes effect on the next call.

Security: skills are instructions the model will follow, so only the human may create them. The
policy layer should keep agent tools from writing under ``_ian/Skills/``; ``cargar_skill`` and
``listar_skills`` are read-only and expose nothing outside the skills root (folder names are
validated against ``SKILL_NAME_RE``, so ``../`` and absolute paths never reach the filesystem).
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from src.core.interfaces import ToolSpec

logger = logging.getLogger(__name__)

SKILL_NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
MAX_NAME_CHARS = 64
MAX_DESCRIPTION_CHARS = 1024
MAX_BODY_CHARS = 20_000  # ~5000 tokens
INDEX_DESCRIPTION_CHARS = 300  # ~100 tokens per index line
EXTRA_DIRS = ("references", "scripts", "assets")
MAX_EXTRA_FILES = 50


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    body: str
    truncated: bool
    path: Path  # the SKILL.md file


def _parse_frontmatter(raw: str) -> tuple[dict[str, Any], str] | None:
    """Split ``---`` YAML frontmatter from the body; ``None`` when absent or not valid YAML."""
    text = raw.lstrip("﻿")
    if not (text.startswith("---\n") or text.startswith("---\r\n")):
        return None
    lines = text.splitlines(keepends=True)
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            block = "".join(lines[1:idx])
            try:
                data = yaml.safe_load(block) or {}
            except yaml.YAMLError:
                data = _lenient_pairs(block)  # e.g. an unquoted `description: Revisa: agenda` written in Obsidian
            if not isinstance(data, dict):
                return None
            return data, "".join(lines[idx + 1 :]).lstrip("\r\n")
    return None


def _lenient_pairs(block: str) -> dict[str, str]:
    """Fallback for frontmatter that is not valid YAML: one ``key: value`` per line, value taken verbatim."""
    out: dict[str, str] = {}
    for line in block.splitlines():
        match = re.match(r"^([A-Za-z_][\w-]*):\s*(.*)$", line)
        if match:
            value = match.group(2).strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            out[match.group(1)] = value
    return out


def _truncate_body(body: str) -> tuple[str, bool]:
    if len(body) <= MAX_BODY_CHARS:
        return body, False
    cut = body[:MAX_BODY_CHARS]
    newline = cut.rfind("\n")
    if newline > MAX_BODY_CHARS // 2:
        cut = cut[:newline]
    notice = f"\n\n[…skill truncada: se omiten {len(body) - len(cut)} caracteres. Resume o divide la skill en `references/`.]"
    return cut.rstrip() + notice, True


class SkillStore:
    """Reads and caches the skills under ``root`` (``<vault>/_ian/Skills``)."""

    def __init__(self, root: Path | str, vault_root: Path | str | None = None) -> None:
        self.root = Path(root)
        self.vault_root = Path(vault_root) if vault_root is not None else None
        # skill dir name -> ((mtime_ns, size), Skill | None); None caches "invalid" so we warn once per edit.
        self._cache: dict[str, tuple[tuple[int, int], Skill | None]] = {}

    # -- reading ---------------------------------------------------------
    def list_skills(self) -> list[Skill]:
        """All valid skills, sorted by name. Never raises."""
        try:
            entries = sorted(p for p in self.root.iterdir() if p.is_dir())
        except OSError:
            return []
        skills: list[Skill] = []
        seen: set[str] = set()
        for entry in entries:
            if entry.name.startswith((".", "_")):
                continue  # templates / hidden folders are not skills
            skill = self._read(entry.name)
            if skill is not None:
                skills.append(skill)
                seen.add(entry.name)
        for stale in set(self._cache) - seen - {e.name for e in entries}:
            self._cache.pop(stale, None)
        return skills

    def get(self, name: str) -> Skill | None:
        """A valid skill by folder name; ``None`` for unknown, invalid or non-conforming names."""
        key = str(name or "").strip()
        if len(key) > MAX_NAME_CHARS or not SKILL_NAME_RE.match(key):
            return None  # also rejects "../x", "a/b", absolute paths, dots and uppercase
        return self._read(key)

    def _read(self, folder: str) -> Skill | None:
        path = self.root / folder / "SKILL.md"
        try:
            stat = path.stat()
        except OSError:
            self._cache.pop(folder, None)
            return None
        key = (stat.st_mtime_ns, stat.st_size)
        cached = self._cache.get(folder)
        if cached is not None and cached[0] == key:
            return cached[1]
        skill = self._parse(folder, path)
        self._cache[folder] = (key, skill)
        return skill

    def _parse(self, folder: str, path: Path) -> Skill | None:
        def skip(reason: str) -> None:
            logger.warning("Skill «%s» ignorada: %s", folder, reason)
            return None

        try:
            real = path.resolve()
            if self.root.resolve() not in real.parents:
                return skip("SKILL.md apunta fuera de la carpeta de skills")
            raw = real.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            return skip(f"no se pudo leer ({type(exc).__name__})")
        if len(folder) > MAX_NAME_CHARS or not SKILL_NAME_RE.match(folder):
            return skip("el nombre de la carpeta debe ser minúsculas, números y guiones (máx. 64)")
        parsed = _parse_frontmatter(raw)
        if parsed is None:
            return skip("falta el frontmatter YAML (--- name / description ---)")
        meta, body = parsed
        name = str(meta.get("name") or "").strip()
        description = " ".join(str(meta.get("description") or "").split())
        if name != folder:
            return skip(f"`name` ({name or 'vacío'}) debe coincidir con la carpeta")
        if not description:
            return skip("falta `description`")
        if len(description) > MAX_DESCRIPTION_CHARS:
            return skip(f"`description` supera {MAX_DESCRIPTION_CHARS} caracteres")
        body, truncated = _truncate_body(body.strip())
        return Skill(name=name, description=description, body=body, truncated=truncated, path=path)

    # -- prompt ----------------------------------------------------------
    def index_block(self, max_items: int = 20) -> str:
        """Compact Spanish prompt block: name — description, nothing else (empty when there are no skills)."""
        skills = self.list_skills()
        if not skills:
            return ""
        lines = [
            "## SKILLS (procedimientos del usuario)",
            "Si la petición encaja con una de estas skills, llama primero a `cargar_skill` con su nombre y sigue "
            "sus pasos. Si no encaja ninguna, ignóralas. Con `listar_skills` ves todas.",
        ]
        for skill in skills[: max(1, max_items)]:
            desc = skill.description
            if len(desc) > INDEX_DESCRIPTION_CHARS:
                desc = desc[: INDEX_DESCRIPTION_CHARS - 1].rstrip() + "…"
            lines.append(f"- {skill.name} — {desc}")
        if len(skills) > max_items:
            lines.append(f"- (+{len(skills) - max_items} más: usa `listar_skills`)")
        return "\n".join(lines)

    # -- tools -----------------------------------------------------------
    def load(self, name: str) -> dict[str, Any]:
        """Body of one skill plus the names of its extra files. Never raises."""
        skill = self.get(name)
        if skill is None:
            available = ", ".join(s.name for s in self.list_skills()) or "(ninguna)"
            return {
                "status": "error",
                "message": f"No existe la skill «{str(name)[:60]}». Skills disponibles: {available}.",
            }
        files = self._extra_files(skill)
        out: dict[str, Any] = {
            "status": "ok",
            "name": skill.name,
            "description": skill.description,
            "instructions": skill.body,
            "files": files,
        }
        if skill.truncated:
            out["truncated"] = True
        if files:
            out["note"] = (
                "Los archivos de `references/` se leen con `read_note` si son Markdown; los de `scripts/` "
                "son solo de referencia: Ian no los ejecuta."
            )
        return out

    def _extra_files(self, skill: Skill) -> dict[str, list[str]]:
        base = skill.path.parent
        files: dict[str, list[str]] = {}
        count = 0
        for sub in EXTRA_DIRS:
            folder = base / sub
            if not folder.is_dir():
                continue
            names: list[str] = []
            for item in sorted(folder.rglob("*")):
                if count >= MAX_EXTRA_FILES:
                    break
                if item.is_file() and not item.is_symlink() and not any(p.startswith(".") for p in item.relative_to(folder).parts):
                    names.append(self._display_path(item))
                    count += 1
            if names:
                files[sub] = names
        return files

    def _display_path(self, path: Path) -> str:
        anchor = self.vault_root if self.vault_root is not None else self.root
        try:
            return path.relative_to(anchor).as_posix()
        except ValueError:
            return path.name

    def build_tools(self) -> list[ToolSpec]:
        """``cargar_skill`` and ``listar_skills`` (both read-only)."""

        def cargar_skill(name: str) -> dict[str, Any]:
            return self.load(name)

        def listar_skills() -> dict[str, Any]:
            skills = self.list_skills()
            return {
                "status": "ok",
                "count": len(skills),
                "skills": [{"name": s.name, "description": s.description} for s in skills],
            }

        return [
            ToolSpec(
                name="cargar_skill",
                description=(
                    "Carga las instrucciones completas de una skill (procedimiento escrito por el usuario) cuando la "
                    "petición encaja con su descripción. Úsala antes de actuar y sigue los pasos que devuelve."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "description": "Nombre exacto de la skill (carpeta), p. ej. 'revision-semanal'."}
                    },
                    "required": ["name"],
                },
                func=cargar_skill,
            ),
            ToolSpec(
                name="listar_skills",
                description="Lista las skills disponibles con su descripción.",
                parameters={"type": "object", "properties": {}},
                func=listar_skills,
            ),
        ]
