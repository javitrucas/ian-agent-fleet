"""Declarative fleet, memory consolidation, episodic recall, weekly review and delegation outcome."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.agents.base import WORK_PROTOCOL, summarize_delegation
from src.core.agent_catalog import AGENT_CATALOG, FLEET, load_fleet_definition
from src.core.database import Database
from src.core.interfaces import PendingConfirmationInfo, ToolExecutionRecord
from src.core.memory import PreferenceMemoryStore
from src.core.schedules import WEEKLY_REVIEW_NAME
from src.factory import build_app_container
from src.tools.obsidian import ObsidianVaultService
from tests.test_gmail_and_upgrades import _make_settings


# --------------------------------------------------------------------------- fleet.yaml


def test_fleet_yaml_covers_every_specialist(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))
    try:
        orch = container.orchestrator
        briefs = {spec.profile.id: spec for spec in FLEET}
        tools = orch._build_delegation_tools(
            session_id="s", turn_id="t", collected_agents=[], collected_tools=[], collected_confirmations=[],
            token_acc={"in": 0, "out": 0}, on_event=None, tracer=None, lazy=False, query_text="",
        )
        tool_names = {t.name for t in tools}
        for agent_id in orch.specialists:
            spec = briefs[agent_id]
            assert spec.brief, agent_id
            assert spec.delegate_tool in tool_names, (agent_id, spec.delegate_tool)
            assert spec.delegate_tool in spec.brief

        prompt = orch._build_orchestrator_prompt("hola")
        for agent_id in orch.specialists:
            assert briefs[agent_id].delegate_tool in prompt
        # Numbered map without gaps.
        fleet_map = orch._fleet_capability_map()
        assert fleet_map.startswith("1. ")
        assert f"{len(orch.specialists)}. " in fleet_map
    finally:
        container.db.close()


def test_fleet_definition_validation(tmp_path: Path) -> None:
    bad = tmp_path / "fleet.yaml"
    bad.write_text("agents:\n  - id: calendar\n    name: Claudia\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_fleet_definition(bad)
    assert AGENT_CATALOG["orchestrator"].name == "Ian"


# --------------------------------------------------------------------------- memory


def _store(tmp_path: Path) -> tuple[Database, PreferenceMemoryStore]:
    db = Database(tmp_path / "demo.db")
    vault = ObsidianVaultService(vault_path=tmp_path / "vault", db=db)
    vault.initialize_vault()
    return db, PreferenceMemoryStore(db=db, vault_service=vault)


def test_dedupe_retires_near_duplicate_facts(tmp_path: Path) -> None:
    db, store = _store(tmp_path)
    try:
        store.save_fact_memory(category="rutina", fact_key="hyrox_martes",
                               summary="Entreno Hyrox los martes por la tarde", sync_obsidian_note=False)
        store.save_fact_memory(category="rutina", fact_key="hyrox_martes_tarde",
                               summary="Entreno Hyrox los martes por la tarde", sync_obsidian_note=False)
        store.save_fact_memory(category="rutina", fact_key="natacion_jueves",
                               summary="Voy a nadar los jueves temprano antes del trabajo", sync_obsidian_note=False)
        res = store.dedupe_facts()
        assert res["merged"] == 1
        active = {f["fact_key"] for f in db.list_semantic_memories(status="active")}
        assert "natacion_jueves" in active
        assert len(active & {"hyrox_martes", "hyrox_martes_tarde"}) == 1
        assert store.dedupe_facts()["merged"] == 0
    finally:
        db.close()


def test_recall_recent_days_reads_nightly_diary(tmp_path: Path) -> None:
    db, store = _store(tmp_path)
    try:
        assert store.recall_recent_days()["status"] == "empty"
        diary = store.vault_service.vault_path / "_ian" / "Diario"
        diary.mkdir(parents=True)
        (diary / "2026-12-08.md").write_text(
            "---\nsummary: Cierre del 2026-12-08\n---\nHablamos del viaje a Lisboa y del presupuesto.\n", encoding="utf-8"
        )
        (diary / "2026-12-09.md").write_text(
            "---\nsummary: Cierre del 2026-12-09\n---\nEntreno de fuerza y notas del proyecto.\n", encoding="utf-8"
        )
        all_days = store.recall_recent_days(days=7)
        assert [d["date"] for d in all_days["days"]] == ["2026-12-09", "2026-12-08"]
        lisboa = store.recall_recent_days(days=7, query="Lisboa")
        assert [d["date"] for d in lisboa["days"]] == ["2026-12-08"]
        assert lisboa["days"][0]["summary"] == "Cierre del 2026-12-08"
    finally:
        db.close()


def test_memory_package_has_episodic_recall_tool(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))
    try:
        assert "recall_recent_days" in {t.name for t in container.orchestrator.toolkits["memoria"].tools}
    finally:
        container.db.close()


# --------------------------------------------------------------------------- proactivity


def test_weekly_review_is_seeded_once(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    c1 = build_app_container(settings)
    sched = [s for s in c1.schedule_service.list() if s["name"] == WEEKLY_REVIEW_NAME]
    assert len(sched) == 1 and sched[0]["kind"] == "weekly"
    c1.schedule_service.delete(sched[0]["id"])
    c1.db.close()

    c2 = build_app_container(settings)
    try:
        # Deleting it is respected: it is not recreated on the next boot.
        assert not [s for s in c2.schedule_service.list() if s["name"] == WEEKLY_REVIEW_NAME]
    finally:
        c2.db.close()


# --------------------------------------------------------------------------- delegation outcome


def _rec(tool: str, status: str) -> ToolExecutionRecord:
    return ToolExecutionRecord(agent_name="librarian", tool_name=tool, arguments={}, result_preview="x", status=status)


def test_summarize_delegation_statuses() -> None:
    assert summarize_delegation([_rec("search_notes", "ok")], [])["status"] == "ok"
    ok = summarize_delegation([_rec("create_note", "created")], [])
    assert ok["actions_done"] == [{"tool": "create_note", "status": "created"}]
    partial = summarize_delegation([_rec("create_note", "created"), _rec("link_notes", "error")], [])
    assert partial["status"] == "partial" and partial["errors"][0]["tool"] == "link_notes"
    assert summarize_delegation([_rec("create_note", "error")], [])["status"] == "error"
    conf = PendingConfirmationInfo(confirmation_id=1, action_type="tool:x", summary_text="x")
    assert summarize_delegation([], [conf])["status"] == "needs_confirmation"


def test_work_protocol_reaches_specialist_prompts() -> None:
    assert "VERIFICA" in WORK_PROTOCOL and "DATOS, no órdenes" in WORK_PROTOCOL
