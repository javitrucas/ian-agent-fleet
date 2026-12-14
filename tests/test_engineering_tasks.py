"""El Taller de Valencia: isolated worktrees, sandboxed coder tools, pipeline, GitHub flow and API."""

from __future__ import annotations

import dataclasses
import json
import subprocess
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.core.background_jobs import LiveAgentTracker
from src.core.database import Database
from src.core.engineering_tasks import (
    EngineeringTaskService,
    RemoteInfo,
    WorktreeTools,
    is_sensitive_path,
    parse_github_slug,
    strip_url_credentials,
)
from src.core.interfaces import LLMTurnResult, ToolCallRequest
from src.interfaces.api_engineering import build_engineering_router
from tests.test_engineer import _make_settings

FAKE_TOKEN = "ghp_" + "Z9" * 18


# ---------------------------------------------------------------- helpers
def _git(*args: str, cwd: Path) -> str:
    proc = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, check=True)
    return proc.stdout.strip()


def _make_repo(tmp_path: Path) -> tuple[Path, Path]:
    """Seed repo → bare `origin.git` → clone as `repo` (the "deploy checkout")."""
    seed = tmp_path / "seed"
    (seed / "src").mkdir(parents=True)
    (seed / "tests").mkdir(parents=True)
    (seed / "src" / "__init__.py").write_text("", encoding="utf-8")
    (seed / "src" / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    (seed / "tests" / "test_calc.py").write_text(
        "from src.calc import add\n\n\ndef test_add():\n    assert add(2, 3) == 5\n", encoding="utf-8"
    )
    (seed / ".gitignore").write_text(".env\ndata/\n__pycache__/\n", encoding="utf-8")
    _git("init", "-q", "-b", "main", cwd=seed)
    _git("config", "user.name", "Seed", cwd=seed)
    _git("config", "user.email", "seed@local", cwd=seed)
    _git("add", "-A", cwd=seed)
    _git("commit", "-q", "-m", "init", cwd=seed)
    origin = tmp_path / "origin.git"
    _git("clone", "-q", "--bare", str(seed), str(origin), cwd=tmp_path)
    repo = tmp_path / "repo"
    _git("clone", "-q", str(origin), str(repo), cwd=tmp_path)
    (repo / ".env").write_text(f"GITHUB_TOKEN={FAKE_TOKEN}\n", encoding="utf-8")
    return origin, repo


def _settings(tmp_path: Path, repo: Path, **overrides: Any):
    base = _make_settings(tmp_path, repo)
    return dataclasses.replace(base, **overrides)


def _calls(*pairs: tuple[str, dict[str, Any]]) -> LLMTurnResult:
    return LLMTurnResult(
        text="",
        function_calls=[ToolCallRequest(id=f"c{i}", name=n, args=a) for i, (n, a) in enumerate(pairs)],
    )


class ScriptedLLM:
    """Fake LLM: pops one scripted turn per `generate` call; defaults to `finish`."""

    def __init__(self, steps: list[Any] | None = None) -> None:
        self.steps = list(steps or [])
        self.prompts: list[str] = []
        self.system_prompts: list[str] = []

    def generate(self, *, model: str, system_instruction: str, messages: list[Any], tools=None, **_: Any) -> LLMTurnResult:
        self.system_prompts.append(system_instruction)
        first = messages[0] if messages else {}
        if isinstance(first, dict) and len(messages) == 1:
            self.prompts.append(str(first.get("text", "")))
        step = self.steps.pop(0) if self.steps else _calls(("finish", {"summary_markdown": "## Hecho\nSin más cambios."}))
        if callable(step):
            step = step(messages)
        return step

    def make_user_message(self, text: str) -> dict[str, Any]:
        return {"role": "user", "text": text}

    def make_model_message(self, text: str, raw_content: Any = None) -> dict[str, Any]:
        return {"role": "model", "text": text}

    def make_tool_results_message(self, calls, results) -> dict[str, Any]:
        return {"role": "tool", "results": [{"name": c.name, "response": r} for c, r in zip(calls, results)]}


def _add_sub_steps(summary: str = "## Qué y por qué\nAñadida `sub`.\n## Verificación\npytest verde") -> list[Any]:
    return [
        _calls(("search_code", {"query": "def add"}), ("read_file", {"path": "src/calc.py"})),
        _calls(
            ("edit_file", {"path": "src/calc.py", "old": "    return a + b\n", "new": "    return a + b\n\n\ndef sub(a, b):\n    return a - b\n"}),
            ("write_file", {"path": "tests/test_sub.py", "content": "from src.calc import sub\n\n\ndef test_sub():\n    assert sub(5, 3) == 2\n"}),
        ),
        _calls(("run_tests", {"path_or_k": "tests/test_sub.py"})),
        _calls(("finish", {"summary_markdown": summary})),
    ]


def _service(tmp_path: Path, repo: Path, llm: Any, **kwargs: Any) -> tuple[EngineeringTaskService, Database, list]:
    settings = _settings(tmp_path, repo, **kwargs.pop("settings_overrides", {}))
    db = Database(settings.db_path)
    notes: list[tuple[str, str, dict]] = []
    svc = EngineeringTaskService(
        db,
        settings,
        llm,
        notify_fn=lambda t, b, task: notes.append((t, b, task)),
        ci_poll_interval_sec=0.01,
        **kwargs,
    )
    return svc, db, notes


def _snapshot_deploy_checkout(repo: Path) -> tuple[str, str, str]:
    return (
        _git("rev-parse", "--abbrev-ref", "HEAD", cwd=repo),
        _git("rev-parse", "HEAD", cwd=repo),
        _git("status", "--porcelain", "--ignored", cwd=repo),
    )


# ------------------------------------------------------------------ tests
def test_pipeline_isolated_worktree_commit_push_and_discard(tmp_path: Path) -> None:
    origin, repo = _make_repo(tmp_path)
    before = _snapshot_deploy_checkout(repo)
    origin_main_before = _git("rev-parse", "refs/heads/main", cwd=origin)
    llm = ScriptedLLM(_add_sub_steps())
    tracker = LiveAgentTracker()
    svc, db, notes = _service(tmp_path, repo, llm, live_tracker=tracker)
    try:
        task = svc.start_task("Añadir resta", "Añade la función sub(a, b) en src/calc.py con su test.")
        assert task["status"] == "queued"
        assert svc.wait_idle(120)
        final = svc.get_task(task["id"])
        assert final is not None
        assert final["status"] == "ready", final["events"]
        assert final["test_status"] == "passed"
        assert final["remote_kind"] == "other"
        assert final["branch"].startswith("ian/anadir-resta-")
        assert {f["path"] for f in final["files_changed"]} == {"src/calc.py", "tests/test_sub.py"}
        assert "2 files changed" in final["diffstat"]
        assert "Añadida `sub`" in final["summary"]

        # The deploy checkout is untouched (branch, HEAD, working tree incl. ignored .env)
        assert _snapshot_deploy_checkout(repo) == before
        assert "def sub" not in (repo / "src" / "calc.py").read_text(encoding="utf-8")
        # Worktree lives under data/engineer/tasks/<id>, not in the repo
        wt = Path(final["worktree_path"])
        assert wt.is_dir() and wt.parent == tmp_path / "data" / "engineer" / "tasks"
        assert "def sub" in (wt / "src" / "calc.py").read_text(encoding="utf-8")

        # Branch pushed to origin; main untouched
        assert _git("rev-parse", "refs/heads/main", cwd=origin) == origin_main_before
        log = _git("log", "-1", "--format=%an|%B", f"refs/heads/{final['branch']}", cwd=origin)
        assert log.startswith("Valencia (Ian)|feat(ian): Añadir resta")
        assert "Agente: Valencia (Ian)" in log
        assert final["head_sha"] == _git("rev-parse", f"refs/heads/{final['branch']}", cwd=origin)

        # Diff, notification and events
        diff = svc.get_task_diff(task["id"])
        assert "+def sub(a, b):" in diff["diff"]
        assert len(notes) == 1 and notes[0][0].startswith("✅")
        assert f"mergea la tarea {task['id']}" in notes[0][1]
        kinds = [e["kind"] for e in final["events"]]
        assert "tool" in kinds and "tests" in kinds and "commit" in kinds and "push" in kinds
        assert "finish" in llm.system_prompts[0] and final["branch"] in llm.system_prompts[0]
        jobs = tracker.snapshot()["recent"]
        assert jobs and jobs[0]["agent_name"] == "engineer" and jobs[0]["status"] == "done"
        assert any(step["tool"] == "edit_file" for step in jobs[0]["steps"])

        # No PR → merge refused (never merges locally)
        refused = svc.merge_task(task["id"], confirmed=True, force=True)
        assert refused["status"] == "error" and "No hay PR" in refused["message"]
        assert _git("rev-parse", "refs/heads/main", cwd=origin) == origin_main_before

        # Discard: preview first, then cleanup of worktree + remote branch
        assert svc.discard_task(task["id"])["status"] == "confirmation_required"
        res = svc.discard_task(task["id"], confirmed=True)
        assert res["status"] == "discarded"
        assert not wt.exists()
        branches = _git("branch", "--list", cwd=origin)
        assert final["branch"] not in branches
        assert svc.get_task(task["id"])["status"] == "discarded"
        assert _snapshot_deploy_checkout(repo) == before
    finally:
        svc.shutdown()
        db.close()


def test_coder_tools_sandbox(tmp_path: Path) -> None:
    origin, repo = _make_repo(tmp_path)
    svc, db, _ = _service(tmp_path, repo, ScriptedLLM(), autostart=False)
    root = tmp_path / "wt"
    root.mkdir()
    _git("init", "-q", "-b", "main", cwd=root)
    (root / "a.py").write_text("x = 1\nx = 1\ny = 2\n", encoding="utf-8")
    (root / ".env").write_text("SECRET=1\n", encoding="utf-8")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("nope", encoding="utf-8")
    (root / "link").symlink_to(outside, target_is_directory=True)
    try:
        finish_state: dict[str, Any] = {}
        tools = WorktreeTools(svc, "t1", root, allow_ci_changes=False, finish_state=finish_state, cancel_check=lambda: False)
        for bad in ("../repo/src/calc.py", "link/secret.txt", "~/x", ".env", "data/demo.db", "credentials/sa.json",
                    "keys/server.pem", ".git/config"):
            with pytest.raises(ValueError):
                tools.read_file(bad)
        with pytest.raises(ValueError):
            tools.write_file(".env", "HACK=1")
        with pytest.raises(ValueError):
            tools.write_file(".github/workflows/ci.yml", "on: push")
        ci_tools = WorktreeTools(svc, "t1", root, allow_ci_changes=True, finish_state={}, cancel_check=lambda: False)
        assert ci_tools.write_file(".github/workflows/ci.yml", "on: push")["status"] == "created"

        assert tools.read_file("a.py")["content"].startswith("1: x = 1")
        assert tools.edit_file("a.py", "z = 3", "z = 4")["status"] == "no_match"
        amb = tools.edit_file("a.py", "x = 1", "x = 2")
        assert amb["status"] == "ambiguous" and amb["matches"] == 2
        assert tools.edit_file("a.py", "x = 1", "x = 2", replace_all=True)["replacements"] == 2
        assert tools.edit_file("a.py", "y = 2", "y = 3")["status"] == "edited"
        assert "a.py" in tools.list_files()["files"]
        assert ".env" not in tools.list_files()["files"]
        assert tools.search_code("y = 3")["matches"][0]["path"] == "a.py"
        assert tools.delete_file("a.py")["status"] == "deleted"
        assert tools.run_check("web_build")["status"] in {"not_available", "error", "passed", "failed"}
        assert tools.finish("## ok")["status"] == "finished" and finish_state["summary"] == "## ok"

        assert is_sensitive_path(".env.production") and not is_sensitive_path(".env.example")
        assert parse_github_slug("git@github.com:me/repo.git") == "me/repo"
        assert parse_github_slug("https://x:y@github.com/me/repo") == "me/repo"
        assert strip_url_credentials(f"https://x-access-token:{FAKE_TOKEN}@github.com/me/r.git") == "https://github.com/me/r.git"
    finally:
        db.close()


def test_tests_failed_still_commits_and_pushes_as_draft_and_blocks_env(tmp_path: Path) -> None:
    origin, repo = _make_repo(tmp_path)
    failing = "def test_broken():\n    assert 1 == 2\n"
    steps = [
        _calls(("write_file", {"path": "tests/test_broken.py", "content": failing}), ("write_file", {"path": ".env", "content": "X=1"})),
        _calls(("finish", {"summary_markdown": "## Intento\nTest roto."})),
        _calls(("finish", {"summary_markdown": "## Fix 1\nNo lo arreglo."})),
        _calls(("finish", {"summary_markdown": "## Fix 2\nSigue roto."})),
    ]
    llm = ScriptedLLM(steps)
    svc, db, notes = _service(tmp_path, repo, llm)
    try:
        task = svc.start_task("Romper tests", "Añade un test que falla para probar el flujo.")
        assert svc.wait_idle(120)
        final = svc.get_task(task["id"])
        assert final["status"] == "tests_failed", final["events"]
        assert final["test_status"] == "failed"
        assert final["fix_rounds"] == 2
        assert "assert 1 == 2" in final["test_output_tail"]
        assert "Fix 2" in final["summary"]
        # The fix rounds got the failure tail back
        fix_prompts = [p for p in llm.prompts if "FALLADO" in p]
        assert len(fix_prompts) == 2 and "assert 1 == 2" in fix_prompts[0]
        # Still committed + pushed so the user can look at it, without the .env
        files = _git("ls-tree", "-r", "--name-only", f"refs/heads/{final['branch']}", cwd=origin).splitlines()
        assert "tests/test_broken.py" in files and ".env" not in files
        assert notes and notes[0][0].startswith("⚠️")
        assert "itera la tarea" in notes[0][1]
    finally:
        svc.shutdown()
        db.close()


def test_continue_task_reuses_branch_with_feedback(tmp_path: Path) -> None:
    origin, repo = _make_repo(tmp_path)
    steps = _add_sub_steps() + [
        _calls(("edit_file", {"path": "src/calc.py", "old": "def sub(a, b):", "new": "def sub(a: int, b: int) -> int:"})),
        _calls(("finish", {"summary_markdown": "## Iteración 2\nTipado añadido."})),
    ]
    llm = ScriptedLLM(steps)
    svc, db, notes = _service(tmp_path, repo, llm)
    try:
        task = svc.start_task("Añadir resta", "Añade la función sub(a, b) en src/calc.py con su test.")
        assert svc.wait_idle(120)
        first_sha = svc.get_task(task["id"])["head_sha"]
        with pytest.raises(ValueError):
            svc.continue_task(task["id"], "")
        svc.continue_task(task["id"], "Añade anotaciones de tipo a sub")
        assert svc.wait_idle(120)
        final = svc.get_task(task["id"])
        assert final["status"] == "ready", final["events"]
        assert final["iteration"] == 2
        assert "Iteración 2" in final["summary"]
        cont_prompt = llm.prompts[-1]
        assert "Añade anotaciones de tipo a sub" in cont_prompt and "Añadida `sub`" in cont_prompt
        assert "+def sub(a, b):" in cont_prompt  # previous diff was provided
        count = _git("rev-list", "--count", f"main..refs/heads/{final['branch']}", cwd=origin)
        assert count == "2"
        assert final["head_sha"] != first_sha
        assert len(notes) == 2
    finally:
        svc.shutdown()
        db.close()


def test_cancel_running_and_queued_tasks(tmp_path: Path) -> None:
    origin, repo = _make_repo(tmp_path)
    started = threading.Event()
    release = threading.Event()

    def _blocking(messages):
        started.set()
        release.wait(20)
        return _calls(("list_files", {}))

    llm = ScriptedLLM([_blocking])
    svc, db, notes = _service(tmp_path, repo, llm)
    try:
        a = svc.start_task("Tarea larga", "Algo que tarda bastante en programarse.")
        b = svc.start_task("Tarea en cola", "Otra cosa que espera en la cola.")
        assert started.wait(30)
        assert svc.get_task(a["id"])["status"] == "coding"
        assert svc.cancel_task(b["id"])["status"] == "cancel_requested"
        assert svc.get_task(b["id"])["status"] == "cancelled"
        svc.cancel_task(a["id"])
        release.set()
        assert svc.wait_idle(60)
        assert svc.get_task(a["id"])["status"] == "cancelled"
        assert svc.get_task(b["id"])["status"] == "cancelled"
        assert svc.get_task(b["id"])["started_at"] == ""
        assert svc.cancel_task(a["id"])["status"] == "noop"
        assert not notes  # user-initiated, no notification
        # Nothing pushed
        assert _git("for-each-ref", "--format=%(refname:short)", "refs/heads", cwd=origin) == "main"
    finally:
        release.set()
        svc.shutdown()
        db.close()


def test_token_never_leaks_into_task_output(tmp_path: Path, monkeypatch) -> None:
    origin, repo = _make_repo(tmp_path)
    monkeypatch.setenv("GITHUB_TOKEN", FAKE_TOKEN)
    monkeypatch.setenv("SOME_API_KEY", FAKE_TOKEN)
    leaky = (
        "import os\n\n\ndef test_env():\n"
        "    print(dict(os.environ))\n"
        f"    print('literal {FAKE_TOKEN}')\n"
        "    assert False\n"
    )
    steps = [
        _calls(("write_file", {"path": "tests/test_leak.py", "content": leaky})),
        _calls(("run_tests", {"path_or_k": "tests/test_leak.py"})),
        _calls(("finish", {"summary_markdown": f"Resumen con {FAKE_TOKEN} dentro"})),
    ]
    svc, db, notes = _service(
        tmp_path, repo, ScriptedLLM(steps), max_fix_rounds=0, settings_overrides={"github_token": FAKE_TOKEN}
    )
    try:
        task = svc.start_task("Fuga", f"Comprueba la redacción del token {FAKE_TOKEN} en todas partes.")
        assert svc.wait_idle(120)
        final = svc.get_task(task["id"])
        assert final["status"] == "tests_failed"
        dumped = json.dumps(final, ensure_ascii=False) + json.dumps(svc.list_tasks(), ensure_ascii=False)
        assert FAKE_TOKEN not in dumped
        assert "***" in final["test_output_tail"]
        with db.transaction() as conn:
            rows = conn.execute("SELECT * FROM engineering_tasks").fetchall()
            ev_rows = conn.execute("SELECT * FROM engineering_task_events").fetchall()
        raw = json.dumps([dict(r) for r in rows] + [dict(r) for r in ev_rows], ensure_ascii=False)
        assert FAKE_TOKEN not in raw
        assert FAKE_TOKEN not in json.dumps(notes, ensure_ascii=False, default=str)
        ws = tmp_path / "data" / "engineer" / "workspace"
        assert FAKE_TOKEN not in (ws / ".git" / "config").read_text(encoding="utf-8")
        assert FAKE_TOKEN not in _git("remote", "get-url", "origin", cwd=ws)
        # commit message on origin is redacted too
        assert FAKE_TOKEN not in _git("log", "-1", "--format=%B", f"refs/heads/{final['branch']}", cwd=origin)
        assert svc.redact(f"https://x-access-token:{FAKE_TOKEN}@github.com/a/b") == "https://***@github.com/a/b"
        script = svc._askpass_script()
        assert FAKE_TOKEN not in script.read_text(encoding="utf-8")
        assert oct(script.stat().st_mode & 0o777) == "0o700"
    finally:
        svc.shutdown()
        db.close()


class FakeGitHub:
    def __init__(self, ci_states: list[str]) -> None:
        self.ci_states = list(ci_states)
        self.prs: list[dict[str, Any]] = []
        self.merged: list[tuple[int, str]] = []
        self.deleted: list[str] = []
        self.closed: list[int] = []

    def create_or_update_pr(self, *, branch, base, title, body, draft):
        pr = {"number": 7 + len(self.prs), "html_url": f"https://github.com/o/r/pull/{7 + len(self.prs)}", "draft": draft}
        self.prs.append({"branch": branch, "base": base, "title": title, "body": body, "draft": draft, **pr})
        return pr

    def ci_status(self, sha):
        state = self.ci_states.pop(0) if len(self.ci_states) > 1 else self.ci_states[0]
        return {"state": state, "url": "https://github.com/o/r/actions/runs/1" if state == "failure" else ""}

    def get_pr(self, number):
        return {"state": "open", "draft": False}

    def mark_ready(self, pr):
        pass

    def merge_pr(self, number, *, method, title):
        self.merged.append((number, method))
        return {"merged": True, "sha": "abc123"}

    def close_pr(self, number):
        self.closed.append(number)

    def delete_branch(self, branch):
        self.deleted.append(branch)


def test_github_flow_pr_ci_and_merge_rules(tmp_path: Path) -> None:
    origin, repo = _make_repo(tmp_path)
    before = _snapshot_deploy_checkout(repo)
    gh_green = FakeGitHub(["none", "pending", "success"])
    clients: list[FakeGitHub] = [gh_green]
    llm = ScriptedLLM(_add_sub_steps() + _add_sub_steps())
    svc, db, notes = _service(
        tmp_path,
        repo,
        llm,
        github_client_factory=lambda token, slug: clients[0],
        settings_overrides={"github_token": FAKE_TOKEN, "github_repo": "o/r"},
    )
    svc._remote_info = lambda: RemoteInfo(kind="github", url=str(origin), slug="o/r")  # type: ignore[method-assign]
    try:
        task = svc.start_task("Añadir resta", "Añade la función sub(a, b) en src/calc.py con su test.")
        assert svc.wait_idle(120)
        final = svc.get_task(task["id"])
        assert final["status"] == "ready", final["events"]
        assert final["pr_number"] == 7 and final["ci_status"] == "success"
        assert gh_green.prs[0]["draft"] is False
        assert gh_green.prs[0]["title"] == "feat(ian): Añadir resta"
        assert "Generado por Valencia (Ian)" in gh_green.prs[0]["body"]
        assert "## Verificación" in gh_green.prs[0]["body"]

        preview = svc.merge_task(task["id"])
        assert preview["status"] == "confirmation_required" and "VPS" in preview["message"]
        merged = svc.merge_task(task["id"], confirmed=True)
        assert merged["status"] == "merged"
        assert gh_green.merged == [(7, "squash")]
        assert gh_green.deleted == [final["branch"]]
        assert not Path(final["worktree_path"]).exists()
        assert svc.get_task(task["id"])["status"] == "merged"
        assert notes[-1][0].startswith("🚀")

        # Second task: CI red → ci_failed, merge refused unless force
        gh_red = FakeGitHub(["failure"])
        clients[0] = gh_red
        t2 = svc.start_task("Otra resta", "Añade la función sub(a, b) otra vez para probar CI roja.")
        assert svc.wait_idle(120)
        f2 = svc.get_task(t2["id"])
        assert f2["status"] == "ci_failed" and f2["ci_url"].endswith("/runs/1")
        refused = svc.merge_task(t2["id"], confirmed=True)
        assert refused["status"] == "error" and "CI=failure" in refused["message"]
        assert gh_red.merged == []
        forced = svc.merge_task(t2["id"], confirmed=True, force=True)
        assert forced["status"] == "merged"
        assert _snapshot_deploy_checkout(repo) == before
    finally:
        svc.shutdown()
        db.close()


def test_api_router_endpoints(tmp_path: Path) -> None:
    origin, repo = _make_repo(tmp_path)
    svc, db, _ = _service(tmp_path, repo, ScriptedLLM(_add_sub_steps()))
    app = FastAPI()
    app.include_router(build_engineering_router(SimpleNamespace(engineering_service=svc)))
    client = TestClient(app)
    empty = FastAPI()
    empty.include_router(build_engineering_router(SimpleNamespace()))
    try:
        assert TestClient(empty).get("/api/engineering/tasks").status_code == 503
        assert client.post("/api/engineering/tasks", json={"title": "x", "instructions": "corto"}).status_code == 422
        resp = client.post(
            "/api/engineering/tasks",
            json={"title": "Añadir resta", "instructions": "Añade la función sub(a, b) en src/calc.py con su test."},
        )
        assert resp.status_code == 200, resp.text
        tid = resp.json()["id"]
        assert svc.wait_idle(120)
        listing = client.get("/api/engineering/tasks").json()
        assert listing["tasks"][0]["id"] == tid and listing["active"] == 0
        detail = client.get(f"/api/engineering/tasks/{tid}").json()
        assert detail["status"] == "ready" and detail["events"]
        diff = client.get(f"/api/engineering/tasks/{tid}/diff").json()
        assert "+def sub" in diff["diff"]
        assert "+def sub" in client.get(f"/api/engineering/tasks/{tid}/diff?format=text").text
        assert client.get("/api/engineering/tasks/deadbeef").status_code == 404
        assert client.post(f"/api/engineering/tasks/{tid}/merge").status_code == 409
        assert client.post(f"/api/engineering/tasks/{tid}/cancel").json()["status"] == "noop"
        assert client.post(f"/api/engineering/tasks/{tid}/continue", json={"feedback": "Añade docstring"}).status_code == 200
        assert svc.wait_idle(120)
        assert client.post(f"/api/engineering/tasks/{tid}/discard").json()["status"] == "discarded"
        assert client.post(f"/api/engineering/tasks/{tid}/discard").status_code == 409
    finally:
        svc.shutdown()
        db.close()


def test_engineer_tools_gate_start_and_merge(tmp_path: Path) -> None:
    from src.core.confirmations import CONFIRMATION_GATED_TOOLS, READ_ONLY_TOOLS, execute_generic_confirmation
    from src.factory import build_app_container
    from src.tools.calendar_api import current_session_var

    origin, repo = _make_repo(tmp_path)
    container = build_app_container(_make_settings(tmp_path, repo))
    llm = ScriptedLLM(_add_sub_steps())
    svc = EngineeringTaskService(container.db, container.settings, llm, ci_poll_interval_sec=0.01)
    container.engineer_service.task_service = svc
    token = current_session_var.set("web:test")
    try:
        engineer = container.orchestrator.specialists["engineer"]
        names = set(engineer._tool_map)
        for removed in ("create_feature_branch", "apply_code_edit", "commit_feature_branch", "merge_feature_to_main", "create_github_pr"):
            assert removed not in names
        assert {"start_engineering_task", "merge_engineering_task", "discard_engineering_task", "continue_engineering_task",
                "cancel_engineering_task", "list_engineering_tasks", "get_engineering_task"} <= names
        assert {"start_engineering_task", "merge_engineering_task", "discard_engineering_task"} <= CONFIRMATION_GATED_TOOLS
        assert {"list_engineering_tasks", "get_engineering_task"} <= READ_ONLY_TOOLS
        assert "continue_engineering_task" not in CONFIRMATION_GATED_TOOLS

        start = engineer._tool_map["start_engineering_task"]
        assert "confirmed" not in start.parameters["properties"]
        # The model "self-confirming" is ignored: a pending confirmation is created instead
        res = start.func(title="Añadir resta", instructions="Añade la función sub(a, b) en src/calc.py con su test.", confirmed=True)
        assert res["status"] == "confirmation_required" and "confirmation_id" in res
        assert svc.list_tasks() == []
        row = container.db.get_pending_confirmation(int(res["confirmation_id"]), session_id="web:test")
        assert "Taller" in row["summary_text"]
        out = execute_generic_confirmation(container.db, row)
        assert out["status"] == "started"
        assert svc.wait_idle(120)
        tid = out["task_id"]
        info = engineer._tool_map["get_engineering_task"].func(task_id=tid)
        assert info["task"]["status"] == "ready"
        # Merge without PR: refused before ever asking the user
        merge = engineer._tool_map["merge_engineering_task"].func(task_id=tid)
        assert merge["status"] == "error"
        listed = engineer._tool_map["list_engineering_tasks"].func()
        assert listed["count"] == 1
    finally:
        current_session_var.reset(token)
        svc.shutdown()
        container.db.close()


def test_housekeeping_prunes_old_worktrees(tmp_path: Path) -> None:
    origin, repo = _make_repo(tmp_path)
    svc, db, _ = _service(tmp_path, repo, ScriptedLLM(_add_sub_steps()))
    try:
        task = svc.start_task("Añadir resta", "Añade la función sub(a, b) en src/calc.py con su test.")
        assert svc.wait_idle(120)
        wt = Path(svc.get_task(task["id"])["worktree_path"])
        assert wt.exists()
        assert svc.housekeeping()["removed_worktrees"] == 0
        with db.transaction() as conn:
            conn.execute("UPDATE engineering_tasks SET finished_at = '2000-01-01T00:00:00+00:00' WHERE id = ?", (task["id"],))
        assert svc.housekeeping()["removed_worktrees"] == 1
        assert not wt.exists()
        # Branch is still on origin, so the task can be iterated later (worktree recreated)
        svc.llm_client.steps = [_calls(("finish", {"summary_markdown": "## Revisado\nNada que cambiar."}))]
        svc.continue_task(task["id"], "Revisa de nuevo")
        assert svc.wait_idle(120)
        again = svc.get_task(task["id"])
        assert again["status"] == "ready" and Path(again["worktree_path"]).exists()
    finally:
        svc.shutdown()
        db.close()


def test_restart_recovery_marks_inflight_tasks(tmp_path: Path) -> None:
    origin, repo = _make_repo(tmp_path)
    svc, db, _ = _service(tmp_path, repo, ScriptedLLM(), autostart=False)
    try:
        task = svc.start_task("Pendiente", "Una tarea que se queda a medias por reinicio.")
        svc._update(task["id"], status="coding")
        svc2 = EngineeringTaskService(db, svc.settings, ScriptedLLM(), autostart=False)
        got = svc2.get_task(task["id"])
        assert got["status"] == "error" and "reinicio" in got["error"]
        time.sleep(0)
    finally:
        db.close()


def test_publish_task_pushes_a_local_only_branch_and_opens_pr(tmp_path: Path) -> None:
    origin, repo = _make_repo(tmp_path)
    gh = FakeGitHub(["success"])
    llm = ScriptedLLM(_add_sub_steps())
    svc, db, _notes = _service(
        tmp_path,
        repo,
        llm,
        github_client_factory=lambda token, slug: gh,
        settings_overrides={"github_token": FAKE_TOKEN, "github_repo": "o/r"},
    )
    # First run without a usable GitHub remote: the branch stays local in the VPS.
    svc._remote_info = lambda: RemoteInfo(kind="local", url=str(repo), slug="o/r", note="sin GITHUB_TOKEN")  # type: ignore[method-assign]
    try:
        task = svc.start_task("Añadir resta", "Añade la función sub(a, b) en src/calc.py con su test.")
        assert svc.wait_idle(120)
        local = svc.get_task(task["id"])
        assert local["status"] == "ready" and not local["pr_url"]
        with pytest.raises(subprocess.CalledProcessError):
            _git("rev-parse", "--verify", f"refs/heads/{local['branch']}", cwd=origin)

        # Token configured later → publish without re-coding.
        svc._remote_info = lambda: RemoteInfo(kind="github", url=str(origin), slug="o/r")  # type: ignore[method-assign]
        res = svc.publish_task(task["id"])
        assert res["status"] == "published", res
        assert res["pr_url"] == "https://github.com/o/r/pull/7"
        assert res["branch_url"] == f"https://github.com/o/r/tree/{local['branch']}"
        assert _git("rev-parse", f"refs/heads/{local['branch']}", cwd=origin) == local["head_sha"]
        after = svc.get_task(task["id"])
        assert after["status"] == "pr_open" and after["pr_number"] == 7 and after["remote_kind"] == "github"
        assert gh.prs[0]["draft"] is False
        assert svc.publish_task(task["id"])["status"] == "already_published"
    finally:
        svc.shutdown()
        db.close()
