#!/usr/bin/env python3
"""One-off migration: separate personal vs agent content in an existing Obsidian vault.

Dry-run by default (writes nothing, prints a Markdown report). With ``--apply`` it:

1. Tags the current state (``pre-migracion-procedencia``) so everything can be undone with
   ``git reset --hard pre-migracion-procedencia``.
2. Moves autonomous content into the agent zone ``_ian/``: MOCs, ``Memoria/``,
   ``02_Areas/Preferencias_Agentes.md`` and Garmin monthly logs.
3. Moves "Sleep Cycle Nocturno" sections out of the user's diary into
   ``_ian/Diario/<día>.md`` (diaries left empty are removed).
4. Converts automatic links (``Conexión semántica automática (similitud …)``) into reviewable
   agent relations (``note_links`` + managed ``[!ian]`` block); sleep-cycle backlinks into
   project notes are dropped as noise.
5. Adds ``origen``/``autor`` to every note that lacks them, inferring the origin from git
   (who created the file), and fixes ``created: '{{date}}'`` with the real creation date.

Usage (on the VPS, with the bot stopped so nothing writes meanwhile):

    python scripts/migrate_vault_provenance.py --vault /opt/ian-agent-fleet/vault_demo \
        --db /opt/ian-agent-fleet/data/agent_fleet.db --report /tmp/migracion.md
    # review /tmp/migracion.md, then:
    python scripts/migrate_vault_provenance.py --vault ... --db ... --apply
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.core.vault_provenance import (  # noqa: E402
    AGENT_ZONE,
    ORIGIN_AGENT,
    ORIGIN_PERSONAL,
    ORIGIN_REQUESTED,
    autonomous_writer,
    strip_managed_blocks,
)
from src.tools.obsidian import ObsidianVaultService, _parse_frontmatter, _render_markdown  # noqa: E402

BACKUP_TAG = "pre-migracion-procedencia"
AUTO_LINK_RE = re.compile(
    r"^- \[\[([^\]|#]+)(?:[|#][^\]]*)?\]\] — Conexión semántica automática \(similitud ([0-9.]+)\)\s*$"
)
SLEEP_LINK_RE = re.compile(r"^- \[\[[^\]]+\]\] — Actividad registrada en Sleep Cycle .*$")
SLEEP_SECTION_RE = re.compile(r"^## (?:\d{4}-\d{2}-\d{2} — )?Sleep Cycle Nocturno\s*$")
AGENT_CREATE_PREFIXES = ("librarian:", "engineer:", "memory:", "librarian ", "ian:")


@dataclass
class Plan:
    moves: list[tuple[str, str, str]] = field(default_factory=list)  # (src, dst, why)
    sleep_sections: dict[str, list[str]] = field(default_factory=dict)  # diary rel -> section texts
    auto_links: list[tuple[str, str, float]] = field(default_factory=list)  # (note, target stem, score)
    dropped_links: list[tuple[str, str]] = field(default_factory=list)
    origins: dict[str, tuple[str, str]] = field(default_factory=dict)  # rel -> (origin, why)
    date_fixes: dict[str, str] = field(default_factory=dict)


def _git(vault: Path, *args: str) -> str:
    res = subprocess.run(["git", *args], cwd=vault, capture_output=True, text=True, encoding="utf-8")
    return res.stdout


def _creation_commit(vault: Path, rel: str) -> tuple[str, str, str]:
    """(author name, subject, ISO date) of the commit that added the file, following renames."""
    out = _git(vault, "log", "--follow", "--diff-filter=A", "--format=%an%x1f%s%x1f%as", "--", rel).strip()
    if not out:
        return "", "", ""
    author, subject, when = (out.splitlines()[-1].split("\x1f") + ["", "", ""])[:3]
    return author, subject, when


def _infer_origin(vault: Path, rel: str, meta: dict, agent_identity: str) -> tuple[str, str]:
    raw = str(meta.get("origen") or "").strip().lower()
    if raw in {ORIGIN_PERSONAL, ORIGIN_REQUESTED, ORIGIN_AGENT}:
        return raw, "ya tenía origen"
    author, subject, _ = _creation_commit(vault, rel)
    if not author:
        return ORIGIN_PERSONAL, "sin historial git (sin confirmar): se asume tuya"
    if author != agent_identity:
        return ORIGIN_PERSONAL, f"creada por {author}"
    if subject.startswith(AGENT_CREATE_PREFIXES):
        return ORIGIN_REQUESTED, f"creada por un agente ({subject[:50]})"
    return ORIGIN_PERSONAL, f"commit ambiguo ({subject[:40]}): se asume tuya"


def _target_for(rel: str, meta: dict, body: str) -> tuple[str, str] | None:
    parts = rel.split("/")
    if parts[0] == AGENT_ZONE:
        return None
    if parts[0] == "MOCs":
        return f"{AGENT_ZONE}/{rel}", "índice automático (MOC)"
    if parts[0] == "Memoria":
        return f"{AGENT_ZONE}/{rel}", "memoria aprendida por Maia"
    if rel == "02_Areas/Preferencias_Agentes.md":
        return f"{AGENT_ZONE}/Sistema/Preferencias_Agentes.md", "documento generado por Maia"
    if parts[0] == "Gimnasio" and re.match(r"Entrenos_\d{4}-\d{2}\.md$", parts[-1]):
        human = strip_managed_blocks(body)
        sections = [s for s in re.split(r"^## ", human, flags=re.MULTILINE)[1:] if s.strip()]
        if sections and all("ID Garmin" in s for s in sections):
            return f"{AGENT_ZONE}/{rel}", "registro automático de Garmin"
    return None


def build_plan(vault: Path, agent_identity: str) -> Plan:
    plan = Plan()
    for path in sorted(vault.rglob("*.md")):
        rel = path.relative_to(vault).as_posix()
        if any(p.startswith(".") for p in path.relative_to(vault).parts) or rel.startswith("_templates/"):
            continue
        meta, body = _parse_frontmatter(path.read_text(encoding="utf-8", errors="replace"))

        move = _target_for(rel, meta, body)
        if move:
            plan.moves.append((rel, move[0], move[1]))
            plan.origins[move[0]] = (ORIGIN_AGENT, move[1])
        elif not rel.startswith(f"{AGENT_ZONE}/"):
            plan.origins[rel] = _infer_origin(vault, rel, meta, agent_identity)

        if "{{" in str(meta.get("created") or ""):
            _, _, when = _creation_commit(vault, rel)
            plan.date_fixes[move[0] if move else rel] = when or str(meta.get("updated") or "")

        if rel.startswith("03_Diario/"):
            lines = body.splitlines()
            sections: list[str] = []
            i = 0
            while i < len(lines):
                if SLEEP_SECTION_RE.match(lines[i]):
                    j = i + 1
                    while j < len(lines) and not re.match(r"^#{1,2} ", lines[j]):
                        j += 1
                    sections.append("\n".join(lines[i + 1 : j]).strip())
                    i = j
                else:
                    i += 1
            if sections:
                plan.sleep_sections[rel] = sections

        for line in body.splitlines():
            m = AUTO_LINK_RE.match(line.strip())
            if m:
                plan.auto_links.append((move[0] if move else rel, m.group(1).strip(), float(m.group(2))))
            elif SLEEP_LINK_RE.match(line.strip()):
                plan.dropped_links.append((rel, line.strip()))
    return plan


def render_report(plan: Plan) -> str:
    by_origin: dict[str, list[str]] = {}
    for rel, (origin, _) in plan.origins.items():
        by_origin.setdefault(origin, []).append(rel)
    out = ["# Migración de procedencia del vault", ""]
    out.append(
        f"- Notas: **{len(by_origin.get(ORIGIN_PERSONAL, []))} tuyas**, "
        f"**{len(by_origin.get(ORIGIN_REQUESTED, []))} pedidas a agentes**, "
        f"**{len(by_origin.get(ORIGIN_AGENT, []))} automáticas**"
    )
    out.append(f"- Se mueven a `{AGENT_ZONE}/`: {len(plan.moves)} · secciones de Sleep Cycle a extraer: "
               f"{sum(len(v) for v in plan.sleep_sections.values())} · enlaces automáticos a revisar: {len(plan.auto_links)} · "
               f"enlaces de ruido a quitar: {len(plan.dropped_links)} · fechas `{{{{date}}}}` a corregir: {len(plan.date_fixes)}")
    out += ["", "## Movimientos a la zona de Ian", "", "| Origen | Destino | Motivo |", "| :--- | :--- | :--- |"]
    out += [f"| {a} | {b} | {why} |" for a, b, why in plan.moves] or ["| — | — | — |"]
    out += ["", "## Resúmenes nocturnos sacados de tu diario", ""]
    out += [f"- {rel}: {len(secs)} sección(es) → `{AGENT_ZONE}/Diario/{Path(rel).stem}.md`" for rel, secs in plan.sleep_sections.items()] or ["- Ninguno"]
    out += ["", "## Enlaces automáticos → relaciones revisables", ""]
    out += [f"- {rel} ↔ [[{stem}]] (similitud {score:.2f})" for rel, stem, score in plan.auto_links] or ["- Ninguno"]
    out += ["", "## Enlaces de ruido que se eliminan", ""]
    out += [f"- {rel}: `{line}`" for rel, line in plan.dropped_links] or ["- Ninguno"]
    out += ["", "## Procedencia asignada", "", "| Nota | Origen | Por qué |", "| :--- | :--- | :--- |"]
    out += [f"| {rel} | {origin} | {why} |" for rel, (origin, why) in sorted(plan.origins.items())]
    return "\n".join(out) + "\n"


def apply_plan(vault_path: Path, plan: Plan, db_path: Path | None, agent_identity: str) -> None:
    from src.core.database import Database

    db = Database(db_path) if db_path else None
    svc = ObsidianVaultService(vault_path=vault_path, db=db, git_user_name=agent_identity)
    svc._git_backup_before_write("migración de procedencia")
    subprocess.run(["git", "tag", "-f", BACKUP_TAG], cwd=vault_path, check=True, capture_output=True)

    with autonomous_writer("librarian"):
        # 1) Sleep Cycle sections out of the personal diary.
        for rel, sections in plan.sleep_sections.items():
            path = vault_path / rel
            meta, body = _parse_frontmatter(path.read_text(encoding="utf-8"))
            day = path.stem
            kept, skip = [], False
            for line in body.splitlines():
                if SLEEP_SECTION_RE.match(line):
                    skip = True
                    continue
                if skip and re.match(r"^#{1,2} ", line):
                    skip = False
                if not skip:
                    kept.append(line)
            new_body = "\n".join(kept).strip() + "\n"
            dest = vault_path / AGENT_ZONE / "Diario" / f"{day}.md"
            dest.parent.mkdir(parents=True, exist_ok=True)
            agent_meta = {"title": f"Resumen de Ian · {day}", "created": day, "updated": day,
                          "tags": ["sleep-cycle", "resumen-diario"], "origen": ORIGIN_AGENT,
                          "autor": "librarian", "summary": f"Resumen nocturno del {day} (migrado desde tu diario)."}
            dest.write_text(_render_markdown(agent_meta, "\n\n".join(sections)), encoding="utf-8")
            leftover = re.sub(r"^#\s+\S.*$", "", strip_managed_blocks(new_body), flags=re.MULTILINE).strip()
            leftover = re.sub(r"## Notas relacionadas\s*", "", leftover).strip()
            if not leftover and str(meta.get("summary", "")).startswith("Bitácora diaria"):
                path.unlink()  # the diary only existed because the sleep cycle created it
            else:
                path.write_text(_render_markdown(meta, new_body), encoding="utf-8")

        # 2) Moves into `_ian/`.
        for src, dst, _ in plan.moves:
            s, d = vault_path / src, vault_path / dst
            if not s.exists():
                continue
            d.parent.mkdir(parents=True, exist_ok=True)
            if d.exists():
                d.write_text(d.read_text(encoding="utf-8") + "\n" + s.read_text(encoding="utf-8"), encoding="utf-8")
                s.unlink()
            else:
                s.rename(d)
        for folder in ("MOCs", "Memoria"):
            f = vault_path / folder
            if f.is_dir() and not any(p for p in f.rglob("*") if p.name != ".gitkeep"):
                for p in f.rglob(".gitkeep"):
                    p.unlink()
                f.rmdir()

        # 3) Strip automatic/noise link lines from bodies.
        for path in vault_path.rglob("*.md"):
            if ".git" in path.parts:
                continue
            raw = path.read_text(encoding="utf-8", errors="replace")
            meta, body = _parse_frontmatter(raw)
            lines = [ln for ln in body.splitlines() if not (AUTO_LINK_RE.match(ln.strip()) or SLEEP_LINK_RE.match(ln.strip()))]
            new_body = "\n".join(lines)
            new_body = re.sub(r"\n## Notas relacionadas\s*(?=\n## |\n%% ian:|\Z)", "\n", new_body).rstrip() + "\n"
            if new_body != body:
                path.write_text(_render_markdown(meta, new_body) if meta else new_body, encoding="utf-8")

        # 4) Provenance + date fixes.
        for rel, (origin, _) in plan.origins.items():
            path = vault_path / rel
            if not path.exists():
                continue
            meta, body = _parse_frontmatter(path.read_text(encoding="utf-8", errors="replace"))
            meta.setdefault("origen", origin)
            meta.setdefault("autor", "yo" if origin == ORIGIN_PERSONAL else "ian")
            if rel in plan.date_fixes and plan.date_fixes[rel]:
                meta["created"] = plan.date_fixes[rel]
            path.write_text(_render_markdown(meta, body), encoding="utf-8")

        # 5) Old automatic links -> reviewable agent relations.
        if db is not None:
            stems = {p.stem.lower(): p.relative_to(vault_path).as_posix() for p in vault_path.rglob("*.md") if ".git" not in p.parts}
            for rel, stem, score in plan.auto_links:
                other = stems.get(stem.lower())
                if other and (vault_path / rel).exists() and other != rel:
                    db.upsert_note_link(rel, other, status="active", score=score, kind="agente", created_by="migracion",
                                        reason=svc._explain_relation(rel, other))
            for rel in {r for r, _, _ in plan.auto_links} | {stems.get(s.lower(), "") for _, s, _ in plan.auto_links}:
                if rel and (vault_path / rel).exists():
                    svc._render_agent_links(rel)

        svc._git_commit_if_dirty("migración: separar contenido personal y automático (_ian/)", origin=ORIGIN_AGENT)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--vault", required=True, type=Path)
    ap.add_argument("--db", type=Path, help="SQLite de la app (necesaria con --apply para las relaciones revisables)")
    ap.add_argument("--agent-identity", default="Agente Obsidian", help="Nombre git con el que commiteaban los agentes")
    ap.add_argument("--report", type=Path, help="Guardar el informe Markdown aquí")
    ap.add_argument("--apply", action="store_true", help="Aplicar (por defecto solo informe)")
    args = ap.parse_args()

    vault = args.vault.resolve()
    if not (vault / ".git").exists():
        print(f"{vault} no es un repo git; abortando por seguridad.", file=sys.stderr)
        return 2
    plan = build_plan(vault, args.agent_identity)
    report = render_report(plan)
    if args.report:
        args.report.write_text(report, encoding="utf-8")
        print(f"Informe guardado en {args.report}")
    else:
        print(report)
    if args.apply:
        if plan.auto_links and not args.db:
            print("Hay enlaces automáticos que convertir: indica --db para no perderlos.", file=sys.stderr)
            return 2
        apply_plan(vault, plan, args.db, args.agent_identity)
        print(f"Migración aplicada. Para deshacer: git -C {vault} reset --hard {BACKUP_TAG}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
