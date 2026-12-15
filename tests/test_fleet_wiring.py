"""Integration: schedules, Taller, Elias and Ian's packages are wired into the app container and the web API."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from src.core.confirmations import CONFIRMATION_GATED_TOOLS
from src.core.fast_router import FastPathRouter
from src.factory import build_app_container
from src.interfaces.web_api import create_web_app
from tests.test_web_api import _make_settings


def test_container_exposes_new_services_and_specialists(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))
    try:
        assert container.schedule_service is not None
        assert container.engineering_service is not None
        assert not hasattr(container, "flashcard_service")
        assert container.browser_service is not None
        specialists = container.orchestrator.specialists
        assert set(specialists) == {"graphics", "browser", "engineer"}
        assert set(container.orchestrator.toolkits) == {"agenda", "notas", "finanzas", "memoria", "musica", "entreno"}
        assert container.engineering_service.notify_fn is not None

        prompt = container.orchestrator._build_orchestrator_prompt("hola")
        assert "delegate_to_browser" in prompt and "delegate_to_teacher" not in prompt
        assert "create_schedule" in prompt
        # Old in-place engineer write tools are gone; Taller tools are gated.
        eng_tools = {t.name for t in specialists["engineer"].tools}
        assert "apply_code_edit" not in eng_tools and "merge_feature_to_main" not in eng_tools
        assert {"start_engineering_task", "merge_engineering_task", "delete_schedule"} <= CONFIRMATION_GATED_TOOLS
    finally:
        if container.browser_service is not None:
            container.browser_service.shutdown()
        container.engineering_service.shutdown()
        container.db.close()


def test_new_routers_are_mounted_before_spa(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))
    try:
        with TestClient(create_web_app(container)) as client:
            for path in ("/api/schedules", "/api/engineering/tasks", "/api/browser/profile"):
                res = client.get(path)
                assert res.status_code == 200, (path, res.status_code, res.text[:200])
                assert res.headers["content-type"].startswith("application/json"), path
            assert container.schedule_loop_owner == "web"
    finally:
        if container.browser_service is not None:
            container.browser_service.shutdown()
        container.engineering_service.shutdown()
        container.db.close()


def test_fast_router_sends_travel_to_elias_and_schedules_to_ian() -> None:
    router = FastPathRouter()
    assert router.classify_deterministic("hazme flashcards de francés").target_agent != "teacher"
    assert router.classify_deterministic("búscame vuelos a Lisboa en marzo").target_agent == "browser"
    sched = router.classify_deterministic("todos los días a las 8 mándame el tiempo")
    assert sched is not None and sched.target_agent == "orchestrator"
