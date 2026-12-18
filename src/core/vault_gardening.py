"""Autonomous Librarian Sleep Cycle & Weekly Vault Gardening (frontmatter, wikilinks & MOCs)."""

from __future__ import annotations

import logging
import re
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from src.core.database import Database
from src.core.memory import PreferenceMemoryStore, is_noisy_memory
from src.core.vault_provenance import (
    AGENT_ZONE,
    ORIGIN_AGENT,
    autonomous_writer,
    is_agent_zone,
    note_origin,
    stamp_new_note,
)
from src.tools.obsidian import ObsidianVaultService, _normalize_tags, _parse_frontmatter, _render_markdown, _title_key

logger = logging.getLogger(__name__)

MOC_DEFINITIONS: tuple[tuple[str, str, tuple[str, ...], tuple[str, ...]], ...] = (
    (
        f"{AGENT_ZONE}/MOCs/Finanzas.md",
        "Mapa de Contenidos · Finanzas",
        ("finanzas", "gasto", "gastos", "ahorro", "inversion", "inversión", "presupuesto", "impuestos"),
        ("Finanzas",),
    ),
    (
        f"{AGENT_ZONE}/MOCs/Deporte.md",
        "Mapa de Contenidos · Deporte y Salud",
        ("deporte", "entreno", "hyrox", "running", "garmin", "strava", "gimnasio", "salud", "sueño", "nutricion"),
        ("Gimnasio", "Salud"),
    ),
    (
        f"{AGENT_ZONE}/MOCs/Proyectos.md",
        "Mapa de Contenidos · Proyectos Activos",
        ("proyecto", "arquitectura", "software", "homelab", "viaje", "roadmap"),
        ("01_Proyectos", "Ideas"),
    ),
    (
        f"{AGENT_ZONE}/MOCs/Personal.md",
        "Mapa de Contenidos · Área Personal y Aprendizaje",
        ("personal", "preferencias", "diario", "lectura", "libro", "receta", "hogar", "aprendizaje", "memoria"),
        ("02_Areas", "03_Diario", "Lecturas", "Recetas"),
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

    # Optional src.core.attention.AttentionPolicy (None = notify the inbox directly, as before).
    attention: Any | None = None

    def set_attention(self, policy: Any | None) -> None:
        self.attention = policy

    def _notify(self, *, topic: str, title: str, body: str, kind: str, event_uid: str, link_path: str) -> None:
        """Diary / gardening summaries are P4: inbox only, never a push."""
        if self.attention is not None:
            self.attention.notify(
                topic=topic, urgency=4, title=title, body=body, kind=kind, source_agent="librarian",
                event_uid=event_uid, link_path=link_path, telegram=False,
            )
        else:
            self.db.create_notification(
                title=title, body=body, kind=kind, source_agent="librarian", event_uid=event_uid, link_path=link_path
            )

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
        # «Quién sabe qué» (MEMORY_MODE=transactiva); set by the factory.
        self.directory: Any | None = None

    def _local_now(self) -> datetime:
        try:
            return datetime.now(ZoneInfo(self.timezone_name or "Europe/Madrid"))
        except Exception:
            return datetime.now()

    def _local_day_utc_bounds(self, day_iso: str) -> tuple[str, str]:
        """UTC ISO bounds [start, end) of a *local* calendar day (messages are stored in UTC)."""
        try:
            tz = ZoneInfo(self.timezone_name or "Europe/Madrid")
        except Exception:
            tz = timezone.utc
        start_local = datetime.combine(date.fromisoformat(day_iso), time.min, tzinfo=tz)
        end_local = start_local + timedelta(days=1)
        return (
            start_local.astimezone(timezone.utc).isoformat(),
            end_local.astimezone(timezone.utc).isoformat(),
        )

    def _recent_day_messages(self, day_iso: str, limit: int = 24) -> list[dict[str, Any]]:
        start_utc, end_utc = self._local_day_utc_bounds(day_iso)
        with self.db._lock:
            rows = self.db._conn.execute(
                """
                SELECT session_id, role, content, created_at
                FROM messages
                WHERE created_at >= ? AND created_at < ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (start_utc, end_utc, limit),
            ).fetchall()
        # No fallback to "the last N messages of any day": a quiet day is summarised as quiet,
        # instead of re-summarising (and re-memorising) old conversations.
        return [dict(r) for r in reversed(rows)]

    def _consolidate_memories(self, day_messages: list[dict[str, Any]], day_iso: str) -> dict[str, Any]:
        """Keep only explicit, first-person durable statements as low-confidence facts.

        Raw chat is never stored as a *preference* (that used to inject random sentences into
        every prompt); preferences are only saved when the user asks Ian explicitly.
        """
        consolidated_facts = 0
        fact_cue_re = re.compile(
            r"^(?:recuerda que|a partir de ahora|mi objetivo es|vivo en|trabajo en|soy alérgic[oa]|prefiero)\b",
            re.IGNORECASE,
        )
        if self.directory is not None:
            # «Recuerda que…» is an explicit request: Ian saved it in Javi's notes during the chat.
            # Only first-person statements left unsaved become pistas.
            fact_cue_re = re.compile(
                r"^(?:mi objetivo es|vivo en|trabajo en|soy alérgic[oa])\b",
                re.IGNORECASE,
            )
        for msg in day_messages:
            if msg.get("role") != "user" or consolidated_facts >= 3:
                continue
            text = re.sub(r"\s+", " ", str(msg.get("content") or "")).strip()
            if not text or len(text) > 220 or "?" in text or is_noisy_memory(text) is not None:
                continue
            if not fact_cue_re.search(text):
                continue
            res = self.memory_store.save_fact_memory(
                category="contexto",
                fact_key=f"auto_{_title_key(text)[:40].replace(' ', '_')}",
                summary=text,
                details=f"Inferido automáticamente del chat del {day_iso}. Revísalo si no es correcto.",
                confidence=0.6,
                evidence=f"chat del {day_iso}",
            )
            if res.get("status") in {"saved", "updated"}:
                consolidated_facts += 1
        return {"preferences_saved": 0, "facts_saved": consolidated_facts}

    def _write_agent_note(
        self,
        rel_path: str,
        *,
        title: str,
        body: str,
        tags: list[str],
        summary: str,
        sources: list[str] | None = None,
        confidence: float | None = None,
    ) -> str:
        """Write (or regenerate) a note fully owned by the agent inside `_ian/`.

        Agent notes are derived data, so regenerating them is idempotent and safe — git keeps
        the history. They are never written outside the agent zone.
        """
        if not is_agent_zone(rel_path):
            raise ValueError(f"Las notas automáticas deben ir en {AGENT_ZONE}/: {rel_path}")
        target = self.vault_service._resolve_safe_path(rel_path)
        today = self._local_now().date().isoformat()
        created = today
        if target.exists():
            old_meta, _ = _parse_frontmatter(target.read_text(encoding="utf-8", errors="replace"))
            created = str(old_meta.get("created") or today)
        meta: dict[str, Any] = {
            "title": title,
            "created": created,
            "updated": today,
            "tags": _normalize_tags(tags),
            "area": rel_path.split("/")[1] if rel_path.count("/") >= 2 else "Ian",
            "status": "activo",
            "summary": summary,
        }
        stamp_new_note(meta, origin=ORIGIN_AGENT, author="librarian", confidence=confidence, sources=sources)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(_render_markdown(meta, body), encoding="utf-8")
        return rel_path

    def _default_sleep_day(self) -> str:
        now_local = self._local_now()
        # The nightly run (03:00) and any daytime/manual run summarise *yesterday*; only a run
        # late in the evening closes the current day. Never summarise half a day at noon.
        day = now_local.date() if now_local.hour >= 21 else now_local.date() - timedelta(days=1)
        return day.isoformat()

    def run_sleep_cycle(self, *, target_date: str | None = None, force: bool = False) -> dict[str, Any]:
        """Nightly Sleep Cycle: summarise a finished day into `_ian/Diario/<día>.md` (agent zone)."""
        with autonomous_writer("librarian"):
            return self._run_sleep_cycle(target_date=target_date, force=force)

    def _run_sleep_cycle(self, *, target_date: str | None, force: bool) -> dict[str, Any]:
        day_iso = (target_date or "").strip() or self._default_sleep_day()
        event_key = f"sleep_cycle:{day_iso}"

        if not force and self.db.is_external_event_processed(event_key):
            return {"status": "already_completed", "date": day_iso}

        day_msgs = self._recent_day_messages(day_iso)
        memory_res = self._consolidate_memories(day_msgs, day_iso)
        try:
            dedupe = self.memory_store.dedupe_facts() if self.memory_store is not None else {"merged": 0}
        except Exception:  # noqa: BLE001 - consolidation must not break the nightly summary
            logger.exception("Fallo deduplicando la memoria")
            dedupe = {"merged": 0}
        memory_res = {
            **memory_res,
            "facts_merged": int(dedupe.get("merged", 0)),
            "merge_ids": [int(i) for i in (dedupe.get("merge_ids") or [])],
        }
        if self.directory is not None:
            try:
                nightly = self.directory.nightly()
                memory_res["pistas_caducadas"] = len((nightly.get("caducadas") or {}).get("expired") or [])
                memory_res["directorio"] = (nightly.get("directorio") or {}).get("miembros", 0)
            except Exception:  # noqa: BLE001 - must not break the nightly summary
                logger.exception("Mantenimiento nocturno del directorio fallido")

        events_list: list[dict[str, Any]] = []
        if self.calendar_service is not None:
            try:
                cal = self.calendar_service.list_events(
                    start_iso=f"{day_iso}T00:00:00", end_iso=f"{day_iso}T23:59:59", max_results=10
                )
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

        # Projects touched today: the whole project name must appear in the chat (no
        # single-token matches like "app" or "plan" that linked everything to everything).
        project_links: list[str] = []
        all_msg_text = _title_key(" ".join(str(m.get("content") or "") for m in day_msgs))
        for p_file in self.vault_service._iter_markdown_files(["01_Proyectos"]):
            key = _title_key(p_file.stem)
            if len(key) >= 5 and re.search(rf"\b{re.escape(key)}\b", all_msg_text):
                project_links.append(p_file.stem)

        user_turns = [str(m.get("content") or "").strip() for m in day_msgs if m.get("role") == "user"]
        total_spent = fin_summary.get("total_spent_eur", fin_summary.get("total_spent", "N/D"))
        steps = garmin_stats.get("steps", "N/D")
        sleep_h = garmin_stats.get("sleep_hours", "N/D")
        bb = garmin_stats.get("body_battery_most_recent") or garmin_stats.get("body_battery_highest") or "N/D"

        summary_line = (
            f"Cierre del {day_iso}: {len(user_turns)} mensajes tuyos en el chat, "
            f"{len(events_list)} evento(s) en la agenda y {memory_res['facts_saved']} dato(s) nuevos en memoria."
        )
        lines = [
            f"> [!summary]\n> {summary_line}",
            "",
            "| Dimensión | Resumen del día |",
            "| :--- | :--- |",
            f"| Agenda | {len(events_list)} evento(s) |",
            f"| Salud / Garmin | Pasos: {steps} · Sueño: {sleep_h} h · Body Battery: {bb} |",
            f"| Finanzas ({day_iso[:7]}) | Gasto acumulado del mes: {total_spent} € |" if total_spent != "N/D" else "| Finanzas | Sin datos |",
            f"| Memoria | {memory_res['facts_saved']} dato(s) inferidos (confianza baja, revisables) |",
        ]
        if memory_res["merge_ids"]:
            # Ids go in the diary so a bad merge can be found and undone (`undo_merge`).
            ids = ", ".join(f"#{i}" for i in memory_res["merge_ids"][:20])
            lines.append(f"| Consolidación | {memory_res['facts_merged']} fusión(es) de pistas ({ids}) · reversibles |")
        if events_list:
            lines.extend(["", "### Agenda"])
            for ev in events_list[:8]:
                lines.append(f"- {str(ev.get('start', ''))[11:16]} {ev.get('title') or ev.get('summary') or 'Evento'}".rstrip())
        if user_turns:
            lines.extend(["", "### Hilos del día"])
            for snippet in user_turns[-4:]:
                clean_snip = re.sub(r"\s+", " ", snippet)[:160]
                lines.append(f"- {clean_snip}")
        if project_links:
            lines.extend(["", "### Proyectos tocados"])
            lines.extend(f"- [[{stem}]]" for stem in project_links[:5])
        personal_daily = self.vault_service.vault_path / "03_Diario" / f"{day_iso}.md"
        if personal_daily.exists():
            lines.extend(["", f"Tu diario de ese día: [[{day_iso}]]"])

        self.vault_service._git_backup_before_write(f"sleep cycle {day_iso}")
        sources = [
            name
            for name, data in (("chat", day_msgs), ("calendar", events_list), ("finanzas", fin_summary), ("garmin", garmin_stats))
            if data
        ]
        daily_path = self._write_agent_note(
            f"{AGENT_ZONE}/Diario/{day_iso}.md",
            title=f"Resumen de Ian · {day_iso}",
            body="\n".join(lines),
            tags=["sleep-cycle", "resumen-diario"],
            summary=summary_line,
            sources=sources,
            confidence=0.8,
        )
        self.vault_service._git_commit_if_dirty(f"librarian: resumen nocturno {day_iso}", origin=ORIGIN_AGENT)

        self.db.mark_external_event_processed(
            event_key=event_key,
            source="sleep_cycle",
            summary=summary_line[:140],
            metadata={"daily_path": daily_path, **memory_res},
        )
        self._notify(
            topic="diario",
            title=f"🌙 Resumen nocturno ({day_iso})",
            body=summary_line,
            kind="sleep_cycle",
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
        """Weekly gardening, always as autonomous agent content (`origen: agente`)."""
        with autonomous_writer("librarian"):
            return self._run_vault_gardening(force=force, max_links_per_run=max_links_per_run)

    def _run_vault_gardening(self, *, force: bool, max_links_per_run: int) -> dict[str, Any]:
        now_local = self._local_now()
        iso_year, iso_week, _ = now_local.isocalendar()
        week_key = f"vault_gardening:{iso_year}-W{iso_week:02d}"

        if not force and self.db.is_external_event_processed(week_key):
            return {"status": "already_completed", "week": f"{iso_year}-W{iso_week:02d}"}

        today = now_local.date().isoformat()
        self.vault_service._git_backup_before_write("jardinería semanal")

        # 1) Frontmatter hygiene. Personal notes only get *missing* metadata added (never
        #    rewritten) plus the old `created: '{{date}}'` template bug fixed.
        normalized_count = 0
        for md_file in self.vault_service._iter_markdown_files():
            rel = md_file.relative_to(self.vault_service.vault_path).as_posix()
            if rel.startswith("_templates/") or rel.startswith(f"{AGENT_ZONE}/MOCs/"):
                continue
            raw = md_file.read_text(encoding="utf-8", errors="replace")
            meta, body = _parse_frontmatter(raw)
            before = dict(meta)
            # Old template bug: `created: '{{date}}'` literals.
            if "{{" in str(meta.get("updated") or ""):
                meta["updated"] = today
            if "{{" in str(meta.get("created") or ""):
                meta["created"] = str(meta.get("updated") or today)
            if is_agent_zone(rel):
                meta.setdefault("title", md_file.stem.replace("_", " ").strip() or md_file.stem)
                meta.setdefault("created", str(meta.get("updated") or today))
                meta.setdefault("updated", today)
                meta.setdefault("area", _infer_area(rel, meta))
                meta.setdefault("status", "activo")
            # Personal notes only get the provenance field; their own metadata is theirs.
            meta.setdefault("origen", note_origin(meta, rel))
            if "tags" in meta:
                clean_tags = _normalize_tags(meta.get("tags") or [])
                if meta.get("tags") != clean_tags:
                    meta["tags"] = clean_tags
            if meta != before:
                md_file.write_text(_render_markdown(meta, body), encoding="utf-8")
                normalized_count += 1

        # Commit the hygiene pass now, as agent work, so the next pre-edit backup does not
        # attribute these metadata changes to the user.
        self.vault_service._git_commit_if_dirty("librarian: metadatos de procedencia", origin=ORIGIN_AGENT)

        # 2) Explained, capped, reviewable relations. Orphans first, then weakly connected
        #    notes (degree <= 2); the strict thresholds decide whether anything is created.
        graph = self.vault_service.get_notes_graph(include_agent_zone=False)
        pool = sorted((n for n in graph["nodes"] if n["degree"] <= 2), key=lambda n: str(n["updated"]), reverse=True)
        pool.sort(key=lambda n: n["degree"])  # stable: orphans first, most recently edited first
        links_created = 0
        linked_pairs: list[str] = []
        for node in pool:
            if links_created >= max_links_per_run:
                break
            src_rel = str(node["id"])
            res = self.vault_service.auto_link_note(src_rel, max_new=min(2, max_links_per_run - links_created))
            for item in res.get("created") or []:
                links_created += 1
                linked_pairs.append(f"{src_rel} <-> {item['target']}")

        # 3) Maps of Content (agent zone, regenerated as a whole: they are derived indexes).
        mocs_updated = self._rebuild_mocs(today)

        self.vault_service._git_commit_if_dirty(
            f"librarian: jardinería semanal ({iso_year}-W{iso_week:02d})", origin=ORIGIN_AGENT
        )
        summary_msg = (
            f"Jardinería semanal: {normalized_count} nota(s) con metadatos completados, "
            f"{links_created} relación(es) sugerida(s) para revisar y {len(mocs_updated)} índice(s) actualizados."
        )
        self.db.mark_external_event_processed(
            event_key=week_key,
            source="vault_gardening",
            summary=summary_msg[:140],
            metadata={"normalized": normalized_count, "links_created": links_created, "mocs": mocs_updated},
        )
        self._notify(
            topic="jardineria",
            title="🌿 Jardinería de Obsidian completada",
            body=summary_msg,
            kind="vault_gardening",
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
        graph = self.vault_service.get_notes_graph(include_agent_zone=False)
        degree = {n["id"]: n["degree"] for n in graph["nodes"]}
        all_notes: list[dict[str, Any]] = []
        for md_file in self.vault_service._iter_markdown_files():
            rel = md_file.relative_to(self.vault_service.vault_path).as_posix()
            if rel.startswith("_templates/") or is_agent_zone(rel):
                continue
            raw = md_file.read_text(encoding="utf-8", errors="replace")
            meta, body = _parse_frontmatter(raw)
            all_notes.append(
                {
                    "path": rel,
                    "stem": md_file.stem,
                    "folder": rel.split("/", 1)[0] if "/" in rel else "(raíz)",
                    "title": str(meta.get("title") or md_file.stem),
                    "tags": _normalize_tags(meta.get("tags") or []),
                    "updated": str(meta.get("updated") or today),
                    "origin": note_origin(meta, rel),
                    "text_lower": f"{rel} {' '.join(meta.get('tags') or [])} {meta.get('summary') or ''}".lower(),
                }
            )

        updated_paths: list[str] = []
        for rel_moc, title, keywords, folder_hints in MOC_DEFINITIONS:
            matched = [
                n for n in all_notes
                if n["folder"] in folder_hints or any(re.search(rf"\b{re.escape(kw)}", n["text_lower"]) for kw in keywords)
            ]
            matched.sort(key=lambda n: n["updated"], reverse=True)
            orphans = [n for n in matched if degree.get(n["path"], 0) == 0]

            lines = [
                f"> [!summary]\n> Índice automático con **{len(matched)} notas**. Lo regenera Ian cada semana; "
                "no lo edites a mano (tus cambios se perderían).",
                "",
                "| Nota | Carpeta | Origen | Actualizada |",
                "| :--- | :--- | :--- | :--- |",
            ]
            if matched:
                for n in matched[:40]:
                    lines.append(f"| [[{n['stem']}]] | {n['folder']} | {n['origin']} | {n['updated']} |")
                if len(matched) > 40:
                    lines.append(f"| *…y {len(matched) - 40} más* | | | |")
            else:
                lines.append("| *Sin notas aún* | — | — | — |")
            if orphans:
                lines.extend(["", "## Sin conexiones todavía", ""])
                lines.extend(f"- [[{n['stem']}]] ({n['folder']})" for n in orphans[:20])

            self._write_agent_note(
                rel_moc,
                title=title,
                body="\n".join(lines),
                tags=["moc", "indice"],
                summary=f"Índice automático con {len(matched)} notas ({len(orphans)} sin conexiones).",
                sources=sorted({n["folder"] for n in matched})[:8],
            )
            updated_paths.append(rel_moc)

        return updated_paths
