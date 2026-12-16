"""El Taller de Valencia: autonomous engineering tasks in isolated git worktrees.

Every task gets its own ``git worktree`` (branch ``ian/<slug>-<id>``) inside a
dedicated clone under ``<data>/engineer/workspace``. The deploy checkout
(``settings.repo_path``) is only ever *read* (``git remote get-url`` / used as a
fetch source); its branch and working tree are never touched.

Pipeline (one task at a time, background thread)::

    queued → preparing → coding → testing → (fixing → testing)* → committing
           → pushing → pr_open → ci_running → ready | ci_failed | tests_failed
                                              | needs_input | error | cancelled
    later: merged | discarded

Secrets: the GitHub token is only handed to git through a ``GIT_ASKPASS`` helper
that reads it from the environment of the git subprocess; it never appears in
URLs, remotes, the DB, events or task output (everything stored is redacted).
"""

from __future__ import annotations

import json
import logging
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Protocol

from src.core.interfaces import ToolSpec

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Status model
# ---------------------------------------------------------------------------

ACTIVE_STATUSES: frozenset[str] = frozenset(
    {"queued", "preparing", "coding", "testing", "fixing", "committing", "pushing", "pr_open", "ci_running"}
)
RESULT_STATUSES: frozenset[str] = frozenset(
    {"ready", "ci_failed", "tests_failed", "needs_input", "error", "cancelled"}
)
CLOSED_STATUSES: frozenset[str] = frozenset({"merged", "discarded"})
NOTIFY_STATUSES: frozenset[str] = frozenset({"ready", "ci_failed", "tests_failed", "needs_input", "error", "merged"})

STATUS_EMOJI: dict[str, str] = {
    "ready": "✅",
    "ci_failed": "❌",
    "tests_failed": "⚠️",
    "needs_input": "❓",
    "error": "💥",
    "cancelled": "⏹️",
    "merged": "🚀",
    "discarded": "🗑️",
}

STATUS_LABEL_ES: dict[str, str] = {
    "queued": "en cola",
    "preparing": "preparando worktree",
    "coding": "programando",
    "testing": "ejecutando tests",
    "fixing": "corrigiendo fallos",
    "committing": "haciendo commit",
    "pushing": "subiendo la rama",
    "pr_open": "PR abierta",
    "ci_running": "esperando CI",
    "ready": "lista para revisar",
    "ci_failed": "CI en rojo",
    "tests_failed": "tests en rojo",
    "needs_input": "necesita tu respuesta",
    "error": "error",
    "cancelled": "cancelada",
    "merged": "mergeada",
    "discarded": "descartada",
}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS engineering_tasks (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    instructions TEXT NOT NULL,
    status TEXT NOT NULL,
    branch TEXT NOT NULL DEFAULT '',
    base_branch TEXT NOT NULL DEFAULT 'main',
    worktree_path TEXT NOT NULL DEFAULT '',
    engine TEXT NOT NULL DEFAULT 'builtin',
    model TEXT NOT NULL DEFAULT '',
    session_id TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    started_at TEXT NOT NULL DEFAULT '',
    finished_at TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    files_changed TEXT NOT NULL DEFAULT '[]',
    diffstat TEXT NOT NULL DEFAULT '',
    test_status TEXT NOT NULL DEFAULT '',
    test_output_tail TEXT NOT NULL DEFAULT '',
    web_check_status TEXT NOT NULL DEFAULT '',
    pr_number INTEGER,
    pr_url TEXT NOT NULL DEFAULT '',
    pr_draft INTEGER NOT NULL DEFAULT 0,
    ci_status TEXT NOT NULL DEFAULT '',
    ci_url TEXT NOT NULL DEFAULT '',
    head_sha TEXT NOT NULL DEFAULT '',
    remote_kind TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    iteration INTEGER NOT NULL DEFAULT 0,
    fix_rounds INTEGER NOT NULL DEFAULT 0,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_engineering_tasks_status ON engineering_tasks(status, updated_at);
CREATE TABLE IF NOT EXISTS engineering_task_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT NOT NULL,
    at TEXT NOT NULL,
    kind TEXT NOT NULL,
    message TEXT NOT NULL,
    data TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_engineering_task_events_task ON engineering_task_events(task_id, id);
"""

_SAFE_BRANCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,99}$")
_TASK_ID_RE = re.compile(r"^[a-f0-9]{6,32}$")
_SECRET_ENV_RE = re.compile(r"(TOKEN|SECRET|PASSWORD|PASSWD|API_KEY|APIKEY|_KEY$|CREDENTIAL|PRIVATE|COOKIE|SESSION)", re.I)
_TOKEN_PATTERNS = [
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"(https?://)[^/@\s:]+:[^/@\s]+@"),
    re.compile(r"(https?://)x-access-token[^@\s]*@"),
]
_CI_KEYWORDS_RE = re.compile(
    r"(\bci\b|ci/cd|\bworkflows?\b|github actions|\.github|pipeline de ci|despliegue continuo)", re.I
)
_MAX_DIFF_BYTES = 200_000
_ENGINEER_ASKPASS_ENV = "IAN_ENGINEER_GIT_TOKEN"


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _now_iso() -> str:
    return _utc_now().isoformat()


def _slugify(text: str, max_len: int = 40) -> str:
    import unicodedata

    norm = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", norm).strip("-")
    return (slug[:max_len].strip("-")) or "tarea"


def _tail(text: str, max_chars: int = 6000) -> str:
    text = text or ""
    if len(text) <= max_chars:
        return text
    return "…(recortado)…\n" + text[-max_chars:]


def is_sensitive_path(rel: str) -> bool:
    """Same secret blocklist as ``RepoEngineerService``: .env, credentials/, data/, *.db, *.key, *.pem."""
    clean = rel.replace("\\", "/").strip("/")
    parts = [p for p in clean.split("/") if p]
    if not parts:
        return False
    if parts[0] == ".git" or ".git" in parts:
        return True
    if "credentials" in parts or parts[0] == "data":
        return True
    name = parts[-1]
    if name == ".env" or (name.startswith(".env.") and name != ".env.example"):
        return True
    if name.endswith((".db", ".sqlite", ".sqlite3", ".pem", ".key", ".p12", ".pfx")):
        return True
    if name in {"id_rsa", "id_ed25519"}:
        return True
    return False


def sanitized_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """Process env without secrets (tokens, API keys...) for git/pytest/npm subprocesses."""
    env = {k: v for k, v in os.environ.items() if not _SECRET_ENV_RE.search(k)}
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.pop("GIT_ASKPASS", None)
    env.pop("SSH_ASKPASS", None)
    if extra:
        env.update(extra)
    return env


class TaskCancelled(Exception):
    """Raised cooperatively when a task cancellation is requested."""


# ---------------------------------------------------------------------------
# GitHub REST client (urllib, no extra deps)
# ---------------------------------------------------------------------------


class GitHubClient:
    """Minimal GitHub REST/GraphQL client for PRs, CI status and merges."""

    api_base = "https://api.github.com"

    def __init__(self, token: str, slug: str, timeout: float = 20.0) -> None:
        self._token = token
        self.slug = slug.strip().strip("/")
        self.timeout = timeout
        self.owner = self.slug.split("/", 1)[0]

    def _request(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        url = path if path.startswith("http") else f"{self.api_base}{path}"
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Accept", "application/vnd.github+json")
        req.add_header("X-GitHub-Api-Version", "2022-11-28")
        req.add_header("User-Agent", "ian-agent-fleet-engineer")
        req.add_header("Authorization", f"Bearer {self._token}")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8") or "null"
                return json.loads(raw)
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", "ignore")
            try:
                msg = json.loads(raw).get("message") or raw
            except Exception:
                msg = raw
            raise RuntimeError(f"GitHub API {exc.code}: {str(msg)[:300]}") from None
        except urllib.error.URLError as exc:
            raise RuntimeError(f"GitHub API no accesible: {exc.reason}") from None

    def find_open_pr(self, branch: str) -> dict[str, Any] | None:
        head = urllib.parse.quote(f"{self.owner}:{branch}", safe="")
        items = self._request("GET", f"/repos/{self.slug}/pulls?state=open&head={head}")
        if isinstance(items, list) and items:
            return items[0]
        return None

    def create_or_update_pr(self, *, branch: str, base: str, title: str, body: str, draft: bool) -> dict[str, Any]:
        existing = self.find_open_pr(branch)
        if existing:
            pr = self._request("PATCH", f"/repos/{self.slug}/pulls/{existing['number']}", {"title": title, "body": body})
            if bool(existing.get("draft")) and not draft:
                self.mark_ready(pr)
                pr["draft"] = False
            return pr
        payload = {"title": title, "head": branch, "base": base, "body": body, "draft": bool(draft)}
        try:
            return self._request("POST", f"/repos/{self.slug}/pulls", payload)
        except RuntimeError as exc:
            # Draft PRs are not available on every plan (e.g. private repos on Free): retry as a normal PR.
            if draft and "draft" in str(exc).lower():
                payload["draft"] = False
                payload["title"] = f"[WIP] {title}"
                return self._request("POST", f"/repos/{self.slug}/pulls", payload)
            raise

    def mark_ready(self, pr: dict[str, Any]) -> None:
        node_id = pr.get("node_id")
        if not node_id:
            return
        query = "mutation($id: ID!) { markPullRequestReadyForReview(input: {pullRequestId: $id}) { clientMutationId } }"
        self._request("POST", f"{self.api_base}/graphql", {"query": query, "variables": {"id": node_id}})

    def get_pr(self, number: int) -> dict[str, Any]:
        return self._request("GET", f"/repos/{self.slug}/pulls/{int(number)}")

    def ci_status(self, sha: str) -> dict[str, Any]:
        """Return {'state': pending|success|failure|none, 'url': str, 'detail': str}."""
        runs = self._request("GET", f"/repos/{self.slug}/commits/{sha}/check-runs?per_page=100")
        check_runs = runs.get("check_runs", []) if isinstance(runs, dict) else []
        combined = self._request("GET", f"/repos/{self.slug}/commits/{sha}/status")
        statuses = combined.get("statuses", []) if isinstance(combined, dict) else []
        failing_url = ""
        pending = False
        failed = False
        for run in check_runs:
            if run.get("status") != "completed":
                pending = True
                continue
            if run.get("conclusion") in {"failure", "cancelled", "timed_out", "action_required", "startup_failure"}:
                failed = True
                failing_url = failing_url or str(run.get("html_url") or "")
        for st in statuses:
            state = st.get("state")
            if state == "pending":
                pending = True
            elif state in {"failure", "error"}:
                failed = True
                failing_url = failing_url or str(st.get("target_url") or "")
        if not check_runs and not statuses:
            return {"state": "none", "url": "", "detail": "Sin checks todavía"}
        if failed:
            return {"state": "failure", "url": failing_url, "detail": "Algún check ha fallado"}
        if pending:
            return {"state": "pending", "url": "", "detail": "Checks en curso"}
        return {"state": "success", "url": "", "detail": f"{len(check_runs) + len(statuses)} checks en verde"}

    def merge_pr(self, number: int, *, method: str, title: str) -> dict[str, Any]:
        return self._request(
            "PUT",
            f"/repos/{self.slug}/pulls/{int(number)}/merge",
            {"merge_method": method, "commit_title": title},
        )

    def close_pr(self, number: int) -> None:
        self._request("PATCH", f"/repos/{self.slug}/pulls/{int(number)}", {"state": "closed"})

    def delete_branch(self, branch: str) -> None:
        ref = urllib.parse.quote(f"heads/{branch}", safe="/")
        self._request("DELETE", f"/repos/{self.slug}/git/refs/{ref}")


def parse_github_slug(remote_url: str) -> str:
    raw = (remote_url or "").strip()
    if not raw:
        return ""
    m = re.match(r"^(?:ssh://)?git@github\.com[:/](.+?)(?:\.git)?/?$", raw)
    if m:
        return m.group(1)
    m = re.match(r"^https?://(?:[^@/]+@)?github\.com/(.+?)(?:\.git)?/?$", raw)
    if m:
        return m.group(1)
    return ""


def strip_url_credentials(url: str) -> str:
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return url
    if parts.scheme in {"http", "https"} and "@" in parts.netloc:
        host = parts.netloc.rsplit("@", 1)[1]
        return urllib.parse.urlunsplit((parts.scheme, host, parts.path, parts.query, parts.fragment))
    return url


@dataclass
class RemoteInfo:
    """Where the engineer workspace fetches from / pushes to."""

    kind: str  # "github" (token + GitHub) | "other" (non-GitHub remote, e.g. local bare) | "local" (repo_path, no push)
    url: str
    slug: str = ""
    note: str = ""

    @property
    def can_push(self) -> bool:
        return self.kind in {"github", "other"}


# ---------------------------------------------------------------------------
# Coding engines
# ---------------------------------------------------------------------------


@dataclass
class CoderContext:
    task_id: str
    system_prompt: str
    prompt: str
    tools: list[ToolSpec]
    model: str
    max_steps: int
    worktree: Path
    cancel_check: Callable[[], bool]
    on_step: Callable[[str, str, dict[str, Any] | None], None]
    finish_state: dict[str, Any] = field(default_factory=dict)


@dataclass
class CoderOutcome:
    summary: str
    finished: bool
    steps: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    model: str = ""


class CoderEngine(Protocol):
    name: str

    def run(self, ctx: CoderContext) -> CoderOutcome: ...


class BuiltinCoderEngine:
    """Own agentic loop on ``llm_client.generate`` with scoped worktree tools and a step budget."""

    name = "builtin"

    def __init__(self, llm_client: Any, *, db: Any = None, settings: Any = None) -> None:
        self.llm_client = llm_client
        self.db = db
        self.settings = settings

    def _generate(self, **kwargs: Any) -> Any:
        last_exc: Exception | None = None
        for attempt in range(3):
            try:
                return self.llm_client.generate(**kwargs)
            except TypeError:
                kwargs.pop("thinking_budget", None)
                return self.llm_client.generate(**kwargs)
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                low = str(exc).lower()
                if attempt < 2 and any(k in low for k in ("429", "503", "unavailable", "resource_exhausted", "overloaded")):
                    time.sleep(3 * (attempt + 1))
                    continue
                raise
        raise last_exc or RuntimeError("LLM sin respuesta")

    def run(self, ctx: CoderContext) -> CoderOutcome:
        llm = self.llm_client
        model = ctx.model
        chooser = getattr(llm, "choose_best_model", None)
        if model.strip().lower().startswith("auto") and callable(chooser):
            model = chooser("auto-smart")
        thinking_budget = None
        try:
            from src.core.agent_catalog import resolve_agent_thinking_level, thinking_level_to_gemini_budget

            thinking_budget = thinking_level_to_gemini_budget(
                resolve_agent_thinking_level(self.db, "engineer") if self.db is not None else "auto",
                model,
                default_budget=getattr(self.settings, "thinking_budget", 0),
            )
        except Exception:
            thinking_budget = None
        max_out = max(8192, int(getattr(self.settings, "max_output_tokens", 0) or 0))
        tool_map = {t.name: t for t in ctx.tools}
        messages: list[Any] = [llm.make_user_message(ctx.prompt)]
        total_in = total_out = 0
        nudged = False
        call_counts: dict[str, int] = {}
        last_text = ""
        for step in range(max(1, ctx.max_steps)):
            if ctx.cancel_check():
                raise TaskCancelled()
            res = self._generate(
                model=model,
                system_instruction=ctx.system_prompt,
                messages=messages,
                tools=ctx.tools,
                max_output_tokens=max_out,
                thinking_budget=thinking_budget,
            )
            total_in += int(getattr(res, "input_tokens", 0) or 0)
            total_out += int(getattr(res, "output_tokens", 0) or 0)
            if res.text:
                last_text = res.text
            if not res.function_calls:
                if nudged:
                    return CoderOutcome(
                        summary=(res.text or last_text or "").strip(),
                        finished=False,
                        steps=step + 1,
                        input_tokens=total_in,
                        output_tokens=total_out,
                        model=model,
                    )
                nudged = True
                messages.append(llm.make_model_message(res.text, res.raw_content))
                messages.append(
                    llm.make_user_message(
                        "[SISTEMA] Nadie va a responderte durante la tarea. Si aún falta trabajo, continúa usando las "
                        "herramientas. Si ya has terminado (o estás bloqueada y necesitas al usuario), llama ahora a "
                        "`finish(summary_markdown)` con el resumen completo."
                    )
                )
                continue
            messages.append(llm.make_model_message(res.text, res.raw_content))
            results: list[dict[str, Any]] = []
            for call in res.function_calls:
                if ctx.cancel_check():
                    raise TaskCancelled()
                tool = tool_map.get(call.name)
                args = call.args if isinstance(call.args, dict) else {}
                sig = f"{call.name}:{json.dumps(args, sort_keys=True, ensure_ascii=False, default=str)}"
                call_counts[sig] = call_counts.get(sig, 0) + 1
                if tool is None:
                    payload: dict[str, Any] = {"status": "error", "message": f"Herramienta desconocida: {call.name}"}
                elif call_counts[sig] >= 4 and call.name not in {"run_tests", "run_check", "git_diff"}:
                    payload = {
                        "status": "loop_prevented",
                        "message": f"Ya llamaste a `{call.name}` con los mismos argumentos varias veces. Cambia de estrategia.",
                    }
                else:
                    ctx.on_step("tool", call.name, {"args": _preview_args(args)})
                    try:
                        raw = tool.func(**args)
                        payload = raw if isinstance(raw, dict) else {"result": raw}
                    except TaskCancelled:
                        raise
                    except TypeError as exc:
                        payload = {"status": "error", "message": f"Argumentos inválidos para {call.name}: {exc}"}
                    except Exception as exc:  # noqa: BLE001
                        payload = {"status": "error", "message": str(exc)}
                results.append(payload)
            remaining = ctx.max_steps - (step + 1)
            if results and "summary" not in ctx.finish_state and remaining in {ctx.max_steps // 4, 3, 1}:
                # Budget reminder piggybacks on the last tool result (no extra user turn needed).
                results[-1] = {
                    **results[-1],
                    "_sistema": (
                        f"Te quedan {remaining} paso(s). Si los tests están en verde, revisa `git_diff` y llama ya a "
                        "`finish(summary_markdown)`; si no, prioriza dejarlo en verde y documenta lo pendiente."
                    ),
                }
            messages.append(llm.make_tool_results_message(res.function_calls, results))
            if "summary" in ctx.finish_state:
                return CoderOutcome(
                    summary=str(ctx.finish_state["summary"]),
                    finished=True,
                    steps=step + 1,
                    input_tokens=total_in,
                    output_tokens=total_out,
                    model=model,
                )
        summary = self._final_summary(ctx, model, messages, max_out) or (last_text or "").strip()
        return CoderOutcome(
            summary=summary
            or "Se alcanzó el presupuesto máximo de pasos antes de que la ingeniera llamara a `finish`.",
            finished=False,
            steps=ctx.max_steps,
            input_tokens=total_in,
            output_tokens=total_out,
            model=model,
        )


    def _final_summary(self, ctx: CoderContext, model: str, messages: list[Any], max_out: int) -> str:
        """Out of steps without `finish`: one tool-less call so the user still gets a real summary."""
        llm = self.llm_client
        try:
            res = self._generate(
                model=model,
                system_instruction=ctx.system_prompt,
                messages=[
                    *messages,
                    llm.make_user_message(
                        "[SISTEMA] Se acabó el presupuesto de pasos. Sin usar herramientas, escribe ahora el resumen final "
                        "en markdown con: **Qué y por qué**, **Archivos**, **Verificación**, **Riesgos** y **Siguientes pasos**. "
                        "Sé honesta sobre lo que quedó sin terminar."
                    ),
                ],
                tools=None,
                max_output_tokens=max_out,
                thinking_budget=None,
            )
            text = (res.text or "").strip()
            return f"_(Resumen redactado al agotar los pasos)_\n\n{text}" if text else ""
        except Exception:  # noqa: BLE001 - best effort
            logger.warning("No se pudo generar el resumen final del Taller", exc_info=True)
            return ""


class BridgeCoderEngine:
    """Antigravity SDK / agy-cli bridge engine, using the same scoped worktree tools."""

    def __init__(self, kind: str, *, db: Any, settings: Any, agy_quota: Any = None) -> None:
        self.agy_quota = agy_quota
        self.name = kind  # "agy" | "antigravity"
        self.db = db
        self.settings = settings

    def run(self, ctx: CoderContext) -> CoderOutcome:
        if ctx.cancel_check():
            raise TaskCancelled()
        if self.name == "agy":
            from src.core.agy_bridge_client import run_agent_via_agy_bridge

            res = run_agent_via_agy_bridge(
                bridge_url=self.settings.agy_bridge_url,
                bridge_token=self.settings.agy_bridge_token,
                agent_name="engineer",
                model_name=ctx.model,
                system_instruction=ctx.system_prompt,
                prompt_text=ctx.prompt,
                tools=ctx.tools,
                session_id=f"engineering:{ctx.task_id}",
                turn_id=f"eng-{ctx.task_id}-{uuid.uuid4().hex[:6]}",
                db=self.db,
                max_iterations=ctx.max_steps,
                effort="high",
            )
            if res.get("bridge_error") is not None and self.agy_quota is not None:
                self.agy_quota.record_failure(ctx.model, res["bridge_error"])
        else:
            from src.core.antigravity_adapter import run_agent_via_antigravity_sdk

            res = run_agent_via_antigravity_sdk(
                agent_name="engineer",
                model_name=ctx.model,
                api_key=self.settings.engineer_api_key or self.settings.gemini_api_key,
                use_vertex=bool(self.settings.engineer_use_vertex),
                workspace_path=ctx.worktree,
                system_instruction=ctx.system_prompt,
                prompt_text=ctx.prompt,
                tools=ctx.tools,
                session_id=f"engineering:{ctx.task_id}",
                turn_id=f"eng-{ctx.task_id}-{uuid.uuid4().hex[:6]}",
                db=self.db,
                timeout_sec=float(os.getenv("ANTIGRAVITY_TASK_TIMEOUT_SEC", "3600") or 3600),  # tareas largas del Taller
            )
        summary = str(ctx.finish_state.get("summary") or res.get("reply") or "")
        return CoderOutcome(
            summary=summary,
            finished="summary" in ctx.finish_state,
            steps=len(res.get("tools_executed") or []),
            input_tokens=int(res.get("input_tokens") or 0),
            output_tokens=int(res.get("output_tokens") or 0),
            model=ctx.model,
        )


def _preview_args(args: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in args.items():
        if isinstance(v, str) and len(v) > 160:
            out[k] = f"{v[:160]}… ({len(v)} chars)"
        else:
            out[k] = v
    return out


# ---------------------------------------------------------------------------
# Worktree-scoped coder tools
# ---------------------------------------------------------------------------


class WorktreeTools:
    """Tools exposed to the coder, sandboxed to one task worktree."""

    def __init__(
        self,
        service: "EngineeringTaskService",
        task_id: str,
        worktree: Path,
        *,
        allow_ci_changes: bool,
        finish_state: dict[str, Any],
        cancel_check: Callable[[], bool],
    ) -> None:
        self.service = service
        self.task_id = task_id
        self.root = worktree.resolve()
        self.allow_ci_changes = allow_ci_changes
        self.finish_state = finish_state
        self.cancel_check = cancel_check

    # -- sandbox ---------------------------------------------------------
    def _resolve(self, path: str, *, for_write: bool = False) -> tuple[Path, str]:
        raw = (path or "").strip().replace("\\", "/")
        if not raw:
            raise ValueError("Ruta vacía.")
        if raw.startswith("~") or re.match(r"^[A-Za-z]:", raw):
            raise ValueError(f"Ruta no permitida: {path}")
        raw = raw.lstrip("/")
        target = (self.root / raw).resolve()
        if target != self.root and self.root not in target.parents:
            raise ValueError(f"Ruta fuera del worktree de la tarea: {path}")
        rel = target.relative_to(self.root).as_posix() if target != self.root else ""
        if rel and is_sensitive_path(rel):
            raise ValueError(f"Acceso bloqueado por seguridad (archivo sensible): {path}")
        if for_write:
            if not rel:
                raise ValueError("No puedes escribir sobre la raíz del worktree.")
            if rel.startswith(".github/workflows") and not self.allow_ci_changes:
                raise ValueError(
                    "Editar .github/workflows está bloqueado salvo que las instrucciones pidan cambios de CI explícitamente."
                )
            if "node_modules" in rel.split("/"):
                raise ValueError("No se puede escribir en node_modules.")
        return target, rel

    # -- tools -----------------------------------------------------------
    def list_files(self, subdir: str = "") -> dict[str, Any]:
        sub = (subdir or "").strip().strip("/")
        if sub:
            self._resolve(sub)
        args = ["ls-files", "--cached", "--others", "--exclude-standard"]
        if sub:
            args += ["--", sub]
        proc = self.service._git(args, cwd=self.root)
        files = sorted({ln.strip() for ln in proc.stdout.splitlines() if ln.strip() and not is_sensitive_path(ln.strip())})
        truncated = len(files) > 600
        return {"status": "ok", "subdir": sub or "(raíz)", "count": len(files), "truncated": truncated, "files": files[:600]}

    def read_file(self, path: str, start: int = 1, end: int = 250) -> dict[str, Any]:
        target, rel = self._resolve(path)
        if not target.is_file():
            return {"status": "not_found", "path": path, "message": "No existe. Usa list_files o search_code."}
        if target.stat().st_size > 2_000_000:
            return {"status": "error", "message": "Archivo demasiado grande para leerlo (>2 MB)."}
        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        total = len(lines)
        s = max(1, int(start or 1))
        e = min(total, max(s, int(end or s + 249)), s + 399)
        body = "\n".join(f"{i}: {lines[i - 1]}" for i in range(s, e + 1)) if total else ""
        return {"status": "ok", "path": rel, "start": s, "end": e, "total_lines": total, "content": body}

    def search_code(self, query: str, glob: str = "") -> dict[str, Any]:
        q = (query or "").strip()
        if not q:
            return {"status": "error", "message": "query vacía"}
        args = ["grep", "-n", "-I", "-i", "-F", "--untracked", "-e", q]
        if glob.strip():
            args += ["--", glob.strip()]
        proc = self.service._git(args, cwd=self.root, timeout=60)
        matches = []
        for ln in proc.stdout.splitlines():
            parts = ln.split(":", 2)
            if len(parts) < 3 or is_sensitive_path(parts[0]):
                continue
            matches.append({"path": parts[0], "line": int(parts[1]) if parts[1].isdigit() else 0, "text": parts[2].strip()[:200]})
            if len(matches) >= 80:
                break
        return {"status": "ok", "query": q, "count": len(matches), "truncated": len(matches) >= 80, "matches": matches}

    def write_file(self, path: str, content: str) -> dict[str, Any]:
        target, rel = self._resolve(path, for_write=True)
        existed = target.exists()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content if isinstance(content, str) else str(content), encoding="utf-8")
        self.service._event(self.task_id, "edit", f"{'Reescrito' if existed else 'Creado'} {rel}", {"path": rel})
        return {"status": "overwritten" if existed else "created", "path": rel, "lines": len(str(content).splitlines())}

    def edit_file(self, path: str, old: str, new: str, replace_all: bool = False) -> dict[str, Any]:
        target, rel = self._resolve(path, for_write=True)
        if not target.is_file():
            return {"status": "not_found", "path": path, "message": "El archivo no existe; usa write_file para crearlo."}
        if not old:
            return {"status": "error", "message": "`old` no puede estar vacío."}
        raw = target.read_text(encoding="utf-8", errors="replace")
        count = raw.count(old)
        if count == 0:
            hint = ""
            first = old.strip().splitlines()[0].strip() if old.strip() else ""
            if first:
                for idx, line in enumerate(raw.splitlines(), start=1):
                    if first in line:
                        hint = f" La primera línea de `old` aparece en la línea {idx}; revisa espacios/indentación con read_file."
                        break
            return {"status": "no_match", "path": rel, "message": f"`old` no aparece literalmente en el archivo.{hint}"}
        if count > 1 and not replace_all:
            return {
                "status": "ambiguous",
                "path": rel,
                "matches": count,
                "message": f"`old` aparece {count} veces. Añade más contexto para que sea único o usa replace_all=true.",
            }
        updated = raw.replace(old, new) if replace_all else raw.replace(old, new, 1)
        target.write_text(updated, encoding="utf-8")
        self.service._event(self.task_id, "edit", f"Editado {rel}", {"path": rel, "replacements": count if replace_all else 1})
        return {"status": "edited", "path": rel, "replacements": count if replace_all else 1}

    def delete_file(self, path: str) -> dict[str, Any]:
        target, rel = self._resolve(path, for_write=True)
        if not target.is_file():
            return {"status": "not_found", "path": path}
        target.unlink()
        self.service._event(self.task_id, "edit", f"Borrado {rel}", {"path": rel})
        return {"status": "deleted", "path": rel}

    def run_tests(self, path_or_k: str = "") -> dict[str, Any]:
        arg = (path_or_k or "").strip()
        cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
        if arg:
            if "/" in arg or arg.endswith(".py") or "::" in arg:
                file_part = arg.split("::", 1)[0]
                self._resolve(file_part)
                cmd.append(arg)
            else:
                cmd += ["-k", arg]
        res = self.service._run_tests_cmd(cmd, self.root, timeout=self.service.tool_test_timeout, cancel_check=self.cancel_check)
        self.service._event(self.task_id, "tool_tests", f"pytest {arg or '(todo)'}: {res['status']}", {"exit_code": res.get("exit_code")})
        return res

    def run_check(self, kind: str) -> dict[str, Any]:
        clean = (kind or "").strip().lower()
        if clean == "pytest":
            return self.run_tests("")
        if clean == "compileall":
            cmd = [sys.executable, "-m", "compileall", "-q", "-x", r"(node_modules|\.git|/web/)", "."]
            res = self.service._run_tests_cmd(cmd, self.root, timeout=300, cancel_check=self.cancel_check)
            return res
        if clean in {"web_typecheck", "web_build"}:
            return self.service._run_web_check(self.root, clean, cancel_check=self.cancel_check)
        return {"status": "error", "message": "kind debe ser pytest, compileall, web_typecheck o web_build."}

    def git_diff(self, path: str = "") -> dict[str, Any]:
        rel = ""
        if path.strip():
            _, rel = self._resolve(path)
        diff = self.service._worktree_diff(self.root, rel_path=rel, base_ref="HEAD")
        return {"status": "ok", "diff": _tail(diff, 30000), "bytes": len(diff)}

    def finish(self, summary_markdown: str) -> dict[str, Any]:
        text = (summary_markdown or "").strip()
        if not text:
            return {"status": "error", "message": "El resumen no puede estar vacío."}
        self.finish_state["summary"] = text
        return {"status": "finished", "message": "Resumen recibido. El sistema verificará, hará commit y abrirá la PR."}

    def build(self) -> list[ToolSpec]:
        s = "string"
        return [
            ToolSpec("list_files", "Lista archivos del worktree (git ls-files + nuevos), opcionalmente bajo un subdirectorio.",
                     {"type": "object", "properties": {"subdir": {"type": s, "description": "Ej: 'src/core', 'tests', 'web/src'."}}},
                     self.list_files),
            ToolSpec("read_file", "Lee un archivo con números de línea (máx. 400 líneas por llamada).",
                     {"type": "object", "properties": {
                         "path": {"type": s, "description": "Ruta relativa al repo."},
                         "start": {"type": "integer", "description": "Línea inicial (1)."},
                         "end": {"type": "integer", "description": "Línea final (250)."}},
                      "required": ["path"]},
                     self.read_file),
            ToolSpec("search_code", "Busca texto literal (case-insensitive) con git grep -n. Devuelve ruta:línea.",
                     {"type": "object", "properties": {
                         "query": {"type": s, "description": "Texto o símbolo."},
                         "glob": {"type": s, "description": "Pathspec opcional, ej: 'src/**/*.py' o 'tests/'."}},
                      "required": ["query"]},
                     self.search_code),
            ToolSpec("write_file", "Crea o sobrescribe un archivo completo. Para cambios parciales usa edit_file.",
                     {"type": "object", "properties": {
                         "path": {"type": s}, "content": {"type": s, "description": "Contenido completo."}},
                      "required": ["path", "content"]},
                     self.write_file),
            ToolSpec("edit_file", "Reemplaza un fragmento EXACTO (`old`, debe ser único salvo replace_all) por `new`.",
                     {"type": "object", "properties": {
                         "path": {"type": s}, "old": {"type": s, "description": "Texto exacto actual (con indentación)."},
                         "new": {"type": s, "description": "Texto nuevo."},
                         "replace_all": {"type": "boolean", "description": "Reemplazar todas las apariciones."}},
                      "required": ["path", "old", "new"]},
                     self.edit_file),
            ToolSpec("delete_file", "Borra un archivo del worktree.",
                     {"type": "object", "properties": {"path": {"type": s}}, "required": ["path"]},
                     self.delete_file),
            ToolSpec("run_tests", "Ejecuta pytest (-q). Vacío = suite completa; ruta (tests/test_x.py[::test]) o expresión -k.",
                     {"type": "object", "properties": {"path_or_k": {"type": s}}},
                     self.run_tests),
            ToolSpec("run_check", "Ejecuta una verificación: pytest, compileall, web_typecheck (tsc) o web_build (vite).",
                     {"type": "object", "properties": {"kind": {"type": s, "enum": ["pytest", "compileall", "web_typecheck", "web_build"]}},
                      "required": ["kind"]},
                     self.run_check),
            ToolSpec("git_diff", "Muestra el diff de tus cambios (respecto al último commit de la rama).",
                     {"type": "object", "properties": {"path": {"type": s, "description": "Archivo opcional."}}},
                     self.git_diff),
            ToolSpec("finish", "Termina la tarea con el resumen final en markdown (qué/por qué, archivos, verificación, riesgos, siguientes pasos).",
                     {"type": "object", "properties": {"summary_markdown": {"type": s}}, "required": ["summary_markdown"]},
                     self.finish),
        ]


def build_coder_system_prompt(*, branch: str, base: str, max_steps: int, allow_ci_changes: bool) -> str:
    ci_rule = (
        "Puedes modificar .github/workflows porque la tarea lo pide."
        if allow_ci_changes
        else "No toques .github/workflows (bloqueado salvo petición explícita de CI)."
    )
    return (
        "Eres **Valencia**, ingeniera de software senior, trabajando de forma AUTÓNOMA en una copia aislada "
        "(git worktree) del repositorio «Ian Agent Fleet»: backend Python 3.11 + FastAPI en `src/`, tests pytest en "
        "`tests/`, web React + Vite + Tailwind + TypeScript en `web/`. Textos de usuario y prompts en español.\n"
        f"Rama de trabajo: `{branch}` (creada desde `{base}`). Nadie te responderá durante la tarea: decide con criterio "
        "y deja las dudas por escrito en el resumen final.\n\n"
        "PROPORCIONALIDAD: ajusta el esfuerzo al tamaño de la tarea. Un cambio de texto, docs o una línea localizada se hace en "
        "pocos pasos (localizar → leer el fragmento → editar → `git_diff` → `finish`), sin auditar el repo entero ni releer "
        "lo que ya leíste. Las features y bugs reales sí siguen el método completo.\n\n"
        "MÉTODO OBLIGATORIO\n"
        "1. Entiende antes de tocar: localiza con `search_code`/`list_files` los módulos implicados y LEE el código real "
        "(`read_file`) y sus tests (`tests/test_*.py`) antes de editar. No inventes APIs ni símbolos que no hayas leído.\n"
        "2. Planifica el cambio mínimo y coherente con el estilo existente (tipado, nombres, logging, textos en español).\n"
        "3. Edita con `edit_file` (fragmento exacto y único, con contexto suficiente) o `write_file` para archivos nuevos. "
        "No reescribas archivos grandes si basta un parche.\n"
        "4. Añade o ajusta tests que cubran el comportamiento nuevo o el bug corregido.\n"
        "5. Ejecuta `run_tests` sobre los tests afectados y después `run_check('pytest')` (suite completa). Si algo falla, "
        "lee el error, corrige y repite hasta verde. Si tocas `web/`, ejecuta `run_check('web_typecheck')`.\n"
        "6. Revisa `git_diff` antes de terminar para asegurarte de que no hay restos, debug ni cambios ajenos.\n"
        "7. Termina SIEMPRE llamando a `finish(summary_markdown)` con estas secciones: **Qué y por qué**, **Archivos** "
        "(lista con una línea por archivo), **Verificación** (qué tests ejecutaste y resultado), **Riesgos** y "
        "**Siguientes pasos**. Si estás bloqueada y necesitas una decisión del usuario, explícalo en el resumen y llama a finish.\n\n"
        "REGLAS\n"
        "- Solo puedes tocar archivos dentro del worktree; `.env`, `credentials/`, `data/`, `*.db`, `*.key`, `*.pem` están bloqueados. "
        f"{ci_rule}\n"
        "- No hagas commits, push ni merges: el sistema verifica, hace commit, sube la rama y abre la PR por ti.\n"
        "- No añadas dependencias nuevas salvo que sea imprescindible (y dilo en Riesgos). El entorno de ejecución no tiene node/npm; "
        "si `web_typecheck` devuelve not_available, la CI lo comprobará.\n"
        f"- Presupuesto: {max_steps} pasos. Sé eficiente: lee rangos amplios, no repitas llamadas idénticas."
    )


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------


class EngineeringTaskService:
    """Queue + pipeline for autonomous engineering tasks in isolated worktrees."""

    def __init__(
        self,
        db: Any,
        settings: Any,
        llm_client: Any,
        notify_fn: Callable[[str, str, dict[str, Any]], None] | None = None,
        live_tracker: Any = None,
        *,
        base_dir: Path | None = None,
        github_client_factory: Callable[[str, str], Any] | None = None,
        engines: dict[str, CoderEngine] | None = None,
        ci_poll_interval_sec: float = 60.0,
        ci_timeout_sec: float = 40 * 60,
        tool_test_timeout: int = 600,
        verify_test_timeout: int = 900,
        max_fix_rounds: int = 2,
        autostart: bool = True,
    ) -> None:
        self.db = db
        self.settings = settings
        self.llm_client = llm_client
        self.notify_fn = notify_fn
        self.live_tracker = live_tracker
        self.base_dir = Path(base_dir) if base_dir else Path(settings.db_path).parent / "engineer"
        self.workspace = self.base_dir / "workspace"
        self.tasks_dir = self.base_dir / "tasks"
        self.private_dir = self.base_dir / ".private"
        self.github_client_factory = github_client_factory or (lambda token, slug: GitHubClient(token, slug))
        self._engines: dict[str, CoderEngine] = dict(engines or {})
        self.ci_poll_interval_sec = ci_poll_interval_sec
        self.ci_timeout_sec = ci_timeout_sec
        self.tool_test_timeout = tool_test_timeout
        self.verify_test_timeout = verify_test_timeout
        self.max_fix_rounds = max_fix_rounds
        self.autostart = autostart

        self._queue: "queue.Queue[tuple[str, str, dict[str, Any]] | None]" = queue.Queue()
        self._cancel_flags: set[str] = set()
        self._lock = threading.RLock()
        self._git_lock = threading.RLock()
        self._worker: threading.Thread | None = None
        self._stop = threading.Event()
        self._current: str | None = None
        self._job_ids: dict[str, str] = {}
        self._idle = threading.Event()
        self._idle.set()

        self.db.ensure_schema(_SCHEMA)
        self._recover_after_restart()

    # ------------------------------------------------------------------ utils
    @property
    def token(self) -> str:
        return str(getattr(self.settings, "github_token", "") or "").strip()

    def redact(self, text: Any) -> str:
        out = "" if text is None else str(text)
        tok = self.token
        if tok and len(tok) >= 6:
            out = out.replace(tok, "***")
        for pat in _TOKEN_PATTERNS:
            out = pat.sub(lambda m: (m.group(1) if m.lastindex else "") + ("***@" if m.lastindex else "***"), out)
        return out

    def _q(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        with self.db.transaction() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    def _x(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        with self.db.transaction() as conn:
            conn.execute(sql, params)

    def _update(self, task_id: str, **fields: Any) -> None:
        if not fields:
            return
        fields["updated_at"] = _now_iso()
        cols = []
        vals: list[Any] = []
        for k, v in fields.items():
            if k == "files_changed" and not isinstance(v, str):
                v = json.dumps(v, ensure_ascii=False)
            elif isinstance(v, str) and k not in {"worktree_path"}:
                v = self.redact(v)
            cols.append(f"{k} = ?")
            vals.append(v)
        vals.append(task_id)
        self._x(f"UPDATE engineering_tasks SET {', '.join(cols)} WHERE id = ?", tuple(vals))

    def _row(self, task_id: str) -> dict[str, Any] | None:
        clean = (task_id or "").strip().lower().lstrip("#")
        rows = self._q("SELECT * FROM engineering_tasks WHERE id = ?", (clean,))
        if not rows and clean and len(clean) >= 4:
            rows = self._q("SELECT * FROM engineering_tasks WHERE id LIKE ? ORDER BY created_at DESC", (f"{clean}%",))
            if len(rows) > 1:
                rows = []
        if not rows:
            return None
        return self._deserialize(rows[0])

    @staticmethod
    def _deserialize(row: dict[str, Any]) -> dict[str, Any]:
        out = dict(row)
        try:
            out["files_changed"] = json.loads(out.get("files_changed") or "[]")
        except (TypeError, ValueError):
            out["files_changed"] = []
        out["pr_draft"] = bool(out.get("pr_draft"))
        out["status_label"] = STATUS_LABEL_ES.get(str(out.get("status")), str(out.get("status")))
        out["active"] = out.get("status") in ACTIVE_STATUSES
        return out

    def _event(self, task_id: str, kind: str, message: str, data: dict[str, Any] | None = None) -> None:
        msg = self.redact(message)[:2000]
        payload = self.redact(json.dumps(data or {}, ensure_ascii=False, default=str))[:8000]
        try:
            self._x(
                "INSERT INTO engineering_task_events (task_id, at, kind, message, data) VALUES (?, ?, ?, ?, ?)",
                (task_id, _now_iso(), kind, msg, payload),
            )
        except Exception:  # noqa: BLE001 - never break the pipeline for a log line
            logger.exception("No se pudo registrar evento de tarea %s", task_id)
        job_id = self._job_ids.get(task_id)
        if job_id and self.live_tracker is not None:
            try:
                tool = ""
                if kind == "tool":
                    tool = msg
                self.live_tracker.record_step(
                    job_id,
                    kind="tool_call" if kind == "tool" else "status",
                    tool=tool,
                    status="running",
                    detail=msg,
                )
            except Exception:  # noqa: BLE001
                pass

    def _set_status(self, task_id: str, status: str, message: str = "", **fields: Any) -> None:
        if status not in ACTIVE_STATUSES:
            fields.setdefault("finished_at", _now_iso())
        self._update(task_id, status=status, **fields)
        self._event(task_id, "status", message or f"Estado: {STATUS_LABEL_ES.get(status, status)}", {"status": status})

    # --------------------------------------------------------------- subprocess
    def _askpass_script(self) -> Path:
        self.private_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self.private_dir, 0o700)
        script = self.private_dir / "git-askpass.sh"
        content = (
            "#!/bin/sh\n"
            'case "$1" in\n'
            '  Username*|username*) echo "x-access-token" ;;\n'
            f'  *) echo "${_ENGINEER_ASKPASS_ENV}" ;;\n'
            "esac\n"
        )
        if not script.exists() or script.read_text(encoding="utf-8") != content:
            script.write_text(content, encoding="utf-8")
        os.chmod(script, 0o700)
        return script

    def _git_env(self, auth: bool) -> dict[str, str]:
        env = sanitized_env()
        if auth and self.token:
            env["GIT_ASKPASS"] = str(self._askpass_script())
            env[_ENGINEER_ASKPASS_ENV] = self.token
        return env

    def _git(
        self,
        args: list[str],
        *,
        cwd: Path,
        auth: bool = False,
        timeout: int = 300,
    ) -> subprocess.CompletedProcess[str]:
        cmd = ["git", "-c", "credential.helper=", "-c", "core.quotepath=off", *args]
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(cwd),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                env=self._git_env(auth),
                check=False,
            )
        except subprocess.TimeoutExpired:
            return subprocess.CompletedProcess(cmd, 124, "", f"git {' '.join(args[:2])} excedió {timeout}s")
        return subprocess.CompletedProcess(cmd, proc.returncode, proc.stdout, self.redact(proc.stderr))

    def _git_ok(self, args: list[str], *, cwd: Path, auth: bool = False, timeout: int = 300) -> str:
        proc = self._git(args, cwd=cwd, auth=auth, timeout=timeout)
        if proc.returncode != 0:
            raise RuntimeError(self.redact(f"git {' '.join(args[:3])} falló: {(proc.stderr or proc.stdout).strip()[:600]}"))
        return proc.stdout

    def _run_proc(
        self,
        cmd: list[str],
        cwd: Path,
        *,
        timeout: int,
        cancel_check: Callable[[], bool] | None = None,
    ) -> tuple[int, str, bool]:
        """Run a process with a sanitized env; kill the whole group on timeout/cancel."""
        with tempfile.TemporaryFile() as out:
            popen_kwargs: dict[str, Any] = {}
            if os.name != "nt":
                popen_kwargs["start_new_session"] = True
            proc = subprocess.Popen(
                cmd, cwd=str(cwd), stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                env=sanitized_env(), **popen_kwargs,
            )
            deadline = time.monotonic() + timeout
            timed_out = False
            cancelled = False
            while True:
                try:
                    rc = proc.wait(timeout=0.5)
                    break
                except subprocess.TimeoutExpired:
                    if time.monotonic() > deadline:
                        timed_out = True
                    elif cancel_check is not None and cancel_check():
                        cancelled = True
                    if timed_out or cancelled:
                        self._kill(proc)
                        rc = proc.wait()
                        break
            out.seek(0)
            text = out.read().decode("utf-8", errors="replace")
        if cancelled:
            raise TaskCancelled()
        return rc, self.redact(text), timed_out

    @staticmethod
    def _kill(proc: subprocess.Popen[Any]) -> None:
        try:
            if os.name != "nt":
                os.killpg(proc.pid, signal.SIGKILL)
            else:
                proc.kill()
        except Exception:  # noqa: BLE001
            try:
                proc.kill()
            except Exception:
                pass

    def _run_tests_cmd(
        self, cmd: list[str], cwd: Path, *, timeout: int, cancel_check: Callable[[], bool] | None = None
    ) -> dict[str, Any]:
        try:
            rc, out, timed_out = self._run_proc(cmd, cwd, timeout=timeout, cancel_check=cancel_check)
        except TaskCancelled:
            raise
        except Exception as exc:  # noqa: BLE001
            return {"status": "error", "exit_code": -1, "output_tail": str(exc)}
        if timed_out:
            return {"status": "timeout", "exit_code": -1, "output_tail": _tail(out, 4000) + f"\n[timeout {timeout}s]"}
        # pytest exit code 5 = no tests collected -> not a failure of the change itself
        status = "passed" if rc in (0, 5) else "failed"
        return {"status": status, "exit_code": rc, "output_tail": _tail(out, 6000)}

    def npm_available(self) -> bool:
        return shutil.which("npm") is not None

    def _run_web_check(self, root: Path, kind: str, *, cancel_check: Callable[[], bool] | None = None) -> dict[str, Any]:
        web = root / "web"
        if not (web / "package.json").exists():
            return {"status": "not_available", "message": "No existe web/package.json."}
        if not self.npm_available():
            return {"status": "not_available", "message": "not_available: CI lo comprobará (no hay npm en este entorno)."}
        npm = shutil.which("npm") or "npm"
        if not (web / "node_modules").exists():
            rc, out, _ = self._run_proc([npm, "ci", "--no-audit", "--no-fund"], web, timeout=600, cancel_check=cancel_check)
            if rc != 0:
                return {"status": "error", "message": "npm ci falló", "output_tail": _tail(out, 3000)}
        cmd = [shutil.which("npx") or "npx", "tsc", "--noEmit"] if kind == "web_typecheck" else [npm, "run", "build"]
        res = self._run_tests_cmd(cmd, web, timeout=600, cancel_check=cancel_check)
        return res

    # ------------------------------------------------------------- workspace
    def _remote_info(self) -> RemoteInfo:
        repo_path = Path(self.settings.repo_path)
        origin = ""
        if (repo_path / ".git").exists():
            proc = self._git(["remote", "get-url", "origin"], cwd=repo_path, timeout=20)
            origin = proc.stdout.strip() if proc.returncode == 0 else ""
        origin = strip_url_credentials(origin)
        slug = str(getattr(self.settings, "github_repo", "") or "").strip() or parse_github_slug(origin)
        if slug and (parse_github_slug(origin) or not origin):
            if self.token:
                return RemoteInfo(kind="github", url=f"https://github.com/{slug}.git", slug=slug)
            return RemoteInfo(
                kind="local",
                url=str(repo_path),
                slug=slug,
                note="sin GITHUB_TOKEN: la rama queda local en el VPS",
            )
        if origin:
            return RemoteInfo(kind="other", url=origin, note="remoto no GitHub: se sube la rama pero no hay PR ni CI")
        return RemoteInfo(kind="local", url=str(repo_path), note="sin remoto GitHub: la rama queda local en el VPS")

    def _ensure_workspace(self, remote: RemoteInfo) -> None:
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.tasks_dir.mkdir(parents=True, exist_ok=True)
        auth = remote.kind == "github"
        with self._git_lock:
            if not (self.workspace / ".git").exists():
                if self.workspace.exists():
                    shutil.rmtree(self.workspace, ignore_errors=True)
                self._git_ok(["clone", "--no-tags", remote.url, str(self.workspace)], cwd=self.base_dir, auth=auth, timeout=900)
            else:
                self._git_ok(["remote", "set-url", "origin", remote.url], cwd=self.workspace)
            self._git_ok(["config", "user.name", self.settings.engineer_git_name], cwd=self.workspace)
            self._git_ok(["config", "user.email", self.settings.engineer_git_email], cwd=self.workspace)
            self._git_ok(["config", "core.hooksPath", "/dev/null"], cwd=self.workspace)
            self._git_ok(["fetch", "origin", "--prune", "--no-tags"], cwd=self.workspace, auth=auth, timeout=600)

    def _create_worktree(self, task: dict[str, Any]) -> Path:
        path = self.tasks_dir / task["id"]
        base = task["base_branch"]
        with self._git_lock:
            if self._git(["rev-parse", "--verify", f"origin/{base}"], cwd=self.workspace).returncode != 0:
                raise RuntimeError(f"La rama base '{base}' no existe en el remoto.")
            if path.exists():
                self._git(["worktree", "remove", "--force", str(path)], cwd=self.workspace)
                shutil.rmtree(path, ignore_errors=True)
            self._git_ok(["worktree", "add", "-B", task["branch"], str(path), f"origin/{base}"], cwd=self.workspace)
            # Do not track origin/<base>: a plain `git push` must never target the base branch.
            self._git(["branch", "--unset-upstream", task["branch"]], cwd=self.workspace)
        return path

    def _ensure_worktree(self, task: dict[str, Any], remote: RemoteInfo) -> Path:
        if task.get("worktree_path") and (Path(task["worktree_path"]) / ".git").exists():
            return Path(task["worktree_path"])
        path = self.tasks_dir / task["id"]
        branch = task["branch"]
        with self._git_lock:
            self._git(["worktree", "prune"], cwd=self.workspace)
            if self._git(["rev-parse", "--verify", f"refs/heads/{branch}"], cwd=self.workspace).returncode == 0:
                self._git_ok(["worktree", "add", str(path), branch], cwd=self.workspace)
            elif self._git(["rev-parse", "--verify", f"origin/{branch}"], cwd=self.workspace).returncode == 0:
                self._git_ok(["worktree", "add", "-B", branch, str(path), f"origin/{branch}"], cwd=self.workspace)
                self._git(["branch", "--unset-upstream", branch], cwd=self.workspace)
            else:
                raise RuntimeError("La rama de la tarea ya no existe (ni local ni en el remoto).")
        return path

    def _remove_worktree(self, task: dict[str, Any], *, delete_branch: bool) -> None:
        if not (self.workspace / ".git").exists():
            return
        path = Path(task.get("worktree_path") or (self.tasks_dir / task["id"]))
        with self._git_lock:
            if path.exists():
                self._git(["worktree", "remove", "--force", str(path)], cwd=self.workspace)
                shutil.rmtree(path, ignore_errors=True)
            self._git(["worktree", "prune"], cwd=self.workspace)
            if delete_branch and task.get("branch"):
                self._git(["branch", "-D", task["branch"]], cwd=self.workspace)

    def _merge_base(self, root: Path, base_branch: str) -> str:
        proc = self._git(["merge-base", f"origin/{base_branch}", "HEAD"], cwd=root)
        return proc.stdout.strip() if proc.returncode == 0 else "HEAD"

    def _intent_to_add_untracked(self, root: Path) -> None:
        proc = self._git(["ls-files", "--others", "--exclude-standard", "-z"], cwd=root)
        paths = [p for p in proc.stdout.split("\0") if p and not is_sensitive_path(p)]
        for i in range(0, len(paths), 200):
            self._git(["add", "-N", "--", *paths[i : i + 200]], cwd=root)

    def _worktree_diff(self, root: Path, *, rel_path: str = "", base_ref: str = "HEAD") -> str:
        self._intent_to_add_untracked(root)
        args = ["diff", base_ref]
        if rel_path:
            args += ["--", rel_path]
        diff = self._git(args, cwd=root, timeout=120).stdout
        return self.redact(diff)

    def _collect_changes(self, root: Path, base_branch: str) -> tuple[list[dict[str, Any]], str]:
        mb = self._merge_base(root, base_branch)
        self._intent_to_add_untracked(root)
        files: list[dict[str, Any]] = []
        for ln in self._git(["diff", "--numstat", mb], cwd=root).stdout.splitlines():
            parts = ln.split("\t", 2)
            if len(parts) == 3:
                files.append(
                    {
                        "path": parts[2],
                        "additions": int(parts[0]) if parts[0].isdigit() else 0,
                        "deletions": int(parts[1]) if parts[1].isdigit() else 0,
                    }
                )
        stat = self._git(["diff", "--shortstat", mb], cwd=root).stdout.strip()
        return files, stat

    # ------------------------------------------------------------------- queue
    def _ensure_worker(self) -> None:
        if not self.autostart:
            return
        with self._lock:
            if self._worker is not None and self._worker.is_alive():
                return
            self._stop.clear()
            self._worker = threading.Thread(target=self._worker_loop, name="engineering-tasks", daemon=True)
            self._worker.start()

    def _enqueue(self, task_id: str, mode: str, payload: dict[str, Any] | None = None) -> None:
        self._idle.clear()
        self._queue.put((task_id, mode, payload or {}))
        self._ensure_worker()

    def _worker_loop(self) -> None:
        while not self._stop.is_set():
            try:
                item = self._queue.get(timeout=0.5)
            except queue.Empty:
                if self._queue.empty() and self._current is None:
                    self._idle.set()
                continue
            if item is None:
                break
            task_id, mode, payload = item
            self._current = task_id
            try:
                self._process(task_id, mode, payload)
            except Exception:  # noqa: BLE001
                logger.exception("Fallo inesperado procesando tarea de ingeniería %s", task_id)
            finally:
                self._current = None
                if self._queue.empty():
                    self._idle.set()

    def run_next_sync(self) -> bool:
        """Process one queued job in the caller thread (tests / autostart=False)."""
        try:
            item = self._queue.get_nowait()
        except queue.Empty:
            return False
        if item is None:
            return False
        task_id, mode, payload = item
        self._current = task_id
        try:
            self._process(task_id, mode, payload)
        finally:
            self._current = None
        return True

    def wait_idle(self, timeout: float = 60.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._queue.empty() and self._current is None:
                return True
            time.sleep(0.05)
        return False

    def shutdown(self, timeout: float = 5.0) -> None:
        self._stop.set()
        with self._lock:
            for tid in list(self._job_ids):
                self._cancel_flags.add(tid)
        self._queue.put(None)
        if self._worker is not None:
            self._worker.join(timeout=timeout)

    def _recover_after_restart(self) -> None:
        try:
            rows = self._q(
                "SELECT id, status FROM engineering_tasks WHERE status IN (%s)" % ",".join("?" * len(ACTIVE_STATUSES)),
                tuple(ACTIVE_STATUSES),
            )
        except Exception:  # noqa: BLE001
            return
        for row in rows:
            if row["status"] == "queued":
                self._enqueue(row["id"], "start")
            else:
                self._update(
                    row["id"],
                    status="error",
                    error="Interrumpida por un reinicio del servicio. Di «itera la tarea» para retomarla.",
                    finished_at=_now_iso(),
                )

    def _is_cancelled(self, task_id: str) -> bool:
        if task_id in self._cancel_flags:
            return True
        job_id = self._job_ids.get(task_id)
        if job_id and self.live_tracker is not None:
            try:
                if self.live_tracker.is_cancelled(job_id):
                    self._cancel_flags.add(task_id)
                    return True
            except Exception:  # noqa: BLE001
                pass
        return False

    def _check_cancel(self, task_id: str) -> None:
        if self._is_cancelled(task_id):
            raise TaskCancelled()

    # ---------------------------------------------------------------- public API
    def start_task(
        self,
        title: str,
        instructions: str,
        base_branch: str = "main",
        *,
        session_id: str = "",
        engine: str = "auto",
    ) -> dict[str, Any]:
        clean_title = " ".join((title or "").split())[:140]
        clean_instr = (instructions or "").strip()
        base = (base_branch or "main").strip() or "main"
        if not clean_title:
            raise ValueError("La tarea necesita un título.")
        if len(clean_instr) < 10:
            raise ValueError("Las instrucciones son demasiado cortas: describe qué hay que cambiar y cómo verificarlo.")
        if not _SAFE_BRANCH_RE.match(base) or ".." in base:
            raise ValueError(f"Rama base inválida: {base_branch}")
        task_id = uuid.uuid4().hex[:8]
        branch = f"ian/{_slugify(clean_title, 36)}-{task_id[:6]}"
        model = self._resolve_model()
        chosen_engine = self._select_engine(engine, model)
        now = _now_iso()
        self._x(
            """
            INSERT INTO engineering_tasks (id, title, instructions, status, branch, base_branch, engine, model,
                                           session_id, created_at, updated_at)
            VALUES (?, ?, ?, 'queued', ?, ?, ?, ?, ?, ?, ?)
            """,
            (task_id, self.redact(clean_title), self.redact(clean_instr), branch, base, chosen_engine, model,
             session_id or "", now, now),
        )
        position = self._queue.qsize() + (1 if self._current else 0)
        self._event(task_id, "status", f"Tarea en cola (posición {position + 1}).", {"status": "queued"})
        snapshot = self.get_task(task_id) or {"id": task_id}
        self._enqueue(task_id, "start")
        return snapshot

    def continue_task(self, task_id: str, feedback: str) -> dict[str, Any]:
        task = self._row(task_id)
        if task is None:
            raise KeyError(f"No existe la tarea {task_id}.")
        if task["status"] in ACTIVE_STATUSES:
            raise ValueError(f"La tarea {task['id']} sigue en marcha ({task['status_label']}). Espera a que termine o cancélala.")
        if task["status"] in CLOSED_STATUSES:
            raise ValueError(f"La tarea {task['id']} ya está {task['status_label']}; lanza una nueva.")
        fb = (feedback or "").strip()
        if len(fb) < 3:
            raise ValueError("Indica qué quieres que cambie (feedback).")
        self._cancel_flags.discard(task["id"])
        self._update(task["id"], status="queued", error="", finished_at="")
        self._event(task["id"], "feedback", f"Nueva iteración pedida: {fb[:400]}", {"feedback": fb[:4000]})
        snapshot = self.get_task(task["id"]) or {}
        self._enqueue(task["id"], "continue", {"feedback": fb, "prev_status": task["status"]})
        return snapshot

    def cancel_task(self, task_id: str) -> dict[str, Any]:
        task = self._row(task_id)
        if task is None:
            raise KeyError(f"No existe la tarea {task_id}.")
        if task["status"] not in ACTIVE_STATUSES:
            return {"status": "noop", "message": f"La tarea ya está {task['status_label']}.", "task": task}
        self._cancel_flags.add(task["id"])
        if task["status"] == "queued" and self._current != task["id"]:
            self._set_status(task["id"], "cancelled", "Cancelada antes de empezar.")
        else:
            self._event(task["id"], "status", "Cancelación solicitada; se detendrá en el siguiente paso.")
        return {"status": "cancel_requested", "task": self.get_task(task["id"])}

    def list_tasks(self, status: str = "", limit: int = 50) -> list[dict[str, Any]]:
        clean = (status or "").strip().lower()
        if clean == "active":
            rows = self._q(
                "SELECT * FROM engineering_tasks WHERE status IN (%s) ORDER BY created_at DESC LIMIT ?"
                % ",".join("?" * len(ACTIVE_STATUSES)),
                (*ACTIVE_STATUSES, int(limit)),
            )
        elif clean:
            rows = self._q(
                "SELECT * FROM engineering_tasks WHERE status = ? ORDER BY created_at DESC LIMIT ?", (clean, int(limit))
            )
        else:
            rows = self._q("SELECT * FROM engineering_tasks ORDER BY created_at DESC LIMIT ?", (int(limit),))
        out = []
        for r in rows:
            d = self._deserialize(r)
            d.pop("instructions", None)
            d["summary"] = (d.get("summary") or "")[:400]
            d["test_output_tail"] = ""
            out.append(d)
        return out

    def get_task(self, task_id: str, *, events_limit: int = 80) -> dict[str, Any] | None:
        task = self._row(task_id)
        if task is None:
            return None
        task["events"] = self.get_events(task["id"], limit=events_limit)
        return task

    def get_events(self, task_id: str, limit: int = 80) -> list[dict[str, Any]]:
        rows = self._q(
            "SELECT id, at, kind, message, data FROM engineering_task_events WHERE task_id = ? ORDER BY id DESC LIMIT ?",
            (task_id, int(limit)),
        )
        out = []
        for r in reversed(rows):
            try:
                r["data"] = json.loads(r.get("data") or "{}")
            except (TypeError, ValueError):
                r["data"] = {}
            out.append(r)
        return out

    def get_task_diff(self, task_id: str, max_bytes: int = _MAX_DIFF_BYTES) -> dict[str, Any]:
        task = self._row(task_id)
        if task is None:
            raise KeyError(f"No existe la tarea {task_id}.")
        diff = ""
        wt = Path(task["worktree_path"]) if task.get("worktree_path") else None
        try:
            if wt is not None and (wt / ".git").exists():
                mb = self._merge_base(wt, task["base_branch"])
                diff = self._worktree_diff(wt, base_ref=mb)
            elif (self.workspace / ".git").exists() and task.get("branch"):
                ref = task["branch"]
                if self._git(["rev-parse", "--verify", f"refs/heads/{ref}"], cwd=self.workspace).returncode != 0:
                    ref = f"origin/{ref}"
                proc = self._git(["diff", f"origin/{task['base_branch']}...{ref}"], cwd=self.workspace, timeout=120)
                diff = self.redact(proc.stdout) if proc.returncode == 0 else ""
        except Exception as exc:  # noqa: BLE001
            logger.warning("No se pudo calcular el diff de %s: %s", task_id, exc)
        raw = diff.encode("utf-8")
        truncated = len(raw) > max_bytes
        if truncated:
            diff = raw[:max_bytes].decode("utf-8", errors="ignore") + "\n…(diff recortado)…\n"
        return {
            "task_id": task["id"],
            "branch": task["branch"],
            "base_branch": task["base_branch"],
            "diff": diff,
            "truncated": truncated,
            "files_changed": task["files_changed"],
            "diffstat": task["diffstat"],
        }

    def publish_task(self, task_id: str) -> dict[str, Any]:
        """Push a task that was left local (no GITHUB_TOKEN back then) and open its PR.

        Does not re-run the coder: it reuses the committed branch. Safe to call again (the PR is
        created or updated).
        """
        task = self._row(task_id)
        if task is None:
            return {"status": "error", "message": f"No existe la tarea {task_id}."}
        if task.get("pr_url"):
            return {"status": "already_published", "pr_url": task["pr_url"], "branch": task["branch"]}
        if task["status"] in ACTIVE_STATUSES:
            return {"status": "error", "message": "La tarea sigue en marcha; espera a que termine."}
        remote = self._remote_info()
        if remote.kind != "github":
            return {
                "status": "error",
                "message": f"No puedo subirla: {remote.note or 'no hay remoto GitHub'}. Falta GITHUB_TOKEN en el .env del VPS.",
            }
        try:
            self._ensure_workspace(remote)
            branch = task["branch"]
            with self._git_lock:
                if self._git(["rev-parse", "--verify", branch], cwd=self.workspace).returncode != 0:
                    return {"status": "error", "message": f"La rama `{branch}` ya no existe en el VPS."}
                push = self._git(
                    ["push", "origin", f"{branch}:refs/heads/{branch}"],
                    cwd=self.workspace,
                    auth=True,
                    timeout=300,
                )
            if push.returncode != 0:
                return {"status": "error", "message": self.redact(f"git push falló: {(push.stderr or push.stdout).strip()[:400]}")}
            self._event(task_id, "push", f"Rama `{branch}` subida a GitHub (publicación posterior).")
            tests_passed = task.get("test_status") == "passed"
            gh = self.github_client_factory(self.token, remote.slug)
            body = self._pr_body(
                task,
                str(task.get("summary") or ""),
                {"status": task.get("test_status") or "", "output_tail": task.get("test_output_tail") or ""},
                str(task.get("web_check_status") or ""),
                tests_passed,
            )
            pr = gh.create_or_update_pr(
                branch=branch,
                base=task["base_branch"],
                title=f"feat(ian): {task['title']}",
                body=body,
                draft=not tests_passed,
            )
        except Exception as exc:  # noqa: BLE001
            return {"status": "error", "message": self.redact(str(exc))[:400]}
        pr_number = int(pr.get("number") or 0)
        pr_url = str(pr.get("html_url") or "")
        self._set_status(
            task_id,
            "pr_open",
            f"PR #{pr_number} abierta: {pr_url}",
            pr_number=pr_number,
            pr_url=pr_url,
            pr_draft=1 if pr.get("draft", not tests_passed) else 0,
            remote_kind="github",
            note="",
        )
        return {
            "status": "published",
            "branch": branch,
            "branch_url": f"https://github.com/{remote.slug}/tree/{branch}",
            "pr_number": pr_number,
            "pr_url": pr_url,
        }

    def merge_task(
        self, task_id: str, method: str = "squash", confirmed: bool = False, force: bool = False
    ) -> dict[str, Any]:
        task = self._row(task_id)
        if task is None:
            return {"status": "error", "message": f"No existe la tarea {task_id}."}
        if task["status"] in ACTIVE_STATUSES:
            return {"status": "error", "message": "La tarea sigue en marcha; espera a que termine."}
        if task["status"] in CLOSED_STATUSES:
            return {"status": "error", "message": f"La tarea ya está {task['status_label']}."}
        if not task.get("pr_number"):
            return {
                "status": "error",
                "message": (
                    "No hay PR en GitHub para esta tarea (sin GITHUB_TOKEN o remoto no GitHub). "
                    "Nunca mergeo en local sobre el checkout de despliegue: configura GITHUB_TOKEN/GITHUB_REPO e itera la tarea."
                ),
            }
        clean_method = (method or "squash").strip().lower()
        if clean_method not in {"squash", "merge", "rebase"}:
            return {"status": "error", "message": "method debe ser squash, merge o rebase."}
        green = task.get("ci_status") == "success" and task.get("test_status") == "passed"
        if not green and not force:
            return {
                "status": "error",
                "message": (
                    f"No mergeo: tests={task.get('test_status') or '?'} · CI={task.get('ci_status') or '?'}. "
                    "Itera la tarea hasta que esté en verde (o pide explícitamente forzar el merge)."
                ),
            }
        if not confirmed:
            return {
                "status": "confirmation_required",
                "task_id": task["id"],
                "pr_url": task.get("pr_url"),
                "message": (
                    f"Voy a mergear la PR #{task['pr_number']} ({clean_method}) de «{task['title']}» en {task['base_branch']}. "
                    "Ojo: el push a main dispara la CI y el despliegue automático en el VPS."
                ),
            }
        remote = self._remote_info()
        if remote.kind != "github":
            return {"status": "error", "message": "Merge solo vía GitHub API y no hay GITHUB_TOKEN/remoto GitHub configurado."}
        gh = self.github_client_factory(self.token, remote.slug)
        try:
            pr = gh.get_pr(int(task["pr_number"]))
            if pr.get("state") != "open":
                return {"status": "error", "message": f"La PR #{task['pr_number']} no está abierta ({pr.get('state')})."}
            if pr.get("draft"):
                if not force:
                    return {"status": "error", "message": "La PR es borrador (tests en rojo). Solo se mergea forzando."}
                gh.mark_ready(pr)
            res = gh.merge_pr(int(task["pr_number"]), method=clean_method, title=f"feat(ian): {task['title']} (#{task['pr_number']})")
        except Exception as exc:  # noqa: BLE001
            msg = self.redact(str(exc))
            self._event(task["id"], "merge", f"Merge fallido: {msg}")
            return {"status": "error", "message": f"GitHub rechazó el merge: {msg}"}
        if not res.get("merged", False):
            return {"status": "error", "message": self.redact(str(res.get("message") or "GitHub no confirmó el merge."))}
        try:
            gh.delete_branch(task["branch"])
        except Exception as exc:  # noqa: BLE001
            self._event(task["id"], "merge", f"No se pudo borrar la rama remota: {self.redact(str(exc))}")
        self._remove_worktree(task, delete_branch=True)
        self._update(task["id"], worktree_path="")
        self._set_status(
            task["id"],
            "merged",
            f"PR #{task['pr_number']} mergeada ({clean_method}). Push a {task['base_branch']} → CI + despliegue en el VPS.",
            head_sha=str(res.get("sha") or task.get("head_sha") or ""),
        )
        final = self.get_task(task["id"]) or task
        self._notify(final)
        return {
            "status": "merged",
            "task_id": task["id"],
            "pr_url": task.get("pr_url"),
            "merge_sha": res.get("sha"),
            "message": (
                f"Mergeada en {task['base_branch']}. El push a main dispara la CI y, si pasa, el despliegue automático en el VPS."
            ),
        }

    def discard_task(self, task_id: str, confirmed: bool = False) -> dict[str, Any]:
        task = self._row(task_id)
        if task is None:
            return {"status": "error", "message": f"No existe la tarea {task_id}."}
        if task["status"] in ACTIVE_STATUSES:
            return {"status": "error", "message": "La tarea sigue en marcha; cancélala antes de descartarla."}
        if task["status"] in CLOSED_STATUSES:
            return {"status": "error", "message": f"La tarea ya está {task['status_label']}."}
        if not confirmed:
            return {
                "status": "confirmation_required",
                "task_id": task["id"],
                "message": f"Voy a descartar «{task['title']}»: cerrar la PR (si hay), borrar la rama `{task['branch']}` y su worktree.",
            }
        notes: list[str] = []
        remote = self._remote_info()
        if task.get("pr_number") and remote.kind == "github":
            gh = self.github_client_factory(self.token, remote.slug)
            try:
                gh.close_pr(int(task["pr_number"]))
                notes.append(f"PR #{task['pr_number']} cerrada")
            except Exception as exc:  # noqa: BLE001
                notes.append(f"no se pudo cerrar la PR: {self.redact(str(exc))}")
            try:
                gh.delete_branch(task["branch"])
                notes.append("rama remota borrada")
            except Exception as exc:  # noqa: BLE001
                notes.append(f"no se pudo borrar la rama remota: {self.redact(str(exc))}")
        elif remote.can_push and (self.workspace / ".git").exists() and task.get("head_sha"):
            proc = self._git(["push", "origin", "--delete", task["branch"]], cwd=self.workspace, auth=remote.kind == "github", timeout=120)
            if proc.returncode == 0:
                notes.append("rama remota borrada")
        self._remove_worktree(task, delete_branch=True)
        self._update(task["id"], worktree_path="")
        self._set_status(task["id"], "discarded", "Tarea descartada" + (f" ({', '.join(notes)})" if notes else "") + ".")
        return {"status": "discarded", "task_id": task["id"], "notes": notes}

    def housekeeping(self, max_age_days: int = 7) -> dict[str, Any]:
        """Remove worktrees of tasks finished more than ``max_age_days`` ago and prune git metadata."""
        cutoff = (_utc_now() - timedelta(days=max_age_days)).isoformat()
        rows = self._q(
            "SELECT * FROM engineering_tasks WHERE worktree_path != '' AND finished_at != '' AND finished_at < ?",
            (cutoff,),
        )
        removed = 0
        for r in rows:
            task = self._deserialize(r)
            if task["status"] in ACTIVE_STATUSES:
                continue
            self._remove_worktree(task, delete_branch=task["status"] in CLOSED_STATUSES)
            self._update(task["id"], worktree_path="")
            removed += 1
        if (self.workspace / ".git").exists():
            with self._git_lock:
                self._git(["worktree", "prune"], cwd=self.workspace)
                self._git(["gc", "--auto", "--quiet"], cwd=self.workspace, timeout=300)
        return {"removed_worktrees": removed}

    # ---------------------------------------------------------------- engines
    def _resolve_model(self) -> str:
        try:
            saved = self.db.get_runtime_settings()
        except Exception:  # noqa: BLE001
            saved = {}
        models = saved.get("agent_models") if isinstance(saved.get("agent_models"), dict) else {}
        model = str(models.get("engineer") or "").strip()
        if model:
            try:
                from src.core.agent_catalog import resolve_model_alias

                model = resolve_model_alias(model)
            except Exception:  # noqa: BLE001
                pass
        return model or self.settings.engineer_model or self.settings.specialist_model

    def _select_engine(self, requested: str, model: str) -> str:
        req = (requested or "auto").strip().lower()
        if req in self._engines:
            return req
        if self.settings.use_mock_llm:
            return "builtin"
        if req in {"agy", "antigravity", "builtin"}:
            return req
        from src.core.agy_bridge_client import is_agy_cli_model
        from src.core.antigravity_adapter import is_antigravity_model

        if is_agy_cli_model(model):
            return "agy"
        if is_antigravity_model(model):
            return "antigravity"
        return "builtin"

    def _engine(self, name: str) -> CoderEngine:
        if name in self._engines:
            return self._engines[name]
        if name in {"agy", "antigravity"}:
            return BridgeCoderEngine(
                name, db=self.db, settings=self.settings, agy_quota=getattr(self.llm_client, "agy_quota", None),
            )
        return BuiltinCoderEngine(self.llm_client, db=self.db, settings=self.settings)

    def _fallback_model(self) -> str:
        from src.core.agy_bridge_client import is_agy_cli_model
        from src.core.antigravity_adapter import is_antigravity_model

        for cand in (self.settings.engineer_model, self.settings.specialist_model, self.settings.gemini_model):
            if cand and not is_agy_cli_model(cand) and not is_antigravity_model(cand):
                return cand
        return "gemini-3.1-flash-lite"

    # --------------------------------------------------------------- pipeline
    def _process(self, task_id: str, mode: str, payload: dict[str, Any]) -> None:
        task = self._row(task_id)
        if task is None:
            return
        if task["status"] != "queued":
            return
        self._current = task_id
        job_id = None
        if self.live_tracker is not None:
            try:
                job_id = self.live_tracker.start_job(
                    session_id=task.get("session_id") or "engineering",
                    agent_name="engineer",
                    task=f"Taller · {task['title']}",
                    mode="background",
                    parent_agent="engineer",
                    role_name="Taller de Valencia",
                    model_name=task.get("model") or "",
                    job_id=f"eng_{task_id}_{uuid.uuid4().hex[:4]}",
                )
                self._job_ids[task_id] = job_id
            except Exception:  # noqa: BLE001
                job_id = None
        final_status = "error"
        try:
            self._pipeline(task, mode, payload)
            final_status = (self._row(task_id) or {}).get("status", "error")
        except TaskCancelled:
            self._set_status(task_id, "cancelled", "Tarea cancelada.")
            final_status = "cancelled"
        except Exception as exc:  # noqa: BLE001
            logger.exception("Tarea de ingeniería %s falló", task_id)
            msg = self.redact(str(exc))[:1500]
            self._set_status(task_id, "error", f"Error: {msg}", error=msg)
            final_status = "error"
        finally:
            self._cancel_flags.discard(task_id)
            if job_id and self.live_tracker is not None:
                try:
                    row = self._row(task_id) or {}
                    if not self.live_tracker.is_cancelled(job_id):
                        self.live_tracker.finish_job(
                            job_id,
                            status=final_status if final_status in {"cancelled", "error"} else "done",
                            reply=f"{STATUS_EMOJI.get(final_status, '')} {row.get('title', '')}: {STATUS_LABEL_ES.get(final_status, final_status)}",
                            error=str(row.get("error") or ""),
                        )
                except Exception:  # noqa: BLE001
                    pass
            self._job_ids.pop(task_id, None)
            final = self.get_task(task_id)
            if final and final.get("status") in NOTIFY_STATUSES:
                self._notify(final)
        try:
            self.housekeeping()
        except Exception:  # noqa: BLE001
            logger.debug("housekeeping falló", exc_info=True)

    def _pipeline(self, task: dict[str, Any], mode: str, payload: dict[str, Any]) -> None:
        tid = task["id"]
        self._check_cancel(tid)
        iteration = int(task.get("iteration") or 0) + 1
        self._set_status(tid, "preparing", "Preparando el worktree aislado…", started_at=task.get("started_at") or _now_iso(),
                         iteration=iteration, finished_at="")
        remote = self._remote_info()
        self._update(tid, remote_kind=remote.kind, note=remote.note)
        self._ensure_workspace(remote)
        self._check_cancel(tid)
        if mode == "continue":
            wt = self._ensure_worktree(task, remote)
        else:
            wt = self._create_worktree(task)
        self._update(tid, worktree_path=str(wt))
        task = self._row(tid) or task
        self._event(tid, "worktree", f"Worktree listo en rama `{task['branch']}` (base `{task['base_branch']}`).")

        allow_ci = bool(_CI_KEYWORDS_RE.search(task["instructions"] + " " + str(payload.get("feedback") or "")))
        system_prompt = build_coder_system_prompt(
            branch=task["branch"], base=task["base_branch"], max_steps=self._max_steps(), allow_ci_changes=allow_ci
        )
        if mode == "continue":
            prompt = self._continue_prompt(
                task, wt, str(payload.get("feedback") or ""), str(payload.get("prev_status") or "")
            )
        else:
            prompt = (
                f"TAREA: {task['title']}\n\nINSTRUCCIONES DEL USUARIO:\n{task['instructions']}\n\n"
                "Empieza explorando el código relevante. Cuando todo esté en verde, llama a finish."
            )

        self._set_status(tid, "coding", "Programando…")
        outcome = self._run_coder(task, wt, system_prompt, prompt, allow_ci)
        summary = outcome.summary

        fix_round = 0
        test_res: dict[str, Any] = {}
        web_status = ""
        while True:
            self._check_cancel(tid)
            self._set_status(tid, "testing", "Verificando: pytest completo…")
            test_res = self._run_tests_cmd(
                [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
                wt,
                timeout=self.verify_test_timeout,
                cancel_check=lambda: self._is_cancelled(tid),
            )
            files, _ = self._collect_changes(wt, task["base_branch"])
            web_status = ""
            web_tail = ""
            if any(f["path"].startswith("web/") for f in files):
                web_res = self._run_web_check(wt, "web_typecheck", cancel_check=lambda: self._is_cancelled(tid))
                web_status = str(web_res.get("status"))
                web_tail = str(web_res.get("output_tail") or web_res.get("message") or "")
            tests_ok = test_res["status"] == "passed" and web_status in {"", "passed", "not_available"}
            self._update(
                tid,
                test_status=test_res["status"],
                test_output_tail=_tail(test_res.get("output_tail", ""), 6000),
                web_check_status=web_status,
            )
            self._event(
                tid,
                "tests",
                f"pytest: {test_res['status']}" + (f" · web: {web_status}" if web_status else ""),
                {"exit_code": test_res.get("exit_code")},
            )
            if tests_ok or fix_round >= self.max_fix_rounds:
                break
            fix_round += 1
            self._update(tid, fix_rounds=int((self._row(tid) or {}).get("fix_rounds") or 0) + 1)
            self._set_status(tid, "fixing", f"Tests en rojo: ronda de corrección {fix_round}/{self.max_fix_rounds}…")
            failure = _tail(test_res.get("output_tail", ""), 5000)
            if web_status and web_status not in {"passed", "not_available"}:
                failure += f"\n\nWEB ({web_status}):\n{_tail(web_tail, 2500)}"
            fix_prompt = (
                f"TAREA: {task['title']}\n\nINSTRUCCIONES ORIGINALES:\n{task['instructions']}\n\n"
                f"TU RESUMEN ANTERIOR:\n{summary[:3000]}\n\n"
                "La verificación automática ha FALLADO tras tus cambios. Salida (final):\n"
                f"```\n{failure}\n```\n"
                "Analiza la causa raíz (puede ser tu cambio o un test que hay que actualizar con criterio), corrige, "
                "vuelve a ejecutar los tests y llama a finish con el resumen actualizado."
            )
            outcome = self._run_coder(task, wt, system_prompt, fix_prompt, allow_ci)
            summary = outcome.summary or summary
        tests_passed = test_res.get("status") == "passed" and web_status in {"", "passed", "not_available"}

        # ---- commit
        self._check_cancel(tid)
        self._set_status(tid, "committing", "Haciendo commit de archivos seguros…")
        committed, skipped = self._commit(task, wt, summary, tests_passed)
        files, stat = self._collect_changes(wt, task["base_branch"])
        head = self._git(["rev-parse", "HEAD"], cwd=wt).stdout.strip()
        self._update(tid, summary=summary, files_changed=files, diffstat=stat, head_sha=head)
        if skipped:
            self._event(tid, "commit", f"Archivos sensibles NO incluidos: {', '.join(skipped[:10])}")
        if not files:
            self._set_status(
                tid,
                "needs_input",
                "La ingeniera no ha producido cambios en el código. Revisa su respuesta y dime cómo seguir.",
                summary=summary or "No hubo cambios.",
            )
            return
        if not committed and mode == "continue":
            self._event(tid, "commit", "Sin cambios nuevos en esta iteración; se reutiliza el último commit.")

        # ---- push
        if not remote.can_push:
            note = remote.note or "sin GITHUB_TOKEN: la rama queda local en el VPS"
            self._set_status(
                tid,
                "tests_failed" if not tests_passed else "ready",
                f"Commit local listo ({note}).",
                note=note,
            )
            return
        self._check_cancel(tid)
        self._set_status(tid, "pushing", f"Subiendo la rama `{task['branch']}`…")
        push = self._git(
            ["push", "origin", f"{task['branch']}:refs/heads/{task['branch']}"],
            cwd=wt,
            auth=remote.kind == "github",
            timeout=300,
        )
        if push.returncode != 0:
            raise RuntimeError(f"git push falló: {(push.stderr or push.stdout).strip()[:500]}")
        self._event(tid, "push", f"Rama `{task['branch']}` subida a origin.")
        if remote.kind != "github":
            self._set_status(
                tid,
                "tests_failed" if not tests_passed else "ready",
                f"Rama subida ({remote.note}).",
                note=remote.note,
            )
            return

        # ---- PR
        gh = self.github_client_factory(self.token, remote.slug)
        body = self._pr_body(self._row(tid) or task, summary, test_res, web_status, tests_passed)
        pr = gh.create_or_update_pr(
            branch=task["branch"],
            base=task["base_branch"],
            title=f"feat(ian): {task['title']}",
            body=body,
            draft=not tests_passed,
        )
        pr_number = int(pr.get("number") or 0)
        pr_url = str(pr.get("html_url") or "")
        self._set_status(
            tid,
            "pr_open",
            f"PR #{pr_number} {'(borrador) ' if not tests_passed else ''}abierta: {pr_url}",
            pr_number=pr_number,
            pr_url=pr_url,
            pr_draft=1 if pr.get("draft", not tests_passed) else 0,
        )
        if not tests_passed:
            self._set_status(tid, "tests_failed", "Tests en rojo tras las rondas de corrección: PR en borrador para que la revises.",
                             ci_status="skipped")
            return

        # ---- CI
        self._set_status(tid, "ci_running", "Esperando a la CI de GitHub…", ci_status="pending",
                         ci_url=f"https://github.com/{remote.slug}/pull/{pr_number}/checks")
        self._poll_ci(tid, gh, head, pr_number, remote.slug)

    def _poll_ci(self, tid: str, gh: Any, sha: str, pr_number: int, slug: str) -> None:
        deadline = time.monotonic() + self.ci_timeout_sec
        checks_url = f"https://github.com/{slug}/pull/{pr_number}/checks"
        none_since = time.monotonic()
        while True:
            self._check_cancel(tid)
            try:
                st = gh.ci_status(sha)
            except Exception as exc:  # noqa: BLE001
                st = {"state": "pending", "detail": self.redact(str(exc))}
            state = st.get("state")
            if state == "success":
                self._set_status(tid, "ready", "CI en verde. Lista para mergear.", ci_status="success", ci_url=checks_url)
                return
            if state == "failure":
                self._set_status(tid, "ci_failed", "La CI ha fallado.", ci_status="failure", ci_url=st.get("url") or checks_url)
                return
            if state == "none" and time.monotonic() - none_since > max(300.0, self.ci_poll_interval_sec * 5):
                self._set_status(tid, "ready", "No se detectaron checks de CI para el commit.", ci_status="none", ci_url=checks_url)
                return
            if state != "none":
                none_since = time.monotonic()
            if time.monotonic() >= deadline:
                self._set_status(tid, "ready", "La CI no terminó en 40 min; revisa los checks en GitHub.", ci_status="timeout",
                                 ci_url=checks_url)
                return
            # sleep in small slices so cancellation is responsive
            end = time.monotonic() + self.ci_poll_interval_sec
            while time.monotonic() < end:
                self._check_cancel(tid)
                time.sleep(min(1.0, max(0.0, end - time.monotonic())))

    def _max_steps(self) -> int:
        return max(4, int(getattr(self.settings, "engineer_max_steps", 40) or 40))

    def _run_coder(self, task: dict[str, Any], wt: Path, system_prompt: str, prompt: str, allow_ci: bool) -> CoderOutcome:
        tid = task["id"]
        finish_state: dict[str, Any] = {}
        cancel_check = lambda: self._is_cancelled(tid)  # noqa: E731
        tools = WorktreeTools(self, tid, wt, allow_ci_changes=allow_ci, finish_state=finish_state, cancel_check=cancel_check).build()
        engine_name = task.get("engine") or "builtin"
        model = task.get("model") or self._resolve_model()
        if engine_name == "antigravity":
            try:
                saved = self.db.get_runtime_settings()
                sdk_model = str(saved.get("engineer_sdk_model") or "").strip()
                if sdk_model:
                    model = sdk_model
            except Exception:  # noqa: BLE001
                pass

        def on_step(kind: str, message: str, data: dict[str, Any] | None) -> None:
            self._event(tid, kind, message, data)

        ctx = CoderContext(
            task_id=tid, system_prompt=system_prompt, prompt=prompt, tools=tools, model=model,
            max_steps=self._max_steps(), worktree=wt, cancel_check=cancel_check, on_step=on_step,
            finish_state=finish_state,
        )
        quota = getattr(self.llm_client, "agy_quota", None)
        if engine_name == "agy" and quota is not None and not quota.is_available(ctx.model):
            self._event(tid, "engine", "Antigravity sin cuota confirmada. Uso el motor integrado.")
            engine_name = "builtin"
            ctx.model = "auto-smart"
        engine = self._engine(engine_name)
        try:
            outcome = engine.run(ctx)
        except TaskCancelled:
            raise
        except Exception as exc:  # noqa: BLE001
            if engine_name == "builtin":
                raise
            if engine_name == "agy" and quota is not None:
                quota.record_failure(ctx.model, exc)
            self._event(tid, "engine", f"Motor {engine_name} falló ({self.redact(str(exc))[:200]}); sigo con el motor integrado.")
            ctx.model = self._fallback_model()
            ctx.finish_state.clear()
            outcome = self._engine("builtin").run(ctx)
        row = self._row(tid) or {}
        self._update(
            tid,
            input_tokens=int(row.get("input_tokens") or 0) + outcome.input_tokens,
            output_tokens=int(row.get("output_tokens") or 0) + outcome.output_tokens,
            model=outcome.model or model,
        )
        self._event(
            tid,
            "coder",
            ("Ingeniera terminó" if outcome.finished else "Ingeniera se detuvo sin llamar a finish")
            + f" ({outcome.steps} pasos).",
            {"finished": outcome.finished},
        )
        return outcome

    def _continue_prompt(self, task: dict[str, Any], wt: Path, feedback: str, prev_status: str = "") -> str:
        mb = self._merge_base(wt, task["base_branch"])
        stat = self._git(["diff", "--stat", mb], cwd=wt).stdout.strip()
        diff = _tail(self._worktree_diff(wt, base_ref=mb), 24000)
        return (
            f"TAREA: {task['title']}\n\nINSTRUCCIONES ORIGINALES:\n{task['instructions']}\n\n"
            f"RESUMEN DE TU ITERACIÓN ANTERIOR:\n{(task.get('summary') or '(sin resumen)')[:4000]}\n\n"
            f"ESTADO ANTERIOR: {prev_status or '?'} · tests: {task.get('test_status') or '?'} · CI: {task.get('ci_status') or '?'}\n"
            + (f"\nFINAL DE LA SALIDA DE TESTS ANTERIOR:\n```\n{_tail(task.get('test_output_tail') or '', 3000)}\n```\n"
               if task.get("test_status") not in {"", "passed"} else "")
            + f"\nCAMBIOS YA HECHOS EN LA RAMA (vs base):\n{stat}\n\n```diff\n{diff}\n```\n\n"
            f"FEEDBACK NUEVO DEL USUARIO (prioritario):\n{feedback}\n\n"
            "Aplica el feedback sobre la rama existente, verifica con tests y llama a finish con el resumen ACTUALIZADO "
            "de todo el trabajo de la rama."
        )

    def _commit(self, task: dict[str, Any], wt: Path, summary: str, tests_passed: bool) -> tuple[bool, list[str]]:
        proc = self._git(["status", "--porcelain", "-z", "--untracked-files=all"], cwd=wt)
        entries = [e for e in proc.stdout.split("\0") if e]
        paths: list[str] = []
        skip_next = False
        for entry in entries:
            if skip_next:
                skip_next = False
                continue
            code, path = entry[:2], entry[3:]
            if code.startswith("R") or code.startswith("C"):
                skip_next = True  # next entry is the original path
            paths.append(path)
        safe = [p for p in paths if not is_sensitive_path(p)]
        skipped = [p for p in paths if is_sensitive_path(p)]
        # Reset the index first so intent-to-add entries of sensitive files are never committed.
        self._git(["reset", "-q"], cwd=wt)
        for i in range(0, len(safe), 200):
            self._git_ok(["add", "-A", "--", *safe[i : i + 200]], cwd=wt)
        if self._git(["diff", "--cached", "--quiet"], cwd=wt).returncode == 0:
            return False, skipped
        body = _tail(summary or "", 6000).strip()
        verification = "Tests: ✅ en verde" if tests_passed else "Tests: ❌ en rojo (PR en borrador)"
        message = f"feat(ian): {task['title']}\n\n{body}\n\n{verification}\nTarea: {task['id']}\n\nAgente: Valencia (Ian)\n"
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False, suffix=".txt") as fh:
            fh.write(self.redact(message))
            msg_path = fh.name
        try:
            self._git_ok(["commit", "-q", "--no-verify", "-F", msg_path], cwd=wt)
        finally:
            try:
                os.unlink(msg_path)
            except OSError:
                pass
        self._event(task["id"], "commit", f"Commit creado ({len(safe)} archivo(s)).")
        return True, skipped

    def _pr_body(
        self, task: dict[str, Any], summary: str, test_res: dict[str, Any], web_status: str, tests_passed: bool
    ) -> str:
        tail = _tail(test_res.get("output_tail") or "", 1500).strip().splitlines()
        last = tail[-1] if tail else ""
        lines = [
            summary.strip() or "_Sin resumen._",
            "",
            "## Verificación",
            f"- pytest: {'✅' if test_res.get('status') == 'passed' else '❌'} `{last[:200]}`",
        ]
        if web_status:
            lines.append(f"- web typecheck: {web_status}")
        if not tests_passed:
            lines += ["", "> ⚠️ Los tests no pasaban tras las rondas de corrección: PR en borrador."]
        lines += ["", "---", f"Generado por Valencia (Ian) · tarea `{task['id']}`"]
        return self.redact("\n".join(lines))

    # ------------------------------------------------------------- notifications
    def format_notification(self, task: dict[str, Any]) -> tuple[str, str]:
        status = str(task.get("status"))
        emoji = STATUS_EMOJI.get(status, "🛠️")
        title = f"{emoji} Taller · {task.get('title', '')} — {STATUS_LABEL_ES.get(status, status)}"
        summary_lines = [ln.strip() for ln in str(task.get("summary") or "").splitlines() if ln.strip()][:6]
        summary_block = "\n".join(ln[:220] for ln in summary_lines) or str(task.get("error") or "")[:400]
        tests = task.get("test_status") or "—"
        tests_icon = "✅" if tests == "passed" else ("❌" if tests in {"failed", "timeout", "error"} else "·")
        ci = task.get("ci_status") or "—"
        lines = [summary_block, "", f"Tests: {tests_icon} {tests} · CI: {ci}"]
        if task.get("diffstat"):
            lines.append(f"Cambios: {task['diffstat']}")
        if task.get("pr_url"):
            lines.append(f"PR: {task['pr_url']}")
        elif task.get("note"):
            lines.append(f"Nota: {task['note']}")
        tid = task.get("id")
        if status == "ready":
            nxt = f"Puedes decir «mergea la tarea {tid}», «itera la tarea {tid}: …» o «descarta la tarea {tid}»."
        elif status in {"ci_failed", "tests_failed", "error", "needs_input"}:
            nxt = f"Dime «itera la tarea {tid}: …» con indicaciones, o «descarta la tarea {tid}»."
        elif status == "merged":
            nxt = "El push a main dispara la CI y el despliegue automático en el VPS."
        else:
            nxt = ""
        if nxt:
            lines += ["", nxt]
        return title, self.redact("\n".join(lines).strip())

    def _notify(self, task: dict[str, Any]) -> None:
        if self.notify_fn is None:
            return
        try:
            title, body = self.format_notification(task)
            safe_task = {k: v for k, v in task.items() if k not in {"events", "test_output_tail", "instructions"}}
            self.notify_fn(title, body, safe_task)
        except Exception:  # noqa: BLE001
            logger.exception("notify_fn falló para la tarea %s", task.get("id"))
