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
    assert any(msg.startswith("backup: cambios manuales") for msg in commits)
    assert any(msg.startswith("ian: crear 01_Proyectos/") for msg in commits)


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


def test_notes_graph_links_shared_tags_and_wikilinks(tmp_path: Path) -> None:
    vault = tmp_path / "vault_demo"
    svc = ObsidianVaultService(vault_path=vault)
    svc.initialize_vault()

    r1 = svc.create_note(
        folder="01_Proyectos",
        title="Proyecto Atlas",
        content="Enlazado con [[Finanzas]] y etiqueta inline #estrategia.",
        tags=["roadmap"],
        force_new=True,
    )
    r2 = svc.create_note(
        folder="00_Inbox",
        title="Idea Presupuesto",
        content="Apunte suelto.",
        tags=["roadmap", "finanzas"],
        force_new=True,
    )
    p1 = r1["path"]
    p2 = r2["path"]

    graph = svc.get_notes_graph()
    node_ids = {n["id"] for n in graph["nodes"]}
    assert p1 in node_ids
    assert p2 in node_ids
    assert "02_Areas/Finanzas.md" in node_ids

    edge_kinds = {(e["source"], e["target"]): e for e in graph["edges"]}
    # Wikilink between Proyecto Atlas and Finanzas
    wiki_pair = tuple(sorted([p1, "02_Areas/Finanzas.md"]))
    assert wiki_pair in edge_kinds
    assert edge_kinds[wiki_pair]["kind"] == "wikilink"

    # Sharing a tag no longer creates an edge (that produced an unreadable hairball);
    # tags stay on the nodes for filtering and colouring.
    tag_pair = tuple(sorted([p1, p2]))
    assert tag_pair not in edge_kinds
    assert "roadmap" in next(n for n in graph["nodes"] if n["id"] == p2)["tags"]


def test_dynamic_folders_tags_move_and_two_stage_semantic_linking(tmp_path: Path) -> None:
    from src.core.database import Database

    vault = tmp_path / "vault_demo"
    db = Database(tmp_path / "demo.db")
    try:
        svc = ObsidianVaultService(vault_path=vault, db=db)
        svc.initialize_vault()

        # Dynamic topic folders work without failing the old 4-folder restriction
        r_receta = svc.create_note(
            folder="Recetas",
            title="Pollo con arroz proteico",
            content="Pechuga de pollo con arroz basmati y curry. Ideal post-entreno.",
            tags=["cocina", "proteina"],
            summary="Receta alta en proteína para después del gimnasio.",
        )
        assert r_receta["status"] == "created"
        assert r_receta["folder"] == "Recetas"

        r_gym = svc.create_note(
            folder="Gimnasio",
            title="Rutina Torso Fuerza",
            content="Press banca, dominadas y remos pesados. Cuidar comida post-entreno con proteína.",
            tags=["entreno", "fuerza"],
            summary="Día de torso e ingesta de proteína.",
        )
        assert r_gym["status"] == "created"

        # Inbox note moved cleanly into Ideas/
        r_inbox = svc.create_note(
            folder="00_Inbox",
            title="Idea club lectura",
            content="Montar grupo mensual de intercambio de libros.",
            tags=["lectura"],
        )
        assert r_inbox["status"] == "created"
        moved = svc.organize_or_move_note(r_inbox["path"], "Ideas")
        assert moved["status"] == "moved"
        assert moved["new_path"].startswith("Ideas/")

        folders = svc.list_folders()
        assert "Recetas" in folders
        assert "Gimnasio" in folders
        assert "Ideas" in folders

        tags_res = svc.list_tags()
        tag_names = {t["tag"] for t in tags_res["tags"]}
        assert {"cocina", "proteina", "fuerza"}.issubset(tag_names)

        # Stage 1: embedding similarity finds candidate notes and caches embeddings in SQLite
        sem = svc.find_semantic_candidates(note_path=r_gym["path"], top_k=5)
        assert sem["status"] == "ok"
        cand_paths = [c["path"] for c in sem["candidates"]]
        assert r_receta["path"] in cand_paths
        assert r_gym["path"] not in cand_paths
        assert len(db.get_note_embeddings_map()) >= 2

        # Stage 2: after reading both notes, agent links them bidirectionally + adds shared tag
        linked = svc.link_notes(
            source_path=r_gym["path"],
            target_path=r_receta["path"],
            reason="Nutrición post-entreno alta en proteína",
            shared_tags=["nutricion-deportiva"],
            bidirectional=True,
        )
        assert linked["status"] == "linked"
        gym_note = svc.read_note(r_gym["path"])
        rec_note = svc.read_note(r_receta["path"])
        assert "[[Pollo con arroz proteico]]" in gym_note["content"]
        assert "[[Rutina Torso Fuerza]]" in rec_note["content"]
        assert "nutricion-deportiva" in gym_note["frontmatter"]["tags"]
        assert "nutricion-deportiva" in rec_note["frontmatter"]["tags"]
    finally:
        db.close()


def test_canonical_folders_daily_note_and_vault_overview(tmp_path: Path) -> None:
    vault = tmp_path / "vault_demo"
    svc = ObsidianVaultService(vault_path=vault)
    svc.initialize_vault()

    # Alias folder normalization ('recetas' -> 'Recetas', 'gym' -> 'Gimnasio') + clean tag normalization
    r_rec = svc.create_note(
        folder="recetas",
        title="Tortilla de claras",
        content="Claras de huevo con avena.",
        tags=["#Desayuno Proteico", "cocina"],
    )
    assert r_rec["status"] == "created"
    assert r_rec["folder"] == "Recetas"

    r_gym = svc.create_note(
        folder="gym",
        title="Series Hyrox",
        content="8x1000m carrera + sled push.",
        tags=["Hyrox"],
    )
    assert r_gym["status"] == "created"
    assert r_gym["folder"] == "Gimnasio"

    # Unconnected inbox note with no tags should show up in inbox_pending & orphan_notes
    r_orphan = svc.create_note(
        folder="inbox",
        title="Apunte suelto sin tags",
        content="Mirar seguro coche.",
        tags=[],
    )
    assert r_orphan["status"] == "created"
    assert r_orphan["folder"] == "00_Inbox"

    # Daily note creation + second append same day without duplication
    d1 = svc.append_daily_note("Arranque del día con energía.", section_title="Mañana", tags=["#Enfoque Diario"], note_date="2026-12-10")
    assert d1["status"] == "created"
    assert d1["path"] == "03_Diario/2026-12-10.md"

    d2 = svc.append_daily_note("Entreno completado por la tarde.", section_title="Tarde", note_date="2026-12-10")
    assert d2["status"] == "updated"
    assert d2["path"] == "03_Diario/2026-12-10.md"
    daily_read = svc.read_note("03_Diario/2026-12-10.md")
    assert "Arranque del día con energía." in daily_read["content"]
    assert "Entreno completado por la tarde." in daily_read["content"]
    assert "enfoque-diario" in daily_read["frontmatter"]["tags"]

    overview = svc.vault_overview()
    assert overview["inbox_pending_count"] == 1
    assert overview["inbox_pending"][0]["path"] == "00_Inbox/Apunte suelto sin tags.md"
    orphan_paths = {item["path"] for item in overview["orphan_notes"]}
    assert "00_Inbox/Apunte suelto sin tags.md" in orphan_paths
    assert overview["folders"]["Recetas"] == 1
    assert overview["folders"]["Gimnasio"] == 1


def test_upsert_note_creates_and_updates_atomically(tmp_path: Path) -> None:
    vault = tmp_path / "vault_demo"
    svc = ObsidianVaultService(vault_path=vault)
    svc.initialize_vault()

    first = svc.upsert_note(
        folder="ideas",
        title="MCPs.md",
        content="Roadmap inicial: Web Search MCP.",
        tags=["#MCP", "Arquitectura"],
        summary="Hoja de ruta de conectores.",
    )
    assert first["status"] == "created"
    assert first["path"] == "Ideas/MCPs.md"

    second = svc.upsert_note(
        folder="Ideas",
        title="MCPs",
        content="Añadido Paquetería Vinted y Strava.",
        tags=["vinted"],
    )
    assert second["status"] == "updated"
    assert second["path"] == "Ideas/MCPs.md"

    note = svc.read_note("Ideas/MCPs.md")
    assert "Web Search MCP." in note["content"]
    assert "Paquetería Vinted y Strava." in note["content"]
    assert set(note["frontmatter"]["tags"]) == {"mcp", "arquitectura", "vinted"}




def test_upsert_never_merges_into_note_from_another_folder(tmp_path: Path) -> None:
    vault = tmp_path / "vault_demo"
    svc = ObsidianVaultService(vault_path=vault)
    svc.initialize_vault()
    svc.create_note(folder="01_Proyectos", title="Rutina proyecto pierna fuerza",
                    content="Plan del proyecto de rutina de pierna y fuerza.", force_new=True)

    res = svc.upsert_note(folder="Gimnasio", title="Rutina pierna fuerza", content="Sentadilla 3x5")

    assert res["status"] == "created"
    assert str(res.get("path", "")).startswith("Gimnasio/")
    project = svc.read_note("01_Proyectos/Rutina proyecto pierna fuerza.md")
    assert "Sentadilla 3x5" not in project["content"]


_RAMEN = (
    "## Ingredientes\n- fideos\n- caldo de pollo\n- huevo\n\n"
    "## Preparación\nHervir el caldo 20 minutos, añadir los fideos y el huevo cocido.\n\n"
    "## Notas\nMejor con un poco de salsa de soja."
)


def _vault_with_ramen(tmp_path: Path) -> ObsidianVaultService:
    svc = ObsidianVaultService(vault_path=tmp_path / "vault_demo")
    svc.initialize_vault()
    svc.create_note(folder="Recetas", title="Ramen", content=_RAMEN, force_new=True)
    return svc


def test_replace_body_blocks_wiping_a_note_with_one_line(tmp_path: Path) -> None:
    svc = _vault_with_ramen(tmp_path)
    res = svc.upsert_note(folder="Recetas", title="Ramen", content="Añadir tofu firme.", mode="replace_body")
    assert res["status"] == "replace_blocked"
    note = svc.read_note("Recetas/Ramen.md")
    assert "caldo de pollo" in note["content"] and "## Preparación" in note["content"]


def test_replace_body_blocks_dropping_sections_even_if_not_shorter(tmp_path: Path) -> None:
    svc = _vault_with_ramen(tmp_path)
    flat = "Receta de ramen con fideos, caldo de pollo, huevo y salsa de soja; hervir veinte minutos y servir bien caliente."
    res = svc.append_or_edit_note("Recetas/Ramen.md", flat, mode="replace_body")
    assert res["status"] == "replace_blocked"
    assert res["headings_before"] == 3 and res["headings_after"] == 0


def test_replace_body_allows_full_rewrite_that_keeps_the_content(tmp_path: Path) -> None:
    svc = _vault_with_ramen(tmp_path)
    new = _RAMEN.replace("Mejor con un poco de salsa de soja.", "Mejor con salsa de soja y tofu firme.")
    res = svc.append_or_edit_note("Recetas/Ramen.md", new, mode="replace_body")
    assert res["status"] == "updated"
    assert "tofu firme" in svc.read_note("Recetas/Ramen.md")["content"]


def test_replace_body_accept_loss_overrides_only_when_explicit(tmp_path: Path) -> None:
    svc = _vault_with_ramen(tmp_path)
    res = svc.append_or_edit_note("Recetas/Ramen.md", "Solo esto.", mode="replace_body", accept_loss=True)
    assert res["status"] == "updated"
    history = subprocess.check_output(["git", "log", "-p", "--", "Recetas/Ramen.md"], cwd=str(svc.vault_path), text=True)
    assert "caldo de pollo" in history, "el contenido anterior sigue recuperable en Git"


def test_replace_body_requires_reading_the_note_in_the_same_turn(tmp_path: Path) -> None:
    from src.core.confirmations import begin_turn_trust, end_turn_trust

    svc = _vault_with_ramen(tmp_path)
    new = _RAMEN + "\n\n## Extra\nCon cebollino."
    token = begin_turn_trust()
    try:
        blocked = svc.append_or_edit_note("Recetas/Ramen.md", new, mode="replace_body")
        assert blocked["status"] == "read_required"
        svc.read_note("Recetas/Ramen.md")
        ok = svc.append_or_edit_note("Recetas/Ramen.md", new, mode="replace_body")
        assert ok["status"] == "updated"
    finally:
        end_turn_trust(token)


def test_replace_body_does_not_touch_short_notes_or_other_modes(tmp_path: Path) -> None:
    svc = ObsidianVaultService(vault_path=tmp_path / "vault_demo")
    svc.initialize_vault()
    svc.create_note(folder="Ideas", title="Corta", content="Una idea.", force_new=True)
    assert svc.append_or_edit_note("Ideas/Corta.md", "Otra idea.", mode="replace_body")["status"] == "updated"
    svc2 = _vault_with_ramen(tmp_path / "b")
    assert svc2.append_or_edit_note("Recetas/Ramen.md", "Añadir tofu.")["status"] == "updated"
