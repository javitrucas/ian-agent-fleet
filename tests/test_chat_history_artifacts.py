"""El historial del chat va sin las capturas pesadas; cada una se pide aparte."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from src.core.artifacts import PNG_SLOT
from src.factory import build_app_container
from src.interfaces.web_api import create_web_app
from tests.test_web_push import _make_settings

PNG = "iVBORw0KGgo" * 4000
SHOT = {"artifact_id": "shot_1", "title": "Captura", "kind": "screenshot", "summary": "", "html": f"<img src='data:image/png;base64,{PNG}'>", "svg": "", "png_b64": PNG, "spec": None}
LIGHT = {**SHOT, "artifact_id": "w_1", "kind": "html", "html": "<p>hola</p>", "png_b64": None}
CHART = {**SHOT, "artifact_id": "c_1", "kind": "chart", "spec": {"type": "chart", "payload": {}}}


def test_history_defers_heavy_artifacts_and_serves_them_apart(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))
    client = TestClient(create_web_app(container, static_dir=tmp_path / "dist"))
    mid = container.db.add_message("web:local", "assistant", "hecho", visual_artifacts=[SHOT, LIGHT, CHART])

    shot, light, chart = client.get("/api/chat/history").json()["messages"][-1]["visual_artifacts"]
    assert shot["html"] == "" and shot["png_b64"] is None and shot["title"] == "Captura"
    assert light == LIGHT and chart == CHART  # ligeros y nativos, como siempre

    res = client.get(shot["deferred_url"])
    full = res.json()
    assert "private" in res.headers["cache-control"]
    assert full["png_b64"] == PNG and res.text.count(PNG) == 1  # la imagen viaja una sola vez
    assert full["html"].replace(PNG_SLOT, PNG) == SHOT["html"]

    assert client.get(f"/api/chat/artifacts/{mid}/otra").status_code == 404
    assert client.get("/api/chat/artifacts/99999/shot_1").status_code == 404
