"""The one-off provenance migration: dry-run is read-only, apply separates personal vs agent."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

from src.core.database import Database
from src.tools.obsidian import _parse_frontmatter

_SPEC = importlib.util.spec_from_file_location(
    "migrate_vault_provenance", Path(__file__).resolve().parents[1] / "scripts" / "migrate_vault_provenance.py"
)
mig = importlib.util.module_from_spec(_SPEC)
assert _SPEC.loader is not None
sys.modules["migrate_vault_provenance"] = mig  # dataclasses need the module registered
_SPEC.loader.exec_module(mig)


def _git(vault: Path, *args: str, author: str = "Agente Obsidian") -> None:
    subprocess.run(
        ["git", "-c", f"user.name={author}", "-c", "user.email=x@y", *args],
        cwd=vault, check=True, capture_output=True,
    )


def _write(vault: Path, rel: str, text: str) -> None:
    p = vault / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def _old_vault(tmp_path: Path) -> Path:
    vault = tmp_path / "vault"
    vault.mkdir()
    _git(vault, "init", "-b", "main")
    _write(vault, "Ideas/Mi idea.md", "# Mi idea\n\nLo escribí yo.\n\n## Notas relacionadas\n\n- [[Plan]] — Conexión semántica automática (similitud 0.8123)\n")
    _git(vault, "add", "-A")
    _git(vault, "commit", "-m", "vault backup: mi portátil", author="Javi")
    _write(vault, "01_Proyectos/Plan.md", "---\ntitle: Plan\ncreated: '{{date}}'\n---\n\n# Plan\n\n## Notas relacionadas\n- [[Mi idea]] — Conexión semántica automática (similitud 0.8123)\n- [[2026-12-10]] — Actividad registrada en Sleep Cycle (2026-12-10)\n")
    _write(vault, "MOCs/Deporte.md", "---\ntitle: MOC\n---\n\n# MOC\n")
    _write(vault, "Gimnasio/Entrenos_2026-12.md", "# Entrenos\n\n## 2026-12-01\n\n### Carrera\n- **ID Garmin:** `1`\n")
    _write(vault, "03_Diario/2026-12-10.md", "---\nsummary: Bitácora diaria del 2026-12-10.\n---\n\n# 2026-12-10\n\n## Sleep Cycle Nocturno\n\n> [!summary]\n> Cierre del día\n")
    _git(vault, "add", "-A")
    _git(vault, "commit", "-m", "librarian: create 01_Proyectos/Plan.md")
    return vault


def test_dry_run_reports_without_touching_files(tmp_path: Path) -> None:
    vault = _old_vault(tmp_path)
    before = {p: p.read_text(encoding="utf-8") for p in vault.rglob("*.md") if ".git" not in p.parts}
    plan = mig.build_plan(vault, "Agente Obsidian")
    report = mig.render_report(plan)
    assert plan.origins["Ideas/Mi idea.md"][0] == "personal"
    assert plan.origins["01_Proyectos/Plan.md"][0] == "pedido"
    assert ("MOCs/Deporte.md", "_ian/MOCs/Deporte.md", "índice automático (MOC)") in plan.moves
    assert any(dst == "_ian/Gimnasio/Entrenos_2026-12.md" for _, dst, _ in plan.moves)
    assert "03_Diario/2026-12-10.md" in plan.sleep_sections
    assert "Migración de procedencia" in report
    after = {p: p.read_text(encoding="utf-8") for p in vault.rglob("*.md") if ".git" not in p.parts}
    assert before == after


def test_apply_separates_zones_and_converts_auto_links(tmp_path: Path) -> None:
    vault = _old_vault(tmp_path)
    db_path = tmp_path / "app.db"
    plan = mig.build_plan(vault, "Agente Obsidian")
    mig.apply_plan(vault, plan, db_path, "Agente Obsidian")

    assert (vault / "_ian/MOCs/Deporte.md").exists() and not (vault / "MOCs").exists()
    assert (vault / "_ian/Gimnasio/Entrenos_2026-12.md").exists()
    assert (vault / "_ian/Diario/2026-12-10.md").exists()
    assert not (vault / "03_Diario/2026-12-10.md").exists()  # diary only existed for the sleep cycle

    idea_meta, idea_body = _parse_frontmatter((vault / "Ideas/Mi idea.md").read_text(encoding="utf-8"))
    assert idea_meta["origen"] == "personal" and idea_meta["autor"] == "yo"
    assert "Conexión semántica automática" not in idea_body
    assert "%% ian:" not in idea_body  # relations live in _ian/, never inside the note
    assert "[[Plan]]" in (vault / "_ian/Sistema/Relaciones sugeridas.md").read_text(encoding="utf-8")

    plan_meta, plan_body = _parse_frontmatter((vault / "01_Proyectos/Plan.md").read_text(encoding="utf-8"))
    assert plan_meta["origen"] == "pedido"
    assert "{{" not in str(plan_meta["created"])
    assert "Sleep Cycle" not in plan_body

    links = Database(db_path).list_note_links(status="active")
    assert len(links) == 1 and links[0]["kind"] == "agente"

    tags = subprocess.check_output(["git", "tag"], cwd=vault, text=True)
    assert mig.BACKUP_TAG in tags
    author = subprocess.check_output(["git", "log", "-1", "--format=%an"], cwd=vault, text=True).strip()
    assert author == "Ian (agente)"
