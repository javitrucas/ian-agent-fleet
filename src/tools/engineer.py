"""Repository Engineer tools: safe read/audit, feature planning, and branch-isolated confirmed edits."""

from __future__ import annotations

import asyncio
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from src.config import Settings
from src.core.agent_catalog import (
    AVAILABLE_GEMINI_MODELS,
    resolve_engineer_sdk_thinking_level,
    resolve_model_alias,
    thinking_level_to_effort,
)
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
    ".ts",
    ".tsx",
    ".css",
    ".md",
    ".txt",
    ".yml",
    ".yaml",
    ".json",
    ".toml",
    ".example",
}

_ALLOWED_EXACT_NAMES = {"Dockerfile", ".gitignore", ".env.example"}
_PROTECTED_BRANCHES = {"main", "master", "HEAD", ""}
_SAFE_BRANCH_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9/_-]{1,79}$")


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
    """Provides repo inspection, feature proposals in Obsidian, and confirmed branch-isolated edits."""

    def __init__(
        self,
        *,
        repo_path: Path,
        db: Database,
        settings: Settings,
        vault_service: Any | None = None,
        llm_client: Any | None = None,
    ) -> None:
        self.repo_path = Path(repo_path).resolve()
        self.db = db
        self.settings = settings
        self.vault_service = vault_service
        self.llm_client = llm_client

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
            dirnames[:] = sorted(d for d in dirnames if d not in _EXCLUDED_DIRS)
            root_path = Path(root_str)
            for fname in filenames:
                path = root_path / fname
                rel = path.relative_to(self.repo_path)
                if _is_sensitive_or_excluded(rel):
                    continue
                files.append(path)
        return sorted(files)

    def _run_git(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *args],
            cwd=str(self.repo_path),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )

    def _current_git_branch(self) -> str:
        if not (self.repo_path / ".git").exists():
            return ""
        proc = self._run_git("rev-parse", "--abbrev-ref", "HEAD")
        if proc.returncode != 0:
            return ""
        return proc.stdout.strip()

    def _git_log(self, limit: int = 10) -> list[dict[str, str]]:
        if not (self.repo_path / ".git").exists():
            return []
        try:
            proc = self._run_git("log", f"-n{limit}", "--pretty=format:%h|%cs|%s")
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
            "current_branch": self._current_git_branch() or "(sin git)",
            "total_source_files": len(files),
            "git_commits": self._git_log(limit=8),
            "recently_modified_files": recent_files,
            "runtime_config": {
                "orchestrator_model": self.settings.orchestrator_model,
                "specialist_model": self.settings.specialist_model,
                "engineer_model": self.settings.engineer_model or self.settings.specialist_model,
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
        """Read a line range from a repository file (max 200 lines per call)."""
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
        """Return recent git commits (if initialized) and recently modified files."""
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
            "current_branch": self._current_git_branch() or "(sin git)",
            "git_commits": commits,
            "recently_modified_files": recent_files,
        }

    def get_git_status_and_diff(self, include_diff: bool = False) -> dict[str, Any]:
        """Inspect current branch, local branches, working tree changes, and optional concise diff."""
        if not (self.repo_path / ".git").exists():
            return {"git_initialized": False, "message": "No existe repositorio Git en la ruta del proyecto."}
        branch = self._current_git_branch()
        status_proc = self._run_git("status", "--short")
        branch_proc = self._run_git("branch", "--format=%(refname:short)")
        out: dict[str, Any] = {
            "git_initialized": True,
            "current_branch": branch,
            "is_protected_branch": branch in _PROTECTED_BRANCHES,
            "branches": [b.strip() for b in branch_proc.stdout.splitlines() if b.strip()],
            "changed_files": [line.strip() for line in status_proc.stdout.splitlines() if line.strip()],
        }
        if include_diff:
            diff_proc = self._run_git("diff", "--stat")
            out["diff_stat"] = diff_proc.stdout.strip()[:4000]
        return out

    def list_available_models(self) -> dict[str, Any]:
        """Report Gemini API models, Antigravity SDK availability, and configured engineer key."""
        api_models = list(AVAILABLE_GEMINI_MODELS)
        effective_key = self.settings.engineer_api_key or self.settings.gemini_api_key
        if not self.settings.use_mock_llm and effective_key:
            try:
                from google import genai

                client = genai.Client(api_key=effective_key)
                discovered = []
                for m in client.models.list():
                    name = getattr(m, "name", "")
                    if "gemini" in name.lower():
                        clean_name = name.removeprefix("models/")
                        if any(k in clean_name for k in ("2.5", "3.1", "4", "flash", "pro", "hydrogen")):
                            discovered.append(clean_name)
                if discovered:
                    api_models = [{"id": m, "label": m} for m in discovered[:16]]
            except Exception as exc:
                api_models.append({"id": "live_check_warning", "label": f"No se pudo consultar API en vivo: {exc}"})

        sdk_installed = importlib.util.find_spec("google.antigravity") is not None
        runtime = self.db.get_runtime_settings()
        sdk_model = str(runtime.get("engineer_sdk_model") or self.settings.engineer_model or "gemini-4-hydrogen")
        return {
            "runtime_llm_mode": "mock" if self.settings.use_mock_llm else "google_genai_api",
            "active_engineer_model": self.settings.engineer_model or self.settings.specialist_model,
            "active_engineer_sdk_model": sdk_model,
            "engineer_api_key_configured": bool(self.settings.engineer_api_key),
            "engineer_use_vertex": (
                runtime["engineer_use_vertex"]
                if isinstance(runtime.get("engineer_use_vertex"), bool)
                else self.settings.engineer_use_vertex
            ),
            "antigravity_sdk_installed": sdk_installed,
            "antigravity_sdk_default_model": "gemini-4-hydrogen",
            "gemini_api_models": api_models,
            "antigravity_host_note": (
                "Valencia incluye integración directa con el SDK `google-antigravity` (`run_antigravity_task`), "
                "usando por defecto `gemini-4-hydrogen` (Hydrogen High) y configurable por separado para "
                "planificar vs programar desde la pestaña Configuración de la Web."
            ),
        }

    def save_feature_proposal(
        self,
        slug: str,
        title: str,
        summary: str,
        architecture_plan: str,
        files_to_touch: list[str] | None = None,
        test_plan: str = "",
        status: str = "planned",
    ) -> dict[str, Any]:
        """Save a structured feature proposal & implementation plan in SQLite and Obsidian."""
        clean_slug = re.sub(r"[^a-z0-9_-]+", "-", slug.strip().lower()).strip("-") or f"propuesta-{date.today().isoformat()}"
        obs_path = ""
        if self.vault_service is not None:
            obs_path = f"Ingenieria/Propuestas/{clean_slug}.md"
            files_md = "\n".join(f"- `{f}`" for f in (files_to_touch or [])) or "- *(Por definir)*"
            body = (
                f"# {title.strip()}\n\n"
                f"**Estado:** `{status}` · **Fecha:** {date.today().isoformat()}\n\n"
                f"## Resumen\n\n{summary.strip()}\n\n"
                f"## Plan de Arquitectura\n\n{architecture_plan.strip()}\n\n"
                f"## Archivos implicados\n\n{files_md}\n\n"
                f"## Plan de Tests\n\n{test_plan.strip() or 'Ejecutar pytest y validar endpoints afectados.'}\n"
            )
            target = self.vault_service._resolve_safe_path(obs_path)
            self.vault_service._git_backup_before_write(f"engineer proposal {clean_slug}")
            target.parent.mkdir(parents=True, exist_ok=True)
            from src.core.vault_provenance import current_origin, stamp_new_note
            from src.tools.obsidian import _render_markdown

            target.write_text(
                _render_markdown(
                    stamp_new_note(
                        {
                            "title": title,
                            "tags": ["ingenieria", "propuesta", status],
                            "updated": date.today().isoformat(),
                            "summary": summary.strip(),
                        },
                        origin=current_origin(),
                        author="engineer",
                    ),
                    body,
                ),
                encoding="utf-8",
            )
            self.vault_service._git_commit_if_dirty(f"engineer: plan {obs_path}")

        plan = self.db.upsert_feature_plan(
            slug=clean_slug,
            title=title,
            summary=summary,
            architecture_plan=architecture_plan,
            files_to_touch=files_to_touch,
            test_plan=test_plan,
            obsidian_path=obs_path,
            status=status,
        )
        return {
            "status": "saved",
            "plan": plan,
            "obsidian_path": obs_path,
            "next_step": "Muestra el plan al usuario y pide confirmación explícita antes de crear rama o editar código.",
        }

    def list_feature_plans(self, status: str = "") -> dict[str, Any]:
        """List stored feature proposals and implementation plans."""
        plans = self.db.list_feature_plans(status=status)
        return {"count": len(plans), "plans": plans}

    def create_feature_branch(self, branch_name: str, confirmed: bool = False) -> dict[str, Any]:
        """Create and switch to a non-protected Git feature branch (requires confirmed=True)."""
        if not confirmed:
            return {
                "status": "confirmation_required",
                "message": "Necesitas confirmación explícita del usuario (`confirmed=true`) antes de crear una rama.",
            }
        if not (self.repo_path / ".git").exists():
            return {"status": "error", "message": "El directorio repo no tiene repositorio Git."}

        clean_branch = branch_name.strip()
        if clean_branch in _PROTECTED_BRANCHES or not _SAFE_BRANCH_RE.match(clean_branch):
            return {
                "status": "error",
                "message": f"Nombre de rama inválido o protegido: {branch_name}. Usa p.ej. 'feat/mi-mejora'.",
            }

        exists_proc = self._run_git("rev-parse", "--verify", clean_branch)
        if exists_proc.returncode == 0:
            proc = self._run_git("checkout", clean_branch)
        else:
            proc = self._run_git("checkout", "-b", clean_branch)

        if proc.returncode != 0:
            return {"status": "error", "message": proc.stderr.strip() or proc.stdout.strip()}
        return {"status": "ok", "current_branch": self._current_git_branch()}

    def apply_code_edit(
        self,
        relative_path: str,
        mode: str = "patch",
        target: str = "",
        replacement: str = "",
        content: str = "",
        confirmed: bool = False,
    ) -> dict[str, Any]:
        """Apply a controlled file patch/create/overwrite on a non-main branch (requires confirmed=True)."""
        if not confirmed:
            return {
                "status": "confirmation_required",
                "path": relative_path,
                "message": "Debes contar con confirmación explícita del usuario (`confirmed=true`) para editar código.",
            }

        # Strict security guard FIRST (blocks .env, credentials, data, traversal)
        path = self._resolve_safe_repo_file(relative_path)

        # Protect main/master branch whenever Git is initialized
        if (self.repo_path / ".git").exists():
            branch = self._current_git_branch()
            if branch in _PROTECTED_BRANCHES:
                return {
                    "status": "error",
                    "message": f"Edición bloqueada en rama protegida '{branch}'. Crea antes una rama con `create_feature_branch`.",
                }

        clean_mode = mode.strip().lower()
        if clean_mode == "patch":
            if not path.exists():
                return {"status": "not_found", "path": relative_path}
            if not target:
                return {"status": "error", "message": "En modo 'patch' debes especificar el texto exacto `target`."}
            raw = path.read_text(encoding="utf-8")
            if target not in raw:
                return {"status": "target_not_found", "path": relative_path}
            updated = raw.replace(target, replacement, 1)
            path.write_text(updated, encoding="utf-8")
            return {"status": "patched", "path": path.relative_to(self.repo_path).as_posix()}

        if clean_mode in {"create", "overwrite"}:
            if clean_mode == "create" and path.exists():
                return {"status": "already_exists", "path": relative_path}
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
            return {"status": clean_mode, "path": path.relative_to(self.repo_path).as_posix()}

        return {"status": "error", "message": f"Modo no soportado: {mode}. Usa 'patch', 'create' o 'overwrite'."}

    def run_tests(self, test_path: str = "") -> dict[str, Any]:
        """Run pytest safely over `tests/` or a specific test file inside the repo."""
        cmd = [sys.executable, "-m", "pytest", "-v"]
        if test_path.strip():
            resolved = self._resolve_safe_repo_file(test_path)
            if not resolved.exists():
                return {"status": "not_found", "path": test_path}
            cmd.append(str(resolved.relative_to(self.repo_path)))

        try:
            proc = subprocess.run(
                cmd,
                cwd=str(self.repo_path),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=90,
                check=False,
            )
            combined = (proc.stdout + "\n" + proc.stderr).strip()
            lines = combined.splitlines()
            tail = "\n".join(lines[-35:])
            return {
                "status": "passed" if proc.returncode == 0 else "failed",
                "exit_code": proc.returncode,
                "output_tail": tail,
            }
        except subprocess.TimeoutExpired:
            return {"status": "timeout", "exit_code": -1, "message": "pytest excedió los 90s."}
        except Exception as exc:
            return {"status": "error", "exit_code": -1, "message": str(exc)}

    def commit_feature_branch(
        self,
        message: str,
        plan_slug: str = "",
        confirmed: bool = False,
    ) -> dict[str, Any]:
        """Commit safe repository edits onto the active feature branch (never commits to main)."""
        if not confirmed:
            return {
                "status": "confirmation_required",
                "message": "Necesitas confirmación explícita (`confirmed=true`) antes de commitear.",
            }
        if not (self.repo_path / ".git").exists():
            return {"status": "error", "message": "No hay repositorio Git inicializado."}
        branch = self._current_git_branch()
        if branch in _PROTECTED_BRANCHES:
            return {"status": "error", "message": f"Commit bloqueado en rama protegida '{branch}'."}

        clean_msg = message.strip()
        if not clean_msg:
            return {"status": "error", "message": "El mensaje de commit no puede estar vacío."}

        # Stage only safe non-sensitive repo files explicitly (never .env, credentials, data)
        safe_paths = [str(p.relative_to(self.repo_path).as_posix()) for p in self._iter_repo_files()]
        if safe_paths:
            self._run_git("add", "--", *safe_paths)

        commit_proc = self._run_git("commit", "-m", clean_msg)
        if commit_proc.returncode != 0:
            err = (commit_proc.stderr or commit_proc.stdout).strip()
            if "nothing to commit" in err.lower():
                return {"status": "clean", "branch": branch, "message": "No hay cambios pendientes para commitear."}
            return {"status": "error", "message": err}

        head_sha = self._run_git("rev-parse", "--short", "HEAD").stdout.strip()
        if plan_slug.strip():
            self.db.update_feature_plan_status(plan_slug.strip(), "implemented", branch_name=branch)
        return {"status": "committed", "branch": branch, "commit": head_sha, "message": clean_msg}

    def merge_feature_to_main(
        self,
        branch_name: str = "",
        plan_slug: str = "",
        push_to_remote: bool = True,
        run_tests_first: bool = True,
        confirmed: bool = False,
    ) -> dict[str, Any]:
        """Merge a tested feature branch into `main` using `--no-ff` (returns pre-merge SHA for instant rollback)."""
        if not confirmed:
            return {
                "status": "confirmation_required",
                "message": "Necesitas confirmación explícita (`confirmed=true`) antes de mergear a `main`.",
            }
        if not (self.repo_path / ".git").exists():
            return {"status": "error", "message": "No hay repositorio Git inicializado."}

        source_branch = branch_name.strip() or self._current_git_branch()
        if source_branch in _PROTECTED_BRANCHES:
            return {
                "status": "error",
                "message": f"Rama origen inválida ('{source_branch}'). Indica o sitúate en una rama de feature antes de mergear.",
            }

        dirty = self._run_git("status", "--porcelain", "-uno").stdout.strip()
        if dirty:
            return {
                "status": "error",
                "message": "Hay cambios sin commitear en el árbol de trabajo. Ejecuta antes `commit_feature_branch`.",
            }

        if run_tests_first:
            test_res = self.run_tests("")
            if test_res.get("status") != "passed":
                return {
                    "status": "tests_failed",
                    "message": "Merge abortado porque `pytest` falló en la rama de feature.",
                    "tests": test_res,
                }

        main_exists = self._run_git("rev-parse", "--verify", "main").returncode == 0
        target_main = "main" if main_exists else "master"

        co_proc = self._run_git("checkout", target_main)
        if co_proc.returncode != 0:
            return {"status": "error", "message": co_proc.stderr.strip() or co_proc.stdout.strip()}

        before_sha = self._run_git("rev-parse", "--short", "HEAD").stdout.strip()
        merge_proc = self._run_git("merge", "--no-ff", source_branch, "-m", f"Merge branch '{source_branch}'")
        if merge_proc.returncode != 0:
            self._run_git("merge", "--abort")
            self._run_git("checkout", source_branch)
            return {
                "status": "merge_conflict",
                "message": merge_proc.stderr.strip() or merge_proc.stdout.strip(),
            }

        after_sha = self._run_git("rev-parse", "--short", "HEAD").stdout.strip()
        pushed = False
        push_note = ""
        if push_to_remote:
            has_origin = bool(self._run_git("remote", "get-url", "origin").stdout.strip())
            if has_origin:
                p_branch = self._run_git("push", "origin", source_branch)
                p_main = self._run_git("push", "origin", target_main)
                pushed = p_main.returncode == 0
                if not pushed:
                    push_note = (p_main.stderr or p_branch.stderr or "").strip()

        if plan_slug.strip():
            self.db.update_feature_plan_status(plan_slug.strip(), "implemented", branch_name=source_branch)

        return {
            "status": "merged",
            "source_branch": source_branch,
            "target_branch": target_main,
            "rollback_before_commit": before_sha,
            "merge_commit": after_sha,
            "pushed_to_origin": pushed,
            "push_note": push_note,
            "note": f"Rollback disponible con: git reset --hard {before_sha}",
        }

    def _run_antigravity_coro_sync(self, coro_fn: Any) -> dict[str, Any]:
        """Execute an async Antigravity SDK coroutine cleanly from sync tool context."""
        try:
            asyncio.get_running_loop()
            with ThreadPoolExecutor(max_workers=1) as pool:
                return pool.submit(lambda: asyncio.run(coro_fn())).result(timeout=180)
        except RuntimeError:
            return asyncio.run(coro_fn())

    def _execute_antigravity_sdk(
        self,
        *,
        task: str,
        model: str,
        api_key: str,
        use_vertex: bool,
        allow_edits: bool,
    ) -> dict[str, Any]:
        """Spawn a scoped local Google Antigravity SDK Agent session inside `self.repo_path`."""
        from google.antigravity import Agent, BuiltinTools, CapabilitiesConfig, LocalAgentConfig
        from google.antigravity.hooks import policy

        async def _run() -> dict[str, Any]:
            if allow_edits:
                caps = CapabilitiesConfig(disabled_tools=[BuiltinTools.GENERATE_IMAGE])
                policies = [policy.allow_all()]
            else:
                caps = CapabilitiesConfig(
                    disabled_tools=[
                        BuiltinTools.CREATE_FILE,
                        BuiltinTools.EDIT_FILE,
                        BuiltinTools.RUN_COMMAND,
                        BuiltinTools.GENERATE_IMAGE,
                    ]
                )
                policies = [policy.confirm_run_command()]

            sys_instructions = (
                "Eres un subagente de ingeniería de Antigravity trabajando dentro del repositorio asignado.\n"
                "REGLAS DE SEGURIDAD INQUEBRANTABLES:\n"
                "- NUNCA leas, muestres ni modifiques archivos `.env`, `credentials/`, `data/`, `*.db`, `*.key`, `*.pem`.\n"
                "- Trabaja únicamente dentro del workspace autorizado y responde en español con precisión técnica."
            )

            cfg_kwargs: dict[str, Any] = {
                "system_instructions": sys_instructions,
                "workspaces": [str(self.repo_path)],
                "capabilities": caps,
                "policies": policies,
                "api_key": api_key,
            }
            if use_vertex:
                cfg_kwargs["vertex"] = True
            if model.strip():
                cfg_kwargs["model"] = model.strip()

            config = LocalAgentConfig(**cfg_kwargs)
            text_parts: list[str] = []
            async with Agent(config) as agent:
                response = await agent.chat(task)
                async for delta in response:
                    text_parts.append(str(delta))

            return {
                "status": "ok",
                "model": model or "gemini-4-hydrogen",
                "mode": "implement_on_branch" if allow_edits else "read_only",
                "reply": "".join(text_parts).strip() or "(Sin salida textual de Antigravity SDK)",
            }

        return self._run_antigravity_coro_sync(_run)

    def run_antigravity_task(
        self,
        task: str,
        mode: str = "read_only",
        model: str = "",
        confirmed: bool = False,
    ) -> dict[str, Any]:
        """Delegate deep code analysis, refactoring, or branch-isolated implementation to Google Antigravity SDK."""
        clean_task = (task or "").strip()
        if not clean_task:
            return {"status": "error", "message": "La tarea para Antigravity SDK no puede estar vacía."}

        clean_mode = (mode or "read_only").strip().lower()
        if clean_mode not in {"read_only", "implement_on_branch"}:
            return {"status": "error", "message": "mode debe ser 'read_only' o 'implement_on_branch'."}

        allow_edits = clean_mode == "implement_on_branch"
        if allow_edits:
            if not confirmed:
                return {
                    "status": "confirmation_required",
                    "message": "Necesitas confirmación explícita (`confirmed=true`) para que Antigravity SDK edite código.",
                }
            if (self.repo_path / ".git").exists():
                branch = self._current_git_branch()
                if branch in _PROTECTED_BRANCHES:
                    return {
                        "status": "error",
                        "message": f"Implementación bloqueada en rama protegida '{branch}'. Crea primero una rama con `create_feature_branch`.",
                    }

        runtime = self.db.get_runtime_settings()
        effective_model = (
            model.strip()
            or str(runtime.get("engineer_sdk_model") or "").strip()
            or self.settings.engineer_model
            or "gemini-4-hydrogen"
        )
        effective_vertex = (
            runtime["engineer_use_vertex"]
            if isinstance(runtime.get("engineer_use_vertex"), bool)
            else self.settings.engineer_use_vertex
        )
        effective_key = self.settings.engineer_api_key or self.settings.gemini_api_key

        if self.settings.use_mock_llm:
            return {
                "status": "ok",
                "mode": clean_mode,
                "model": effective_model,
                "reply": f"[Mock Antigravity SDK · {clean_mode}] Tarea procesada sobre {self.repo_path.name}: {clean_task[:140]}",
            }

        from src.core.agy_bridge_client import call_agy_bridge_prompt, is_agy_cli_model, normalize_agy_cli_model

        if is_agy_cli_model(effective_model):
            role_note = (
                "SOLO LECTURA: analiza e informa sin editar archivos ni ejecutar comandos destructivos."
                if not allow_edits
                else "IMPLEMENTACIÓN EN RAMA ACTUAL: implementa el cambio pedido con tests en verde, sin tocar .env/credentials/data."
            )
            try:
                sdk_thinking = resolve_engineer_sdk_thinking_level(self.db)
                cli_res = call_agy_bridge_prompt(
                    bridge_url=self.settings.agy_bridge_url,
                    token=self.settings.agy_bridge_token,
                    prompt=f"{role_note}\n\nTAREA:\n{clean_task}",
                    model=normalize_agy_cli_model(effective_model),
                    effort=thinking_level_to_effort(
                        sdk_thinking,
                        effective_model,
                        default="high" if allow_edits else "medium",
                    ),
                )
                return {
                    "status": "ok",
                    "mode": clean_mode,
                    "model": effective_model,
                    "reply": cli_res.get("reply", ""),
                    "input_tokens": cli_res.get("input_tokens", 0),
                    "output_tokens": cli_res.get("output_tokens", 0),
                }
            except Exception as exc:
                return {
                    "status": "error",
                    "model": effective_model,
                    "message": str(exc),
                }

        if not effective_key:
            return {
                "status": "error",
                "message": "Falta ENGINEER_API_KEY o GEMINI_API_KEY en .env para invocar google-antigravity SDK.",
            }

        if importlib.util.find_spec("google.antigravity") is None:
            return {
                "status": "error",
                "message": "El paquete `google-antigravity` no está instalado en el entorno actual.",
            }

        try:
            return self._execute_antigravity_sdk(
                task=clean_task,
                model=effective_model,
                api_key=effective_key,
                use_vertex=effective_vertex,
                allow_edits=allow_edits,
            )
        except Exception as exc:
            return {
                "status": "error",
                "model": effective_model,
                "message": f"Error ejecutando Antigravity SDK: {exc}",
            }

    def get_fleet_quotas_and_telemetry(self, refresh_usage: bool = False, limit: int = 10) -> dict[str, Any]:
        """Inspect live `agy` Pro quotas, AI Studio daily runs, bridge status, and recent agent runs/tools."""
        from src.core.agy_bridge_client import check_agy_bridge_health, fetch_agy_bridge_usage

        bridge = check_agy_bridge_health(
            self.settings.agy_bridge_url,
            token=self.settings.agy_bridge_token,
            timeout_sec=1.0,
        )
        usage = (
            fetch_agy_bridge_usage(
                self.settings.agy_bridge_url,
                token=self.settings.agy_bridge_token,
                force_refresh=bool(refresh_usage),
                timeout_sec=3.0,
            )
            if bridge.get("reachable") and bridge.get("agy_installed")
            else {"status": "offline", "groups": [], "message": bridge.get("message", "")}
        )
        overview = self.db.get_backend_overview(limit=max(1, min(30, int(limit))))
        runtime = self.db.get_runtime_settings()
        return {
            "agy_bridge_status": bridge,
            "agy_pro_quotas": usage,
            "api_quota_summary": self.db.get_today_model_usage_summary(),
            "saved_runtime_models": runtime.get("agent_models", {}),
            "engineer_sdk_model": runtime.get("engineer_sdk_model") or self.settings.engineer_model,
            "recent_runs": overview["recent_runs"][:limit],
            "recent_tools": overview["recent_tools"][:limit],
        }

    def list_git_branches(self) -> dict[str, Any]:
        """List local/remote git branches and the last 12 commits."""
        if not (self.repo_path / ".git").exists():
            return {"git_initialized": False, "message": "No existe repositorio Git en esta ruta."}
        current = self._current_git_branch()
        branches_proc = self._run_git("branch", "-a", "--format=%(refname:short)")
        branches = [b.strip() for b in branches_proc.stdout.splitlines() if b.strip()]
        return {
            "git_initialized": True,
            "current_branch": current,
            "is_protected_branch": current in _PROTECTED_BRANCHES,
            "branches": branches,
            "recent_commits": self._git_log(limit=12),
        }

    def run_frontend_build_check(self) -> dict[str, Any]:
        """Safely run `npm run build` (`tsc -b && vite build`) inside `web/` to verify TypeScript & Vite."""
        web_dir = self.repo_path / "web"
        if not (web_dir / "package.json").exists():
            return {"status": "error", "message": "No existe web/package.json en el repositorio."}
        npm_bin = shutil.which("npm") or ("npm.cmd" if os.name == "nt" else "npm")
        try:
            proc = subprocess.run(
                [npm_bin, "run", "build"],
                cwd=web_dir,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=90,
                check=False,
            )
            combined = (proc.stdout + "\n" + proc.stderr).strip()
            return {
                "status": "passed" if proc.returncode == 0 else "failed",
                "exit_code": proc.returncode,
                "output_tail": combined[-2200:],
            }
        except Exception as exc:
            return {"status": "error", "message": f"Error ejecutando `npm run build`: {exc}"}

    def spawn_engineer_subagent(
        self,
        role_name: str,
        task: str,
        model_id: str = "",
        focus: str = "audit",
    ) -> dict[str, Any]:
        """Spawn a bounded read-only engineering subagent (code audit, search, tests, architecture review)."""
        if self.llm_client is None:
            return {
                "status": "error",
                "message": "El subagente de ingeniería no tiene `llm_client` inyectado.",
            }
        from src.agents.subagents import run_temporary_subagent
        from src.tools.calendar_api import current_session_var

        runtime = self.db.get_runtime_settings()
        saved_models = runtime.get("agent_models") if isinstance(runtime.get("agent_models"), dict) else {}
        default_model = str(saved_models.get("engineer") or self.settings.engineer_model or self.settings.specialist_model)
        chosen_model = resolve_model_alias(model_id) if model_id.strip() else default_model
        session_id = current_session_var.get() or "web:default"
        turn_id = f"engsub-{uuid.uuid4().hex[:8]}"

        readonly_tools = [
            t
            for t in self.build_tools(include_subagent_tool=False)
            if t.name
            in {
                "get_repo_overview",
                "list_repo_files",
                "search_code",
                "read_code_file",
                "get_recent_updates",
                "get_git_status_and_diff",
                "list_git_branches",
                "list_available_models",
                "get_fleet_quotas_and_telemetry",
                "run_tests",
                "run_frontend_build_check",
            }
        ]

        instructions = (
            f"Enfoque técnico asignado: {focus}.\n"
            "Eres un subagente técnico de solo lectura al servicio de Valencia (Ingeniera). "
            "Inspecciona código real y cita siempre rutas y líneas exactas sin inventar."
        )
        res = run_temporary_subagent(
            role_name=role_name or "Auditor Técnico",
            mission=task,
            instructions=instructions,
            model_name=chosen_model,
            tools=readonly_tools,
            llm_client=self.llm_client,
            db=self.db,
            settings=self.settings,
            session_id=session_id,
            turn_id=turn_id,
            creator="engineer",
        )
        if res.get("status") != "ok":
            return res
        return {
            "status": "ok",
            "subagent_id": res["subagent_id"],
            "role_name": res["role_name"],
            "model": res["model"],
            "tools_used": res["tools_used"],
            "reply": res["reply"],
        }

    @staticmethod
    def _parse_github_urls(remote_url: str) -> tuple[str, str]:
        """Convert SSH/HTTPS git remote URL into (owner/repo, clean https URL)."""
        raw = (remote_url or "").strip()
        if not raw:
            return "", ""
        if raw.startswith("git@github.com:"):
            slug = raw[len("git@github.com:") :].removesuffix(".git").strip("/")
            return slug, f"https://github.com/{slug}"
        if "github.com/" in raw:
            part = raw.split("github.com/", 1)[1].removesuffix(".git").strip("/")
            return part, f"https://github.com/{part}"
        return "", raw.removesuffix(".git")

    def get_repo_git_panel(self, relative_path: str = "", commit_sha: str = "") -> dict[str, Any]:
        """Structured Git, GitHub remote, numstat changed files, commits, and unified diff for Web UI & Valencia."""
        import shutil

        if not (self.repo_path / ".git").exists():
            return {"git_initialized": False, "message": "No existe repositorio Git en la ruta del proyecto."}

        branch = self._current_git_branch()
        remote_url = self._run_git("remote", "get-url", "origin").stdout.strip()
        github_repo, github_url = self._parse_github_urls(remote_url)
        branches = [b.strip() for b in self._run_git("branch", "--format=%(refname:short)").stdout.splitlines() if b.strip()]
        commits = self._git_log(limit=12)

        numstat_map: dict[str, tuple[int, int]] = {}
        ns_proc = self._run_git("diff", "--numstat")
        for ln in ns_proc.stdout.splitlines():
            parts = ln.split("\t", 2)
            if len(parts) == 3:
                try:
                    add_n = int(parts[0]) if parts[0].isdigit() else 0
                    del_n = int(parts[1]) if parts[1].isdigit() else 0
                    numstat_map[parts[2].strip()] = (add_n, del_n)
                except ValueError:
                    pass

        changed_files: list[dict[str, Any]] = []
        st_proc = self._run_git("status", "--short")
        for line in st_proc.stdout.splitlines():
            if not line.strip():
                continue
            code = line[:2].strip() or "M"
            fpath = line[3:].strip().strip('"')
            if fpath.startswith((".env", "credentials/", "data/")):
                continue
            adds, dels = numstat_map.get(fpath, (0, 0))
            changed_files.append({"status": code, "path": fpath, "additions": adds, "deletions": dels})

        clean_sha = re.sub(r"[^a-zA-Z0-9_^~.-]", "", (commit_sha or "").strip())
        clean_path = (relative_path or "").strip()
        if clean_path:
            # Validate safe repo path before invoking git diff on it
            safe_p = self._resolve_safe_repo_file(clean_path)
            clean_path = safe_p.relative_to(self.repo_path).as_posix()

        if clean_sha:
            diff_args = ["show", "--stat", "--patch", clean_sha]
        elif clean_path:
            diff_args = ["diff", "HEAD", "--", clean_path]
        else:
            diff_args = ["diff", "HEAD"]
        diff_proc = self._run_git(*diff_args)
        unified_diff = (diff_proc.stdout or "").strip()
        if not unified_diff and not clean_sha and not clean_path:
            # Show latest commit diff if tree is clean so inspector isn't blank
            last_proc = self._run_git("show", "--stat", "--patch", "HEAD")
            unified_diff = (last_proc.stdout or "").strip()

        plans = self.db.list_feature_plans()[:8]
        compare_url = ""
        if github_url and branch and branch not in _PROTECTED_BRANCHES:
            compare_url = f"{github_url}/compare/main...{branch}?expand=1"

        return {
            "git_initialized": True,
            "current_branch": branch,
            "is_protected_branch": branch in _PROTECTED_BRANCHES,
            "branches": branches,
            "remote_url": remote_url,
            "github_repo": github_repo,
            "github_url": github_url,
            "compare_url": compare_url,
            "gh_cli_available": shutil.which("gh") is not None,
            "changed_files": changed_files,
            "recent_commits": commits,
            "unified_diff": unified_diff[:18000],
            "diff_target": clean_sha or clean_path or ("HEAD" if not changed_files else "working_tree"),
            "feature_plans": plans,
        }

    def create_github_pr(
        self,
        title: str,
        body: str = "",
        base_branch: str = "main",
        confirmed: bool = False,
    ) -> dict[str, Any]:
        """Push feature branch and create a GitHub PR via `gh` CLI (or return compare PR URL)."""
        import shutil

        if not confirmed:
            return {
                "status": "confirmation_required",
                "message": "Necesitas confirmación explícita (`confirmed=true`) antes de publicar rama o abrir PR en GitHub.",
            }
        if not (self.repo_path / ".git").exists():
            return {"status": "error", "message": "No existe repositorio Git inicializado."}

        branch = self._current_git_branch()
        if branch in _PROTECTED_BRANCHES:
            return {"status": "error", "message": f"No puedes abrir PR desde la rama protegida '{branch}'."}

        clean_title = (title or "").strip()
        if not clean_title:
            return {"status": "error", "message": "Debes indicar un título para la Pull Request."}

        dirty = self._run_git("status", "--porcelain", "-uno").stdout.strip()
        if dirty:
            return {
                "status": "error",
                "message": "Hay cambios sin commitear. Ejecuta primero `commit_feature_branch(..., confirmed=true)`.",
            }

        remote_url = self._run_git("remote", "get-url", "origin").stdout.strip()
        github_repo, github_url = self._parse_github_urls(remote_url)
        base = (base_branch or "main").strip() or "main"
        compare_url = f"{github_url}/compare/{base}...{branch}?expand=1" if github_url else ""

        pushed = False
        push_note = ""
        if remote_url:
            p = self._run_git("push", "-u", "origin", branch)
            pushed = p.returncode == 0
            push_note = (p.stderr or p.stdout or "").strip()

        if shutil.which("gh") is not None and pushed:
            pr_proc = subprocess.run(
                ["gh", "pr", "create", "--base", base, "--head", branch, "--title", clean_title, "--body", body or clean_title],
                cwd=str(self.repo_path),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                check=False,
            )
            if pr_proc.returncode == 0:
                return {
                    "status": "created",
                    "branch": branch,
                    "base": base,
                    "github_repo": github_repo,
                    "pr_url": pr_proc.stdout.strip(),
                    "pushed": True,
                }
            push_note = (pr_proc.stderr or pr_proc.stdout or push_note).strip()

        return {
            "status": "pr_url_ready" if compare_url else "pushed_no_gh",
            "branch": branch,
            "base": base,
            "github_repo": github_repo,
            "compare_url": compare_url,
            "pushed": pushed,
            "note": push_note or "Usa el enlace compare_url para abrir la PR con 1 clic en GitHub.",
        }

    def preview_code_diff_in_chat(
        self,
        title: str = "Diff de cambios",
        summary: str = "",
        relative_path: str = "",
        commit_sha: str = "",
    ) -> dict[str, Any]:
        """Render an interactive syntax-highlighted unified diff card directly inside chat."""
        import html as html_lib
        import uuid
        from src.core.interfaces import VisualArtifact
        from src.tools.graphics import current_artifacts_var

        panel = self.get_repo_git_panel(relative_path=relative_path, commit_sha=commit_sha)
        diff_text = str(panel.get("unified_diff") or "")
        if not diff_text:
            return {"status": "empty", "message": "No hay diferencias de código que mostrar."}

        adds = sum(1 for ln in diff_text.splitlines() if ln.startswith("+") and not ln.startswith("+++"))
        dels = sum(1 for ln in diff_text.splitlines() if ln.startswith("-") and not ln.startswith("---"))
        esc = html_lib.escape
        branch = str(panel.get("current_branch") or "HEAD")

        rows_html: list[str] = []
        for idx, line in enumerate(diff_text.splitlines()[:220], start=1):
            cls = "ctx"
            if line.startswith(("diff --git", "index ", "--- ", "+++ ")):
                cls = "hdr"
            elif line.startswith("@@"):
                cls = "hunk"
            elif line.startswith("+"):
                cls = "add"
            elif line.startswith("-"):
                cls = "del"
            rows_html.append(
                f'<div class="ln {cls}"><span class="no">{idx}</span><span class="tx">{esc(line)}</span></div>'
            )

        diff_html = f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<style>
  :root {{ --bg: #121118; --card: #17151F; --border: rgba(246,241,231,0.1); --ink: #F4EFE6; --muted: #9D9487; --add-bg: rgba(16,185,129,0.13); --add-tx: #6EE7B7; --del-bg: rgba(244,63,94,0.13); --del-tx: #FDA4AF; --hunk-bg: rgba(232,155,72,0.12); --hunk-tx: #F5C787; --hdr-tx: #A78BFA; }}
  html[data-theme="light"] {{ --bg: #FAF7F0; --card: #F3EFE6; --border: rgba(28,25,23,0.12); --ink: #1C1917; --muted: #78716C; --add-bg: rgba(4,120,87,0.11); --add-tx: #047857; --del-bg: rgba(190,18,60,0.10); --del-tx: #BE123C; --hunk-bg: rgba(194,116,34,0.12); --hunk-tx: #9A5514; --hdr-tx: #4338CA; }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; padding: 14px 16px; background: var(--bg); color: var(--ink); font-family: "Plus Jakarta Sans", -apple-system, sans-serif; }}
  .top {{ display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 10px; }}
  .title {{ font-family: "Fraunces", Georgia, serif; font-size: 16px; font-weight: 500; margin: 0; }}
  .sub {{ font-size: 11.5px; color: var(--muted); margin: 2px 0 0; }}
  .badges {{ display: flex; align-items: center; gap: 6px; font-family: ui-monospace, monospace; font-size: 11px; }}
  .b {{ padding: 2px 8px; border-radius: 999px; border: 1px solid var(--border); background: var(--card); }}
  .b-add {{ color: var(--add-tx); }}
  .b-del {{ color: var(--del-tx); }}
  .code {{ border: 1px solid var(--border); border-radius: 12px; overflow: hidden; background: var(--card); font-family: ui-monospace, SFMono-Regular, monospace; font-size: 11.5px; line-height: 1.5; }}
  .ln {{ display: flex; gap: 10px; padding: 1px 10px; white-space: pre-wrap; word-break: break-word; }}
  .no {{ color: var(--muted); min-width: 28px; text-align: right; user-select: none; opacity: 0.6; }}
  .tx {{ flex: 1; }}
  .add {{ background: var(--add-bg); color: var(--add-tx); }}
  .del {{ background: var(--del-bg); color: var(--del-tx); }}
  .hunk {{ background: var(--hunk-bg); color: var(--hunk-tx); font-weight: 600; }}
  .hdr {{ color: var(--hdr-tx); font-weight: 600; padding-top: 4px; }}
</style>
</head>
<body>
  <div class="top">
    <div>
      <h3 class="title">{esc(title)}</h3>
      {f'<p class="sub">{esc(summary)}</p>' if summary else ''}
    </div>
    <div class="badges">
      <span class="b">{esc(branch)}</span>
      <span class="b b-add">+{adds}</span>
      <span class="b b-del">-{dels}</span>
    </div>
  </div>
  <div class="code">{"".join(rows_html)}</div>
  <script>
    (function () {{
      const n = () => {{ try {{ window.parent.postMessage({{ type: "ian-visual-height", height: Math.ceil(document.documentElement.scrollHeight) }}, "*"); }} catch (e) {{}} }};
      if (typeof ResizeObserver !== "undefined") new ResizeObserver(n).observe(document.body);
      window.addEventListener("load", n); setTimeout(n, 60);
    }})();
  </script>
</body>
</html>"""

        clean_title = (title or "Diff de cambios").strip()
        svg_stub = (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="680" height="160" viewBox="0 0 680 160">'
            f'<rect width="680" height="160" rx="14" fill="#121118" stroke="#2B2735"/>'
            f'<text x="28" y="54" fill="#F4EFE6" font-size="18" font-family="Georgia, serif">{esc(clean_title[:56])}</text>'
            f'<text x="28" y="88" fill="#A78BFA" font-size="13" font-family="monospace">Rama: {esc(branch)}</text>'
            f'<text x="28" y="118" fill="#6EE7B7" font-size="13" font-family="monospace">+{adds} añadidos</text>'
            f'<text x="170" y="118" fill="#FDA4AF" font-size="13" font-family="monospace">-{dels} eliminados</text>'
            f"</svg>"
        )
        art = VisualArtifact(
            artifact_id=f"code_{uuid.uuid4().hex[:10]}",
            title=clean_title,
            kind="code",
            summary=summary or f"Rama {branch} (+{adds} / -{dels})",
            html=diff_html,
            svg=svg_stub,
            png_b64=None,
        )
        bucket = current_artifacts_var.get()
        if bucket is not None:
            bucket.append(art)
        return {
            "status": "ok",
            "artifact_id": art.artifact_id,
            "branch": branch,
            "additions": adds,
            "deletions": dels,
            "diff_target": panel.get("diff_target"),
        }

    def build_tools(self, *, include_subagent_tool: bool = True) -> list[ToolSpec]:
        """Expose inspection, planning, subagent, telemetry, and branch-isolated implementation tools."""
        tools = [
            ToolSpec(
                name="get_repo_overview",
                description="Muestra resumen del repositorio, rama activa, archivos modificados y configuración (sin secretos).",
                parameters={"type": "object", "properties": {}},
                func=self.get_repo_overview,
            ),
            ToolSpec(
                name="list_repo_files",
                description="Lista los archivos fuente, tests y docs del repositorio (excluye .env, credentials y data).",
                parameters={
                    "type": "object",
                    "properties": {
                        "subdir": {"type": "string", "description": "Subcarpeta opcional (ej: 'src', 'tests', 'web/src')."}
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
                description="Lee un rango de líneas de un archivo del repositorio (máx. 200 líneas por llamada).",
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
                description="Consulta las últimas actualizaciones del repositorio (git log y archivos modificados recientes).",
                parameters={
                    "type": "object",
                    "properties": {
                        "limit": {"type": "integer", "description": "Cantidad de elementos a devolver (por defecto 10)."}
                    },
                },
                func=self.get_recent_updates,
            ),
            ToolSpec(
                name="get_git_status_and_diff",
                description="Inspecciona rama actual, ramas existentes y estado del árbol Git.",
                parameters={
                    "type": "object",
                    "properties": {
                        "include_diff": {"type": "boolean", "description": "Si true, incluye diff resumido."}
                    },
                },
                func=self.get_git_status_and_diff,
            ),
            ToolSpec(
                name="list_available_models",
                description="Lista modelos disponibles en Gemini API para tu API key y aclara disponibilidad frente a Antigravity.",
                parameters={"type": "object", "properties": {}},
                func=self.list_available_models,
            ),
            ToolSpec(
                name="save_feature_proposal",
                description="Guarda una propuesta/plan técnico de nueva feature en SQLite y en Obsidian (Ingenieria/Propuestas/).",
                parameters={
                    "type": "object",
                    "properties": {
                        "slug": {"type": "string", "description": "Identificador corto kebab-case (ej: export-pdf-finanzas)."},
                        "title": {"type": "string", "description": "Título de la feature."},
                        "summary": {"type": "string", "description": "Qué resuelve y valor para el usuario."},
                        "architecture_plan": {"type": "string", "description": "Pasos técnicos concretos."},
                        "files_to_touch": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Rutas del repo que se modificarían.",
                        },
                        "test_plan": {"type": "string", "description": "Cómo verificarlo con pytest/build."},
                        "status": {"type": "string", "enum": ["proposed", "planned", "in_progress", "implemented"]},
                    },
                    "required": ["slug", "title", "summary", "architecture_plan"],
                },
                func=self.save_feature_proposal,
            ),
            ToolSpec(
                name="list_feature_plans",
                description="Lista las propuestas y planes técnicos guardados por Valencia.",
                parameters={
                    "type": "object",
                    "properties": {
                        "status": {"type": "string", "description": "Filtro opcional: proposed, planned, in_progress, implemented."}
                    },
                },
                func=self.list_feature_plans,
            ),
            ToolSpec(
                name="create_feature_branch",
                description="Crea o cambia a una rama Git de feature (nunca main). Requiere confirmed=true tras permiso del usuario.",
                parameters={
                    "type": "object",
                    "properties": {
                        "branch_name": {"type": "string", "description": "Nombre de rama (ej: feat/nueva-herramienta)."},
                        "confirmed": {"type": "boolean", "description": "Solo true cuando el usuario haya confirmado implementar."},
                    },
                    "required": ["branch_name"],
                },
                func=self.create_feature_branch,
            ),
            ToolSpec(
                name="apply_code_edit",
                description=(
                    "Aplica un parche o crea/sobrescribe código en el repo sobre una rama de feature (bloquea main y secretos). "
                    "Requiere confirmed=true tras aprobación explícita del usuario."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "relative_path": {"type": "string", "description": "Archivo relativo a editar o crear."},
                        "mode": {"type": "string", "enum": ["patch", "create", "overwrite"]},
                        "target": {"type": "string", "description": "Texto exacto a reemplazar en modo patch."},
                        "replacement": {"type": "string", "description": "Texto nuevo en modo patch."},
                        "content": {"type": "string", "description": "Contenido completo en modo create/overwrite."},
                        "confirmed": {"type": "boolean", "description": "Solo true con confirmación explícita del usuario."},
                    },
                    "required": ["relative_path"],
                },
                func=self.apply_code_edit,
            ),
            ToolSpec(
                name="run_tests",
                description="Ejecuta pytest en el repositorio o sobre un archivo de test concreto.",
                parameters={
                    "type": "object",
                    "properties": {
                        "test_path": {"type": "string", "description": "Archivo opcional (ej: 'tests/test_engineer.py'). Vacío = toda la suite."}
                    },
                },
                func=self.run_tests,
            ),
            ToolSpec(
                name="commit_feature_branch",
                description="Crea un commit en la rama de feature activa con archivos seguros. Requiere confirmed=true.",
                parameters={
                    "type": "object",
                    "properties": {
                        "message": {"type": "string", "description": "Mensaje de commit claro."},
                        "plan_slug": {"type": "string", "description": "Slug opcional del plan implementado para marcarlo 'implemented'."},
                        "confirmed": {"type": "boolean", "description": "Solo true con confirmación explícita del usuario."},
                    },
                    "required": ["message"],
                },
                func=self.commit_feature_branch,
            ),
            ToolSpec(
                name="merge_feature_to_main",
                description=(
                    "Mergea (`--no-ff`) una rama de feature ya commiteada hacia `main` tras pasar `pytest` "
                    "y guarda el commit SHA previo para rollback. Requiere confirmed=true."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "branch_name": {"type": "string", "description": "Rama de feature a mergear (vacío = rama activa)."},
                        "plan_slug": {"type": "string", "description": "Slug opcional del plan implementado."},
                        "push_to_remote": {"type": "boolean", "description": "Si true (defecto), hace push a origin si existe."},
                        "run_tests_first": {"type": "boolean", "description": "Si true (defecto), exige que pytest pase antes del merge."},
                        "confirmed": {"type": "boolean", "description": "Solo true cuando el usuario pida mergear/confirmar."},
                    },
                },
                func=self.merge_feature_to_main,
            ),
            ToolSpec(
                name="run_antigravity_task",
                description=(
                    "Delega análisis complejos, refactors o programación multi-archivo al SDK oficial de Antigravity "
                    "(`google-antigravity`). Usa mode='read_only' para analizar o 'implement_on_branch' (con confirmed=true en rama no-main) para programar."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "task": {"type": "string", "description": "Instrucción técnica completa para el agente Antigravity."},
                        "mode": {
                            "type": "string",
                            "enum": ["read_only", "implement_on_branch"],
                            "description": "read_only para auditar/planificar; implement_on_branch para editar en una rama ya creada.",
                        },
                        "model": {"type": "string", "description": "Modelo opcional (ej: 'gemini-4-hydrogen', 'gemini-2.5-pro', 'gemini-2.5-flash')."},
                        "confirmed": {"type": "boolean", "description": "Obligatorio true cuando mode='implement_on_branch'."},
                    },
                    "required": ["task"],
                },
                func=self.run_antigravity_task,
            ),
            ToolSpec(
                name="list_git_branches",
                description="Lista ramas locales/remotas y los últimos commits del repositorio.",
                parameters={"type": "object", "properties": {}},
                func=self.list_git_branches,
            ),
            ToolSpec(
                name="run_frontend_build_check",
                description="Ejecuta `npm run build` (`tsc -b && vite build`) en `web/` para verificar TypeScript y Vite.",
                parameters={"type": "object", "properties": {}},
                func=self.run_frontend_build_check,
            ),
            ToolSpec(
                name="get_fleet_quotas_and_telemetry",
                description="Inspecciona cuotas reales (`agy` Pro 5h/semanal y AI Studio diario), estado del puente, modelos activos y últimas ejecuciones.",
                parameters={
                    "type": "object",
                    "properties": {
                        "refresh_usage": {"type": "boolean", "description": "Si true, fuerza lectura fresca de `agy usage`."},
                        "limit": {"type": "integer", "description": "Número de runs/tools recientes a devolver."},
                    },
                },
                func=self.get_fleet_quotas_and_telemetry,
            ),
            ToolSpec(
                name="preview_code_diff_in_chat",
                description=(
                    "Genera un visor interactivo de diff de código (`+`/`-` coloreado) integrado en el chat "
                    "para los cambios en curso o un commit concreto."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "title": {"type": "string", "description": "Título del bloque de diff."},
                        "summary": {"type": "string", "description": "Breve resumen técnico del cambio."},
                        "relative_path": {"type": "string", "description": "Archivo concreto opcional."},
                        "commit_sha": {"type": "string", "description": "Hash de commit opcional (ej: HEAD o a1b2c3d)."},
                    },
                },
                func=self.preview_code_diff_in_chat,
            ),
            ToolSpec(
                name="create_github_pr",
                description=(
                    "Publica la rama de feature activa en origin y abre Pull Request con `gh` CLI (o devuelve URL compare_url). "
                    "Requiere confirmed=true."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "title": {"type": "string", "description": "Título de la Pull Request."},
                        "body": {"type": "string", "description": "Descripción técnica y tests verificados."},
                        "base_branch": {"type": "string", "description": "Rama destino (por defecto 'main')."},
                        "confirmed": {"type": "boolean", "description": "Solo true con confirmación del usuario."},
                    },
                    "required": ["title"],
                },
                func=self.create_github_pr,
            ),
        ]
        if include_subagent_tool:
            tools.append(
                ToolSpec(
                    name="spawn_engineer_subagent",
                    description=(
                        "Crea y ejecuta un subagente temporal de ingeniería en modo solo lectura "
                        "(auditoría, revisión de seguridad, búsqueda paralela o verificación) con el modelo Gemini que elijas."
                    ),
                    parameters={
                        "type": "object",
                        "properties": {
                            "role_name": {"type": "string", "description": "Rol del subagente (ej. 'Revisor Backend', 'Auditor Frontend')."},
                            "task": {"type": "string", "description": "Tarea técnica concreta a investigar o auditar."},
                            "model_id": {"type": "string", "description": "Modelo opcional (ej. `agy-cli/gemini-4-hydrogen-low`, `agy-cli/gemini-4-hydrogen-high`)."},
                            "focus": {"type": "string", "description": "Área de foco opcional (`audit`, `security`, `frontend`, `tests`)."},
                        },
                        "required": ["role_name", "task"],
                    },
                    func=self.spawn_engineer_subagent,
                )
            )
        return tools
