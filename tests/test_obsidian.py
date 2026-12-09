"""Tests for Obsidian Vault auto-initialization, Git backup commits, and Librarian rules."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from src.tools.obsidian import ObsidianVaultService


def _git_log_messages(vault: Path) -> list[str]:
    out = subprocess.check_output(
        ["git", "log", "--pretty=%s"],
        cwd=str(vault),
        text=True,
        encoding="utf-8",
    )
    return [line.strip() for line in out.splitlines() if line.strip()]


def test_vault_auto_init_creates_structure_and_git_repo(tmp_path: Path) -> None:
    vault = tmp_path / "vault_demo"
    svc = ObsidianVaultService(vault_path=vault)
    info = svc.initialize_vault()

    assert info["was_empty"] is True
    assert info["git_initialized"] is True
    for folder in ("00_Inbox", "01_Proyectos", "02_Areas", "03_Diario", "_templates"):
        assert (vault / folder).is_dir()
    assert (vault / "_templates" / "nota_base.md").is_file()
    assert (vault / "02_Areas" / "Finanzas.md").is_file()
    assert (vault / ".git").is_dir()

    commits = _git_log_messages(vault)
    assert commits == ["chore: initialize obsidian demo vault"]


def test_pre_edit_git_backup_captures_manual_user_changes(tmp_path: Path) -> None:
    vault = tmp_path / "vault_demo"
    svc = ObsidianVaultService(vault_path=vault)
    svc.initialize_vault()

    # Simulate user editing a note locally on their computer before the agent runs
    manual_note = vault / "00_Inbox" / "idea_manual.md"
    manual_note.write_text("# Idea manual\nTexto escrito por el usuario.\n", encoding="utf-8")

    res = svc.create_note(
        folder="01_Proyectos",
        title="Proyecto Demo Agentes",
        content="Primera definición del proyecto.",
        tags=["agentes", "python"],
        summary="Proyecto de flota de agentes.",
    )
    assert res["status"] == "created"
    assert res["pre_edit_backup_commit"] is not None

    commits = _git_log_messages(vault)
    assert any(msg.startswith("backup: pre-edit snapshot") for msg in commits)
    assert any(msg.startswith("librarian: create 01_Proyectos/") for msg in commits)


def test_create_note_blocks_duplicate_in_projects_or_areas(tmp_path: Path) -> None:
    vault = tmp_path / "vault_demo"
    svc = ObsidianVaultService(vault_path=vault)
    svc.initialize_vault()

    # Finanzas.md already exists in 02_Areas
    dup_res = svc.create_note(
        folder="02_Areas",
        title="Finanzas",
        content="Nuevo apunte financiero.",
        tags=["finanzas"],
    )
    assert dup_res["status"] == "existing_note_found"
    assert any(m["path"] == "02_Areas/Finanzas.md" for m in dup_res["matches"])

    # Updating with dated section works cleanly
    upd = svc.append_or_edit_note(
        relative_path="02_Areas/Finanzas.md",
        section_content="Revisar presupuesto mensual.",
        section_title="Presupuesto",
    )
    assert upd["status"] == "updated"
    read_back = svc.read_note("02_Areas/Finanzas.md")
    assert "Revisar presupuesto mensual." in read_back["content"]


def test_path_traversal_is_rejected(tmp_path: Path) -> None:
    vault = tmp_path / "vault_demo"
    svc = ObsidianVaultService(vault_path=vault)
    svc.initialize_vault()

    with pytest.raises(ValueError):
        svc.read_note("../../etc/passwd")


def test_create_note_strips_duplicate_leading_title(tmp_path: Path) -> None:
    vault = tmp_path / "vault_demo"
    svc = ObsidianVaultService(vault_path=vault)
    svc.initialize_vault()

    res = svc.create_note(
        folder="00_Inbox",
        title="Prueba Limpia",
        content="# Prueba Limpia\n\nContenido único.",
        tags=["test"],
    )
    assert res["status"] == "created"
    note = svc.read_note(res["path"])
    assert note["content"].count("# Prueba Limpia") == 1
