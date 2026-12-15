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


HYROX_FILLER = "Hyrox combina carrera y estaciones de fuerza resistencia: trineo, remo, burpees y wall balls para la carrera hyrox.\n" * 2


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

    vault.create_note(
        folder="01_Proyectos",
        title="Homelab Proxmox",
        content="Configuración inicial del servidor doméstico.",
        tags=["homelab", "servidor"],
        force_new=True,
    )
    personal_daily = vault.vault_path / "03_Diario" / "2026-12-10.md"
    personal_daily.write_text("# 10 dic\n\nHoy escribí yo esto.\n", encoding="utf-8")
    db.add_message("web:default", "user", "Recuerda que entreno Hyrox los martes y jueves")
    db.add_message("web:default", "user", "Hoy he avanzado con Homelab Proxmox")
    db.add_message("web:default", "assistant", "Genial.")
    db.add_message("web:default", "user", "hola")  # noise should be skipped
    with db._lock, db._conn:
        db._conn.execute("UPDATE messages SET created_at = '2026-12-10T10:00:00+00:00'")

    gardener = container.gardener_service
    assert gardener is not None

    first = gardener.run_sleep_cycle(target_date="2026-12-10", force=False)
    assert first["status"] == "ok"
    # The nightly summary is agent content: it lives in `_ian/`, not in the user's diary.
    assert first["daily_path"] == "_ian/Diario/2026-12-10.md"
    assert first["preferences_saved"] == 0  # raw chat is never stored as a preference
    assert first["facts_saved"] == 1
    assert first["projects_linked"] == ["Homelab Proxmox"]

    daily = vault.read_note("_ian/Diario/2026-12-10.md")
    assert daily["origin"] == "agente"
    assert daily["frontmatter"]["origen"] == "agente"
    assert "| Dimensión | Resumen del día |" in daily["content"]
    assert "[[Homelab Proxmox]]" in daily["content"]
    assert "[[2026-12-10]]" in daily["content"]
    # The user's own diary is untouched.
    assert personal_daily.read_text(encoding="utf-8") == "# 10 dic\n\nHoy escribí yo esto.\n"
    project = vault.read_note("01_Proyectos/Homelab Proxmox.md")
    assert "Sleep Cycle" not in project["content"]

    second = gardener.run_sleep_cycle(target_date="2026-12-10", force=False)
    assert second["status"] == "already_completed"
    # Forced re-runs regenerate the same agent note instead of duplicating sections.
    gardener.run_sleep_cycle(target_date="2026-12-10", force=True)
    again = vault.read_note("_ian/Diario/2026-12-10.md")
    assert again["content"].count("| Dimensión | Resumen del día |") == 1

    notifs = db.list_notifications()["notifications"]
    assert any(n["kind"] == "sleep_cycle" for n in notifs)


def test_sleep_cycle_quiet_day_does_not_reuse_old_messages(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))
    container.db.add_message("web:default", "user", "Recuerda que vivo en Valencia desde hace años")
    res = container.gardener_service.run_sleep_cycle(target_date="2020-01-01", force=True)
    assert res["status"] == "ok"
    assert res["facts_saved"] == 0
    note = container.vault_service.read_note(res["daily_path"])
    assert "Valencia" not in note["content"]


def test_vault_gardening_normalizes_links_orphans_and_builds_mocs(tmp_path: Path) -> None:
    db = Database(tmp_path / "test.db")
    vault = ObsidianVaultService(vault_path=tmp_path / "vault", db=db)
    vault.initialize_vault()
    memory = PreferenceMemoryStore(db=db, vault_service=vault)

    orphan_a = vault.vault_path / "Gimnasio" / "Plan Hyrox.md"
    orphan_a.parent.mkdir(parents=True, exist_ok=True)
    orphan_a.write_text("# Plan Hyrox\n\nEntreno carrera 8 km y trineo hyrox fuerza resistencia.\n" + HYROX_FILLER, encoding="utf-8")
    orphan_b = vault.vault_path / "Gimnasio" / "Nutricion Hyrox.md"
    orphan_b.write_text("# Nutricion Hyrox\n\nCarbohidratos e hidratación para carrera hyrox resistencia fuerza.\n" + HYROX_FILLER, encoding="utf-8")
    unrelated = vault.vault_path / "Recetas" / "Bizcocho.md"
    unrelated.parent.mkdir(parents=True, exist_ok=True)
    unrelated.write_text("# Bizcocho\n\nHarina, huevos, azúcar y limón al horno. " + "Receta de la abuela con yogur y aceite. " * 4 + "\n", encoding="utf-8")

    gardener = VaultGardenerService(db=db, vault_service=vault, memory_store=memory)
    res = gardener.run_vault_gardening(force=False, max_links_per_run=6)
    assert res["status"] == "ok"
    assert res["normalized_count"] >= 2
    assert res["links_created"] == 1
    assert set(res["mocs_updated"]) == {
        "_ian/MOCs/Finanzas.md",
        "_ian/MOCs/Deporte.md",
        "_ian/MOCs/Proyectos.md",
        "_ian/MOCs/Personal.md",
    }

    raw_a = orphan_a.read_text(encoding="utf-8")
    meta_a, body_a = _parse_frontmatter(raw_a)
    # Personal notes only gain the provenance field; no invented title/area/status/summary.
    assert meta_a == {"origen": "personal"}
    # The user's text is intact; the relation lives in the agentic zone, never inside the note.
    assert body_a.startswith("# Plan Hyrox\n\nEntreno carrera 8 km y trineo hyrox fuerza resistencia.\n" + HYROX_FILLER)
    assert "%% ian:" not in body_a and "[[Nutricion Hyrox]]" not in body_a
    relations = vault.read_note("_ian/Sistema/Relaciones sugeridas.md")
    assert relations["origin"] == "agente"
    assert "[[Nutricion Hyrox]]" in relations["content"] and "[[Plan Hyrox]]" in relations["content"]
    assert "## Notas relacionadas" not in body_a
    assert "[[Bizcocho]]" not in body_a  # below threshold: no meaningless relation

    graph = vault.get_notes_graph(include_agent_zone=False)
    kinds = {(e["source"], e["target"]): e for e in graph["edges"]}
    pair = tuple(sorted(["Gimnasio/Plan Hyrox.md", "Gimnasio/Nutricion Hyrox.md"]))
    assert kinds[pair]["kind"] == "agente"
    assert kinds[pair]["reason"]

    deporte_moc = vault.read_note("_ian/MOCs/Deporte.md")
    assert deporte_moc["origin"] == "agente"
    assert "| Nota | Carpeta | Origen | Actualizada |" in deporte_moc["content"]
    assert "[[Plan Hyrox]]" in deporte_moc["content"]

    again = gardener.run_vault_gardening(force=False)
    assert again["status"] == "already_completed"

    # Rejecting the relation removes it and it is never re-created.
    rej = vault.reject_agent_link("Gimnasio/Plan Hyrox.md", "Gimnasio/Nutricion Hyrox.md")
    assert rej["status"] == "rejected"
    assert "[[Nutricion Hyrox]]" not in orphan_a.read_text(encoding="utf-8")
    redo = gardener.run_vault_gardening(force=True)
    assert redo["links_created"] == 0
    assert "[[Nutricion Hyrox]]" not in orphan_a.read_text(encoding="utf-8")


def test_notas_package_has_gardening_tool_and_autonomy_triggers(tmp_path: Path) -> None:
    import asyncio

    container = build_app_container(_make_settings(tmp_path))
    lib_tools = {t.name for t in container.orchestrator.toolkits["notas"].tools}
    assert "run_vault_gardening" in lib_tools
    assert "attach_media_to_note" in lib_tools

    assert container.autonomy_engine is not None
    res = asyncio.run(container.autonomy_engine.trigger("gardening", force=True))
    assert res["status"] == "ok"
    assert res["results"]["vault_gardening"]["status"] == "ok"


def test_sleep_cycle_uses_local_day_bounds_and_previous_day(tmp_path: Path, monkeypatch) -> None:
    from datetime import datetime as _dt
    from zoneinfo import ZoneInfo

    container = build_app_container(_make_settings(tmp_path))
    gardener = container.gardener_service
    gardener.timezone_name = "Europe/Madrid"

    # Madrid is UTC+1 in December: local day 2026-12-10 == [2026-12-09T23:00Z, 2026-12-10T23:00Z)
    start, end = gardener._local_day_utc_bounds("2026-12-10")
    assert start.startswith("2026-12-09T23:00:00") and end.startswith("2026-12-10T23:00:00")

    with container.db._lock, container.db._conn:
        for ts, txt in [
            ("2026-12-09T23:30:00+00:00", "dentro: 00:30 local del 10"),
            ("2026-12-10T22:59:00+00:00", "dentro: 23:59 local del 10"),
            ("2026-12-10T23:30:00+00:00", "fuera: ya es día 11 local"),
        ]:
            container.db._conn.execute(
                "INSERT INTO messages (session_id, role, content, created_at) VALUES (?, ?, ?, ?)",
                ("s", "user", txt, ts),
            )
    msgs = [m["content"] for m in gardener._recent_day_messages("2026-12-10")]
    assert msgs == ["dentro: 00:30 local del 10", "dentro: 23:59 local del 10"]

    # Running at 03:00 local on the 11th must summarise the 10th.
    monkeypatch.setattr(gardener, "_local_now", lambda: _dt(2026, 12, 11, 3, 0, tzinfo=ZoneInfo("Europe/Madrid")))
    res = gardener.run_sleep_cycle(force=True)
    assert res.get("date") == "2026-12-10"
