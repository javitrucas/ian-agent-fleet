"""Personal vs requested vs autonomous content in the vault, write decisions and link review."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from src.core.database import Database
from src.core.vault_provenance import autonomous_writer, requested_writer
from src.tools.obsidian import ObsidianVaultService, _parse_frontmatter


@pytest.fixture()
def vault(tmp_path: Path) -> ObsidianVaultService:
    svc = ObsidianVaultService(vault_path=tmp_path / "vault", db=Database(tmp_path / "t.db"))
    svc.initialize_vault()
    return svc


def _meta(svc: ObsidianVaultService, rel: str) -> tuple[dict, str]:
    return _parse_frontmatter((svc.vault_path / rel).read_text(encoding="utf-8"))


def _git(svc: ObsidianVaultService, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=svc.vault_path, text=True)


def test_requested_note_is_stamped_and_template_date_is_real(vault: ObsidianVaultService) -> None:
    with requested_writer("librarian"):
        res = vault.create_note("Ideas", "App de recetas", "Una app para mis recetas.", tags=["app"])
    meta, _ = _meta(vault, res["path"])
    assert res["path"] == "Ideas/App de recetas.md"
    assert meta["origen"] == "pedido" and meta["autor"] == "librarian"
    assert "{{" not in str(meta["created"]) and meta["created"] == meta["updated"]
    trailers = _git(vault, "log", "-1", "--format=%an|%(trailers:key=Origen,valueonly)%(trailers:key=Agente,valueonly)")
    assert "pedido" in trailers and "Ian" in trailers  # retired Aitor → Ian


def test_autonomous_writes_go_to_agent_zone_with_bot_author(vault: ObsidianVaultService) -> None:
    with autonomous_writer("trainer"):
        res = vault.upsert_note("Gimnasio", "Entrenos_2026-12", "### Carrera 5 km")
    assert res["path"] == "_ian/Gimnasio/Entrenos_2026-12.md"
    meta, _ = _meta(vault, res["path"])
    assert meta["origen"] == "agente"
    assert _git(vault, "log", "-1", "--format=%an").strip() == "Ian (agente)"

    # The chat (requested writes) cannot drop user content into the agent zone.
    with requested_writer("librarian"):
        blocked = vault.create_note("_ian/Ideas", "Algo", "x")
    assert blocked["status"] == "error"


def test_monthly_logs_never_fuzzy_merge_into_previous_month(vault: ObsidianVaultService) -> None:
    with autonomous_writer("trainer"):
        nov = vault.upsert_note("Gimnasio", "Entrenos_2026-11", "### Noviembre")
        dec = vault.upsert_note("Gimnasio", "Entrenos_2026-12", "### Diciembre")
    assert nov["decision"] == "ADD" and dec["decision"] == "ADD"
    assert nov["path"] != dec["path"]
    assert "Diciembre" not in (vault.vault_path / nov["path"]).read_text(encoding="utf-8")


def test_autonomous_append_never_touches_a_personal_note(vault: ObsidianVaultService) -> None:
    note = vault.vault_path / "03_Diario" / "2026-12-10.md"
    original = "# Mi día\n\nHoy escribí esto yo, con mi estilo.\n"
    note.write_text(original, encoding="utf-8")
    with autonomous_writer("librarian"):
        res = vault.append_or_edit_note("03_Diario/2026-12-10.md", "Dormiste 7 h.", section_title="Salud")
    assert res["mode"] == "agent_annotation"
    assert note.read_text(encoding="utf-8") == original  # byte for byte
    ann = vault.vault_path / "_ian/Anotaciones/2026-12-10.md"
    meta, body = _parse_frontmatter(ann.read_text(encoding="utf-8"))
    assert meta["origen"] == "agente" and "[[2026-12-10]]" in body and "Dormiste 7 h." in body


def test_upsert_updates_exact_title_anywhere_and_lists_grow_in_place(vault: ObsidianVaultService) -> None:
    lista = vault.vault_path / "Listas" / "Lista de la compra.md"
    lista.parent.mkdir(parents=True)
    lista.write_text("# Lista de la compra\n\n## Pendiente\n\n- [ ] Leche\n- [ ] Pan\n\n## Notas\n\nIr al mercado.\n", encoding="utf-8")
    with requested_writer("librarian"):
        res = vault.upsert_note(
            "00_Inbox", "lista de la compra", "Huevos\nPan", mode="append_to_list", list_section="Pendiente"
        )
        again = vault.upsert_note("00_Inbox", "Lista de la compra", "Huevos", mode="append_to_list", list_section="Pendiente")
    assert res["path"] == "Listas/Lista de la compra.md"
    assert res["decision"] == "UPDATE" and res["items_added"] == ["Huevos"]
    assert again["status"] == "noop"
    body = lista.read_text(encoding="utf-8")
    assert "- [ ] Pan\n- [ ] Huevos\n\n## Notas" in body
    assert not (vault.vault_path / "00_Inbox" / "lista de la compra.md").exists()


def test_append_to_list_uses_a_heading_in_content_as_the_list_name(vault: ObsidianVaultService) -> None:
    """Seen in staging: content "## Notas de cocina\n- menos sal" became the item "- ## Notas de cocina"."""
    note = vault.vault_path / "Recetas" / "Ramen.md"
    note.parent.mkdir(parents=True)
    note.write_text("# Ramen\n\n## Pasos\n\n1. Caldo.\n2. Servir.\n", encoding="utf-8")
    with requested_writer("librarian"):
        vault.upsert_note("Recetas", "Ramen", "## Notas de cocina\n- Menos sal al tare.", mode="append_to_list")
    body = note.read_text(encoding="utf-8")
    assert "- ## " not in body
    assert "## Notas de cocina\n\n- Menos sal al tare." in body
    assert "1. Caldo.\n2. Servir." in body


def test_replace_body_never_applies_to_a_title_match_in_another_folder(vault: ObsidianVaultService) -> None:
    src = vault.vault_path / "Ideas" / "Viaje.md"
    src.parent.mkdir(parents=True)
    src.write_text("---\naliases: [Escapada]\n---\n\n# Viaje\n\nMi texto largo que no se puede perder.\n", encoding="utf-8")
    with requested_writer("librarian"):
        vault.upsert_note("01_Proyectos", "Viaje", "Nuevo plan", mode="append_dated_section")
    assert "Mi texto largo" in src.read_text(encoding="utf-8")
    with requested_writer("librarian"):
        res = vault.upsert_note("Ideas", "Escapada", "Reescrito", mode="replace_body")
    assert res["path"] == "Ideas/Viaje.md" and res["mode"] == "append_dated_section"
    text = src.read_text(encoding="utf-8")
    assert "Mi texto largo" in text and "Reescrito" in text  # matched by title -> appended, not wiped


def test_accepting_and_rejecting_agent_relations(vault: ObsidianVaultService) -> None:
    for name in ("Plan Hyrox", "Nutricion Hyrox"):
        (vault.vault_path / "Gimnasio").mkdir(exist_ok=True)
        (vault.vault_path / "Gimnasio" / f"{name}.md").write_text(f"# {name}\n\nTexto.\n", encoding="utf-8")
    a, b = "Gimnasio/Plan Hyrox.md", "Gimnasio/Nutricion Hyrox.md"
    with autonomous_writer("librarian"):
        out = vault.link_notes(a, b, score=0.81)
    assert out["kind"] == "agente"
    rel = vault.get_note_relations(a)
    assert [x["path"] for x in rel["agent_links"]] == [b]
    assert rel["agent_links"][0]["reason"]

    acc = vault.accept_agent_link(a, b)
    assert acc["status"] == "accepted"
    body_a = (vault.vault_path / a).read_text(encoding="utf-8")
    assert "## Notas relacionadas" in body_a and "[[Nutricion Hyrox]]" in body_a
    assert "%% ian:enlaces %%" not in body_a  # promoted out of the agent block
    edge = next(e for e in vault.get_notes_graph()["edges"] if {e["source"], e["target"]} == {a, b})
    assert edge["kind"] == "wikilink"

    relations = (vault.vault_path / "_ian/Sistema/Relaciones sugeridas.md").read_text(encoding="utf-8")
    assert "[[Nutricion Hyrox]]" not in relations  # accepted: no longer a pending suggestion


def test_agent_links_are_capped_per_note(vault: ObsidianVaultService) -> None:
    folder = vault.vault_path / "Ideas"
    folder.mkdir()
    for i in range(7):
        (folder / f"N{i}.md").write_text(f"# N{i}\n", encoding="utf-8")
    with autonomous_writer("librarian"):
        results = [vault.link_notes("Ideas/N0.md", f"Ideas/N{i}.md", score=0.9)["status"] for i in range(1, 7)]
    assert results.count("linked") == 4
    assert "skipped_cap" in results


def test_auto_link_skips_pairs_already_linked_in_one_direction(vault: ObsidianVaultService) -> None:
    filler = " ".join(["homelab proxmox servidor backups restic disco"] * 6)
    (vault.vault_path / "01_Proyectos").mkdir(exist_ok=True)
    (vault.vault_path / "01_Proyectos" / "Homelab.md").write_text(f"# Homelab\n\n{filler}\n", encoding="utf-8")
    (vault.vault_path / "01_Proyectos" / "Backups.md").write_text(f"# Backups\n\nVer [[Homelab]]. {filler}\n", encoding="utf-8")
    cands = vault.find_semantic_candidates(note_path="01_Proyectos/Homelab.md")["candidates"]
    backups = next(c for c in cands if c["path"] == "01_Proyectos/Backups.md")
    assert backups["already_linked"] is True
    with autonomous_writer("librarian"):
        assert vault.auto_link_note("01_Proyectos/Homelab.md")["created"] == []


def test_review_endpoint_rejects_agent_link(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from src.interfaces.web_api import create_web_app
    from tests.test_phase4_sleep_and_gardening import _make_settings
    from src.factory import build_app_container

    container = build_app_container(_make_settings(tmp_path))
    vault = container.vault_service
    for name in ("A", "B"):
        (vault.vault_path / "Ideas").mkdir(exist_ok=True)
        (vault.vault_path / "Ideas" / f"{name}.md").write_text(f"# {name}\n", encoding="utf-8")
    with autonomous_writer("librarian"):
        vault.link_notes("Ideas/A.md", "Ideas/B.md", score=0.9)
    client = TestClient(create_web_app(container))
    res = client.post("/api/notes/links/review", json={"source": "Ideas/A.md", "target": "Ideas/B.md", "action": "reject"})
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "rejected"
    rel = client.get("/api/notes/relations", params={"path": "Ideas/A.md"}).json()
    assert rel["agent_links"] == []
