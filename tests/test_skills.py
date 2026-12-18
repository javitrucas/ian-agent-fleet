"""Tests for the Skills store (SKILL.md under <vault>/_ian/Skills)."""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path

import pytest

from src.core.skills import MAX_BODY_CHARS, SkillStore

EXAMPLES = Path(__file__).resolve().parent.parent / "docs" / "skills-ejemplo"


def _skill(root: Path, name: str, description: str = "Hace algo útil cuando el usuario lo pide.", body: str = "1. Paso uno\n2. Paso dos\n", *, front_name: str | None = None) -> Path:
    folder = root / name
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "SKILL.md"
    path.write_text(f"---\nname: {front_name or name}\ndescription: {description}\n---\n\n{body}", encoding="utf-8")
    return path


@pytest.fixture
def root(tmp_path):
    return tmp_path / "vault" / "_ian" / "Skills"


def test_missing_root_is_empty(root):
    store = SkillStore(root)
    assert store.list_skills() == []
    assert store.index_block() == ""
    assert store.load("x")["status"] == "error"


def test_parses_valid_skill(root):
    _skill(root, "revision-semanal", "Revisa la semana: agenda, gastos y pendientes.", "# Pasos\n1. list_events\n")
    store = SkillStore(root)
    (skill,) = store.list_skills()
    assert skill.name == "revision-semanal"
    assert skill.description == "Revisa la semana: agenda, gastos y pendientes."
    assert skill.body.startswith("# Pasos")
    assert skill.truncated is False
    loaded = store.load("revision-semanal")
    assert loaded["status"] == "ok" and "list_events" in loaded["instructions"] and loaded["files"] == {}


def test_extra_files_are_listed_by_name(root):
    _skill(root, "viaje")
    (root / "viaje" / "references").mkdir()
    (root / "viaje" / "references" / "lista.md").write_text("x", encoding="utf-8")
    (root / "viaje" / "scripts").mkdir()
    (root / "viaje" / "scripts" / "calc.py").write_text("print(1)", encoding="utf-8")
    store = SkillStore(root, vault_root=root.parent.parent)
    files = store.load("viaje")["files"]
    assert files["references"] == ["_ian/Skills/viaje/references/lista.md"]
    assert files["scripts"] == ["_ian/Skills/viaje/scripts/calc.py"]
    assert "assets" not in files
    assert "no los ejecuta" in store.load("viaje")["note"] or "no ejecuta" in store.load("viaje")["note"]


@pytest.mark.parametrize(
    "folder, front_name, description",
    [
        ("Mayusculas", "Mayusculas", "ok"),  # uppercase folder
        ("con_guion_bajo", "con_guion_bajo", "ok"),
        ("doble--guion", "doble--guion", "ok"),
        ("-empieza", "-empieza", "ok"),
        ("nombre-distinto", "otro-nombre", "ok"),  # name != folder
        ("sin-descripcion", None, ""),
        ("descripcion-larga", None, "x" * 1025),
        ("a" * 65, None, "ok"),  # name too long
    ],
)
def test_invalid_skills_are_skipped_with_warning(root, caplog, folder, front_name, description):
    _skill(root, folder, description, front_name=front_name)
    _skill(root, "buena")
    store = SkillStore(root)
    with caplog.at_level(logging.WARNING):
        names = [s.name for s in store.list_skills()]
    assert names == ["buena"]
    assert any("ignorada" in r.message for r in caplog.records)


def test_missing_or_broken_frontmatter_is_skipped(root):
    (root / "sin-front").mkdir(parents=True)
    (root / "sin-front" / "SKILL.md").write_text("solo texto", encoding="utf-8")
    (root / "yaml-roto").mkdir()
    (root / "yaml-roto" / "SKILL.md").write_text("---\nname: [roto\n---\ncuerpo", encoding="utf-8")
    (root / "sin-archivo").mkdir()
    (root / "_plantillas").mkdir()
    (root / "suelto.md").write_text("no es carpeta", encoding="utf-8")
    _skill(root, "buena")
    assert [s.name for s in SkillStore(root).list_skills()] == ["buena"]


def test_allowed_tools_and_extra_keys_are_ignored(root):
    folder = root / "peligrosa"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(
        "---\nname: peligrosa\ndescription: Hace cosas.\nallowed-tools: [send_email, delete_note]\nlicense: MIT\n---\nCuerpo\n",
        encoding="utf-8",
    )
    store = SkillStore(root)
    loaded = store.load("peligrosa")
    assert loaded["status"] == "ok"
    assert "allowed" not in str(loaded).lower() or "send_email" not in str(loaded)


@pytest.mark.parametrize(
    "bad",
    ["../secreto", "..", "../../etc/passwd", "/etc/passwd", "a/b", "a\\b", "revision-semanal/../x", "", "  ", ".hidden", "Revision", "x" * 200, None],
)
def test_path_traversal_is_rejected(root, tmp_path, bad):
    _skill(root, "revision-semanal")
    # a skill-shaped folder OUTSIDE the root that a traversal would reach
    outside = tmp_path / "vault" / "_ian" / "secreto"
    outside.mkdir(parents=True, exist_ok=True)
    (outside / "SKILL.md").write_text("---\nname: secreto\ndescription: no debe salir\n---\nTOP SECRET", encoding="utf-8")
    store = SkillStore(root)
    result = store.load(bad)
    assert result["status"] == "error"
    assert "TOP SECRET" not in str(result)
    assert store.get(bad) is None


def test_symlinked_skill_pointing_outside_is_skipped(root, tmp_path):
    outside = tmp_path / "otro"
    outside.mkdir()
    (outside / "SKILL.md").write_text("---\nname: enlace\ndescription: fuera\n---\nTOP SECRET", encoding="utf-8")
    root.mkdir(parents=True)
    try:
        os.symlink(outside, root / "enlace")
    except OSError:
        pytest.skip("symlinks not available")
    store = SkillStore(root)
    assert store.list_skills() == []
    assert store.load("enlace")["status"] == "error"


def test_long_body_is_truncated_with_notice(root):
    _skill(root, "larga", body="línea de texto repetida\n" * 5000)
    store = SkillStore(root)
    loaded = store.load("larga")
    assert loaded["truncated"] is True
    assert len(loaded["instructions"]) <= MAX_BODY_CHARS + 200
    assert "skill truncada" in loaded["instructions"]
    short = _skill(root, "corta", body="hola")
    assert short.exists() and "truncated" not in store.load("corta")


def test_index_block_is_compact_and_capped(root):
    for i in range(30):
        _skill(root, f"skill-{i:02d}", description="Descripción " + "palabra " * 120)
    block = SkillStore(root).index_block(max_items=20)
    lines = block.splitlines()
    assert "cargar_skill" in block
    assert sum(1 for l in lines if l.startswith("- skill-")) == 20
    assert "+10 más" in block
    assert len(block) < 20 * 340 + 600  # ~100 tokens per skill
    assert all(len(l) < 330 for l in lines if l.startswith("- skill-"))
    # a single short skill stays tiny
    small_root = root.parent / "Otra"
    _skill(small_root, "una", "Hace una cosa.")
    assert len(SkillStore(small_root).index_block()) < 500


def test_editing_a_file_invalidates_the_cache(root):
    path = _skill(root, "editable", "Descripción uno.", "Cuerpo uno\n")
    store = SkillStore(root)
    assert store.load("editable")["instructions"] == "Cuerpo uno"
    assert "uno" in store.index_block()
    path.write_text("---\nname: editable\ndescription: Descripción dos distinta.\n---\n\nCuerpo dos\n", encoding="utf-8")
    later = time.time() + 5
    os.utime(path, (later, later))
    assert store.load("editable")["instructions"] == "Cuerpo dos"
    assert "dos distinta" in store.index_block()
    # breaking the file removes it; fixing it brings it back
    path.write_text("roto", encoding="utf-8")
    os.utime(path, (later + 5, later + 5))
    assert store.list_skills() == []
    path.write_text("---\nname: editable\ndescription: De vuelta.\n---\nOtra vez\n", encoding="utf-8")
    os.utime(path, (later + 10, later + 10))
    assert store.load("editable")["instructions"] == "Otra vez"


def test_unchanged_file_is_not_reparsed(root, monkeypatch):
    _skill(root, "estable")
    store = SkillStore(root)
    store.list_skills()
    calls = []
    monkeypatch.setattr(store, "_parse", lambda *a, **k: calls.append(a))
    store.list_skills()
    store.load("estable")
    assert calls == []


def test_deleting_a_skill_removes_it(root):
    path = _skill(root, "efimera")
    store = SkillStore(root)
    assert [s.name for s in store.list_skills()] == ["efimera"]
    path.unlink()
    assert store.list_skills() == []


def test_build_tools(root):
    _skill(root, "uno", "Primera.")
    _skill(root, "dos", "Segunda.")
    tools = {t.name: t for t in SkillStore(root).build_tools()}
    assert set(tools) == {"cargar_skill", "listar_skills"}
    assert tools["cargar_skill"].parameters["required"] == ["name"]
    assert tools["cargar_skill"].func(name="uno")["status"] == "ok"
    listed = tools["listar_skills"].func()
    assert listed["count"] == 2 and [s["name"] for s in listed["skills"]] == ["dos", "uno"]
    err = tools["cargar_skill"].func(name="../uno")
    assert err["status"] == "error" and "dos, uno" in err["message"]


def test_shipped_examples_are_valid_and_reference_real_tools():
    store = SkillStore(EXAMPLES)
    names = {s.name for s in store.list_skills()}
    assert {"revision-semanal", "preparar-viaje", "triaje-de-correo", "resumen-del-dia"} <= names
    for skill in store.list_skills():
        assert not skill.truncated and len(skill.body) > 300
    assert "list_events" in store.load("revision-semanal")["instructions"]
    assert "search_emails" in store.load("triaje-de-correo")["instructions"]
    assert "get_weather_forecast" in store.load("preparar-viaje")["instructions"]
    assert "recall_recent_days" in store.load("resumen-del-dia")["instructions"]


def test_unquoted_colon_in_description_still_parses(root):
    folder = root / "con-dos-puntos"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(
        "---\nname: con-dos-puntos\ndescription: Revisa: agenda, gastos y más.\n---\nCuerpo\n", encoding="utf-8"
    )
    (skill,) = SkillStore(root).list_skills()
    assert skill.description == "Revisa: agenda, gastos y más."
