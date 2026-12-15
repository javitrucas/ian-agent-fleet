"""Migration to the transactive memory (MEMORY_MODE=transactiva), with backup and rollback.

    python -m src.core.memoria_migracion                  # plan only: shows what would change
    python -m src.core.memoria_migracion --apply          # backup + migrate
    python -m src.core.memoria_migracion --apply --mover-antiguas
    python -m src.core.memoria_migracion --rollback data/backups/memoria-<fecha>/manifest.json

What `--apply` does, in order:

1. Backup: a copy of the SQLite database (online backup API) and the vault's HEAD commit,
   written to ``<db dir>/backups/memoria-<fecha>/manifest.json``.
2. Every active rule gets its note in ``_ian/Reglas/`` and every active fact becomes a *pista*
   in ``_ian/Pistas/``; the old atomic notes in ``_ian/Memoria/`` are removed (git keeps them).
3. Rules that name retired agents (Aitor, Maia…) or that the fleet already contradicts are retired
   (their notes stay, marked ``estado: sustituida``).
4. With ``--mover-antiguas``: old memory notes that ended up in Javi's folders (the pre-``_ian``
   format, e.g. ``Memoria/Ciudad Residencia Origen.md``) are removed, because their pista now
   exists in ``_ian/Pistas/``. Without the flag they are only listed.
5. The «quién sabe qué» directory is written (``_ian/Miembros/`` + index).
6. Schedules whose text still names retired agents are renamed to Ian.

`--rollback` restores the database copy and reverts only the vault commits made by the memory
process after the backup (``memoria:``/``memory:``), never Javi's own commits.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.config import Settings
from src.core.database import Database
from src.core.memoria_notas import LEGACY_MEMORY_DIR
from src.core.memory import MEMORY_MODE_TRANSACTIVE, PreferenceMemoryStore
from src.core.transactive import TransactiveDirectory
from src.core.vault_provenance import autonomous_writer, is_agent_zone
from src.tools.obsidian import ObsidianVaultService, _parse_frontmatter

RETIRED_AGENT_RE = re.compile(r"\b(Aitor|Maia|Claudia|Jaime|Sofía|Sofia|Matías|Matias)\b")
# Rules the current fleet contradicts (checked by key and by text).
CONTRADICTED_RULES: dict[str, str] = {
    "sync_reminders_to_calendar": "Los recordatorios van solo al calendario Personal, nunca al compartido.",
}
# System notes that ended up in Javi's folders; they belong to the agentic memory.
SYSTEM_NOTES_TO_MOVE: tuple[str, ...] = ("02_Areas/Preferencias_Agentes.md", "02_Areas/Ian_System_Evolution.md")
SYSTEM_NOTES_DIR = "_ian/Sistema"
_OLD_ATOMIC_RE = re.compile(r"^- \*\*Clave:\*\* `", re.MULTILINE)


def _stale_rules(db: Database) -> list[dict[str, str]]:
    out = []
    for p in db.get_active_preferences():
        text = f"{p['pref_key']} {p['rule_text']}"
        if p["pref_key"] in CONTRADICTED_RULES:
            out.append({"clave": p["pref_key"], "motivo": CONTRADICTED_RULES[p["pref_key"]]})
        elif "Nuestro Calendario" in p["rule_text"] and "recordatorio" in p["rule_text"].lower():
            out.append({"clave": p["pref_key"], "motivo": CONTRADICTED_RULES["sync_reminders_to_calendar"]})
        elif RETIRED_AGENT_RE.search(text):
            out.append({"clave": p["pref_key"], "motivo": "Nombra a un agente retirado."})
    return out


def _old_memory_notes_outside_agent_zone(vault: ObsidianVaultService) -> list[str]:
    out = []
    for path in vault._iter_markdown_files():
        rel = path.relative_to(vault.vault_path).as_posix()
        if is_agent_zone(rel):
            continue
        raw = path.read_text(encoding="utf-8", errors="replace")
        meta, body = _parse_frontmatter(raw)
        tags = [str(t).lower() for t in (meta.get("tags") or [])]
        if _OLD_ATOMIC_RE.search(body) and "memoria" in tags:
            out.append(rel)
    return out


def _system_notes_to_move(vault: ObsidianVaultService) -> list[str]:
    return [rel for rel in SYSTEM_NOTES_TO_MOVE if (vault.vault_path / rel).is_file()]


def _stale_schedules(db: Database) -> list[dict[str, str]]:
    with db.transaction() as conn:
        exists = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='agent_schedules'").fetchone()
        rows = conn.execute("SELECT id, name, prompt FROM agent_schedules").fetchall() if exists else []
    return [
        {"id": r["id"], "name": r["name"]}
        for r in rows
        if RETIRED_AGENT_RE.search(f"{r['name']} {r['prompt']}")
    ]


def _build(settings: Settings) -> tuple[Database, ObsidianVaultService, PreferenceMemoryStore]:
    db = Database(settings.db_path)
    vault = ObsidianVaultService(
        vault_path=settings.vault_path,
        git_user_name=settings.git_user_name,
        git_user_email=settings.git_user_email,
        agent_git_name=settings.vault_agent_git_name,
        agent_git_email=settings.vault_agent_git_email,
        auto_link_min_similarity=settings.vault_autolink_min_similarity,
        db=db,
        embed_fn=None,
    )
    store = PreferenceMemoryStore(db=db, vault_service=vault, embed_fn=None, mode=MEMORY_MODE_TRANSACTIVE)
    return db, vault, store


def plan(settings: Settings) -> dict[str, Any]:
    db, vault, _store = _build(settings)
    legacy_dir = vault.vault_path / LEGACY_MEMORY_DIR
    return {
        "db": str(settings.db_path),
        "vault": str(settings.vault_path),
        "reglas_a_notas": [p["pref_key"] for p in db.get_active_preferences()],
        "hechos_a_pistas": [f["fact_key"] for f in db.list_semantic_memories(status="active", limit=5000)],
        "notas_antiguas_en_ian": sorted(p.name for p in legacy_dir.glob("*.md")) if legacy_dir.is_dir() else [],
        "reglas_a_retirar": _stale_rules(db),
        "notas_antiguas_en_tus_carpetas": _old_memory_notes_outside_agent_zone(vault),
        "tareas_con_agentes_retirados": _stale_schedules(db),
        "notas_del_sistema_a_ian": _system_notes_to_move(vault),
    }


def apply(settings: Settings, *, move_old: bool = False) -> dict[str, Any]:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup_dir = settings.db_path.parent / "backups" / f"memoria-{stamp}"
    backup_dir.mkdir(parents=True, exist_ok=True)
    db_copy = backup_dir / settings.db_path.name
    src = sqlite3.connect(str(settings.db_path))
    dst = sqlite3.connect(str(db_copy))
    with dst:
        src.backup(dst)
    src.close()
    dst.close()

    db, vault, store = _build(settings)
    vault._ensure_git_identity()
    head = vault._run_git("rev-parse", "HEAD", check=False).stdout.strip()
    manifest = {"created_at": stamp, "db_backup": str(db_copy), "db_path": str(settings.db_path), "vault": str(vault.vault_path), "vault_head": head}
    (backup_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    result: dict[str, Any] = {"manifest": str(backup_dir / "manifest.json")}
    result["notas"] = store.bootstrap_notes()
    retired = []
    for item in _stale_rules(db):
        res = store.supersede_preference(item["clave"])
        retired.append({**item, "status": res.get("status")})
    result["reglas_retiradas"] = retired

    old_notes = _old_memory_notes_outside_agent_zone(vault)
    if move_old and old_notes:
        with autonomous_writer("memory"):
            vault._git_backup_before_write("memoria: notas antiguas fuera de _ian")
            for rel in old_notes:
                (vault.vault_path / rel).unlink()
            vault._git_commit_if_dirty("memoria: quita notas de memoria antiguas de tus carpetas (ya son pistas)", author="memory")
        result["notas_antiguas_quitadas"] = old_notes
    else:
        result["notas_antiguas_en_tus_carpetas"] = old_notes

    system_notes = _system_notes_to_move(vault)
    if system_notes:
        with autonomous_writer("memory"):
            vault._git_backup_before_write("memoria: notas del sistema a _ian")
            target = vault.vault_path / SYSTEM_NOTES_DIR
            target.mkdir(parents=True, exist_ok=True)
            for rel in system_notes:
                dest = target / Path(rel).name
                if dest.exists():
                    # Old copy of a note the system still regenerates (the memory index): drop it, keep the live one.
                    (vault.vault_path / rel).unlink()
                else:
                    (vault.vault_path / rel).rename(dest)
            vault._git_commit_if_dirty("memoria: mueve notas del sistema de tus carpetas a _ian/Sistema", author="memory")
    result["notas_del_sistema_movidas"] = system_notes

    directory = TransactiveDirectory(db=db, vault_service=vault, memory_store=store, mode=MEMORY_MODE_TRANSACTIVE)
    store.directory = directory
    result["directorio"] = directory.rebuild_notes()

    renamed = []
    with db.transaction() as conn:
        for row in _stale_schedules(db):
            r = conn.execute("SELECT name, prompt FROM agent_schedules WHERE id = ?", (row["id"],)).fetchone()
            name = RETIRED_AGENT_RE.sub("Ian", str(r["name"]))
            prompt = RETIRED_AGENT_RE.sub("Ian", str(r["prompt"]))
            conn.execute("UPDATE agent_schedules SET name = ?, prompt = ? WHERE id = ?", (name, prompt, row["id"]))
            renamed.append(row["id"])
    result["tareas_renombradas"] = renamed
    return result


def rollback(manifest_path: Path) -> dict[str, Any]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    db_path = Path(manifest["db_path"])
    backup = Path(manifest["db_backup"])
    src = sqlite3.connect(str(backup))
    dst = sqlite3.connect(str(db_path))
    with dst:
        src.backup(dst)
    src.close()
    dst.close()

    vault = ObsidianVaultService(vault_path=Path(manifest["vault"]))
    log = vault._run_git("log", "--format=%H %s", f"{manifest['vault_head']}..HEAD", check=False).stdout.splitlines()
    ours = [line.split(" ", 1)[0] for line in log if re.match(r"^\S+ (memoria|memory):", line)]
    reverted = []
    for sha in ours:  # newest first
        proc = vault._run_git("revert", "--no-edit", sha, check=False)
        if proc.returncode != 0:
            vault._run_git("revert", "--abort", check=False)
            return {"status": "partial", "db": "restaurada", "revertidos": reverted, "fallo_en": sha, "error": proc.stderr[-400:]}
        reverted.append(sha)
    return {"status": "ok", "db": "restaurada", "revertidos": reverted}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Migración a la memoria transactiva de Ian.")
    parser.add_argument("--apply", action="store_true", help="Hace copia de seguridad y migra.")
    parser.add_argument("--mover-antiguas", action="store_true", help="Quita de tus carpetas las notas de memoria antiguas.")
    parser.add_argument("--rollback", type=Path, help="Ruta al manifest.json de la copia de seguridad.")
    parser.add_argument(
        "--limpiar-bloques", action="store_true",
        help="Quita de tus notas los bloques %%%% ian:… %%%% (relaciones y anotaciones pasan a _ian/).",
    )
    args = parser.parse_args(argv)
    if args.rollback:
        out = rollback(args.rollback)
    elif args.limpiar_bloques:
        _db, vault, _store = _build(Settings.from_env())
        vault._ensure_git_identity()
        out = vault.clean_managed_blocks()
    else:
        settings = Settings.from_env()
        out = apply(settings, move_old=args.mover_antiguas) if args.apply else plan(settings)
    json.dump(out, sys.stdout, ensure_ascii=False, indent=2, default=str)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
