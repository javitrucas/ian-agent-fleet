"""Transactive memory (MEMORY_MODE=transactiva): personal vs agentic memory and «quién sabe qué».

The invariants from the design are tests here:

* Javi's notes are the truth; agents only write there when he asks (`guardar(tipo="personal")`).
* Pistas (agent deductions) never land in his folders.
* Re-indexing never rewrites a note outside `_ian/`, and SQLite can be rebuilt from the vault.
* The registry stores metadata only (no text of Javi's).
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest

from src.core.database import Database
from src.core.memoria_notas import PISTAS_DIR, REGLAS_DIR, pista_path, regla_path
from src.core.memory import PreferenceMemoryStore
from src.core.transactive import DIRECTORY_INDEX_PATH, MEMBERS_DIR, PERSONAL_PROFILE_PATH, TransactiveDirectory
from src.tools.obsidian import _parse_frontmatter


def _fleet(tmp_path: Path, *, toolkits: set[str] | None = None, tools: set[str] | None = None):
    from src.tools.obsidian import ObsidianVaultService

    db = Database(tmp_path / "demo.db")
    vault = ObsidianVaultService(vault_path=tmp_path / "vault")
    vault.initialize_vault()
    store = PreferenceMemoryStore(db=db, vault_service=vault, mode="transactiva")
    directory = TransactiveDirectory(
        db=db,
        vault_service=vault,
        memory_store=store,
        available_toolkits=toolkits if toolkits is not None else {"agenda", "notas", "finanzas", "memoria", "musica", "entreno"},
        available_tools=tools if tools is not None else {"delegate_to_graphics", "delegate_to_browser", "delegate_to_engineer"},
    )
    store.directory = directory
    return db, vault, store, directory


def _personal_snapshot(vault) -> dict[str, str]:
    out = {}
    for path in vault.vault_path.rglob("*.md"):
        rel = path.relative_to(vault.vault_path).as_posix()
        if not rel.startswith("_ian/") and not rel.startswith(".git/"):
            out[rel] = path.read_text(encoding="utf-8")
    return out


def _write_personal(vault, rel: str, text: str) -> None:
    target = vault.vault_path / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


# --------------------------------------------------------------------------- invariants


def test_pista_never_lands_in_personal_folders(tmp_path: Path) -> None:
    db, vault, store, directory = _fleet(tmp_path)
    before = _personal_snapshot(vault)
    res = directory.guardar("Javi vive en Cork, Irlanda", tipo="pista", categoria="perfil", clave="ciudad_residencia")
    assert res["status"] == "saved"
    assert res["obsidian_note"] == pista_path("ciudad_residencia")
    assert res["obsidian_note"].startswith(f"{PISTAS_DIR}/")
    assert _personal_snapshot(vault) == before
    meta, body = _parse_frontmatter((vault.vault_path / res["obsidian_note"]).read_text(encoding="utf-8"))
    assert meta["tipo"] == "pista" and meta["origen"] == "agente" and meta["estado"] == "activa"
    assert meta["confianza"] < 0.9  # a deduction, not something Javi stated
    assert "no confirmada" in body


def test_reindex_never_rewrites_personal_notes_and_db_rebuilds_from_vault(tmp_path: Path) -> None:
    db, vault, store, directory = _fleet(tmp_path)
    _write_personal(vault, "02_Areas/Salud.md", "# Salud\n\nMi texto, que nadie debe tocar.\n")
    directory.guardar("Javi entrena Hyrox los martes", tipo="pista", clave="rutina_hyrox")
    directory.guardar("Los recordatorios nunca por correo", tipo="regla", clave="sin_correo", ambito="calendar")
    before = _personal_snapshot(vault)

    # A fresh database (the index lost) is rebuilt from the notes alone.
    db2 = Database(tmp_path / "otra.db")
    store2 = PreferenceMemoryStore(db=db2, vault_service=vault, mode="transactiva")
    stats = store2.sync_from_vault(force=True)
    assert stats["added"] == 2
    assert [f["fact_key"] for f in db2.list_semantic_memories(status="active")] == ["rutina_hyrox"]
    assert [p["pref_key"] for p in db2.get_active_preferences()] == ["sin_correo"]

    directory.rebuild_notes()
    store.sync_from_vault(force=True)
    assert _personal_snapshot(vault) == before


def test_registry_keeps_metadata_only(tmp_path: Path) -> None:
    db, vault, store, directory = _fleet(tmp_path)
    secret = "mi contraseña del banco es pato123"
    directory.guardar(secret, tipo="personal", tema="banco")
    directory.recordar(secret)
    with db.transaction() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM memoria_registro").fetchall()]
    assert {r["accion"] for r in rows} == {"guardar", "recordar"}
    dump = json.dumps(rows, ensure_ascii=False)
    assert "pato123" not in dump and "contraseña" not in dump
    assert all(r["consulta_chars"] == len(secret) for r in rows)


# --------------------------------------------------------------------------- guardar (policy)


def test_personal_identity_goes_to_yo_note(tmp_path: Path) -> None:
    db, vault, store, directory = _fleet(tmp_path)
    res = directory.guardar("Vivo en Cork y trabajo en TrendAI", tipo="personal", categoria="perfil")
    assert res["memoria"] == "personal"
    raw = (vault.vault_path / PERSONAL_PROFILE_PATH).read_text(encoding="utf-8")
    meta, body = _parse_frontmatter(raw)
    assert "Vivo en Cork y trabajo en TrendAI" in body and "## Sobre mí" in body
    assert meta.get("origen") == "pedido"
    assert db.list_semantic_memories(status="active") == []  # not a pista


def test_personal_topic_goes_to_existing_topic_note(tmp_path: Path) -> None:
    db, vault, store, directory = _fleet(tmp_path)
    _write_personal(vault, "Gimnasio/Zapatillas.md", "# Zapatillas\n\nLas que uso para correr.\n")
    directory.guardar("Mi talla de zapatilla de correr es 44", tipo="personal", tema="zapatillas")
    body = (vault.vault_path / "Gimnasio/Zapatillas.md").read_text(encoding="utf-8")
    assert "Las que uso para correr." in body  # Javi's text untouched
    assert "Mi talla de zapatilla de correr es 44" in body


def test_nota_yo_always_means_the_profile(tmp_path: Path) -> None:
    """Seen in staging: the model passed ``nota="Yo"`` with a gym topic and a stray Gimnasio/Yo.md appeared."""
    db, vault, store, directory = _fleet(tmp_path)
    directory.guardar("Mi talla de zapatillas es la 44", tipo="personal", tema="zapatillas", nota="Yo")
    assert (vault.vault_path / PERSONAL_PROFILE_PATH).exists()
    assert [p.relative_to(vault.vault_path).as_posix() for p in vault.vault_path.rglob("Yo.md")] == [PERSONAL_PROFILE_PATH]


def test_nota_name_finds_the_existing_note_anywhere(tmp_path: Path) -> None:
    db, vault, store, directory = _fleet(tmp_path)
    _write_personal(vault, "Recetas/Ramen.md", "# Ramen\n\nCaldo de 12 horas.\n")
    directory.guardar("Menos sal en el tare", tipo="personal", nota="ramen", tema="entreno")
    body = (vault.vault_path / "Recetas/Ramen.md").read_text(encoding="utf-8")
    assert "Caldo de 12 horas." in body and "Menos sal en el tare" in body
    assert sorted(p.name for p in (vault.vault_path / "Recetas").glob("*.md")) == ["Ramen.md"]
    assert not (vault.vault_path / "Gimnasio").exists()


def test_rule_note_is_written_and_editable(tmp_path: Path) -> None:
    db, vault, store, directory = _fleet(tmp_path)
    directory.guardar("Muestra el calendario en vista semanal", tipo="regla", clave="vista_calendario", ambito="calendar")
    note = vault.vault_path / regla_path("vista_calendario")
    raw = note.read_text(encoding="utf-8")
    note.write_text(raw.replace("Muestra el calendario en vista semanal", "Muestra el calendario en vista diaria"), encoding="utf-8")
    block = store.get_prompt_block("calendar")
    assert "vista diaria" in block and "vista semanal" not in block


# --------------------------------------------------------------------------- vault is the truth


def test_editing_a_pista_in_obsidian_updates_the_index(tmp_path: Path) -> None:
    db, vault, store, directory = _fleet(tmp_path)
    directory.guardar("Javi vive en Dublín", tipo="pista", clave="ciudad")
    note = vault.vault_path / pista_path("ciudad")
    note.write_text(note.read_text(encoding="utf-8").replace("# Javi vive en Dublín", "# Javi vive en Cork"), encoding="utf-8")
    facts = store.list_active_preferences()["facts"]
    assert [f["summary"] for f in facts] == ["Javi vive en Cork"]


def test_deleting_a_note_retires_the_memory(tmp_path: Path) -> None:
    db, vault, store, directory = _fleet(tmp_path)
    directory.guardar("A Javi le gusta el ramen casero", tipo="pista", clave="gusto_ramen")
    directory.guardar("Respuestas cortas", tipo="regla", clave="respuestas_cortas")
    (vault.vault_path / pista_path("gusto_ramen")).unlink()
    (vault.vault_path / regla_path("respuestas_cortas")).unlink()
    snap = store.get_full_memory_snapshot()
    assert snap["facts"] == [] and snap["preferences"] == []
    # History kept, nothing re-created behind Javi's back.
    assert snap["history_facts"][0]["fact_key"] == "gusto_ramen"
    assert not (vault.vault_path / pista_path("gusto_ramen")).exists()


def test_marking_estado_caducada_retires_and_invalidate_marks_note(tmp_path: Path) -> None:
    db, vault, store, directory = _fleet(tmp_path)
    directory.guardar("Javi trabaja en Loomis", tipo="pista", clave="trabajo")
    res = store.invalidate_memory("trabajo")
    assert res["status"] == "invalidated"
    meta, _ = _parse_frontmatter((vault.vault_path / pista_path("trabajo")).read_text(encoding="utf-8"))
    assert meta["estado"] == "caducada"
    # Javi revives it by hand.
    note = vault.vault_path / pista_path("trabajo")
    note.write_text(note.read_text(encoding="utf-8").replace("estado: caducada", "estado: activa"), encoding="utf-8")
    assert [f["fact_key"] for f in store.list_active_preferences()["facts"]] == ["trabajo"]


def test_prompt_marks_pistas_as_unconfirmed(tmp_path: Path) -> None:
    db, vault, store, directory = _fleet(tmp_path)
    directory.guardar("Javi entrena Hyrox los martes", tipo="pista", clave="rutina_hyrox", categoria="rutina")
    block = store.get_prompt_block("orchestrator", query_text="¿qué entreno hago los martes? hyrox")
    assert "NO confirmadas" in block and "Hyrox" in block
    assert "QUIÉN SABE QUÉ" in block and "Entreno" in block


def test_prompt_always_carries_javis_profile(tmp_path: Path) -> None:
    """Seen locally: «¿cuál es mi dirección?» said it had no address although Yo.md had it."""
    db, vault, store, directory = _fleet(tmp_path)
    directory.guardar("Dirección actual: 1 Calle Falsa, Cork", tipo="personal", categoria="perfil")
    block = store.get_prompt_block("orchestrator", query_text="¿cuál es mi dirección?")
    assert "SOBRE JAVI" in block and "- Dirección actual: 1 Calle Falsa, Cork" in block
    assert not re.search(r"\(\d{2}/\d{2}/\d{4}\)", block)  # the save date is not part of the fact


# --------------------------------------------------------------------------- recordar / directory


def test_recordar_prefers_personal_notes_and_points_to_external_member(tmp_path: Path) -> None:
    db, vault, store, directory = _fleet(tmp_path)
    _write_personal(vault, "Gimnasio/Plan Hyrox.md", "---\ntags: [hyrox]\n---\n# Plan Hyrox\n\nMartes series, domingo tirada larga.\n")
    directory.guardar("Javi entrena Hyrox los domingos", tipo="pista", clave="hyrox_domingo")
    out = directory.recordar("plan de hyrox")
    kinds = [r["tipo"] for r in out["respuestas"]]
    assert kinds[0] == "personal" and out["respuestas"][0]["fuente"] == "Gimnasio/Plan Hyrox.md"
    assert out["respuestas"][0]["miembro"] == "entreno"
    pistas = [r for r in out["respuestas"] if r["tipo"] == "pista"]
    assert all(r["confirmado"] is False for r in pistas)
    assert out["preguntar_a"] and out["preguntar_a"][0]["miembro"] == "entreno"
    assert "Garmin" in out["preguntar_a"][0]["fuentes"]


def test_broken_pointer_is_marked_and_skipped(tmp_path: Path) -> None:
    db, vault, store, directory = _fleet(tmp_path, toolkits={"notas", "memoria", "agenda"}, tools=set())
    entreno = directory.member("entreno")
    assert entreno.estado == "roto" and "entreno" in entreno.motivo
    assert directory.member("natalia").estado == "roto"
    assert all(m.id != "entreno" for m, _ in directory.rutas("cómo fue mi entreno de hyrox"))
    out = directory.recordar("cómo fue mi entreno de hyrox")
    assert all(p["miembro"] != "entreno" for p in out["preguntar_a"])


def test_rebuild_notes_links_members_to_notes_and_keeps_javi_section(tmp_path: Path) -> None:
    db, vault, store, directory = _fleet(tmp_path)
    _write_personal(vault, "Gimnasio/Plan Hyrox.md", "---\ntags: [hyrox]\n---\n# Plan Hyrox\n")
    directory.rebuild_notes()
    member = vault.vault_path / f"{MEMBERS_DIR}/Entreno.md"
    raw = member.read_text(encoding="utf-8")
    assert "[[Gimnasio/Plan Hyrox]]" in raw
    meta, _ = _parse_frontmatter(raw)
    assert "hyrox" in meta["temas"] and meta["estado"] == "ok" and meta["origen"] == "agente"
    member.write_text(raw.replace("*(Escribe aquí si quieres que Ian sepa algo más de este miembro; se conserva al regenerar.)*",
                                  "También sabe de mi lesión de rodilla."), encoding="utf-8")
    directory.rebuild_notes()
    assert "También sabe de mi lesión de rodilla." in member.read_text(encoding="utf-8")
    assert (vault.vault_path / DIRECTORY_INDEX_PATH).is_file()
    # Javi's note in the member text feeds routing.
    assert any(m.id == "entreno" for m, _ in directory.rutas("rodilla"))


def test_stale_pistas_expire_nightly(tmp_path: Path) -> None:
    db, vault, store, directory = _fleet(tmp_path)
    directory.guardar("Javi estudia alemán", tipo="pista", clave="aleman")
    with db.transaction() as conn:
        conn.execute("UPDATE semantic_memories SET updated_at = '2020-01-01T00:00:00+00:00'")
    out = directory.expire_stale_pistas()
    assert out["expired"] == ["aleman"]


# --------------------------------------------------------------------------- legacy arm untouched


def test_legacy_mode_keeps_old_layout(tmp_path: Path) -> None:
    from src.tools.obsidian import ObsidianVaultService

    db = Database(tmp_path / "demo.db")
    vault = ObsidianVaultService(vault_path=tmp_path / "vault")
    vault.initialize_vault()
    store = PreferenceMemoryStore(db=db, vault_service=vault)
    assert store.legacy
    res = store.save_fact_memory(category="perfil", fact_key="ciudad", summary="Javi vive en Cork, Irlanda")
    assert res["obsidian_note"].startswith("_ian/Memoria/")
    assert not (vault.vault_path / REGLAS_DIR).exists() and not (vault.vault_path / PISTAS_DIR).exists()


def test_memoria_toolkit_tools_by_mode(tmp_path: Path) -> None:
    from src.agents.memory_agent import build_memoria_toolkit

    db, vault, store, directory = _fleet(tmp_path)
    names = {t.name for t in build_memoria_toolkit(memory_store=store, directory=directory).tools}
    assert {"recordar", "guardar", "quien_sabe"} <= names and "search_vault_notes" not in names
    legacy = {t.name for t in build_memoria_toolkit(memory_store=store).tools}
    assert "recordar" not in legacy and "search_vault_notes" in legacy


# --------------------------------------------------------------------------- migration


def _git(vault_path: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=vault_path, capture_output=True, text=True, check=True).stdout


@pytest.fixture
def legacy_install(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from src.tools.obsidian import ObsidianVaultService

    vault_path = tmp_path / "vault"
    db_path = tmp_path / "data" / "demo.db"
    db_path.parent.mkdir(parents=True)
    db = Database(db_path)
    vault = ObsidianVaultService(vault_path=vault_path)
    vault.initialize_vault()
    _git(vault_path, "init", "-q") if not (vault_path / ".git").exists() else None
    _git(vault_path, "config", "user.email", "t@t")
    _git(vault_path, "config", "user.name", "t")
    store = PreferenceMemoryStore(db=db, vault_service=vault)  # legacy, as in production today
    store.save_fact_memory(category="perfil", fact_key="ciudad", summary="Javi vive en Cork, Irlanda")
    store.save_preference(scope="calendar", pref_key="sin_correo", rule_text="Recordatorios sin aviso por correo electrónico.")
    store.save_preference(scope="global", pref_key="protocolo", rule_text="Pide a Aitor que actualice la nota de arquitectura.")
    _write_personal(vault, "Memoria/Ciudad.md", "---\ntags: [memoria, perfil]\n---\n# Javi vive en Cork\n\n- **Clave:** `ciudad`\n")
    _write_personal(vault, "02_Areas/Salud.md", "# Salud\n\nMío.\n")
    _git(vault_path, "add", "-A")
    _git(vault_path, "commit", "-qm", "estado inicial")
    with db.transaction() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS agent_schedules (id TEXT PRIMARY KEY, name TEXT, prompt TEXT)")
        conn.execute("INSERT INTO agent_schedules (id, name, prompt) VALUES ('s1', 'Jardinería', 'Aitor enlaza las notas')")
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setenv("VAULT_PATH", str(vault_path))
    return db_path, vault_path


def test_migration_plan_apply_and_rollback(legacy_install, tmp_path: Path) -> None:
    from src.config import Settings
    from src.core import memoria_migracion as mig

    db_path, vault_path = legacy_install
    settings = Settings.from_env()
    assert settings.db_path == db_path and settings.vault_path.resolve() == vault_path.resolve()
    personal_before = {p: (vault_path / p).read_text() for p in ["02_Areas/Salud.md"]}
    (vault_path / "02_Areas/Preferencias_Agentes.md").write_text("# Preferencias de los agentes\n", encoding="utf-8")
    _git(vault_path, "add", "-A")
    _git(vault_path, "commit", "-qm", "sistema")

    plan = mig.plan(settings)
    assert plan["notas_del_sistema_a_ian"] == ["02_Areas/Preferencias_Agentes.md"]
    assert set(plan["hechos_a_pistas"]) == {"ciudad"} and set(plan["reglas_a_notas"]) == {"sin_correo", "protocolo"}
    assert [r["clave"] for r in plan["reglas_a_retirar"]] == ["protocolo"]
    assert plan["notas_antiguas_en_tus_carpetas"] == ["Memoria/Ciudad.md"]
    assert not (vault_path / PISTAS_DIR).exists()  # plan changes nothing

    out = mig.apply(settings, move_old=True)
    assert (vault_path / pista_path("ciudad")).is_file()
    assert (vault_path / regla_path("sin_correo")).is_file()
    assert not (vault_path / "_ian/Memoria").exists()
    assert not (vault_path / "Memoria/Ciudad.md").exists()
    assert out["reglas_retiradas"][0]["clave"] == "protocolo"
    db = Database(db_path)
    assert [p["pref_key"] for p in db.get_active_preferences()] == ["sin_correo"]
    with db.transaction() as conn:
        assert conn.execute("SELECT prompt FROM agent_schedules WHERE id='s1'").fetchone()["prompt"] == "Ian enlaza las notas"
    assert (vault_path / f"{MEMBERS_DIR}/Entreno.md").is_file()
    assert {p: (vault_path / p).read_text() for p in personal_before} == personal_before
    assert not (vault_path / "02_Areas/Preferencias_Agentes.md").exists()
    index = (vault_path / "_ian/Sistema/Preferencias_Agentes.md").read_text(encoding="utf-8")
    assert "Memoria agéntica" in index and "Preferencias de los agentes" not in index  # the live index wins

    # Javi edits something of his own after the migration: rollback must keep it.
    (vault_path / "02_Areas/Salud.md").write_text("# Salud\n\nMío, editado después.\n", encoding="utf-8")
    _git(vault_path, "add", "-A")
    _git(vault_path, "commit", "-qm", "chore(vault): auto sync")

    back = mig.rollback(Path(out["manifest"]))
    assert back["status"] == "ok" and back["revertidos"], back
    db = Database(db_path)
    assert {p["pref_key"] for p in db.get_active_preferences()} == {"sin_correo", "protocolo"}
    assert (vault_path / "Memoria/Ciudad.md").is_file()
    assert (vault_path / "02_Areas/Preferencias_Agentes.md").is_file()
    assert not (vault_path / PISTAS_DIR).exists() or not any((vault_path / PISTAS_DIR).glob("*.md"))
    assert "Mío, editado después." in (vault_path / "02_Areas/Salud.md").read_text()


def test_routing_embeds_profiles_in_parallel_and_keeps_the_same_ranking() -> None:
    """Arranque en frío: ~12 embeddings por turno. En serie eran ≈16 s con red; en paralelo, lo que tarde uno."""
    import threading
    import time

    from src.core.embeddings import local_semantic_vector
    from src.core.transactive import MEMBERS, FixedRoutingPolicy, Member

    members = [Member(spec=spec) for spec in MEMBERS]
    calls: list[str] = []
    lock = threading.Lock()

    def slow_embed(text: str) -> list[float]:
        time.sleep(0.15)
        with lock:
            calls.append(text)
        return local_semantic_vector(text)

    started = time.monotonic()
    ranked = FixedRoutingPolicy(slow_embed).rutas("cuánto he gastado este mes en el súper", members)
    elapsed = time.monotonic() - started

    assert len(calls) == len(members) + 1  # la consulta + un perfil por miembro
    assert elapsed < 0.15 * (len(members) + 1) / 2, f"embeddings en serie: {elapsed:.2f}s"
    reference = FixedRoutingPolicy(local_semantic_vector).rutas("cuánto he gastado este mes en el súper", members)
    assert [m.id for m, _ in ranked] == [m.id for m, _ in reference]
