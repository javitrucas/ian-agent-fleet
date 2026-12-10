"""Tests for the read-only Repository Engineer Agent and secret-file blocking."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.config import Settings
from src.factory import build_app_container


def _make_settings(tmp_path: Path, repo_path: Path) -> Settings:
    return Settings(
        telegram_bot_token="test-token",
        telegram_allowed_user_id=123,
        gemini_api_key="",
        gemini_model="gemini-3.1-flash-lite",
        orchestrator_model="gemini-3.1-flash-lite",
        specialist_model="gemini-3.1-flash-lite",
        max_output_tokens=1024,
        max_history_messages=12,
        max_tool_iterations=6,
        thinking_budget=0,
        use_mock_google=True,
        use_mock_llm=True,
        google_credentials_path=tmp_path / "creds.json",
        google_token_path=tmp_path / "tok.json",
        google_calendar_id="primary",
        expenses_sheet_id="mock",
        expenses_sheet_range="Gastos!A1:F200",
        timezone="Europe/Dublin",
        vault_path=tmp_path / "vault_demo",
        db_path=tmp_path / "data" / "demo.db",
        git_user_name="Agente Obsidian",
        git_user_email="agente@local.demo",
        log_level="INFO",
        repo_path=repo_path,
    )


def test_engineer_service_reads_code_and_blocks_secrets(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    (repo / "credentials").mkdir(parents=True)
    (repo / "data").mkdir(parents=True)
    (repo / "src" / "app.py").write_text("def hello():\n    return 'world'\n", encoding="utf-8")
    (repo / ".env").write_text("GEMINI_API_KEY=SUPER_SECRET\n", encoding="utf-8")
    (repo / "credentials" / "service_account.json").write_text('{"private_key": "SECRET"}', encoding="utf-8")

    container = build_app_container(_make_settings(tmp_path, repo))
    try:
        eng = container.engineer_service
        files = eng.list_repo_files()
        assert "src/app.py" in files["files"]
        assert ".env" not in files["files"]
        assert "credentials/service_account.json" not in files["files"]

        search_res = eng.search_code("hello")
        assert search_res["count"] == 1
        assert search_res["matches"][0]["path"] == "src/app.py"

        read_res = eng.read_code_file("src/app.py", start_line=1, end_line=10)
        assert "1: def hello():" in read_res["content"]

        with pytest.raises(ValueError):
            eng.read_code_file(".env")
        with pytest.raises(ValueError):
            eng.read_code_file("credentials/service_account.json")

        recent = eng.get_recent_updates()
        assert recent["recently_modified_files"][0]["path"] == "src/app.py"
    finally:
        container.db.close()


def test_orchestrator_delegates_repo_questions_to_engineer(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "main.py").write_text("print('ok')\n", encoding="utf-8")

    container = build_app_container(_make_settings(tmp_path, repo))
    try:
        res = container.orchestrator.handle_user_message(
            "telegram:123",
            "¿Qué archivos tiene el repositorio y cuáles fueron las últimas actualizaciones?",
        )
        assert "engineer" in res.agents_used
        assert "src/main.py" in res.reply
    finally:
        container.db.close()


def test_engineer_proposes_plans_protects_main_and_edits_feature_branch(tmp_path: Path) -> None:
    import subprocess

    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    (repo / "tests").mkdir(parents=True)
    (repo / "src" / "hello.py").write_text("def greet() -> str:\n    return 'hola'\n", encoding="utf-8")
    (repo / ".env").write_text("GEMINI_API_KEY=SECRET\n", encoding="utf-8")

    subprocess.run(["git", "init", "-b", "main"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@local"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "add", "src/hello.py"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=str(repo), check=True, capture_output=True)

    container = build_app_container(_make_settings(tmp_path, repo))
    try:
        eng = container.engineer_service

        # Models info clarifies Antigravity host vs Gemini API
        models_info = eng.list_available_models()
        assert "Hydrogen High" in models_info["antigravity_host_note"]

        # Propose & save feature plan -> SQLite + Obsidian
        plan_res = eng.save_feature_proposal(
            slug="saludo-ingles",
            title="Añadir saludo bilingüe",
            summary="Actualizar greet() para devolver saludo mejorado.",
            architecture_plan="Editar src/hello.py y verificar con test.",
            files_to_touch=["src/hello.py"],
            test_plan="Ejecutar test unitario.",
        )
        assert plan_res["status"] == "saved"
        assert (container.vault_service.vault_path / plan_res["obsidian_path"]).is_file()
        assert eng.list_feature_plans()["count"] == 1

        # Edits without confirmation are rejected
        no_conf = eng.apply_code_edit(
            "src/hello.py", mode="patch", target="return 'hola'", replacement="return 'hola mundo'", confirmed=False
        )
        assert no_conf["status"] == "confirmation_required"

        # Edits on protected `main` branch are blocked even if confirmed=True
        on_main = eng.apply_code_edit(
            "src/hello.py", mode="patch", target="return 'hola'", replacement="return 'hola mundo'", confirmed=True
        )
        assert on_main["status"] == "error"

        # Secrets remain blocked even with confirmed=True
        with pytest.raises(ValueError):
            eng.apply_code_edit(".env", mode="overwrite", content="HACK=1", confirmed=True)

        # Create isolated feature branch -> patch -> commit -> plan marked implemented
        br = eng.create_feature_branch("feat/saludo-ingles", confirmed=True)
        assert br["status"] == "ok"
        assert br["current_branch"] == "feat/saludo-ingles"

        patched = eng.apply_code_edit(
            "src/hello.py", mode="patch", target="return 'hola'", replacement="return 'hola mundo'", confirmed=True
        )
        assert patched["status"] == "patched"
        assert "hola mundo" in (repo / "src" / "hello.py").read_text(encoding="utf-8")

        committed = eng.commit_feature_branch("feat: improve greeting", plan_slug="saludo-ingles", confirmed=True)
        assert committed["status"] == "committed"
        assert eng.list_feature_plans(status="implemented")["count"] == 1

        # Merge feature branch cleanly into main with rollback SHA recorded (without external tests/remote)
        merged = eng.merge_feature_to_main(
            branch_name="feat/saludo-ingles",
            plan_slug="saludo-ingles",
            push_to_remote=False,
            run_tests_first=False,
            confirmed=True,
        )
        assert merged["status"] == "merged"
        assert merged["target_branch"] == "main"
        assert merged["rollback_before_commit"]
        assert merged["merge_commit"]
        assert "hola mundo" in (repo / "src" / "hello.py").read_text(encoding="utf-8")
    finally:
        container.db.close()


def test_engineer_antigravity_sdk_guards_and_execution(monkeypatch, tmp_path: Path) -> None:
    import subprocess

    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "mod.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "init", "-b", "main"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@local"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "add", "src/mod.py"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=str(repo), check=True, capture_output=True)

    settings = _make_settings(tmp_path, repo)
    # Simulate non-mock runtime with engineer_api_key configured
    real_settings = Settings(
        **{
            **settings.__dict__,
            "use_mock_llm": False,
            "gemini_api_key": "fake-main-key",
            "engineer_api_key": "fake-eng-key",
            "engineer_model": "gemini-4-hydrogen",
        }
    )
    container = build_app_container(real_settings)
    try:
        eng = container.engineer_service
        info = eng.list_available_models()
        assert info["engineer_api_key_configured"] is True
        assert info["antigravity_sdk_installed"] is True

        # Editing requires confirmation
        need_conf = eng.run_antigravity_task("Refactoriza mod.py", mode="implement_on_branch", confirmed=False)
        assert need_conf["status"] == "confirmation_required"

        # Editing on protected `main` is blocked
        blocked_main = eng.run_antigravity_task("Refactoriza mod.py", mode="implement_on_branch", confirmed=True)
        assert blocked_main["status"] == "error"

        captured: list[dict] = []

        def _fake_sdk(**kwargs):
            captured.append(kwargs)
            return {
                "status": "ok",
                "model": kwargs["model"],
                "mode": "implement_on_branch" if kwargs["allow_edits"] else "read_only",
                "reply": "Refactor completado vía Antigravity SDK.",
            }

        monkeypatch.setattr(eng, "_execute_antigravity_sdk", _fake_sdk)

        # Read-only analysis succeeds even on main
        ro = eng.run_antigravity_task("Analiza mod.py", mode="read_only")
        assert ro["status"] == "ok"
        assert captured[-1]["allow_edits"] is False
        assert captured[-1]["api_key"] == "fake-eng-key"
        assert captured[-1]["model"] == "gemini-4-hydrogen"

        # Implement succeeds once on a feature branch with confirmed=True
        eng.create_feature_branch("feat/agy-refactor", confirmed=True)
        impl = eng.run_antigravity_task("Refactoriza mod.py", mode="implement_on_branch", confirmed=True)
        assert impl["status"] == "ok"
        assert captured[-1]["allow_edits"] is True

        # Runtime setting engineer_sdk_model overrides default dynamically
        container.db.set_runtime_settings({"engineer_sdk_model": "gemini-3.1-pro-preview-customtools", "engineer_use_vertex": True})
        eng.run_antigravity_task("Revisa mod.py", mode="read_only")
        assert captured[-1]["model"] == "gemini-3.1-pro-preview-customtools"
        assert captured[-1]["use_vertex"] is True

        # Any fleet specialist can also be switched to gemini-4-hydrogen via SpecialistAgent.run
        from src.agents import base as base_mod

        called_specs: list[dict] = []

        def _fake_universal_sdk(**kwargs):
            called_specs.append(kwargs)
            return {
                "reply": "OK desde Antigravity SDK universal",
                "input_tokens": 10,
                "output_tokens": 5,
                "tools_executed": [],
                "pending_confirmations": [],
            }

        monkeypatch.setattr(base_mod, "run_agent_via_antigravity_sdk", _fake_universal_sdk)
        container.orchestrator.specialists["calendar"].model_name = "gemini-4-hydrogen"
        cal_res = container.orchestrator.specialists["calendar"].run(
            session_id="test:agy", turn_id="t1", task="¿Qué eventos hay hoy?"
        )
        assert "Antigravity SDK universal" in cal_res.reply
        assert called_specs[-1]["agent_name"] == "calendar"
        assert called_specs[-1]["model_name"] == "gemini-4-hydrogen"
    finally:
        container.db.close()


def test_engineer_git_panel_diff_artifact_and_github_pr_guards(tmp_path: Path) -> None:
    import subprocess
    from src.tools.graphics import current_artifacts_var

    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "app.py").write_text("def greet():\n    return 'hola'\n", encoding="utf-8")
    subprocess.run(["git", "init", "-b", "main"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@local"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "remote", "add", "origin", "git@github.com:javitrucas/ian-agent-fleet.git"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "add", "src/app.py"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=str(repo), check=True, capture_output=True)

    container = build_app_container(_make_settings(tmp_path, repo))
    try:
        eng = container.engineer_service
        eng.create_feature_branch("feat/code-ui", confirmed=True)
        eng.apply_code_edit("src/app.py", mode="patch", target="return 'hola'", replacement="return 'hola v2'", confirmed=True)

        panel = eng.get_repo_git_panel()
        assert panel["git_initialized"] is True
        assert panel["current_branch"] == "feat/code-ui"
        assert panel["github_repo"] == "javitrucas/ian-agent-fleet"
        assert "https://github.com/javitrucas/ian-agent-fleet/compare/main...feat/code-ui" in panel["compare_url"]
        assert any(f["path"] == "src/app.py" for f in panel["changed_files"])
        assert "+    return 'hola v2'" in panel["unified_diff"]

        # Preview diff inside chat registers a VisualArtifact with kind='code'
        token = current_artifacts_var.set([])
        try:
            diff_res = eng.preview_code_diff_in_chat(title="Cambio en app.py", summary="Actualiza saludo")
            arts = current_artifacts_var.get()
        finally:
            current_artifacts_var.reset(token)

        assert diff_res["status"] == "ok"
        assert diff_res["additions"] >= 1
        assert arts is not None and len(arts) == 1
        assert arts[0].kind == "code"
        assert "hola v2" in arts[0].html

        # PR requires confirmed=True and clean working tree
        assert eng.create_github_pr("PR Test", confirmed=False)["status"] == "confirmation_required"
        assert eng.create_github_pr("PR Test", confirmed=True)["status"] == "error"
    finally:
        container.db.close()
