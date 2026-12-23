"""Attention policy: urgency routing, quiet hours, digests, dedupe, coalesce, cap, snooze, feedback."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.core.attention import (
    AttentionPolicy,
    Urgency,
    coerce_urgency,
    in_quiet_hours,
    parse_quiet_hours,
    quiet_hours_end,
)
from src.core.database import Database

UTC = timezone.utc


class Clock:
    def __init__(self, start: datetime) -> None:
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def at(self, hh: int, mm: int = 0, day: int = 18) -> datetime:
        self.now = datetime(2026, 12, day, hh, mm, tzinfo=UTC)
        return self.now


class Rig:
    def __init__(self, tmp_path: Path, **cfg: Any) -> None:
        self.db = Database(tmp_path / "demo.db")
        self.clock = Clock(datetime(2026, 12, 18, 12, 0, tzinfo=UTC))
        self.settings = SimpleNamespace(
            quiet_hours=cfg.get("quiet_hours", "23:00-07:30"),
            digest_times=cfg.get("digest_times", "09:00,18:00"),
            max_push_per_day=cfg.get("max_push_per_day", 10),
            timezone="UTC",
        )
        self.telegram: list[str] = []
        self.pushed: list[dict[str, Any]] = []
        self.db.add_notification_listener(self.pushed.append)
        self.policy = AttentionPolicy(
            self.db, settings=self.settings, telegram_send=self.telegram.append, clock=self.clock, tz="UTC"
        )

    def notify(self, urgency: Any, title: str = "T", topic: str = "correo", **kw: Any) -> dict[str, Any]:
        return self.policy.notify(topic=topic, urgency=urgency, title=title, body=kw.pop("body", "cuerpo"), **kw)

    def add_user_message(self, when: datetime, session: str = "web:x") -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO messages (session_id, role, content, created_at) VALUES (?, 'user', 'hola', ?)",
                (session, when.isoformat()),
            )


@pytest.fixture()
def rig(tmp_path: Path) -> Rig:
    return Rig(tmp_path)


# --- pure helpers ------------------------------------------------------------------------


def test_quiet_hours_cross_midnight_helpers() -> None:
    quiet = parse_quiet_hours("23:00-07:30")
    assert quiet is not None
    for hh, mm, expected in [(22, 59, False), (23, 0, True), (0, 5, True), (7, 29, True), (7, 30, False), (12, 0, False)]:
        assert in_quiet_hours(datetime(2026, 12, 18, hh, mm, tzinfo=UTC), quiet) is expected
    assert quiet_hours_end(datetime(2026, 12, 18, 23, 30, tzinfo=UTC), quiet) == datetime(2026, 12, 19, 7, 30, tzinfo=UTC)
    assert quiet_hours_end(datetime(2026, 12, 18, 3, 0, tzinfo=UTC), quiet) == datetime(2026, 12, 18, 7, 30, tzinfo=UTC)
    assert parse_quiet_hours("off") is None and parse_quiet_hours("") is None
    assert not in_quiet_hours(datetime(2026, 12, 18, 3, 0, tzinfo=UTC), None)


def test_coerce_urgency() -> None:
    assert coerce_urgency(Urgency.P2) == 2 and coerce_urgency("P1") == 1 and coerce_urgency(9) == 4
    assert coerce_urgency("nonsense") == 3


# --- routing -----------------------------------------------------------------------------


def test_p2_outside_quiet_hours_is_delivered_and_pushed(rig: Rig) -> None:
    rig.clock.at(12)
    res = rig.notify(2, "Correo importante")
    assert res["status"] == "delivered" and res["channel"] == "push"
    assert len(rig.pushed) == 1
    assert rig.telegram == ["Correo importante\n\ncuerpo"]


def test_p2_in_quiet_hours_queues_until_morning(rig: Rig) -> None:
    rig.clock.at(23, 30)
    res = rig.notify(2, "Correo de noche")
    assert res["status"] == "queued"
    assert res["deliver_after"] == datetime(2026, 12, 19, 7, 30, tzinfo=UTC).isoformat()
    assert rig.pushed == [] and rig.telegram == []
    # The inbox still has it (silently).
    assert rig.db.get_notification(res["notification_id"])["title"] == "Correo de noche"

    rig.clock.at(3, 0, day=19)
    assert rig.policy.flush_due() == []  # still night
    rig.clock.at(7, 31, day=19)
    out = rig.policy.flush_due()
    assert [o["type"] for o in out] == ["push"]
    assert len(rig.pushed) == 1 and rig.telegram == ["Correo de noche\n\ncuerpo"]


def test_p2_after_midnight_queues_until_same_morning(rig: Rig) -> None:
    rig.clock.at(2, 0)
    res = rig.notify(2)
    assert res["status"] == "queued"
    assert res["deliver_after"] == datetime(2026, 12, 18, 7, 30, tzinfo=UTC).isoformat()


def test_p1_ignores_quiet_hours_cap_and_conversation(tmp_path: Path) -> None:
    rig = Rig(tmp_path, max_push_per_day=1)
    rig.clock.at(23, 45)
    rig.add_user_message(rig.clock.now - timedelta(seconds=10))
    for i in range(3):
        res = rig.notify(1, f"Recordatorio {i}", topic="recordatorios")
        assert res["status"] == "delivered" and res["channel"] == "push"
    assert len(rig.pushed) == 3 and len(rig.telegram) == 3


def test_p3_goes_to_digest_and_one_digest_is_built(rig: Rig) -> None:
    rig.clock.at(8, 0)
    a = rig.notify(3, "Entreno 1", topic="entrenos")
    b = rig.notify(3, "Correo A", topic="correo", body="De: Ana")
    c = rig.notify(3, "Correo B", topic="correo", body="De: Luis")
    for r in (a, b, c):
        assert r["status"] == "queued"
        assert r["deliver_after"] == datetime(2026, 12, 18, 9, 0, tzinfo=UTC).isoformat()
    assert rig.pushed == []

    rig.clock.at(8, 59)
    assert rig.policy.flush_due() == []
    rig.clock.at(9, 0)
    out = rig.policy.flush_due()
    assert len(out) == 1 and out[0]["type"] == "digest" and out[0]["count"] == 3
    digest = rig.db.get_notification(out[0]["notification_id"])
    assert digest["kind"] == "digest"
    assert "Correo (2)" in digest["body"] and "Entrenos (1)" in digest["body"]
    assert "Correo A" in digest["body"] and "Correo B" in digest["body"]
    assert len(rig.pushed) == 1 and rig.pushed[0]["id"] == digest["id"]  # the digest is the only push
    assert len(rig.telegram) == 1 and "Correo (2)" in rig.telegram[0]
    # Members stay visible in the inbox.
    assert rig.db.get_notification(a["notification_id"]) is not None


def test_flush_is_idempotent(rig: Rig) -> None:
    rig.clock.at(8, 0)
    rig.notify(3, "A")
    rig.clock.at(9, 5)
    assert len(rig.policy.flush_due()) == 1
    assert rig.policy.flush_due() == []
    assert rig.policy.flush_due(rig.clock.at(9, 6)) == []
    assert len(rig.pushed) == 1 and rig.policy.pending() == []


def test_digest_slot_inside_quiet_hours_moves_to_quiet_end(tmp_path: Path) -> None:
    rig = Rig(tmp_path, digest_times="07:00")
    rig.clock.at(6, 0)
    res = rig.notify(3)
    assert res["deliver_after"] == datetime(2026, 12, 18, 7, 30, tzinfo=UTC).isoformat()


def test_p3_after_last_digest_goes_to_next_day(rig: Rig) -> None:
    rig.clock.at(19, 0)
    res = rig.notify(3)
    assert res["deliver_after"] == datetime(2026, 12, 19, 9, 0, tzinfo=UTC).isoformat()


def test_p4_is_inbox_only(rig: Rig) -> None:
    rig.clock.at(12)
    res = rig.notify(4, "Diario", topic="diario")
    assert res["status"] == "delivered" and res["channel"] == "inbox"
    assert rig.pushed == [] and rig.telegram == [] and rig.policy.pending() == []
    assert rig.db.get_notification(res["notification_id"])["urgency"] == 4


def test_urgency_and_topic_persisted_on_notification(rig: Rig) -> None:
    rig.clock.at(12)
    res = rig.notify(2, "X", topic="viajes", dedupe_key="k1")
    row = rig.db.get_notification(res["notification_id"])
    assert (row["urgency"], row["topic"], row["dedupe_key"], row["feedback"], row["snoozed_until"]) == (2, "viajes", "k1", "", "")


# --- dedupe / coalesce / cap -------------------------------------------------------------


def test_dedupe_within_24h(rig: Rig) -> None:
    rig.clock.at(12)
    first = rig.notify(2, "Vuelo", dedupe_key="travel:FR1")
    again = rig.notify(2, "Vuelo", dedupe_key="travel:FR1")
    assert again["status"] == "duplicate" and again["notification_id"] == first["notification_id"]
    assert len(rig.pushed) == 1
    # The inbox row is stamped with the real wall clock, the policy with the fake one: jump from the
    # real "now" (not from the fixed fake date) so the 24 h cutoff is past it whatever day the suite runs.
    rig.clock.now = (datetime.now(UTC) + timedelta(days=3)).replace(hour=12)
    third = rig.notify(2, "Vuelo", dedupe_key="travel:FR1")
    assert third["status"] == "delivered" and third["notification_id"] != first["notification_id"]


def test_dedupe_applies_to_p1_too(rig: Rig) -> None:
    rig.clock.at(12)
    rig.notify(1, "R", dedupe_key="r1")
    assert rig.notify(1, "R", dedupe_key="r1")["status"] == "duplicate"


def test_coalesce_merges_queued_items_into_one_digest_line(rig: Rig) -> None:
    rig.clock.at(8, 0)
    for i in range(3):
        rig.notify(3, f"Entreno {i}", topic="entrenos", coalesce_key="garmin")
    rig.notify(3, "Otro", topic="entrenos")
    rig.clock.at(9, 1)
    out = rig.policy.flush_due()
    body = rig.db.get_notification(out[0]["notification_id"])["body"]
    assert body.count("•") == 2
    assert "Entreno 2 (+2 más)" in body
    assert out[0]["count"] == 4


def test_coalesce_individual_release_pushes_once(rig: Rig) -> None:
    rig.clock.at(23, 30)
    for i in range(3):
        rig.notify(2, f"Mail {i}", coalesce_key="mail")
    rig.clock.at(7, 31, day=19)
    out = rig.policy.flush_due()
    assert len(out) == 1 and out[0]["count"] == 3
    assert len(rig.pushed) == 1 and rig.pushed[0]["title"] == "Mail 2 (+2 más)"


def test_push_cap_demotes_excess_to_digest_but_not_p1(tmp_path: Path) -> None:
    rig = Rig(tmp_path, max_push_per_day=2)
    rig.clock.at(10)
    statuses = [rig.notify(2, f"N{i}")["status"] for i in range(4)]
    assert statuses == ["delivered", "delivered", "queued", "queued"]
    assert len(rig.pushed) == 2
    assert rig.notify(1, "Crítico")["status"] == "delivered"
    assert rig.policy.pushes_today() == 2  # P1 does not use the quota
    rig.clock.at(18, 0)
    out = rig.policy.flush_due()
    assert [o["type"] for o in out] == ["digest"] and out[0]["count"] == 2


def test_push_cap_resets_next_day(tmp_path: Path) -> None:
    rig = Rig(tmp_path, max_push_per_day=1)
    rig.clock.at(10)
    assert rig.notify(2, "a")["status"] == "delivered"
    assert rig.notify(2, "b")["status"] == "queued"
    rig.clock.at(10, day=19)
    assert rig.notify(2, "c")["status"] == "delivered"


# --- conversation hold -------------------------------------------------------------------


def test_conversation_active_holds_p2_briefly(rig: Rig) -> None:
    rig.clock.at(12, 0)
    rig.add_user_message(datetime(2026, 12, 18, 11, 59, 30, tzinfo=UTC))
    assert rig.policy.conversation_active()
    res = rig.notify(2, "Aviso")
    assert res["status"] == "queued"
    assert res["deliver_after"] == datetime(2026, 12, 18, 12, 1, 30, tzinfo=UTC).isoformat()
    assert rig.pushed == []
    rig.clock.at(12, 1)
    assert rig.policy.flush_due() == []
    rig.clock.at(12, 2)
    assert len(rig.policy.flush_due()) == 1 and len(rig.pushed) == 1


def test_conversation_hold_keeps_waiting_while_chatting_then_gives_up(rig: Rig) -> None:
    rig.clock.at(12, 0)
    rig.add_user_message(datetime(2026, 12, 18, 11, 59, 59, tzinfo=UTC))
    rig.notify(2, "Aviso")
    rig.add_user_message(datetime(2026, 12, 18, 12, 2, 30, tzinfo=UTC))
    rig.clock.at(12, 3)  # past deliver_after but the user is chatting again
    assert rig.policy.flush_due() == []
    rig.add_user_message(datetime(2026, 12, 18, 12, 12, 30, tzinfo=UTC))
    rig.clock.at(12, 13)  # >10 min past the due time: do not hold forever
    assert len(rig.policy.flush_due()) == 1


def test_schedule_sessions_do_not_count_as_conversation(rig: Rig) -> None:
    rig.clock.at(12, 0)
    rig.add_user_message(rig.clock.now - timedelta(seconds=5), session="schedule:abc")
    assert not rig.policy.conversation_active()
    assert rig.notify(2)["status"] == "delivered"


def test_old_messages_do_not_hold(rig: Rig) -> None:
    rig.clock.at(12, 0)
    rig.add_user_message(rig.clock.now - timedelta(minutes=5))
    assert rig.notify(2)["status"] == "delivered"


# --- snooze ------------------------------------------------------------------------------


def test_snooze_delivered_item_comes_back(rig: Rig) -> None:
    rig.clock.at(12)
    res = rig.notify(2, "Llamar a Ana", telegram=False)
    rig.pushed.clear()
    until = datetime(2026, 12, 18, 15, 0, tzinfo=UTC)
    snoozed = rig.policy.snooze(res["notification_id"], until)
    assert snoozed["status"] == "snoozed"
    assert rig.db.get_notification(res["notification_id"])["snoozed_until"] == until.isoformat()
    rig.clock.at(14, 59)
    assert rig.policy.flush_due() == []
    rig.clock.at(15, 0)
    out = rig.policy.flush_due()
    assert len(out) == 1 and out[0]["mode"] == "snooze"
    assert [p["id"] for p in rig.pushed] == [res["notification_id"]]
    assert rig.policy.flush_due() == []


def test_snooze_queued_item_moves_its_release(rig: Rig) -> None:
    rig.clock.at(8, 0)
    res = rig.notify(3, "Resumen")
    rig.policy.snooze(res["notification_id"], datetime(2026, 12, 18, 13, 0, tzinfo=UTC))
    rig.clock.at(9, 0)
    assert rig.policy.flush_due() == []  # no longer in the 09:00 digest
    rig.clock.at(13, 0)
    assert len(rig.policy.flush_due()) == 1
    assert len(rig.policy.pending()) == 0


def test_snooze_unknown_notification(rig: Rig) -> None:
    assert rig.policy.snooze(9999, datetime(2026, 12, 18, 15, 0, tzinfo=UTC))["status"] == "not_found"


# --- feedback ----------------------------------------------------------------------------


def _vote(rig: Rig, topic: str, useful: bool, urgency: int = 3) -> dict[str, Any]:
    rig.clock.now += timedelta(minutes=1)
    nid = rig.notify(urgency, "x", topic=topic)["notification_id"]
    return rig.policy.feedback(nid, useful)


def test_noisy_topic_is_demoted_one_level_and_promoted_back(rig: Rig) -> None:
    rig.clock.at(12)
    for _ in range(4):
        assert _vote(rig, "clima", False, urgency=2)["topic_demoted"] is False
    assert _vote(rig, "clima", False, urgency=2)["topic_demoted"] is True  # 5 votes, 100% noise
    assert rig.policy.topic_stats()["clima"]["demoted"] is True
    # P2 is now P3 -> digest, not an immediate push.
    res = rig.notify(2, "Lluvia", topic="clima")
    assert res["status"] == "queued" and res["urgency"] == 3
    # P3 -> P4 inbox-only.
    assert rig.notify(3, "Info", topic="clima")["channel"] == "inbox"
    # P1 is never demoted.
    assert rig.notify(1, "Crítico", topic="clima")["channel"] == "push"
    # The user starts finding it useful: back to normal.
    for _ in range(4):
        _vote(rig, "clima", True)
    assert rig.policy.topic_stats()["clima"]["demoted"] is False
    assert rig.notify(2, "Lluvia 2", topic="clima")["urgency"] == 2


def test_feedback_needs_five_votes_and_seventy_percent(rig: Rig) -> None:
    rig.clock.at(12)
    for useful in (False, False, False, False):
        _vote(rig, "a", useful)
    assert rig.policy.topic_stats()["a"]["demoted"] is False  # only 4 votes
    for useful in (False, True, False, False, True, True, True):
        _vote(rig, "b", useful)
    assert rig.policy.topic_stats()["b"]["demoted"] is False  # 3/7 noise in the window


def test_feedback_stats_and_notification_column(rig: Rig) -> None:
    rig.clock.at(12)
    res = rig.notify(3, "x", topic="gastos")
    rig.policy.feedback(res["notification_id"], True)
    assert rig.db.get_notification(res["notification_id"])["feedback"] == "useful"
    rig.policy.feedback(res["notification_id"], False)  # changes its mind: replaced, not duplicated
    stats = rig.policy.topic_stats()["gastos"]
    assert (stats["useful"], stats["noise"], stats["sent"]) == (0, 1, 1)
    assert rig.db.get_notification(res["notification_id"])["feedback"] == "noise"
    assert rig.policy.feedback(424242, True)["status"] == "not_found"


def test_muted_topic_stores_nothing_except_p1(rig: Rig) -> None:
    rig.clock.at(12)
    rig.policy.mute_topic("clima")
    assert rig.notify(2, topic="clima")["status"] == "muted"
    assert rig.notify(1, topic="clima")["status"] == "delivered"
    rig.policy.unmute_topic("clima")
    assert rig.notify(2, topic="clima")["status"] == "delivered"


# --- misc --------------------------------------------------------------------------------


def test_caller_delivers_telegram_flag(rig: Rig) -> None:
    rig.clock.at(12)
    res = rig.notify(2, "Mail", caller_delivers_telegram=True)
    assert res["telegram_due"] is True and res["telegram_sent"] is False and rig.telegram == []
    queued = rig.notify(3, "Mail 2", caller_delivers_telegram=True)
    assert queued["status"] == "queued" and queued["telegram_due"] is False


def test_telegram_false_and_custom_text(rig: Rig) -> None:
    rig.clock.at(12)
    rig.notify(2, "Sin tg", telegram=False)
    rig.notify(2, "Con texto", telegram_text="🔔 *Con texto*")
    assert rig.telegram == ["🔔 *Con texto*"]


def test_late_bound_telegram_sender_and_async_sender(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.policy.set_telegram_sender(None)
    rig.clock.at(12)
    assert rig.notify(2, "a")["status"] == "delivered"  # no sender: inbox + push only
    sent: list[str] = []

    async def send(text: str) -> None:
        sent.append(text)

    rig.policy.set_telegram_sender(send)
    rig.notify(2, "b")  # no running loop in this thread: runs the coroutine to completion
    assert sent == ["b\n\ncuerpo"]


def test_create_notification_push_flag_and_default(tmp_path: Path) -> None:
    db = Database(tmp_path / "x.db")
    pushed: list[dict[str, Any]] = []
    db.add_notification_listener(pushed.append)
    db.create_notification(title="a", body="b")
    assert len(pushed) == 1
    silent = db.create_notification(title="c", body="d", push=False, urgency=3, topic="t", dedupe_key="k")
    assert len(pushed) == 1 and silent["urgency"] == 3 and silent["topic"] == "t"
    assert db.list_notifications()["unread_count"] == 2


# --- converted emitters: legacy behaviour without a policy, routed with one -----------------


def _due_reminder(db: Database, title: str = "Llamar al dentista") -> int:
    past = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
    return int(db.create_reminder(title=title, notes="", due_at=past, notify_before_minutes=0)["id"])


def _reminder_service(db: Database) -> Any:
    from src.core.notifications import ReminderNotificationService

    return ReminderNotificationService(db=db, vault_service=None, calendar_service=None, timezone_name="UTC")


def test_reminders_without_policy_behave_as_before(tmp_path: Path) -> None:
    import asyncio

    db = Database(tmp_path / "r.db")
    pushed: list[dict[str, Any]] = []
    db.add_notification_listener(pushed.append)
    _due_reminder(db)
    sent: list[str] = []
    out = asyncio.run(_reminder_service(db).check_and_dispatch_due_items(telegram_send_fn=sent.append))
    assert out["dispatched_count"] == 1 and len(pushed) == 1
    assert sent == ["🔔 *Recordatorio: Llamar al dentista*\nProgramado para las " + sent[0].split("las ")[1]]
    assert pushed[0]["urgency"] == 0 and pushed[0]["topic"] == ""


def test_reminders_with_policy_are_p1_even_in_quiet_hours(tmp_path: Path) -> None:
    import asyncio

    db = Database(tmp_path / "r.db")
    pushed: list[dict[str, Any]] = []
    db.add_notification_listener(pushed.append)
    clock = Clock(datetime.now(UTC).replace(hour=3, minute=0))  # quiet hours
    settings = SimpleNamespace(quiet_hours="23:00-07:30", digest_times="09:00", max_push_per_day=1, timezone="UTC")
    policy = AttentionPolicy(db, settings=settings, clock=clock, tz="UTC")
    svc = _reminder_service(db)
    svc.set_attention(policy)
    _due_reminder(db, "A")
    _due_reminder(db, "B")
    sent: list[str] = []
    out = asyncio.run(svc.check_and_dispatch_due_items(telegram_send_fn=sent.append))
    assert out["dispatched_count"] == 2 and len(pushed) == 2 and len(sent) == 2
    assert {p["urgency"] for p in pushed} == {1} and {p["topic"] for p in pushed} == {"recordatorios"}


def test_reminder_tick_flushes_the_queue_and_commitments(tmp_path: Path) -> None:
    import asyncio

    from src.core.commitments import CommitmentService

    db = Database(tmp_path / "r.db")
    pushed: list[dict[str, Any]] = []
    db.add_notification_listener(pushed.append)
    clock = Clock(datetime(2026, 12, 18, 12, 0, tzinfo=UTC))
    settings = SimpleNamespace(quiet_hours="off", digest_times="12:30", max_push_per_day=10, timezone="UTC")
    policy = AttentionPolicy(db, settings=settings, clock=clock, tz="UTC")
    commitments = CommitmentService(db, attention=policy, clock=clock, timezone_name="UTC")
    commitments.record(text="Entregar el informe", due_at="2026-12-18T12:05:00")
    policy.notify(topic="correo", urgency=3, title="Correo", body="x")
    svc = _reminder_service(db)
    svc.set_attention(policy)
    svc.set_commitments(commitments)
    clock.now = datetime(2026, 12, 18, 12, 31, tzinfo=UTC)
    asyncio.run(svc.check_and_dispatch_due_items())
    titles = [p["title"] for p in pushed]
    assert any("Compromiso vencido" in t for t in titles)  # P2 alert pushed
    assert any(t.startswith("📋 Resumen") for t in titles)  # queued P3 released in the digest


def _engine(db: Database) -> Any:
    from src.core.autonomy import FleetAutonomyEngine

    return FleetAutonomyEngine(db=db)


def test_autonomy_alert_without_policy_is_legacy(tmp_path: Path) -> None:
    db = Database(tmp_path / "a.db")
    pushed: list[dict[str, Any]] = []
    db.add_notification_listener(pushed.append)
    pending: list[str] = []
    _engine(db)._emit_alert(
        event_key="auto:x", title="📩 Correo", body="De: Ana", kind="autonomy_gmail",
        pending_tg_messages=pending, topic="correo", urgency=2,
    )
    assert len(pushed) == 1 and pending == ["📩 Correo\n\nDe: Ana"] and pushed[0]["urgency"] == 0


def test_autonomy_alert_with_policy_delivers_now_and_defers_p3(tmp_path: Path) -> None:
    db = Database(tmp_path / "a.db")
    pushed: list[dict[str, Any]] = []
    db.add_notification_listener(pushed.append)
    clock = Clock(datetime(2026, 12, 18, 12, 0, tzinfo=UTC))
    settings = SimpleNamespace(quiet_hours="23:00-07:30", digest_times="18:00", max_push_per_day=10, timezone="UTC")
    policy = AttentionPolicy(db, settings=settings, clock=clock, tz="UTC")
    tg: list[str] = []
    policy.set_telegram_sender(tg.append)
    engine = _engine(db)
    engine.set_attention(policy)
    pending: list[str] = []
    engine._emit_alert(event_key="auto:a", title="📩 Correo", body="x", kind="autonomy_gmail",
                       pending_tg_messages=pending, topic="correo", urgency=2)
    engine._emit_alert(event_key="auto:b", title="✅ Entreno", body="y", kind="autonomy_workout",
                       pending_tg_messages=pending, topic="entrenos", urgency=3)
    assert pending == ["📩 Correo\n\nx"]  # P2 goes through the engine's own Telegram list
    assert len(pushed) == 1 and tg == []
    clock.now = datetime(2026, 12, 18, 18, 1, tzinfo=UTC)
    policy.flush_due()
    assert len(pushed) == 2 and pushed[1]["kind"] == "digest" and len(tg) == 1  # P3: digest, policy sends Telegram
    assert db.get_notification(1)["event_uid"] == "auto:a"


def test_expenses_and_gardening_helpers(tmp_path: Path) -> None:
    from src.core.expenses_autofill import ExpenseAutofillService
    from src.core.vault_gardening import VaultGardenerService

    db = Database(tmp_path / "e.db")
    pushed: list[dict[str, Any]] = []
    db.add_notification_listener(pushed.append)
    expenses = ExpenseAutofillService(db, finance_service=SimpleNamespace(), timezone_name="UTC")
    gardener = object.__new__(VaultGardenerService)
    gardener.db = db
    expenses._notify("Gastos sin apuntar", "b", 2)
    gardener._notify(topic="diario", title="🌙 Resumen", body="b", kind="sleep_cycle", event_uid="e1", link_path="")
    assert len(pushed) == 2 and all(p["urgency"] == 0 for p in pushed)  # legacy: straight to inbox + push

    clock = Clock(datetime(2026, 12, 18, 12, 0, tzinfo=UTC))
    settings = SimpleNamespace(quiet_hours="23:00-07:30", digest_times="18:00", max_push_per_day=10, timezone="UTC")
    policy = AttentionPolicy(db, settings=settings, clock=clock, tz="UTC")
    expenses.set_attention(policy)
    gardener.set_attention(policy)
    expenses._notify("Gastos sin apuntar", "b2", 2)  # P2 -> push
    expenses._notify("¿Gastos de hoy?", "b3", 3)  # P3 -> queued
    gardener._notify(topic="diario", title="🌙 Resumen 2", body="b", kind="sleep_cycle", event_uid="e2", link_path="")  # P4
    assert len(pushed) == 3
    rows = {r["title"]: r for r in db.list_notifications()["notifications"]}
    assert rows["🌙 Resumen 2"]["urgency"] == 4 and rows["¿Gastos de hoy?"]["urgency"] == 3
    assert len(policy.pending()) == 1


def test_arrival_prompt_with_and_without_policy(tmp_path: Path) -> None:
    from src.core import user_location
    from src.core.location_prompts import TravelArrivalPrompt

    db = Database(tmp_path / "l.db")
    user_location.configure(db)
    try:
        user_location._persist({"city": "Cork", "timezone": "Europe/Dublin", "latitude": 1.0, "longitude": 1.0, "source": "t"})
        landed = datetime(2026, 12, 15, 21, 0, tzinfo=UTC)

        class Cal:
            def list_events(self, **_: Any) -> dict[str, Any]:
                return {"events": [{"id": "ev1", "title": "Vuelo: Cork - Málaga (FR1)", "start": "2026-12-15T18:00:00+00:00",
                                    "end": "2026-12-15T20:00:00+00:00"}]}

        pushed: list[dict[str, Any]] = []
        db.add_notification_listener(pushed.append)
        legacy = TravelArrivalPrompt(db, Cal(), now_fn=lambda: landed).check()
        assert len(legacy) == 1 and legacy[0]["title"].startswith("📍") and len(pushed) == 1

        db2 = Database(tmp_path / "l2.db")
        user_location.configure(db2)
        user_location._persist({"city": "Cork", "timezone": "Europe/Dublin", "latitude": 1.0, "longitude": 1.0, "source": "t"})
        settings = SimpleNamespace(quiet_hours="off", digest_times="09:00", max_push_per_day=10, timezone="UTC")
        policy = AttentionPolicy(db2, settings=settings, clock=lambda: landed, tz="UTC")
        prompt = TravelArrivalPrompt(db2, Cal(), now_fn=lambda: landed)
        prompt.set_attention(policy)
        created = prompt.check()
        assert len(created) == 1 and created[0]["title"].startswith("📍") and created[0]["urgency"] == 2
        assert created[0]["topic"] == "ubicacion"
    finally:
        user_location.reset()
