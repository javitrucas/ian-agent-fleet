"""Phase 4 tests: Editorial Librarian frontmatter, nightly Sleep Cycle & weekly Vault Gardening."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from src.config import Settings
from src.core.database import Database
from src.core.memory import PreferenceMemoryStore
from src.core.vault_gardening import VaultGardenerService
from src.factory import build_app_container
from src.tools.obsidian import ObsidianVaultService, _parse_frontmatter


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        telegram_bot_token="test-token",
        telegram_allowed_user_id=123456,
        gemini_api_key="",
        gemini_model="gemini-2.5-flash-lite",
        orchestrator_model="gemini-2.5-flash-lite",
        specialist_model="gemini-2.5-flash-lite",
        max_output_tokens=1024,
        max_history_messages=12,
        max_tool_iterations=8,
        thinking_budget=0,
        use_mock_google=True,
        use_mock_llm=True,
        google_credentials_path=tmp_path / "creds.json",
        google_token_path=tmp_path / "token.json",
        google_calendar_id="primary",
        expenses_sheet_id="mock_sheet",
        expenses_sheet_range="Gastos!A1:F200",
        timezone="Europe/Madrid",
        vault_path=tmp_path / "vault_demo",
        db_path=tmp_path / "data" / "test.db",
        git_user_name="Agente Obsidian",
        git_user_email="agente@local.demo",
        log_level="INFO",
        repo_path=tmp_path,
    )


def test_sleep_cycle_idempotent_consolidation_and_daily_note(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))
    db = container.db
    vault = container.vault_service

    # Seed active project note and conversation cues
    vault.create_note(
        folder="01_Proyectos",
        title="Homelab Proxmox",
        content="Configuración inicial del servidor doméstico.",
        tags=["homelab", "servidor"],
        force_new=True,
    )
    db.add_message("web:default", "user", "Prefiero resúmenes ejecutivos cortos en Homelab Proxmox")
    db.add_message("web:default", "assistant", "Entendido, usaré resúmenes ejecutivos.")
    db.add_message("web:default", "user", "hola")  # noise should be skipped

    gardener = container.gardener_service
    assert gardener is not None

    first = gardener.run_sleep_cycle(target_date="2026-12-10", force=False)
    assert first["status"] == "ok"
    assert first["daily_path"] == "03_Diario/2026-12-10.md"
    assert first["preferences_saved"] >= 1
    assert "Homelab Proxmox" in first["projects_linked"]

    daily = vault.read_note("03_Diario/2026-12-10.md")
    assert "> [!summary]" in daily["content"]
    assert "| Dimensión | Resumen del día |" in daily["content"]
    assert "[[Homelab Proxmox]]" in daily["content"]
    assert daily["frontmatter"]["title"]
    assert daily["frontmatter"]["area"] == "03_Diario"

    # Idempotency check: second call for same date skips cleanly
    second = gardener.run_sleep_cycle(target_date="2026-12-10", force=False)
    assert second["status"] == "already_completed"

    notifs = db.list_notifications()["notifications"]
    assert any(n["kind"] == "sleep_cycle" for n in notifs)


def test_vault_gardening_normalizes_links_orphans_and_builds_mocs(tmp_path: Path) -> None:
    db = Database(tmp_path / "test.db")
    vault = ObsidianVaultService(vault_path=tmp_path / "vault", db=db)
    vault.initialize_vault()
    memory = PreferenceMemoryStore(db=db, vault_service=vault)

    # Create two semantically related orphan notes without complete frontmatter
    orphan_a = vault.vault_path / "Gimnasio" / "Plan Hyrox.md"
    orphan_a.parent.mkdir(parents=True, exist_ok=True)
    orphan_a.write_text("# Plan Hyrox\n\nEntreno carrera 8 km y trineo hyrox fuerza resistencia.\n", encoding="utf-8")

    orphan_b = vault.vault_path / "Gimnasio" / "Nutricion Hyrox.md"
    orphan_b.write_text("# Nutricion Hyrox\n\nCarbohidratos e hidratación para carrera hyrox resistencia fuerza.\n", encoding="utf-8")

    gardener = VaultGardenerService(db=db, vault_service=vault, memory_store=memory)
    res = gardener.run_vault_gardening(force=False, max_links_per_run=6)
    assert res["status"] == "ok"
    assert res["normalized_count"] >= 2
    assert res["links_created"] >= 1
    assert set(res["mocs_updated"]) == {
        "MOCs/Finanzas.md",
        "MOCs/Deporte.md",
        "MOCs/Proyectos.md",
        "MOCs/Personal.md",
    }

    # Verify original content preserved & frontmatter enriched
    raw_a = orphan_a.read_text(encoding="utf-8")
    meta_a, body_a = _parse_frontmatter(raw_a)
    for req_key in ("title", "created", "updated", "tags", "area", "status", "summary"):
        assert req_key in meta_a
    assert "Entreno carrera 8 km y trineo hyrox fuerza resistencia." in body_a
    assert "[[Nutricion Hyrox]]" in body_a

    # Verify MOCs contain callout, table, wikilinks & Mermaid flowchart
    deporte_moc = vault.read_note("MOCs/Deporte.md")
    assert "> [!summary]" in deporte_moc["content"]
    assert "| Nota | Carpeta | Tags | Actualizada |" in deporte_moc["content"]
    assert "```mermaid" in deporte_moc["content"]
    assert "[[Plan Hyrox]]" in deporte_moc["content"]

    # Weekly idempotency check
    again = gardener.run_vault_gardening(force=False)
    assert again["status"] == "already_completed"


def test_librarian_has_gardening_tool_and_autonomy_triggers(tmp_path: Path) -> None:
    import asyncio

    container = build_app_container(_make_settings(tmp_path))
    lib_tools = {t.name for t in container.orchestrator.librarian.tools}
    assert "run_vault_gardening" in lib_tools
    assert "attach_media_to_note" in lib_tools

    assert container.autonomy_engine is not None
    res = asyncio.run(container.autonomy_engine.trigger("gardening", force=True))
    assert res["status"] == "ok"
    assert res["results"]["vault_gardening"]["status"] == "ok"
