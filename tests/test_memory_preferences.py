"""Tests for dynamic preference memory, superseding older rules, and Obsidian sync."""

from __future__ import annotations

from pathlib import Path

from src.agents.memory_agent import should_observe_turn
from src.core.database import Database
from src.core.memory import PREFERENCES_NOTE_PATH, PreferenceMemoryStore
from src.tools.obsidian import ObsidianVaultService


def test_preference_memory_saves_supersedes_and_syncs_obsidian(tmp_path: Path) -> None:
    db = Database(tmp_path / "demo.db")
    vault = ObsidianVaultService(vault_path=tmp_path / "vault_demo")
    vault.initialize_vault()
    store = PreferenceMemoryStore(db=db, vault_service=vault)

    try:
        r1 = store.save_preference(
            scope="calendar",
            pref_key="calendar_default_range",
            rule_text="Cuando pregunte por el calendario de manera general, muestra el resumen diario.",
            reason="Primera preferencia",
        )
        assert r1["status"] == "saved"
        assert "resumen diario" in store.get_prompt_block("calendar")

        # Newer rule with same pref_key supersedes the older one
        r2 = store.save_preference(
            scope="calendar",
            pref_key="calendar_default_range",
            rule_text="Cuando pregunte por el calendario de manera general, muestra la vista semanal.",
            reason="El usuario cambió a vista semanal",
        )
        assert r2["preference"]["superseded_count"] == 1

        prompt_block = store.get_prompt_block("calendar")
        assert "vista semanal" in prompt_block
        assert "resumen diario" not in prompt_block

        note_text = (vault.vault_path / PREFERENCES_NOTE_PATH).read_text(encoding="utf-8")
        assert "vista semanal" in note_text
        assert "Historial de reglas reemplazadas" in note_text
    finally:
        db.close()


def test_should_observe_turn_detects_preference_cues() -> None:
    assert should_observe_turn("Prefiero que el calendario me diga el semanal en vez del diario") is True
    assert should_observe_turn("A partir de ahora cuenta la inversión como ahorro") is True
    assert should_observe_turn("Entreno Hyrox los martes por la tarde") is True
    assert should_observe_turn("hola!!") is False
    assert should_observe_turn("ok") is False
    assert should_observe_turn("¿qué tengo el viernes?") is False


def test_hybrid_bitemporal_facts_reinforcement_and_antinoise(tmp_path: Path) -> None:
    db = Database(tmp_path / "demo.db")
    vault = ObsidianVaultService(vault_path=tmp_path / "vault_demo", db=db)
    vault.initialize_vault()
    store = PreferenceMemoryStore(db=db, vault_service=vault)

    try:
        # Anti-noise filter rejects short greetings/filler
        noisy = store.save_preference(scope="global", pref_key="ruido", rule_text="Hola!")
        assert noisy["status"] == "rejected_noise"

        # Identical preference reinforces evidence_count instead of duplicating
        p1 = store.save_preference(
            scope="finance",
            pref_key="savings_rule",
            rule_text="Cuenta las aportaciones a fondos indexados como ahorro.",
        )
        assert p1["status"] == "saved"
        p2 = store.save_preference(
            scope="finance",
            pref_key="savings_rule",
            rule_text="Cuenta las aportaciones a fondos indexados como ahorro.",
        )
        assert p2["status"] == "reinforced"
        assert p2["preference"]["evidence_count"] == 2

        # Atomic Zettelkasten fact + Obsidian note + bi-temporal invalidation
        f1 = store.save_fact_memory(
            category="rutina",
            fact_key="rutina_hyrox",
            summary="Entrena Hyrox los martes y domingos.",
            details="Suele ir a las 20:00.",
            tags=["hyrox", "entreno"],
        )
        assert f1["status"] == "saved"
        assert f1["obsidian_note"].startswith("_ian/Memoria/")
        assert (vault.vault_path / f1["obsidian_note"]).is_file()

        # Hybrid search + contextual prompt injection finds the fact
        found = store.search_memories("qué días entrena hyrox")
        assert found["count"] >= 1
        assert any(m["key"] == "rutina_hyrox" for m in found["matches"])
        ctx_block = store.get_prompt_block("orchestrator", query_text="planifica mi semana de hyrox")
        assert "Entrena Hyrox los martes y domingos." in ctx_block

        # Bi-temporal update / invalidation preserves timeline
        inv = store.invalidate_memory("rutina_hyrox", reason="Cambió de horario")
        assert inv["status"] == "invalidated"
        snap = store.get_full_memory_snapshot()
        assert snap["facts_count"] == 0
        assert len(snap["history_facts"]) == 1
        assert snap["history_facts"][0]["valid_until"] != ""
    finally:
        db.close()
