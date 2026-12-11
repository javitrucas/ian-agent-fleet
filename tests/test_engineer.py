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


def test_engineer_proposes_plans_and_has_no_in_place_write_tools(tmp_path: Path) -> None:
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

        # The in-place write tools on the deploy checkout are gone: changes go through the Taller.
        names = {t.name for t in eng.build_tools()}
        for removed in (
            "create_feature_branch",
            "apply_code_edit",
            "commit_feature_branch",
            "merge_feature_to_main",
            "create_github_pr",
        ):
            assert removed not in names
            assert not hasattr(eng, removed)
        assert "start_engineering_task" in names

        # Without a wired task service the Taller tools fail gracefully
        if eng.task_service is None:
            res = eng.start_engineering_task("X", "Instrucciones suficientemente largas", confirmed=True)
            assert res["status"] == "error"

        # The deploy checkout stays on main and untouched
        branch = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=str(repo), capture_output=True, text=True, check=True
        ).stdout.strip()
        assert branch == "main"
        assert "hola'" in (repo / "src" / "hello.py").read_text(encoding="utf-8")
    finally:
        container.db.close()


def test_engineer_antigravity_sdk_read_only_and_execution(monkeypatch, tmp_path: Path) -> None:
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

        captured: list[dict] = []

        def _fake_sdk(**kwargs):
            captured.append(kwargs)
            return {
                "status": "ok",
                "model": kwargs["model"],
                "mode": "read_only",
                "reply": "Análisis completado vía Antigravity SDK.",
            }

        monkeypatch.setattr(eng, "_execute_antigravity_sdk", _fake_sdk)

        # Always read-only: the SDK can never edit the deploy checkout
        ro = eng.run_antigravity_task("Analiza mod.py")
        assert ro["status"] == "ok"
        assert captured[-1]["allow_edits"] is False
        assert captured[-1]["api_key"] == "fake-eng-key"
        assert captured[-1]["model"] == "gemini-4-hydrogen"

        # Runtime setting engineer_sdk_model overrides default dynamically
        container.db.set_runtime_settings({"engineer_sdk_model": "gemini-3.1-pro-preview-customtools", "engineer_use_vertex": True})
        eng.run_antigravity_task("Revisa mod.py")
        assert captured[-1]["model"] == "gemini-3.1-pro-preview-customtools"
        assert captured[-1]["use_vertex"] is True
        assert captured[-1]["allow_edits"] is False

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


def test_engineer_git_panel_and_diff_artifact(tmp_path: Path) -> None:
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
    # A local (uncommitted) change in the working tree, made outside the agent
    (repo / "src" / "app.py").write_text("def greet():\n    return 'hola v2'\n", encoding="utf-8")

    container = build_app_container(_make_settings(tmp_path, repo))
    try:
        eng = container.engineer_service
        panel = eng.get_repo_git_panel()
        assert panel["git_initialized"] is True
        assert panel["current_branch"] == "main"
        assert panel["github_repo"] == "javitrucas/ian-agent-fleet"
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

        # task_id without a wired Taller fails gracefully
        if eng.task_service is None:
            assert eng.preview_code_diff_in_chat(task_id="abcd1234")["status"] == "error"
    finally:
        container.db.close()
