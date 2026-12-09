"""Strictly read-only repository inspection tools for the Engineer Agent."""

from __future__ import annotations

import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.config import Settings
from src.core.database import Database
from src.core.interfaces import ToolSpec

_EXCLUDED_DIRS = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    "credentials",
    "data",
    "vault_demo",
    "node_modules",
    "dist",
}

_ALLOWED_EXTENSIONS = {
    ".py",
    ".md",
    ".txt",
    ".yml",
    ".yaml",
    ".json",
    ".toml",
    ".example",
}

_ALLOWED_EXACT_NAMES = {"Dockerfile", ".gitignore", ".env.example"}


def _is_sensitive_or_excluded(rel_path: Path) -> bool:
    parts = rel_path.parts
    if any(p in _EXCLUDED_DIRS for p in parts):
        return True
    name = rel_path.name
    if name == ".env" or (name.startswith(".env.") and name != ".env.example"):
        return True
    if name.endswith((".db", ".sqlite", ".pem", ".key")):
        return True
    if name in _ALLOWED_EXACT_NAMES:
        return False
    return rel_path.suffix.lower() not in _ALLOWED_EXTENSIONS


class RepoEngineerService:
    """Provides strictly read-only code, architecture, and recent-update inspection."""

    def __init__(self, *, repo_path: Path, db: Database, settings: Settings) -> None:
        self.repo_path = Path(repo_path).resolve()
        self.db = db
        self.settings = settings

    def _resolve_safe_repo_file(self, relative_path: str) -> Path:
        clean_rel = relative_path.strip().lstrip("/\\")
        target = (self.repo_path / clean_rel).resolve()
        if target != self.repo_path and self.repo_path not in target.parents:
            raise ValueError(f"Ruta fuera del repositorio no permitida: {relative_path}")
        rel = target.relative_to(self.repo_path)
        if _is_sensitive_or_excluded(rel):
            raise ValueError(f"Acceso bloqueado por seguridad a archivo sensible o excluido: {relative_path}")
        return target

    def _iter_repo_files(self, subdir: str = "") -> list[Path]:
        base = self.repo_path
        if subdir.strip():
            clean_sub = subdir.strip().lstrip("/\\")
            candidate = (self.repo_path / clean_sub).resolve()
            if candidate != self.repo_path and self.repo_path not in candidate.parents:
                raise ValueError(f"Subdirectorio fuera del repositorio: {subdir}")
            base = candidate
        if not base.exists():
            return []

        files: list[Path] = []
        for root_str, dirnames, filenames in os.walk(base):
            # Prune excluded/heavy directories (.venv, .git, vault_demo, etc.) BEFORE descending
            dirnames[:] = sorted(d for d in dirnames if d not in _EXCLUDED_DIRS)
            root_path = Path(root_str)
            for fname in filenames:
                path = root_path / fname
                rel = path.relative_to(self.repo_path)
                if _is_sensitive_or_excluded(rel):
                    continue
                files.append(path)
        return sorted(files)

    def _git_log(self, limit: int = 10) -> list[dict[str, str]]:
        if not (self.repo_path / ".git").exists():
            return []
        try:
            proc = subprocess.run(
                ["git", "log", f"-n{limit}", "--pretty=format:%h|%cs|%s"],
                cwd=str(self.repo_path),
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            if proc.returncode != 0 or not proc.stdout.strip():
                return []
            commits = []
            for line in proc.stdout.splitlines():
                parts = line.split("|", 2)
                if len(parts) == 3:
                    commits.append({"hash": parts[0], "date": parts[1], "message": parts[2]})
            return commits
        except Exception:
            return []

    def get_repo_overview(self) -> dict[str, Any]:
        """Return repository file tree, active configuration summary (no secrets), and recent updates."""
        files = self._iter_repo_files()
        by_mtime = sorted(files, key=lambda p: p.stat().st_mtime, reverse=True)
        recent_files = [
            {
                "path": p.relative_to(self.repo_path).as_posix(),
                "updated_utc": datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc).strftime("%Y-%m-%d %H:%M"),
                "lines": sum(1 for _ in p.open("r", encoding="utf-8", errors="replace")),
            }
            for p in by_mtime[:12]
        ]
        return {
            "repo_path": str(self.repo_path),
            "total_source_files": len(files),
            "git_commits": self._git_log(limit=8),
            "recently_modified_files": recent_files,
            "runtime_config": {
                "orchestrator_model": self.settings.orchestrator_model,
                "specialist_model": self.settings.specialist_model,
                "use_mock_google": self.settings.use_mock_google,
                "use_mock_llm": self.settings.use_mock_llm,
                "timezone": self.settings.timezone,
                "tts_mode": self.settings.tts_mode,
                "tts_voice": self.settings.tts_voice,
            },
        }

    def list_repo_files(self, subdir: str = "") -> dict[str, Any]:
        """List readable source/test/config files in the repository."""
        files = self._iter_repo_files(subdir)
        return {
            "subdir": subdir or "(raíz)",
            "count": len(files),
            "files": [p.relative_to(self.repo_path).as_posix() for p in files],
        }

    def search_code(self, query: str, subdir: str = "") -> dict[str, Any]:
        """Search source, tests, and docs for a keyword or symbol name (case-insensitive)."""
        q = query.strip().lower()
        if not q:
            return {"query": query, "count": 0, "matches": []}

        matches: list[dict[str, Any]] = []
        for path in self._iter_repo_files(subdir):
            rel = path.relative_to(self.repo_path).as_posix()
            try:
                lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            for idx, line in enumerate(lines, start=1):
                if q in line.lower():
                    matches.append({"path": rel, "line": idx, "text": line.strip()[:180]})
                    if len(matches) >= 35:
                        return {"query": query, "count": len(matches), "truncated": True, "matches": matches}
        return {"query": query, "count": len(matches), "truncated": False, "matches": matches}

    def read_code_file(self, relative_path: str, start_line: int = 1, end_line: int = 160) -> dict[str, Any]:
        """Read a line range from a repository file (strictly read-only, max 200 lines per call)."""
        path = self._resolve_safe_repo_file(relative_path)
        if not path.exists() or not path.is_file():
            return {"status": "not_found", "path": relative_path}

        start = max(1, int(start_line))
        end = max(start, min(int(end_line), start + 199))
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        total = len(lines)
        sliced = [f"{i}: {lines[i - 1]}" for i in range(start, min(end, total) + 1)]
        return {
            "status": "ok",
            "path": path.relative_to(self.repo_path).as_posix(),
            "start_line": start,
            "end_line": min(end, total),
            "total_lines": total,
            "content": "\n".join(sliced),
        }

    def get_recent_updates(self, limit: int = 10) -> dict[str, Any]:
        """Return recent git commits (if initialized), recently modified code files, and SQLite tool/agent stats."""
        files = self._iter_repo_files()
        by_mtime = sorted(files, key=lambda p: p.stat().st_mtime, reverse=True)[:limit]
        recent_files = [
            {
                "path": p.relative_to(self.repo_path).as_posix(),
                "updated_utc": datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc).strftime("%Y-%m-%d %H:%M"),
            }
            for p in by_mtime
        ]
        commits = self._git_log(limit=limit)
        return {
            "git_initialized": (self.repo_path / ".git").exists(),
            "git_commits": commits,
            "recently_modified_files": recent_files,
            "note": (
                "Sin .git en la raíz del proyecto; ordenando por fecha real de modificación de archivos."
                if not commits
                else "Historial obtenido desde git log y fechas de modificación."
            ),
        }

    def build_tools(self) -> list[ToolSpec]:
        """Expose strictly read-only repository engineering tools."""
        return [
            ToolSpec(
                name="get_repo_overview",
                description="Muestra resumen del repositorio, archivos modificados recientemente y configuración activa (sin secretos).",
                parameters={"type": "object", "properties": {}},
                func=self.get_repo_overview,
            ),
            ToolSpec(
                name="list_repo_files",
                description="Lista los archivos fuente, tests y docs del repositorio (excluye .env, credentials y data).",
                parameters={
                    "type": "object",
                    "properties": {
                        "subdir": {"type": "string", "description": "Subcarpeta opcional (ej: 'src', 'tests')."}
                    },
                },
                func=self.list_repo_files,
            ),
            ToolSpec(
                name="search_code",
                description="Busca funciones, clases, variables o texto en el código del repositorio.",
                parameters={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Texto o símbolo a buscar."},
                        "subdir": {"type": "string", "description": "Subcarpeta opcional donde buscar."},
                    },
                    "required": ["query"],
                },
                func=self.search_code,
            ),
            ToolSpec(
                name="read_code_file",
                description="Lee un rango de líneas de un archivo del repositorio (solo lectura, máx. 200 líneas por llamada).",
                parameters={
                    "type": "object",
                    "properties": {
                        "relative_path": {"type": "string", "description": "Ruta relativa (ej: 'src/core/tts.py')."},
                        "start_line": {"type": "integer", "description": "Línea inicial (por defecto 1)."},
                        "end_line": {"type": "integer", "description": "Línea final (por defecto 160)."},
                    },
                    "required": ["relative_path"],
                },
                func=self.read_code_file,
            ),
            ToolSpec(
                name="get_recent_updates",
                description="Consulta las últimas actualizaciones del repositorio (git log si existe y archivos modificados más recientes).",
                parameters={
                    "type": "object",
                    "properties": {
                        "limit": {"type": "integer", "description": "Cantidad de elementos a devolver (por defecto 10)."}
                    },
                },
                func=self.get_recent_updates,
            ),
        ]
