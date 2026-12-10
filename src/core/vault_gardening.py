"""Autonomous Librarian Sleep Cycle & Weekly Vault Gardening (frontmatter, wikilinks & MOCs)."""

from __future__ import annotations

import logging
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from src.core.database import Database
from src.core.memory import PreferenceMemoryStore, is_noisy_memory
from src.tools.obsidian import ObsidianVaultService, _normalize_tags, _parse_frontmatter, _render_markdown

logger = logging.getLogger(__name__)

MOC_DEFINITIONS: tuple[tuple[str, str, tuple[str, ...], tuple[str, ...]], ...] = (
    (
        "MOCs/Finanzas.md",
        "Mapa de Contenidos · Finanzas",
        ("finanzas", "gasto", "gastos", "ahorro", "inversion", "inversión", "presupuesto", "impuestos"),
        ("Finanzas",),
    ),
    (
        "MOCs/Deporte.md",
        "Mapa de Contenidos · Deporte y Salud",
        ("deporte", "entreno", "hyrox", "running", "garmin", "strava", "gimnasio", "salud", "sueño", "nutricion"),
        ("Gimnasio", "Salud"),
    ),
    (
        "MOCs/Proyectos.md",
        "Mapa de Contenidos · Proyectos Activos",
        ("proyecto", "arquitectura", "software", "homelab", "viaje", "roadmap"),
        ("01_Proyectos", "Ideas"),
    ),
    (
        "MOCs/Personal.md",
        "Mapa de Contenidos · Área Personal y Aprendizaje",
        ("personal", "preferencias", "diario", "lectura", "libro", "receta", "hogar", "aprendizaje", "memoria"),
        ("02_Areas", "03_Diario", "Lecturas", "Recetas", "Memoria"),
    ),
)

_FOLDER_AREA_MAP: dict[str, str] = {
    "01_Proyectos": "Proyectos",
    "02_Areas": "Areas",
    "03_Diario": "Diario",
    "Gimnasio": "Deporte",
    "Lecturas": "Aprendizaje",
    "Recetas": "Hogar",
    "Ideas": "Ideas",
    "Memoria": "Personal",
    "Recordatorios": "Personal",
    "00_Inbox": "Inbox",
}


def _infer_area(rel_path: str, meta: dict[str, Any]) -> str:
    existing = str(meta.get("area") or "").strip()
    if existing:
        return existing
    top = rel_path.split("/", 1)[0]
    if "finanz" in rel_path.lower():
        return "Finanzas"
    if "salud" in rel_path.lower():
        return "Salud"
    return _FOLDER_AREA_MAP.get(top, "Personal")


class VaultGardenerService:
    """Runs nightly memory/daily consolidation ('Sleep Cycle') and weekly Obsidian vault gardening."""

    def __init__(
        self,
        *,
        db: Database,
        vault_service: ObsidianVaultService,
        memory_store: PreferenceMemoryStore,
        calendar_service: Any | None = None,
        finance_service: Any | None = None,
        garmin_service: Any | None = None,
        strava_service: Any | None = None,
        timezone_name: str = "Europe/Madrid",
    ) -> None:
        self.db = db
        self.vault_service = vault_service
        self.memory_store = memory_store
        self.calendar_service = calendar_service
        self.finance_service = finance_service
        self.garmin_service = garmin_service
        self.strava_service = strava_service
        self.timezone_name = timezone_name

    def _local_now(self) -> datetime:
        try:
            return datetime.now(ZoneInfo(self.timezone_name or "Europe/Madrid"))
        except Exception:
            return datetime.now()

    def _recent_day_messages(self, day_iso: str, limit: int = 24) -> list[dict[str, Any]]:
        with self.db._lock:
            rows = self.db._conn.execute(
                """
                SELECT session_id, role, content, created_at
                FROM messages
                WHERE substr(created_at, 1, 10) = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (day_iso, limit),
            ).fetchall()
            if not rows:
                rows = self.db._conn.execute(
                    """
                    SELECT session_id, role, content, created_at
                    FROM messages
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (min(12, limit),),
                ).fetchall()
        return [dict(r) for r in reversed(rows)]

    def _consolidate_memories(self, day_messages: list[dict[str, Any]], day_iso: str) -> dict[str, Any]:
        """Consolidate durable preferences/facts via existing `PreferenceMemoryStore` without changing SQLite schema."""
        consolidated_facts = 0
        consolidated_prefs = 0
        fact_cue_re = re.compile(
            r"\b(mi objetivo|vivo en|entreno|suelo|prefiero|siempre que|a partir de ahora|recuerda que)\b",
            re.IGNORECASE,
        )
        pref_cue_re = re.compile(r"\b(prefiero|a partir de ahora|siempre que|formato|por defecto)\b", re.IGNORECASE)

        for msg in day_messages:
            if msg.get("role") != "user":
                continue
            text = re.sub(r"\s+", " ", str(msg.get("content") or "")).strip()
            if not text or len(text) > 220 or is_noisy_memory(text) is not None:
                continue
            if pref_cue_re.search(text) and consolidated_prefs < 3:
                key = f"sleep_{day_iso}_{consolidated_prefs + 1}"
                res = self.memory_store.save_preference(
                    scope="global",
                    pref_key=key,
                    rule_text=text,
                    reason=f"Consolidado en Sleep Cycle {day_iso}",
                )
                if res.get("status") == "saved":
                    consolidated_prefs += 1
            elif fact_cue_re.search(text) and consolidated_facts < 3:
                key = f"fact_{day_iso}_{consolidated_facts + 1}"
                res = self.memory_store.save_fact_memory(
                    category="contexto",
                    fact_key=key,
                    content=text,
                    source_context=f"Sleep Cycle {day_iso}",
                )
                if res.get("status") in {"saved", "updated"}:
                    consolidated_facts += 1
        return {"preferences_saved": consolidated_prefs, "facts_saved": consolidated_facts}

    def run_sleep_cycle(self, *, target_date: str | None = None, force: bool = False) -> dict[str, Any]:
        """Run nightly Sleep Cycle: collect daily signals, consolidate memory, enrich Daily & project notes."""
        now_local = self._local_now()
        day_iso = (target_date or "").strip() or now_local.date().isoformat()
        event_key = f"sleep_cycle:{day_iso}"

        if not force and self.db.is_external_event_processed(event_key):
            return {"status": "already_completed", "date": day_iso}

        day_msgs = self._recent_day_messages(day_iso)
        memory_res = self._consolidate_memories(day_msgs, day_iso)

        # Gather structured day slices
        events_list: list[dict[str, Any]] = []
        if self.calendar_service is not None:
            try:
                d_start = f"{day_iso}T00:00:00"
                d_end = f"{day_iso}T23:59:59"
                cal = self.calendar_service.list_events(start_iso=d_start, end_iso=d_end, max_results=10)
                events_list = list(cal.get("events") or [])
            except Exception as exc:
                logger.debug("Sleep cycle calendar slice skipped: %s", exc)

        fin_summary: dict[str, Any] = {}
        if self.finance_service is not None:
            try:
                fin_summary = self.finance_service.get_dashboard_analytics(day_iso[:7]) or {}
            except Exception as exc:
                logger.debug("Sleep cycle finance slice skipped: %s", exc)

        garmin_stats: dict[str, Any] = {}
        if self.garmin_service is not None:
            try:
                g = self.garmin_service.get_garmin_health_stats(target_date=day_iso)
                if g.get("status") == "ok":
                    garmin_stats = g.get("stats") or g.get("health") or {}
            except Exception as exc:
                logger.debug("Sleep cycle Garmin slice skipped: %s", exc)

        # Identify active projects mentioned today for [[wikilinks]]
        project_links: list[str] = []
        all_msg_text = " ".join(str(m.get("content") or "") for m in day_msgs).lower()
        for p_file in self.vault_service._iter_markdown_files(["01_Proyectos"]):
            stem = p_file.stem
            if stem.lower() in all_msg_text or any(tok in all_msg_text for tok in stem.lower().split("-")):
                project_links.append(stem)

        # Build human editorial entry with callout + summary table
        user_turns = [str(m.get("content") or "").strip() for m in day_msgs if m.get("role") == "user"]
        total_spent = fin_summary.get("total_spent_eur", fin_summary.get("total_spent", "N/D"))
        steps = garmin_stats.get("steps", "N/D")
        sleep_h = garmin_stats.get("sleep_hours", "N/D")
        bb = garmin_stats.get("body_battery_most_recent") or garmin_stats.get("body_battery_highest") or "N/D"

        summary_line = (
            f"Cierre del {day_iso}: {len(user_turns)} intervenciones en chat, "
            f"{len(events_list)} evento(s) en agenda y {memory_res['facts_saved'] + memory_res['preferences_saved']} "
            "elemento(s) consolidados en memoria."
        )
        lines = [
            f"> [!summary]\n> {summary_line}",
            "",
            "| Dimensión | Resumen del día |",
            "| :--- | :--- |",
            f"| Agenda | {len(events_list)} evento(s) registrado(s) |",
            f"| Salud / Garmin | Pasos: {steps} · Sueño: {sleep_h}h · Body Battery: {bb} |",
            f"| Finanzas ({day_iso[:7]}) | Gasto acumulado del mes: {total_spent} € |" if total_spent != "N/D" else "| Finanzas | Sin movimientos nuevos |",
            f"| Memoria | {memory_res['preferences_saved']} preferencias · {memory_res['facts_saved']} hechos |",
        ]
        if user_turns:
            lines.append("")
            lines.append("### Hilos clave del día")
            for snippet in user_turns[-4:]:
                clean_snip = re.sub(r"\s+", " ", snippet)[:160]
                lines.append(f"- {clean_snip}")
        if project_links:
            lines.append("")
            lines.append("### Proyectos tocados")
            for stem in project_links[:5]:
                lines.append(f"- [[{stem}]]")

        daily_res = self.vault_service.append_daily_note(
            entry="\n".join(lines),
            section_title="Sleep Cycle Nocturno",
            tags=["sleep-cycle", "diario"],
            note_date=day_iso,
        )
        daily_path = str(daily_res.get("path") or f"03_Diario/{day_iso}.md")

        # Link daily note back onto touched active project notes (non-destructive)
        for p_file in self.vault_service._iter_markdown_files(["01_Proyectos"]):
            if p_file.stem in project_links[:3]:
                p_rel = p_file.relative_to(self.vault_service.vault_path).as_posix()
                self.vault_service.link_notes(
                    source_path=p_rel,
                    target_path=daily_path,
                    reason=f"Actividad registrada en Sleep Cycle ({day_iso})",
                    bidirectional=False,
                )

        self.db.mark_external_event_processed(
            event_key=event_key,
            source="sleep_cycle",
            summary=summary_line[:140],
            metadata={"daily_path": daily_path, **memory_res},
        )
        self.db.create_notification(
            title=f"🌙 Sleep Cycle completado ({day_iso})",
            body=summary_line,
            kind="sleep_cycle",
            source_agent="librarian",
            event_uid=f"auto:{event_key}",
            link_path=daily_path,
        )
        return {
            "status": "ok",
            "date": day_iso,
            "daily_path": daily_path,
            "projects_linked": project_links[:5],
            **memory_res,
        }

    def run_vault_gardening(self, *, force: bool = False, max_links_per_run: int = 12) -> dict[str, Any]:
        """Normalize missing frontmatter, connect semantic orphan notes, and refresh MOCs."""
        now_local = self._local_now()
        iso_year, iso_week, _ = now_local.isocalendar()
        week_key = f"vault_gardening:{iso_year}-W{iso_week:02d}"

        if not force and self.db.is_external_event_processed(week_key):
            return {"status": "already_completed", "week": f"{iso_year}-W{iso_week:02d}"}

        today = now_local.date().isoformat()
        normalized_count = 0

        # 1) Normalize frontmatter across notes (preserving full body verbatim)
        for md_file in self.vault_service._iter_markdown_files():
            rel = md_file.relative_to(self.vault_service.vault_path).as_posix()
            if rel.startswith("MOCs/") or rel.startswith("_templates/"):
                continue
            raw = md_file.read_text(encoding="utf-8", errors="replace")
            meta, body = _parse_frontmatter(raw)
            changed = False

            if not meta.get("title"):
                meta["title"] = md_file.stem.replace("_", " ").replace("-", " ").strip() or md_file.stem
                changed = True
            if not meta.get("created"):
                meta["created"] = str(meta.get("updated") or today)
                changed = True
            if not meta.get("updated"):
                meta["updated"] = today
                changed = True
            if not meta.get("area"):
                meta["area"] = _infer_area(rel, meta)
                changed = True
            if not meta.get("status"):
                meta["status"] = "activo"
                changed = True
            clean_tags = _normalize_tags(meta.get("tags") or [])
            if meta.get("tags") != clean_tags:
                meta["tags"] = clean_tags
                changed = True
            if "summary" not in meta:
                meta["summary"] = ""
                changed = True

            if changed:
                md_file.write_text(_render_markdown(meta, body), encoding="utf-8")
                normalized_count += 1

        # 2) Detect orphan notes (degree == 0) and connect them semantically via embeddings
        overview = self.vault_service.vault_overview()
        orphans = [o for o in overview.get("orphan_notes", []) if not str(o.get("path", "")).startswith("MOCs/")]
        links_created = 0
        linked_pairs: list[str] = []
        for orph in orphans:
            if links_created >= max_links_per_run:
                break
            src_rel = str(orph["path"])
            if int(orph.get("degree", 0)) > 0:
                continue
            cand_res = self.vault_service.find_semantic_candidates(note_path=src_rel, top_k=3)
            candidates = [
                c
                for c in (cand_res.get("candidates") or [])
                if not str(c.get("path", "")).startswith("MOCs/") and float(c.get("similarity", 0.0)) >= 0.22
            ]
            if not candidates:
                continue
            best = candidates[0]
            link_res = self.vault_service.link_notes(
                source_path=src_rel,
                target_path=str(best["path"]),
                reason=f"Conexión semántica automática (similitud {best['similarity']})",
                bidirectional=True,
            )
            if link_res.get("status") == "linked" and (link_res.get("source_updated") or link_res.get("target_updated")):
                links_created += 1
                linked_pairs.append(f"{src_rel} <-> {best['path']}")

        # 3) Maintain Maps of Content (`MOCs/Finanzas.md`, `MOCs/Deporte.md`, `MOCs/Proyectos.md`, `MOCs/Personal.md`)
        mocs_updated = self._rebuild_mocs(today)

        self.vault_service._git_commit_if_dirty(f"librarian: vault gardening ({iso_year}-W{iso_week:02d})")
        summary_msg = (
            f"Jardinería semanal: {normalized_count} nota(s) normalizada(s), "
            f"{links_created} enlace(s) nuevo(s) y {len(mocs_updated)} MOC(s) actualizados."
        )
        self.db.mark_external_event_processed(
            event_key=week_key,
            source="vault_gardening",
            summary=summary_msg[:140],
            metadata={"normalized": normalized_count, "links_created": links_created, "mocs": mocs_updated},
        )
        self.db.create_notification(
            title="🌿 Jardinería de Obsidian completada",
            body=summary_msg,
            kind="vault_gardening",
            source_agent="librarian",
            event_uid=f"auto:{week_key}" if not force else "",
            link_path=mocs_updated[0] if mocs_updated else "",
        )
        return {
            "status": "ok",
            "week": f"{iso_year}-W{iso_week:02d}",
            "normalized_count": normalized_count,
            "links_created": links_created,
            "linked_pairs": linked_pairs,
            "mocs_updated": mocs_updated,
        }

    def _rebuild_mocs(self, today: str) -> list[str]:
        all_notes: list[dict[str, Any]] = []
        for md_file in self.vault_service._iter_markdown_files():
            rel = md_file.relative_to(self.vault_service.vault_path).as_posix()
            if rel.startswith("MOCs/") or rel.startswith("_templates/"):
                continue
            raw = md_file.read_text(encoding="utf-8", errors="replace")
            meta, body = _parse_frontmatter(raw)
            all_notes.append(
                {
                    "path": rel,
                    "stem": md_file.stem,
                    "folder": rel.split("/", 1)[0],
                    "title": str(meta.get("title") or md_file.stem),
                    "tags": _normalize_tags(meta.get("tags") or []),
                    "updated": str(meta.get("updated") or today),
                    "summary": str(meta.get("summary") or "").strip(),
                    "text_lower": f"{rel} {meta} {body[:400]}".lower(),
                }
            )

        updated_paths: list[str] = []
        moc_dir = self.vault_service.vault_path / "MOCs"
        moc_dir.mkdir(parents=True, exist_ok=True)

        for rel_moc, title, keywords, folder_hints in MOC_DEFINITIONS:
            matched: list[dict[str, Any]] = []
            for note in all_notes:
                if note["folder"] in folder_hints or any(kw in note["text_lower"] for kw in keywords):
                    matched.append(note)
            matched.sort(key=lambda n: n["updated"], reverse=True)

            meta = {
                "title": title,
                "created": today,
                "updated": today,
                "tags": ["moc", "indice"],
                "area": title.split("·")[-1].strip(),
                "status": "activo",
                "summary": f"Índice vivo con {len(matched)} notas conectadas.",
            }
            lines = [
                f"> [!summary]\n> Mapa de Contenidos vivo con **{len(matched)} notas** organizadas automáticamente.",
                "",
                "| Nota | Carpeta | Tags | Actualizada |",
                "| :--- | :--- | :--- | :--- |",
            ]
            if matched:
                for n in matched[:30]:
                    tags_txt = ", ".join(f"`#{t}`" for t in n["tags"][:3]) or "—"
                    lines.append(f"| [[{n['stem']}]] | {n['folder']} | {tags_txt} | {n['updated']} |")
                lines.extend(["", "## Mapa visual", "", "```mermaid", "flowchart LR"])
                root_id = re.sub(r"[^a-zA-Z0-9]", "", Path(rel_moc).stem) or "MOC"
                lines.append(f'  {root_id}["{title}"]')
                for idx, n in enumerate(matched[:8], start=1):
                    safe_lbl = str(n["title"]).replace('"', "'")[:32]
                    lines.append(f'  {root_id} --> N{idx}["{safe_lbl}"]')
                lines.append("```")
            else:
                lines.append("| *Sin notas aún* | — | — | — |")

            target = self.vault_service._resolve_safe_path(rel_moc)
            target.write_text(_render_markdown(meta, "\n".join(lines)), encoding="utf-8")
            updated_paths.append(rel_moc)

        return updated_paths
