"""Commitments ledger: record/dedupe, lifecycle alerts, prompt block and tools."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.core.attention import AttentionPolicy
from src.core.commitments import CommitmentService
from src.core.database import Database

UTC = timezone.utc


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture()
def rig(tmp_path: Path) -> SimpleNamespace:
    db = Database(tmp_path / "demo.db")
    clock = Clock()
    pushed: list[dict[str, Any]] = []
    db.add_notification_listener(pushed.append)
    settings = SimpleNamespace(quiet_hours="23:00-07:30", digest_times="09:00,18:00", max_push_per_day=10, timezone="UTC")
    policy = AttentionPolicy(db, settings=settings, clock=clock, tz="UTC")
    svc = CommitmentService(db, attention=policy, clock=clock, timezone_name="UTC")
    return SimpleNamespace(db=db, clock=clock, policy=policy, svc=svc, pushed=pushed)


def test_record_and_list_open(rig: SimpleNamespace) -> None:
    res = rig.svc.record(text="Enviar el resumen a María", kind="promesa_ian", counterparty="María", due_at="2026-12-20")
    assert res["status"] == "created"
    c = res["commitment"]
    assert c["status"] == "abierto" and c["kind"] == "promesa_ian" and c["due_at"].startswith("2026-12-20T23:59:59")
    rig.svc.record(text="Llamar a Ana", kind="promesa_usuario")
    items = rig.svc.list_open()
    assert [i["text"] for i in items] == ["Enviar el resumen a María", "Llamar a Ana"]  # dated first


def test_record_dedupes_near_identical_open_items(rig: SimpleNamespace) -> None:
    first = rig.svc.record(text="Enviar el resumen a María", kind="promesa_ian")
    again = rig.svc.record(text="enviar el resumen a maría.", kind="promesa_ian")
    assert again["status"] == "duplicate" and again["commitment"]["id"] == first["commitment"]["id"]
    # Different kind or different content is not a duplicate.
    assert rig.svc.record(text="Enviar el resumen a María", kind="esperando")["status"] == "created"
    assert rig.svc.record(text="Enviar la factura a Pedro", kind="promesa_ian")["status"] == "created"
    assert len(rig.svc.list_open()) == 3


def test_closed_items_do_not_block_a_new_identical_one(rig: SimpleNamespace) -> None:
    cid = rig.svc.record(text="Pagar el seguro")["commitment"]["id"]
    assert rig.svc.close(cid, "hecho")["status"] == "ok"
    assert rig.svc.record(text="Pagar el seguro")["status"] == "created"


def test_record_validation(rig: SimpleNamespace) -> None:
    assert rig.svc.record(text="  ")["status"] == "error"
    assert rig.svc.record(text="x", kind="otra")["status"] == "error"
    assert rig.svc.record(text="x", due_at="mañana por la tarde")["status"] == "error"


def test_close_statuses(rig: SimpleNamespace) -> None:
    cid = rig.svc.record(text="Mandar fotos")["commitment"]["id"]
    assert rig.svc.close(cid, "borrado")["status"] == "error"
    done = rig.svc.close(cid, "descartado")
    assert done["status"] == "ok" and done["commitment"]["status"] == "descartado" and done["commitment"]["closed_at"]
    assert rig.svc.close(cid)["status"] == "already_closed"
    assert rig.svc.close(999)["status"] == "not_found"
    assert rig.svc.list_open() == []


def test_due_passed_becomes_vencido_and_alerts_once(rig: SimpleNamespace) -> None:
    cid = rig.svc.record(text="Entregar el informe", due_at="2026-12-18T14:00:00")["commitment"]["id"]
    assert rig.svc.due_alerts() == []  # not yet
    rig.clock.now = datetime(2026, 12, 18, 14, 1, tzinfo=UTC)
    fired = rig.svc.due_alerts()
    assert [f["type"] for f in fired] == ["vencido"] and fired[0]["alert"]["status"] == "delivered"
    assert rig.svc.get(cid)["status"] == "vencido"
    assert len(rig.pushed) == 1 and "Compromiso vencido" in rig.pushed[0]["title"]
    assert rig.pushed[0]["topic"] == "compromisos" and rig.pushed[0]["urgency"] == 2
    assert rig.svc.due_alerts() == []  # once
    assert [i["id"] for i in rig.svc.list_open()] == [cid]  # still open until closed
    assert rig.svc.close(cid)["status"] == "ok"


def test_vencido_alert_in_quiet_hours_waits_for_morning(rig: SimpleNamespace) -> None:
    rig.svc.record(text="Entregar el informe", due_at="2026-12-18T23:30:00")
    rig.clock.now = datetime(2026, 12, 18, 23, 45, tzinfo=UTC)
    fired = rig.svc.due_alerts()
    assert fired[0]["alert"]["status"] == "queued" and rig.pushed == []
    rig.clock.now = datetime(2026, 12, 19, 7, 31, tzinfo=UTC)
    rig.policy.flush_due()
    assert len(rig.pushed) == 1


def test_stale_open_item_gets_one_weekly_digest_nudge(rig: SimpleNamespace) -> None:
    cid = rig.svc.record(text="Mirar lo del seguro")["commitment"]["id"]
    rig.clock.now += timedelta(days=6)
    assert rig.svc.due_alerts() == []
    rig.clock.now += timedelta(days=1, hours=1)
    fired = rig.svc.due_alerts()
    assert [f["type"] for f in fired] == ["recordatorio_semanal"] and fired[0]["alert"]["status"] == "queued"
    assert rig.pushed == []  # digest-level: no immediate push
    assert rig.svc.get(cid)["status"] == "abierto" and rig.svc.get(cid)["last_nudged_at"]
    rig.clock.now += timedelta(days=3)
    assert rig.svc.due_alerts() == []  # not again this week
    rig.clock.now += timedelta(days=4)
    assert [f["type"] for f in rig.svc.due_alerts()] == ["recordatorio_semanal"]


def test_weekly_nudges_coalesce_into_one_digest_line(rig: SimpleNamespace) -> None:
    rig.svc.record(text="Mirar lo del seguro")
    rig.svc.record(text="Ordenar el trastero")
    rig.clock.now += timedelta(days=8)
    assert len(rig.svc.due_alerts()) == 2
    rig.clock.now = datetime(2026, 12, 26, 18, 1, tzinfo=UTC)
    out = rig.policy.flush_due()
    body = rig.db.get_notification(out[0]["notification_id"])["body"]
    assert body.count("•") == 1 and "(+1 más)" in body


def test_without_attention_policy_falls_back_to_inbox(tmp_path: Path) -> None:
    db = Database(tmp_path / "demo.db")
    clock = Clock()
    pushed: list[dict[str, Any]] = []
    db.add_notification_listener(pushed.append)
    svc = CommitmentService(db, clock=clock, timezone_name="UTC")
    svc.record(text="Entregar", due_at="2026-12-18T13:00:00")
    clock.now = datetime(2026, 12, 18, 13, 5, tzinfo=UTC)
    assert len(svc.due_alerts()) == 1
    assert len(pushed) == 1 and db.list_notifications()["unread_count"] == 1


def test_prompt_block(rig: SimpleNamespace) -> None:
    assert rig.svc.prompt_block() == ""
    rig.svc.record(text="Enviar el resumen", kind="promesa_ian", counterparty="María", due_at="2026-12-20")
    rig.svc.record(text="Respuesta del presupuesto", kind="esperando", counterparty="Pedro", due_at="2026-12-18T12:30:00")
    rig.svc.record(text="Llamar al dentista")
    rig.clock.now = datetime(2026, 12, 18, 13, 0, tzinfo=UTC)
    rig.svc.due_alerts()
    block = rig.svc.prompt_block()
    lines = block.splitlines()
    assert lines[0].startswith("Compromisos abiertos")
    assert "Esperando a Pedro: Respuesta del presupuesto — VENCIDO" in lines[1]
    assert "Ian prometió a María: Enviar el resumen — para el 20/12" in lines[2]
    assert "Javi prometió: Llamar al dentista" in lines[3]
    assert len(lines) == 4


def test_prompt_block_limit_and_overflow(rig: SimpleNamespace) -> None:
    for i in range(8):
        rig.svc.record(text=f"Tarea numero {i} distinta {chr(97 + i) * 6}")
    block = rig.svc.prompt_block(limit=5)
    assert block.count("- #") == 5
    assert "(+3 más" in block


def test_tools(rig: SimpleNamespace) -> None:
    tools = {t.name: t for t in rig.svc.build_tools()}
    assert set(tools) == {"registrar_compromiso", "listar_compromisos", "cerrar_compromiso"}
    assert tools["registrar_compromiso"].parameters["required"] == ["texto"]
    assert {"texto", "para_cuando", "con"} <= set(tools["registrar_compromiso"].parameters["properties"])
    assert tools["cerrar_compromiso"].parameters["required"] == ["id"]

    created = tools["registrar_compromiso"].func(texto="Mandar el contrato", para_cuando="2026-12-22", con="Lucía")
    assert created["status"] == "created" and created["commitment"]["counterparty"] == "Lucía"
    dup = tools["registrar_compromiso"].func(texto="Mandar el contrato")
    assert dup["status"] == "duplicate" and "message" in dup
    listed = tools["listar_compromisos"].func()
    assert listed["count"] == 1
    cid = listed["commitments"][0]["id"]
    assert tools["cerrar_compromiso"].func(id=cid)["commitment"]["status"] == "hecho"
    assert tools["cerrar_compromiso"].func(id="x")["status"] == "error"
    assert tools["listar_compromisos"].func()["count"] == 0
