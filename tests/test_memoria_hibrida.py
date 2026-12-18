"""Hybrid retrieval of the memory (FASE 2.1): FTS5/BM25 fused with cosine by RRF, plus the Diario.

The 96-d local embedding (no provider) misses rare exact words; BM25 finds them. The floor of relevance
stays: `score` keeps its meaning and an unrelated question still finds nothing.
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from pathlib import Path

import pytest

from src.core.database import Database
from src.core.memory import (
    FACT_MIN_SIMILARITY_LOCAL,
    PreferenceMemoryStore,
    _rrf,
    _fts_term_expr,
)
from src.core.transactive import TransactiveDirectory
from src.tools.obsidian import ObsidianVaultService

RARE = "Kubernetes"
# The rare word lives only in the tags, so neither the keyword bonus nor a 96-d vector can see it.
LONG_FACT = (
    "Javi mantiene un clúster en el servidor de casa para los proyectos de domótica, "
    "las copias nocturnas y las pruebas de despliegue de su agente personal."
)


def _store(tmp_path: Path, *, hybrid: bool | None = True, mode: str = "transactiva", embed_fn=None):
    db = Database(tmp_path / "demo.db")
    vault = ObsidianVaultService(vault_path=tmp_path / "vault", db=db)
    vault.initialize_vault()
    store = PreferenceMemoryStore(db=db, vault_service=vault, mode=mode, embed_fn=embed_fn, hybrid_search=hybrid)
    return db, vault, store


def _fleet(tmp_path: Path):
    db, vault, store = _store(tmp_path)
    directory = TransactiveDirectory(
        db=db, vault_service=vault, memory_store=store,
        available_toolkits={"agenda", "notas", "finanzas", "memoria", "musica", "entreno"},
        available_tools={"delegate_to_graphics", "delegate_to_browser", "delegate_to_engineer"},
    )
    store.directory = directory
    return db, vault, store, directory


def _seed(store: PreferenceMemoryStore) -> None:
    store.save_fact_memory(
        category="contexto", fact_key="infra_casa", summary=LONG_FACT, tags=["kubernetes"], sync_obsidian_note=False
    )
    store.save_fact_memory(
        category="contexto", fact_key="sync_obsidian", summary="Usa la sincronización de Obsidian entre el móvil y el portátil.",
        sync_obsidian_note=False,
    )
    store.save_fact_memory(category="rutina", fact_key="rutina_hyrox", summary="Entrena Hyrox los martes y domingos.", sync_obsidian_note=False)
    store.save_fact_memory(category="perfil", fact_key="vive_en_cork", summary="Vive en Cork, Irlanda.", sync_obsidian_note=False)


def test_fts_index_follows_every_write_and_rebuilds(tmp_path: Path) -> None:
    db, _vault, store = _store(tmp_path)
    assert store.hybrid is True
    _seed(store)
    store.save_preference(scope="global", pref_key="formato", rule_text="Responde siempre en viñetas cortas y directas.")

    def indexed() -> int:
        with db.transaction() as conn:
            return conn.execute("SELECT count(*) FROM memory_fts").fetchone()[0]

    assert indexed() == 5
    store.invalidate_memory("rutina_hyrox")
    with db.transaction() as conn:
        status = conn.execute("SELECT status FROM memory_fts WHERE memory_fts MATCH 'hyrox'").fetchone()[0]
    assert status == "superseded"  # kept (history stays searchable) but marked
    # A wiped index is rebuilt from SQLite, and the nightly forced sync does it too.
    with db.transaction() as conn:
        conn.execute("DELETE FROM memory_fts")
    assert indexed() == 0
    store.sync_from_vault(force=True)
    assert indexed() == 5
    # A fresh store on an out-of-step index repairs it at start-up.
    with db.transaction() as conn:
        conn.execute("DELETE FROM memory_fts")
    PreferenceMemoryStore(db=db, vault_service=store.vault_service, mode="transactiva", hybrid_search=True)
    assert indexed() == 5
    db.close()


def test_rare_exact_word_found_by_bm25_when_the_local_embedding_misses(tmp_path: Path) -> None:
    db, _vault, store = _store(tmp_path)
    _seed(store)
    query = RARE.lower()
    q_vec = store._compute_embedding(query)
    fact = next(f for f in db.list_semantic_memories(include_embeddings=True) if f["fact_key"] == "infra_casa")
    cosine_only = store._similarity(query, q_vec, f"{fact['category']} {fact['fact_key']} {fact['summary']}", fact["embedding"])
    assert cosine_only < FACT_MIN_SIMILARITY_LOCAL  # the 96-d vector does not see it
    assert sum(1 for f in db.list_semantic_memories() if "kubernetes" in f["summary"].lower()) == 0

    plain = PreferenceMemoryStore(db=db, vault_service=store.vault_service, mode="transactiva", hybrid_search=False)
    assert plain.hybrid is False
    top_plain = plain.search_memories(query, top_k=3)["matches"][0]
    assert not (top_plain["key"] == "infra_casa" and top_plain["score"] >= FACT_MIN_SIMILARITY_LOCAL)

    top = store.search_memories(query, top_k=3)["matches"][0]
    assert top["key"] == "infra_casa"
    assert top["score"] >= FACT_MIN_SIMILARITY_LOCAL  # `score` keeps its meaning: it passes recordar's floor
    assert top["bm25_rank"] == 1 and top["rrf"] > 0

    # The prompt block uses it too.
    block = store.get_prompt_block("orchestrator", query_text="¿qué tengo montado con kubernetes?")
    assert "clúster" in block
    # Accents do not matter (remove_diacritics): «sincronizacion» finds «sincronización».
    accent = store.search_memories("sincronizacion", top_k=2)["matches"][0]
    assert accent["key"] == "sync_obsidian" and accent["score"] >= FACT_MIN_SIMILARITY_LOCAL


def test_recordar_finds_the_exact_word_and_still_ignores_unrelated_questions(tmp_path: Path) -> None:
    _db, _vault, store, directory = _fleet(tmp_path)
    _seed(store)
    res = directory.recordar("kubernetes")
    pistas = [r for r in res["respuestas"] if r["tipo"] == "pista"]
    assert pistas and "clúster" in pistas[0]["texto"]
    # Floor intact: a question that shares no distinctive word returns no pista.
    unrelated = directory.recordar("cuánto he gastado este mes en comida")
    assert not [r for r in unrelated["respuestas"] if r["tipo"] == "pista"]


def test_common_words_do_not_admit_candidates(tmp_path: Path) -> None:
    """A word present in many memories is not distinctive: it must not lift anything over the floor."""
    db, _vault, store = _store(tmp_path)
    for i in range(12):
        store.save_fact_memory(
            category="contexto", fact_key=f"dato_{i}", summary=f"Dato número {i}: le gusta el café por las mañanas {i}.",
            sync_obsidian_note=False,
        )
    assert store._bm25_terms("café", active_only=True) == []
    assert store._bm25_ranked("café") == []
    db.close()


def test_rrf_fuses_two_rankings() -> None:
    fused = _rrf(["a", "b", "c"], ["c", "x"])
    assert fused["c"] == pytest.approx(1 / 63 + 1 / 61)
    assert fused["a"] == pytest.approx(1 / 61) and fused["x"] == pytest.approx(1 / 62)
    assert max(fused, key=fused.get) == "c"
    assert _fts_term_expr('a"b') == '("ab")'
    assert "*" in _fts_term_expr("entrenamiento")


def test_flag_off_and_legacy_keep_the_old_behaviour(tmp_path: Path) -> None:
    db, _vault, off = _store(tmp_path / "off", hybrid=False)
    assert off.hybrid is False
    _seed(off)
    top = off.search_memories("kubernetes", top_k=3)["matches"][0]
    assert "bm25_rank" not in top
    db.close()

    db2, _v2, legacy = _store(tmp_path / "legacy", mode="legacy")
    assert legacy.hybrid is False and legacy.contradictions is False
    with db2.transaction() as conn:
        assert conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'memory_fts'").fetchone() is None
    db2.close()


def test_env_flag_is_used_when_not_passed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MEMORY_HYBRID_SEARCH", "false")
    db, _vault, store = _store(tmp_path, hybrid=None)
    assert store.hybrid is False
    db.close()


def test_missing_fts5_degrades_to_plain_search(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(self: PreferenceMemoryStore) -> bool:
        raise sqlite3.OperationalError("no such module: fts5")

    monkeypatch.setattr(PreferenceMemoryStore, "_fts_out_of_step", boom)
    db, _vault, store = _store(tmp_path)
    # The first table creation already succeeded; make the second start-up hit the error path.
    store2 = PreferenceMemoryStore(db=db, vault_service=store.vault_service, mode="transactiva", hybrid_search=True)
    assert store2.hybrid is False
    assert store2.search_memories("kubernetes")["matches"] == []
    db.close()


# --------------------------------------------------------------------------- Diario


def _diary(vault, day: date, text: str) -> None:
    folder = vault.vault_path / "_ian" / "Diario"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{day.isoformat()}.md").write_text(
        f"---\nsummary: Cierre del {day.isoformat()}\n---\n{text}\n", encoding="utf-8"
    )


def test_diary_falls_back_to_bm25_outside_the_window_and_default_is_unchanged(tmp_path: Path) -> None:
    db, vault, store = _store(tmp_path)
    today = date.today()
    _diary(vault, today - timedelta(days=1), "Entreno de fuerza y notas del proyecto.")
    for back in range(2, 9):  # the window is the last 7 diary files
        _diary(vault, today - timedelta(days=back), "Día tranquilo en casa.")
    _diary(vault, today - timedelta(days=40), "Hablamos del viaje a Lisboa y del presupuesto del hotel.")

    # Default behaviour: a topic inside the window is found exactly as before.
    near = store.recall_recent_days(days=7, query="entreno")
    assert [d["date"] for d in near["days"]] == [(today - timedelta(days=1)).isoformat()]
    assert "busqueda" not in near
    # Nothing in the last 7 days mentions Lisboa: BM25 over the whole diary answers.
    far = store.recall_recent_days(days=7, query="¿cuándo hablamos de Lisboa?")
    assert far["busqueda"] == "bm25"
    assert [d["date"] for d in far["days"]] == [(today - timedelta(days=40)).isoformat()]
    # The index follows edits.
    _diary(vault, today - timedelta(days=40), "Ahora hablamos de Oporto.")
    assert store.recall_recent_days(days=7, query="lisboa")["days"] == []
    assert store.recall_recent_days(days=7, query="oporto")["days"][0]["date"] == (today - timedelta(days=40)).isoformat()
    db.close()


def test_diary_search_is_untouched_in_legacy_and_with_the_flag_off(tmp_path: Path) -> None:
    for name, kwargs in (("legacy", {"mode": "legacy"}), ("off", {"hybrid": False})):
        db, vault, store = _store(tmp_path / name, **kwargs)
        for back in range(1, 9):
            _diary(vault, date.today() - timedelta(days=back), "Día tranquilo en casa.")
        _diary(vault, date.today() - timedelta(days=40), "Hablamos del viaje a Lisboa.")
        res = store.recall_recent_days(days=7, query="lisboa")
        assert res["count"] == 0 and "busqueda" not in res
        db.close()
