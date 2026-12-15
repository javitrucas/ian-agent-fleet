"""The web editor writes notes exactly as typed and never overwrites an Obsidian edit."""
from __future__ import annotations

from pathlib import Path

import pytest

from src.core.database import Database
from src.core.vault_provenance import personal_writer
from src.tools.obsidian import ObsidianVaultService


@pytest.fixture()
def vault(tmp_path: Path) -> ObsidianVaultService:
    svc = ObsidianVaultService(vault_path=tmp_path / "vault", db=Database(tmp_path / "t.db"))
    svc.initialize_vault()
    return svc


ODD = "---\ntags: [x]\n# comentario yaml\n---\n\n#  Título raro\n\n*  lista con dos espacios\n%% oculto %%\n> [!summary]\n> hola\n\n| a |b|\n|-|-|\n"


def test_save_is_byte_for_byte(vault: ObsidianVaultService) -> None:
    note = vault.vault_path / "Ideas" / "Rara.md"
    note.parent.mkdir(exist_ok=True)
    note.write_text("# vieja\n", encoding="utf-8")
    loaded = vault.read_note("Ideas/Rara.md")
    with personal_writer():
        res = vault.save_note_text("Ideas/Rara.md", ODD, base_hash=loaded["hash"])
    assert res["status"] == "saved"
    assert note.read_text(encoding="utf-8") == ODD
    assert vault.read_note("Ideas/Rara.md")["raw"] == ODD


def test_save_refuses_when_obsidian_changed_the_file(vault: ObsidianVaultService) -> None:
    note = vault.vault_path / "Ideas" / "Viaje.md"
    note.parent.mkdir(exist_ok=True)
    note.write_text("# Viaje\n\nv1\n", encoding="utf-8")
    loaded = vault.read_note("Ideas/Viaje.md")
    note.write_text("# Viaje\n\nv2 desde Obsidian\n", encoding="utf-8")  # synced meanwhile
    with personal_writer():
        res = vault.save_note_text("Ideas/Viaje.md", "# Viaje\n\nmi edición\n", base_hash=loaded["hash"])
    assert res["status"] == "conflict" and "v2 desde Obsidian" in res["raw"]
    assert "v2 desde Obsidian" in note.read_text(encoding="utf-8")


def test_create_and_delete(vault: ObsidianVaultService) -> None:
    with personal_writer():
        a = vault.create_blank_note("Ideas", "Plan: viaje/Japón")
        b = vault.create_blank_note("Ideas", "Plan: viaje/Japón")
    assert a["path"] == "Ideas/Plan viaje Japón.md" and b["path"] == "Ideas/Plan viaje Japón 2.md"
    assert "origen: personal" in a["raw"]
    with personal_writer():
        assert vault.delete_note(a["path"], confirmed=True)["status"] == "deleted"
    assert not (vault.vault_path / a["path"]).exists()


@pytest.mark.parametrize("bad", ["../fuera.md", ".git/config", "_templates/nota_base.md", "Ideas/foto.png"])
def test_editor_cannot_touch_non_notes(vault: ObsidianVaultService, bad: str) -> None:
    with pytest.raises(ValueError):
        vault.save_note_text(bad, "x")
