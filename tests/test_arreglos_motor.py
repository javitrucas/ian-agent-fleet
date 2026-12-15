"""Arreglos del motor: CI visible para la ingeniera, memoria sin contaminación y zona horaria de las tareas programadas."""

from __future__ import annotations

import subprocess
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.agents.memory_agent import _MEMORY_RULES, should_observe_turn
from src.core import schedules as schedules_mod
from src.core import user_location
from src.core.database import Database
from src.core.interfaces import AgentExecutionResult
from src.core.memory import FACT_MIN_SIMILARITY, FACT_MIN_SIMILARITY_LOCAL, PreferenceMemoryStore
from src.tools import engineer as engineer_mod
from src.tools.engineer import RepoEngineerService, _summarize_ci_log
from src.tools.obsidian import ObsidianVaultService


# --------------------------------------------------------------------------- 1. CI / GitHub Actions


class _FakeActionsClient:
    """Stands in for GitHubActionsClient: no network."""

    def __init__(self, token: str, slug: str) -> None:
        self.token = token
        self.slug = slug
        self.calls: list[tuple[str, Any]] = []

    def list_workflow_runs(self, *, branch: str = "", status: str = "", per_page: int = 10) -> list[dict[str, Any]]:
        self.calls.append(("runs", (branch, status, per_page)))
        return [
            engineer_mod._run_view(
                {
                    "id": 991,
                    "name": "Build Web",
                    "head_branch": "main",
                    "status": "completed",
                    "conclusion": "failure",
                    "created_at": "2026-12-15T07:00:00Z",
                    "html_url": "https://github.com/javi/fleet/actions/runs/991",
                    "head_sha": "abcdef1234567890",
                    "head_commit": {"message": "feat: nueva vista\n\ncuerpo"},
                }
            )
        ]

    def get_workflow_run(self, run_id: int) -> dict[str, Any]:
        return {"id": run_id, "name": "Build Web", "head_branch": "main", "status": "completed", "conclusion": "failure"}

    def list_run_jobs(self, run_id: int) -> list[dict[str, Any]]:
        return [
            {"id": 1, "name": "lint", "conclusion": "success", "steps": []},
            {
                "id": 2,
                "name": "build",
                "conclusion": "failure",
                "html_url": "https://github.com/javi/fleet/actions/runs/991/job/2",
                "steps": [
                    {"name": "Install", "conclusion": "success"},
                    {"name": "npm run build", "conclusion": "failure"},
                ],
            },
        ]

    def get_job_logs(self, job_id: int) -> str:
        noise = "\n".join(f"2026-12-15T07:01:{i % 60:02d}.0000000Z vite transforming chunk {i}" for i in range(500))
        return (
            noise
            + "\n2026-12-15T07:02:00.1234567Z src/views/Life.tsx(42,7): error TS2322: Type 'string' is not assignable to type 'number'."
            + "\n2026-12-15T07:02:01.0000000Z ##[error]Process completed with exit code 2."
        )


def _engineer(tmp_path: Path, *, token: str = "ghp_test", repo_slug: str = "javi/fleet") -> RepoEngineerService:
    repo = tmp_path / "repo"
    (repo / "web").mkdir(parents=True, exist_ok=True)
    settings = SimpleNamespace(github_token=token, github_repo=repo_slug)
    svc = RepoEngineerService(repo_path=repo, db=None, settings=settings)  # type: ignore[arg-type]
    svc.github_client_factory = _FakeActionsClient
    return svc


def test_get_ci_runs_lists_runs_with_filters(tmp_path: Path) -> None:
    svc = _engineer(tmp_path)
    out = svc.get_ci_runs(branch="main", status="failure", limit=5)
    assert out["status"] == "ok" and out["repo"] == "javi/fleet" and out["count"] == 1
    run = out["runs"][0]
    assert run["name"] == "Build Web" and run["conclusion"] == "failure" and run["branch"] == "main"
    assert run["html_url"].endswith("/runs/991") and run["head_sha"] == "abcdef123456"
    assert run["commit_message"] == "feat: nueva vista"


def test_get_ci_run_logs_returns_failed_steps_and_real_error(tmp_path: Path) -> None:
    out = _engineer(tmp_path).get_ci_run_logs(991)
    assert out["status"] == "ok" and out["jobs_total"] == 2
    [job] = out["failed_jobs"]
    assert job["name"] == "build" and job["failed_steps"] == ["npm run build"]
    assert any("error TS2322" in ln for ln in job["error_lines"])
    assert "error TS2322" in job["log_tail"] and "##[error]Process completed" in job["log_tail"]
    # Trimmed to a sane size and without the ISO timestamps.
    assert len(job["log_tail"]) <= 4100 and "2026-12-15T07" not in job["log_tail"]


def test_ci_tools_degrade_without_token_or_bad_id(tmp_path: Path) -> None:
    svc = _engineer(tmp_path, token="")
    assert svc.get_ci_runs()["status"] == "unavailable"
    assert "GITHUB_TOKEN" in svc.get_ci_runs()["message"]
    assert _engineer(tmp_path).get_ci_run_logs("abc")["status"] == "error"


def test_ci_tools_are_registered_for_the_engineer(tmp_path: Path) -> None:
    names = {t.name for t in _engineer(tmp_path).build_tools()}
    assert {"get_ci_runs", "get_ci_run_logs", "run_frontend_build_check"} <= names


def test_github_actions_client_paths_without_network(monkeypatch: pytest.MonkeyPatch) -> None:
    client = engineer_mod.GitHubActionsClient("tok", "javi/fleet")
    seen: list[str] = []

    def _fake_request(method: str, path: str, body: Any = None) -> Any:
        seen.append(path)
        if path.endswith("/jobs?filter=latest&per_page=50"):
            return {"jobs": [{"id": 5}]}
        return {"workflow_runs": [{"id": 1, "name": "CI", "head_branch": "main"}]}

    monkeypatch.setattr(client, "_request", _fake_request)
    runs = client.list_workflow_runs(branch="main", status="failure", per_page=99)
    assert runs[0]["id"] == 1
    assert seen[0] == "/repos/javi/fleet/actions/runs?per_page=30&branch=main&status=failure"
    assert client.list_run_jobs(7) == [{"id": 5}]


def test_summarize_ci_log_bounds_size() -> None:
    raw = "\n".join(f"line {i} " + "x" * 200 for i in range(1000))
    out = _summarize_ci_log(raw)
    assert out["log_lines_total"] == 1000 and len(out["log_tail"]) <= 4100


def test_frontend_build_check_without_npm_is_unavailable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    svc = _engineer(tmp_path)
    (svc.repo_path / "web" / "package.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(engineer_mod.shutil, "which", lambda name: None)
    out = svc.run_frontend_build_check()
    assert out == {
        "status": "unavailable",
        "message": "npm no está instalado en este entorno; usa los logs de CI (get_ci_runs/get_ci_run_logs)",
    }

    # Even if `which` finds something that then vanishes, no exception leaks out.
    monkeypatch.setattr(engineer_mod.shutil, "which", lambda name: "/nope/npm")

    def _boom(*a: Any, **k: Any) -> subprocess.CompletedProcess[str]:
        raise FileNotFoundError(2, "No such file or directory", "npm")

    monkeypatch.setattr(engineer_mod.subprocess, "run", _boom)
    assert svc.run_frontend_build_check()["status"] == "unavailable"


def test_engineer_prompt_requires_ci_logs_before_diagnosing(tmp_path: Path) -> None:
    from src.agents.engineer import build_engineer_agent

    settings = SimpleNamespace(
        github_token="x", timezone="Europe/Dublin", engineer_model="", specialist_model="m", max_tool_iterations=4
    )
    try:
        agent = build_engineer_agent(
            engineer_service=_engineer(tmp_path), llm_client=None, db=None, settings=settings  # type: ignore[arg-type]
        )
    except Exception as exc:  # pragma: no cover - SpecialistAgent signature drift
        pytest.skip(f"SpecialistAgent no construible con stubs: {exc}")
    prompt = agent.system_prompt_builder()
    assert "get_ci_runs" in prompt and "get_ci_run_logs" in prompt and "NUNCA adivines" in prompt


# --------------------------------------------------------------------------- 2. Memoria


def test_reminders_and_single_workouts_are_not_observed() -> None:
    assert should_observe_turn("Recuérdame llamar a mi madre el viernes") is False
    assert should_observe_turn("recuérdame llamar a mi madre los viernes a las 19") is False
    assert should_observe_turn("Hoy entreno Hyrox a las 19:00") is False
    assert should_observe_turn("Ponme un recordatorio para entrenar mañana") is False
    # Explicit routines and preferences still are.
    assert should_observe_turn("Entreno Hyrox los martes por la tarde") is True
    assert should_observe_turn("Prefiero los resúmenes en viñetas") is True
    assert should_observe_turn("Recuerda que soy alérgico a los frutos secos") is True
    # Scheduled runs are never observed.
    assert should_observe_turn("[Tarea programada «Briefing matutino» · 15/12/2026 08:30]\nPrefiero…") is False


def test_observer_rules_forbid_tasks_as_facts_and_ian_as_subject() -> None:
    assert "Recordatorios, tareas" in _MEMORY_RULES and "NO son hechos ni hábitos" in _MEMORY_RULES
    assert "evidencia repetida" in _MEMORY_RULES
    assert "SIEMPRE Javi" in _MEMORY_RULES and "nunca Ian" in _MEMORY_RULES


@pytest.fixture()
def store(tmp_path: Path):
    db = Database(tmp_path / "demo.db")
    vault = ObsidianVaultService(vault_path=tmp_path / "vault_demo", db=db)
    vault.initialize_vault()
    yield PreferenceMemoryStore(db=db, vault_service=vault)
    db.close()


def test_prompt_block_only_injects_relevant_facts(store: PreferenceMemoryStore) -> None:
    assert 0 < FACT_MIN_SIMILARITY_LOCAL < FACT_MIN_SIMILARITY < 1
    store.save_fact_memory(category="rutina", fact_key="rutina_hyrox", summary="Entrena Hyrox los martes y domingos.")
    store.save_fact_memory(
        category="rutina", fact_key="habito_llamar_madre", summary="Javi tiene el hábito de llamar a su madre los viernes."
    )
    store.save_fact_memory(category="perfil", fact_key="vive_en_cork", summary="Vive en Cork, Irlanda.")
    store.save_preference(scope="global", pref_key="formato", rule_text="Responde siempre en viñetas cortas y directas.")

    hyrox = store.get_prompt_block("orchestrator", query_text="planifica mi semana de hyrox")
    assert "Entrena Hyrox" in hyrox
    assert "madre" not in hyrox and "Cork" not in hyrox

    weather = store.get_prompt_block("orchestrator", query_text="qué tiempo hace hoy en Cork")
    assert "Vive en Cork" in weather and "madre" not in weather

    unrelated = store.get_prompt_block("orchestrator", query_text="cuánto he gastado este mes")
    assert "CONTEXTO PERSONAL" not in unrelated
    # Core preferences stay always-on, with or without a query.
    assert "viñetas cortas" in unrelated
    no_query = store.get_prompt_block("calendar")
    assert "viñetas cortas" in no_query and "CONTEXTO PERSONAL" not in no_query


# --------------------------------------------------------------------------- 3. Zona horaria


@pytest.fixture()
def in_cork(tmp_path: Path):
    db = Database(tmp_path / "loc.db")
    user_location.configure(db)
    user_location._persist({"city": "Cork", "timezone": "Europe/Dublin", "latitude": 51.9, "longitude": -8.47, "source": "test"})
    yield
    user_location.reset()
    db.close()


def test_scheduled_briefing_uses_current_location_timezone(in_cork: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """Incident: Cork's 08:30 briefing was stamped 09:30 (frozen Europe/Madrid) and the agenda shifted 1 h."""
    instant = datetime(2026, 12, 15, 8, 30, tzinfo=timezone.utc)  # 08:30 in Cork (UTC+0), 09:30 in Madrid

    class _FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):  # type: ignore[no-untyped-def, override]
            return instant.astimezone(tz) if tz else instant.replace(tzinfo=None)

    monkeypatch.setattr(schedules_mod, "datetime", _FixedDateTime)
    prompts: list[str] = []

    class _Orch:
        def handle_user_message(self, session_id: str, user_text: str, on_event: Any = None) -> AgentExecutionResult:
            prompts.append(user_text)
            return AgentExecutionResult(reply="ok")

    # The factory builds the runner with settings.timezone (Madrid) long before Javi moved to Cork.
    runner = schedules_mod.make_orchestrator_runner(_Orch(), "Europe/Madrid")
    runner({"id": "sch_brief", "name": "Briefing matutino", "prompt": "Hazme el briefing", "agent": "orchestrator"})
    header = prompts[0].splitlines()[0]
    assert "15/12/2026 08:30 (Europe/Dublin)" in header
    assert "09:30" not in header
    assert "`when`" in prompts[0]

    # Same clock the chat path shows in its system prompt.
    from src.agents.base import current_datetime_context

    assert "(Europe/Dublin" in current_datetime_context("Europe/Madrid")


def test_schedule_service_and_snapshot_follow_location(in_cork: None, tmp_path: Path) -> None:
    from src.core.context_snapshot import ContextSnapshotService

    db = Database(tmp_path / "s.db")
    try:
        svc = schedules_mod.ScheduleService(db, "Europe/Madrid")
        assert svc.timezone_name == "Europe/Dublin"
        snap = ContextSnapshotService(cache_path=tmp_path / "snap.json", timezone_name="Europe/Madrid")
        assert snap.timezone_name == "Europe/Dublin"
    finally:
        db.close()


def test_antigravity_session_has_timeout() -> None:
    """Antigravity reintenta 503 sin límite: la sesión debe cortarse y dejar paso al modelo de la API."""
    import asyncio

    import pytest

    from src.core.antigravity_adapter import AntigravityTimeoutError, _run_coro_sync

    async def _hangs() -> None:
        await asyncio.sleep(30)

    with pytest.raises(AntigravityTimeoutError) as exc:
        _run_coro_sync(_hangs, timeout=0.2)
    assert "timeout" in str(exc.value).lower()


def test_antigravity_aborts_on_repeated_503() -> None:
    import asyncio
    import logging
    import threading

    import pytest

    from src.core.antigravity_adapter import _UnavailableWatcher

    w = _UnavailableWatcher(threading.get_ident())
    rec = logging.LogRecord("root", logging.WARNING, __file__, 1,
                            "System step error (HTTP 503): Error 503, high demand", None, None)
    w.emit(rec)
    w.emit(rec)
    assert w.count == 2
    other = logging.LogRecord("root", logging.WARNING, __file__, 1, "System step error (HTTP 503)", None, None)
    other.thread = -1
    w.emit(other)
    assert w.count == 2
