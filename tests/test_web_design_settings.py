"""Ajustes de apariencia: diseño (teatro|vision|juguete) y tema validado por diseño."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.factory import build_app_container
from src.interfaces.web_api import _DESIGN_THEMES, _resolve_design_theme, create_web_app
from tests.test_web_api import _make_settings


@pytest.fixture()
def container(tmp_path: Path):
    return build_app_container(_make_settings(tmp_path))


@pytest.fixture()
def client(tmp_path: Path, container):
    dist_dir = tmp_path / "web_dist"
    dist_dir.mkdir(parents=True, exist_ok=True)
    (dist_dir / "index.html").write_text("<html><body>Ian UI</body></html>", encoding="utf-8")
    yield TestClient(create_web_app(container, static_dir=dist_dir))


def test_defaults_are_teatro_dark(client: TestClient) -> None:
    data = client.get("/api/settings").json()
    assert data["design"] == "teatro"
    assert data["theme"] == "dark"


@pytest.mark.parametrize(
    ("design", "theme"),
    [(d, t) for d, themes in _DESIGN_THEMES.items() for t in themes],
)
def test_patch_both_roundtrips(client: TestClient, design: str, theme: str) -> None:
    r = client.patch("/api/settings", json={"design": design, "theme": theme})
    assert r.status_code == 200
    assert (r.json()["design"], r.json()["theme"]) == (design, theme)
    got = client.get("/api/settings").json()
    assert (got["design"], got["theme"]) == (design, theme)


def test_patch_only_theme_uses_saved_design(client: TestClient) -> None:
    client.patch("/api/settings", json={"design": "vision", "theme": "alba"})
    r = client.patch("/api/settings", json={"theme": "aurora"})
    assert r.status_code == 200
    assert (r.json()["design"], r.json()["theme"]) == ("vision", "aurora")


def test_patch_only_theme_foreign_to_design_falls_to_first(client: TestClient) -> None:
    client.patch("/api/settings", json={"design": "vision", "theme": "aurora"})
    r = client.patch("/api/settings", json={"theme": "caramelo"})
    assert r.status_code == 200
    assert (r.json()["design"], r.json()["theme"]) == ("vision", "alba")


def test_patch_only_design_keeps_theme_if_valid_else_first(client: TestClient) -> None:
    client.patch("/api/settings", json={"theme": "light"})
    # `light` no es de vision → primero de vision.
    r = client.patch("/api/settings", json={"design": "vision"})
    assert (r.json()["design"], r.json()["theme"]) == ("vision", "alba")
    # Vuelta a teatro: `alba` no es de teatro → `dark`.
    r = client.patch("/api/settings", json={"design": "teatro"})
    assert (r.json()["design"], r.json()["theme"]) == ("teatro", "dark")


def test_patch_design_with_foreign_theme_falls_to_first(client: TestClient) -> None:
    r = client.patch("/api/settings", json={"design": "juguete", "theme": "dark"})
    assert r.status_code == 200
    assert (r.json()["design"], r.json()["theme"]) == ("juguete", "crema")


def test_patch_rejects_unknown_values(client: TestClient) -> None:
    assert client.patch("/api/settings", json={"design": "neon"}).status_code == 400
    assert client.patch("/api/settings", json={"theme": "fucsia"}).status_code == 400
    got = client.get("/api/settings").json()
    assert (got["design"], got["theme"]) == ("teatro", "dark")


def test_other_settings_patch_keeps_appearance(client: TestClient) -> None:
    client.patch("/api/settings", json={"design": "juguete", "theme": "mono"})
    r = client.patch("/api/settings", json={"max_history_messages": 14})
    assert r.status_code == 200
    assert (r.json()["design"], r.json()["theme"]) == ("juguete", "mono")


def test_legacy_stored_values_are_normalised(client: TestClient, container) -> None:
    # Un `theme` guardado que ya no encaja con el diseño no rompe el GET.
    container.db.set_runtime_settings({"design": "juguete", "theme": "dark"})
    got = client.get("/api/settings").json()
    assert (got["design"], got["theme"]) == ("juguete", "crema")


def test_resolve_helper() -> None:
    assert _resolve_design_theme(None, None) == ("teatro", "dark")
    assert _resolve_design_theme("raro", "alba") == ("teatro", "dark")
    assert _resolve_design_theme("vision", "light") == ("vision", "alba")
    assert _resolve_design_theme("juguete", "tinta") == ("juguete", "tinta")
