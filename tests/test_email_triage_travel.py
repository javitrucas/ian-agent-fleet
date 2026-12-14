"""Gmail triage rules + mute-sender feedback, and travel bookings from email -> calendar + reminders."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from src.core.email_triage import classify_email
from src.core.travel_email import (
    EXTRACTION_SYSTEM,
    find_duplicate_event,
    is_travel_booking_candidate,
    parse_extraction,
)
from src.factory import build_app_container
from src.interfaces.web_api import create_web_app
from src.tools.gmail_api import GmailService
from tests.test_autonomy_engine import _make_settings

DUBLIN = ZoneInfo("Europe/Dublin")
MADRID = ZoneInfo("Europe/Madrid")


def _mail(mid: str, sender: str, subject: str, *, snippet: str = "", body: str = "", unread: bool = True,
          labels: list[str] | None = None, list_unsubscribe: bool = False) -> dict[str, Any]:
    return {
        "id": mid,
        "thread_id": f"thr_{mid}",
        "from": sender,
        "to": "javi@example.com",
        "subject": subject,
        "date": "Mon, 14 Dec 2026 09:00:00 +0000",
        "unread": unread,
        "snippet": snippet or subject,
        "body": body or snippet or subject,
        "labels": labels if labels is not None else ["INBOX", "UNREAD", "CATEGORY_UPDATES"],
        "list_unsubscribe": list_unsubscribe,
    }


ALIEXPRESS = "AliExpress <aeug-new-item-alert29@newarrival.aliexpress.com>"
RYANAIR_MKT = "Ryanair <marketing@marketing.ryanairemail.com>"
RYANAIR_SVC = "Ryanair <service@service.ryanairemail.com>"
VINTED = "Team Vinted <no-reply@vinted.es>"
REVOLUT = "Revolut <no-reply@revolut.com>"
LINKEDIN = "LinkedIn <notifications-noreply@linkedin.com>"

# Real notifications from production (Dec 2026) and what they should become.
REAL_EXAMPLES: list[tuple[dict[str, Any], str]] = [
    (_mail("ae1", ALIEXPRESS, "Envío local sin cargos de importación", list_unsubscribe=True), "skip"),
    (_mail("ae2", ALIEXPRESS, "Sin aranceles. Sin tasas. Sin preocupaciones.", list_unsubscribe=True), "skip"),
    (_mail("rm1", RYANAIR_MKT, "C4N9YJ | Antes de tu vuelo a Malaga ✈️", list_unsubscribe=True), "skip"),
    (_mail("rm2", RYANAIR_MKT, "C4N9YJ | Tu viaje a Malaga está a la vuelta de la esquina"), "skip"),
    (_mail("vi1", VINTED, "New offer for Tommy Hilfiger jumper"), "skip"),
    (_mail("vi2", VINTED, "Your offer was declined for Tommy Hilfiger jumper"), "skip"),
    (_mail("li1", LINKEDIN, "Javi, you appeared in 12 searches this week", labels=["INBOX", "UNREAD", "IMPORTANT"]), "skip"),
    (_mail("li2", "LinkedIn <messages-noreply@linkedin.com>", "Ana te ha enviado un mensaje nuevo"), "skip"),
    (_mail("rv1", REVOLUT, "Has enviado 825 € a Jeremy Canty / Thomas Lally 💸", list_unsubscribe=True), "important"),
    # Real and useful, but the travel workflow owns it: no duplicate generic alert.
    (_mail("rs1", RYANAIR_SVC, "C4N9YJ | Realiza el check-in online para tu vuelo"), "skip"),
]


@pytest.mark.parametrize(("msg", "expected"), REAL_EXAMPLES, ids=[m["id"] for m, _ in REAL_EXAMPLES])
def test_triage_rules_on_real_examples(msg: dict[str, Any], expected: str) -> None:
    assert classify_email(msg).decision == expected


def test_triage_rules_keep_high_signal_and_humans() -> None:
    assert classify_email(_mail("h1", "Ana García <ana.garcia@gmail.com>", "¿Cenamos el sábado?", labels=["INBOX", "UNREAD", "CATEGORY_PERSONAL"])).decision == "important"
    assert classify_email(_mail("h2", "AEAT <notificaciones@agenciatributaria.gob.es>", "Nueva notificación electrónica de Hacienda")).decision == "important"
    assert classify_email(_mail("h3", "Clínica Dental <citas@clinicadental.es>", "Confirmación de tu cita del jueves")).decision == "important"
    # Gmail's own categories are never worth a push.
    assert classify_email(_mail("p1", "Ana <ana@gmail.com>", "Hola", labels=["CATEGORY_PROMOTIONS"])).reason == "gmail_category"
    # With the travel workflow off, the Ryanair check-in mail is no longer swallowed as "travel".
    assert classify_email(REAL_EXAMPLES[-1][0], travel_workflow_enabled=False).reason != "travel_workflow"


def _container_with_mail(tmp_path: Path, messages: list[dict[str, Any]], llm_fn: Any = None):
    container = build_app_container(_make_settings(tmp_path))
    gmail = GmailService(use_mock=True)
    gmail._mock_messages = messages
    engine = container.autonomy_engine
    engine.gmail_service = gmail
    engine.llm_fn = llm_fn
    return container, engine


def test_triage_engine_only_notifies_useful_mail_and_is_idempotent(tmp_path: Path) -> None:
    container, engine = _container_with_mail(tmp_path, [m for m, _ in REAL_EXAMPLES])
    res = engine.triage_important_emails(force=False)
    assert [n["id"] for n in res["notified"]] == ["rv1"]
    assert res["skipped"]["rs1"] == "travel_workflow"
    assert res["skipped"]["ae1"] == "junk_domain"
    assert res["skipped"]["rm1"] == "marketing_sender"

    titles = [n["title"] for n in container.db.list_notifications(50)["notifications"]]
    assert titles == ["📩 Correo importante: Has enviado 825 € a Jeremy Canty / Thomas Lally 💸"]
    assert engine.triage_important_emails(force=False)["notified_count"] == 0


def test_mute_sender_from_notification_learning_loop(tmp_path: Path) -> None:
    ana = "Ana García <Ana.Garcia@gmail.com>"
    container, engine = _container_with_mail(tmp_path, [_mail("a1", ana, "¿Cenamos el sábado?", labels=["INBOX", "UNREAD", "CATEGORY_PERSONAL"])])
    assert engine.triage_important_emails(force=False)["notified_count"] == 1
    notif = container.db.list_notifications(10)["notifications"][0]
    assert notif["kind"] == "autonomy_gmail"
    assert notif["event_uid"] == "auto:gmail:important:a1"

    client = TestClient(create_web_app(container))
    res = client.post(f"/api/notifications/{notif['id']}/mute-sender")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["muted"] == {"pattern": "ana.garcia@gmail.com", "kind": "address", "display": "Ana García"}
    assert body["notifications"][0]["is_read"]
    assert client.get("/api/muted-senders").json()["muted_senders"][0]["pattern"] == "ana.garcia@gmail.com"

    # A new mail from the muted sender is skipped; other senders still get through.
    engine.gmail_service._mock_messages = [
        _mail("a2", ana, "Otra cosa importante", labels=["INBOX", "UNREAD", "CATEGORY_PERSONAL"]),
        _mail("b1", "Luis <luis@gmail.com>", "Te llamo luego", labels=["INBOX", "UNREAD", "CATEGORY_PERSONAL"]),
    ]
    res2 = engine.triage_important_emails(force=False)
    assert [n["id"] for n in res2["notified"]] == ["b1"]
    assert res2["skipped"]["a2"] == "muted_sender"

    # Only mail notifications can be muted; unknown ids are 404.
    other = container.db.create_notification(title="x", body="y", kind="reminder")
    assert client.post(f"/api/notifications/{other['id']}/mute-sender").status_code == 400
    assert client.post("/api/notifications/999999/mute-sender").status_code == 404
    # Undo.
    assert client.delete("/api/muted-senders/ana.garcia@gmail.com").status_code == 200
    assert not engine.muted_senders.is_muted("ana.garcia@gmail.com")


def test_mute_by_domain(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))
    store = container.autonomy_engine.muted_senders
    store.mute("Shop <ventas@mail.tienda.com>", scope="domain")
    assert store.is_muted("otra@mail.tienda.com")
    assert store.is_muted("x@sub.mail.tienda.com")
    assert not store.is_muted("x@tienda.com")


def test_triage_llm_tiebreaker_is_optional_and_cached(tmp_path: Path) -> None:
    ambiguous = _mail("amb1", "Banco Ejemplo <avisos@bancoejemplo.es>", "Actualización de tus condiciones",
                      labels=["INBOX", "UNREAD", "IMPORTANT", "CATEGORY_UPDATES"])
    assert classify_email(ambiguous).decision == "ambiguous"

    # Without an LLM the ambiguous mail is dropped (no noise).
    _container, engine = _container_with_mail(tmp_path / "a", [ambiguous])
    assert engine.triage_important_emails(force=False)["notified_count"] == 0

    calls: list[str] = []

    def fake_llm(system: str, text: str, max_tokens: int) -> str:
        calls.append(text)
        return '{"important": true}'

    _container, engine = _container_with_mail(tmp_path / "b", [ambiguous], llm_fn=fake_llm)
    assert engine.triage_important_emails(force=False)["notified"][0]["reason"] == "llm_tiebreaker"
    assert engine.triage_important_emails(force=True)["notified"][0]["reason"] == "llm_tiebreaker_cached"
    assert len(calls) == 1


# ---------------------------------------------------------------------------
# Travel bookings from email
# ---------------------------------------------------------------------------


def _flight_json(dep: datetime, arr: datetime, *, number: str = "FR7735", ref: str = "C4N9YJ",
                 checkin_opens: str = "") -> str:
    return json.dumps(
        {
            "is_booking": True,
            "segments": [
                {
                    "type": "flight", "carrier": "Ryanair", "number": number, "from": "Cork", "to": "Málaga",
                    "from_detail": "Aeropuerto de Cork", "to_detail": "Aeropuerto de Málaga",
                    "departure": dep.isoformat(), "arrival": arr.isoformat(), "booking_ref": ref,
                    "terminal": "T1", "checkin_opens": checkin_opens,
                }
            ],
        }
    )


def _future_flight(days: int = 3) -> tuple[datetime, datetime]:
    base = datetime.now(DUBLIN) + timedelta(days=days)
    dep = base.replace(hour=18, minute=20, second=0, microsecond=0)
    arr = (dep + timedelta(hours=3, minutes=15)).astimezone(MADRID)
    return dep, arr


def test_parse_extraction_builds_title_key_and_times() -> None:
    dep, arr = _future_flight()
    segs = parse_extraction("```json\n" + _flight_json(dep, arr) + "\n```", fallback_tz=MADRID)
    assert len(segs) == 1
    seg = segs[0]
    assert seg.title() == "Vuelo: Cork - Málaga (FR7735)"
    assert seg.dedup_key() == f"travel:seg:flight:FR7735:{dep.date().isoformat()}"
    start, end = seg.start_end()
    assert datetime.fromisoformat(start) == dep and datetime.fromisoformat(end) == arr
    assert "Reserva: C4N9YJ" in seg.description("x") and "Terminal: T1" in seg.description("x")

    # Naive times are local to each airport (Cork = Dublin time, Málaga = Madrid time).
    naive = json.loads(_flight_json(dep, arr))
    naive["segments"][0]["departure"] = "2026-12-15T18:20:00"
    naive["segments"][0]["arrival"] = "2026-12-15T22:35:00"
    seg2 = parse_extraction(json.dumps(naive), fallback_tz=MADRID)[0]
    assert seg2.departure.utcoffset() == timedelta(0)
    assert seg2.arrival.utcoffset() == timedelta(hours=1)

    assert parse_extraction('{"is_booking": false, "segments": []}', fallback_tz=MADRID) == []
    assert parse_extraction("no json here", fallback_tz=MADRID) == []
    assert parse_extraction('{"is_booking": true, "segments": [{"type": "flight"}]}', fallback_tz=MADRID) == []


def test_travel_candidate_filter() -> None:
    assert is_travel_booking_candidate({"from": RYANAIR_SVC, "subject": "C4N9YJ | Realiza el check-in online para tu vuelo"})
    assert is_travel_booking_candidate({"from": "Renfe <venta@renfe.es>", "subject": "Confirmación de compra de billete"})
    assert not is_travel_booking_candidate({"from": RYANAIR_MKT, "subject": "C4N9YJ | Antes de tu vuelo a Malaga ✈️"})
    assert not is_travel_booking_candidate({"from": "Ana <ana@gmail.com>", "subject": "Fotos del viaje"})


def test_find_duplicate_event_matches_number_or_similar_title() -> None:
    dep, arr = _future_flight()
    seg = parse_extraction(_flight_json(dep, arr), fallback_tz=MADRID)[0]
    assert find_duplicate_event(seg, [{"id": "1", "title": "Vuelo: Cork - Málaga (FR7735)"}])
    assert find_duplicate_event(seg, [{"id": "2", "title": "✈️ a Málaga", "description": "vuelo FR 7735"}])
    assert find_duplicate_event(seg, [{"id": "3", "title": "Vuelo Cork Malaga"}])
    assert find_duplicate_event(seg, [{"id": "4", "title": "Comida con Marta"}, {"id": "5", "title": "Vuelo FR77351"}]) is None
    # The same-day return flight or another flight on the same route is not a duplicate.
    assert find_duplicate_event(seg, [{"id": "6", "title": "Vuelo: Málaga - Cork (FR7736)"}]) is None
    assert find_duplicate_event(seg, [{"id": "7", "title": "Vuelo: Cork - Málaga (FR7799)"}]) is None
    assert find_duplicate_event(seg, [{"id": "8", "title": "Vuelta Malaga Cork"}]) is None


def _ryanair_booking_mails() -> list[dict[str, Any]]:
    return [
        _mail("t1", RYANAIR_SVC, "C4N9YJ | Confirmación de tu reserva", unread=False, body="Reserva C4N9YJ FR7735 Cork - Málaga"),
        _mail("t2", RYANAIR_SVC, "C4N9YJ | Realiza el check-in online para tu vuelo", body="Check-in FR7735"),
        _mail("t3", RYANAIR_SVC, "C4N9YJ | Tu viaje a Malaga está a la vuelta de la esquina", body="FR7735 pronto"),
        _mail("t4", RYANAIR_MKT, "C4N9YJ | Antes de tu vuelo a Malaga ✈️", body="Añade un coche de alquiler"),
        _mail("t5", "Ana <ana@gmail.com>", "Fotos del viaje", body="Mira"),
    ]


def _fake_extractor(dep: datetime, arr: datetime, calls: list[str]):
    def fake_llm(system: str, text: str, max_tokens: int) -> str:
        if system != EXTRACTION_SYSTEM:  # the triage tiebreaker shares the same callable
            return '{"important": false}'
        calls.append(text)
        return _flight_json(dep, arr)

    return fake_llm


def _calendar_events(container, dep: datetime) -> list[dict[str, Any]]:
    return container.calendar_service.list_events(
        start_iso=(dep - timedelta(days=1)).isoformat(), end_iso=(dep + timedelta(days=1)).isoformat(), max_results=50
    )["events"]


def test_travel_creates_one_event_per_segment_with_reminders_and_notification(tmp_path: Path) -> None:
    dep, arr = _future_flight()
    calls: list[str] = []
    container, engine = _container_with_mail(tmp_path, _ryanair_booking_mails(), llm_fn=_fake_extractor(dep, arr, calls))

    res = engine.sync_travel_from_email(force=False)
    assert res["status"] == "ok"
    assert res["added_count"] == 1
    # Marketing and personal mail never reach the LLM; the 3 booking mails do.
    assert len(calls) == 3

    flights = [e for e in _calendar_events(container, dep) if "FR7735" in e["title"]]
    assert len(flights) == 1
    ev = flights[0]
    assert ev["title"] == "Vuelo: Cork - Málaga (FR7735)"
    assert datetime.fromisoformat(ev["start"]) == dep
    assert "Reserva: C4N9YJ" in ev["description"]
    assert ev["location"] == "Aeropuerto de Cork (T1)"

    reminders = {r["title"]: r for r in container.db.list_reminders("pending")}
    leave = reminders["Sal hacia el aeropuerto (FR7735 Cork → Málaga)"]
    checkin = reminders["Haz el check-in online (FR7735 Cork → Málaga)"]
    assert datetime.fromisoformat(leave["due_at"]) == dep - timedelta(hours=2, minutes=30)
    assert datetime.fromisoformat(checkin["due_at"]) == dep - timedelta(hours=24)
    assert leave["notify_before_minutes"] == 0

    notifs = [n for n in container.db.list_notifications(50)["notifications"] if n["kind"] == "autonomy_travel"]
    assert len(notifs) == 1
    assert notifs[0]["title"] == "✈️ Vuelo añadido al calendario"
    assert "Cork → Málaga · FR7735" in notifs[0]["body"]
    assert "Reserva C4N9YJ" in notifs[0]["body"]
    assert "Te aviso:" in notifs[0]["body"]


def test_travel_is_idempotent_across_ticks(tmp_path: Path) -> None:
    dep, arr = _future_flight()
    calls: list[str] = []
    container, engine = _container_with_mail(tmp_path, _ryanair_booking_mails(), llm_fn=_fake_extractor(dep, arr, calls))
    engine.scheduled_externally = False  # exercise the legacy loop path (normally the schedule runs it)

    import asyncio

    first = asyncio.run(engine.run_tick(now_monotonic=1000.0))
    assert first["executed"]["travel_email"]["added_count"] == 1
    # Not due yet: the travel workflow runs every 15 min.
    assert "travel_email" not in asyncio.run(engine.run_tick(now_monotonic=1100.0))["executed"]
    second = asyncio.run(engine.run_tick(now_monotonic=1000.0 + 901))
    assert second["executed"]["travel_email"]["added_count"] == 0
    assert len(calls) == 3  # processed emails are never re-read by the LLM

    # Even a forced manual trigger can't duplicate events or reminders.
    forced = asyncio.run(engine.trigger("travel", force=True))
    assert forced["results"]["travel_email"]["added_count"] == 0
    assert len([e for e in _calendar_events(container, dep) if "FR7735" in e["title"]]) == 1
    assert len(container.db.list_reminders("pending")) == 2
    assert len([n for n in container.db.list_notifications(50)["notifications"] if n["kind"] == "autonomy_travel"]) == 1


def test_travel_does_not_duplicate_event_created_by_hand(tmp_path: Path) -> None:
    dep, arr = _future_flight()
    calls: list[str] = []
    container, engine = _container_with_mail(tmp_path, _ryanair_booking_mails(), llm_fn=_fake_extractor(dep, arr, calls))
    manual = container.calendar_service.create_event(
        title="Vuelo: Cork - Málaga (FR7735)",
        start_iso=dep.astimezone(MADRID).isoformat(),
        end_iso=(dep + timedelta(hours=3)).astimezone(MADRID).isoformat(),
        allow_overlap=True,
    )["event"]

    res = engine.sync_travel_from_email(force=False)
    assert res["added_count"] == 0
    assert res["already_in_calendar"][0]["calendar_event_id"] == manual["id"]
    assert len([e for e in _calendar_events(container, dep) if "FR7735" in e["title"]]) == 1

    # Reminders are still useful; the notification says it was already there.
    assert len(container.db.list_reminders("pending")) == 2
    notif = [n for n in container.db.list_notifications(50)["notifications"] if n["kind"] == "autonomy_travel"]
    assert len(notif) == 1
    assert notif[0]["title"] == "⏰ Recordatorios para tu vuelo FR7735"
    assert "Ya lo tenías en el calendario" in notif[0]["body"]


def test_travel_reminders_skip_past_times_and_use_checkin_opening(tmp_path: Path) -> None:
    # Departure in 2 hours: leaving 2h30 before and the 24h check-in are already past.
    dep = (datetime.now(DUBLIN) + timedelta(hours=2)).replace(second=0, microsecond=0)
    arr = dep + timedelta(hours=3)
    soon = [_mail("s1", RYANAIR_SVC, "AB12CD | Confirmación de tu reserva")]
    container, engine = _container_with_mail(tmp_path / "soon", soon, llm_fn=_fake_extractor(dep, arr, []))
    assert engine.sync_travel_from_email()["added_count"] == 1
    assert container.db.list_reminders("pending") == []

    # A train with an explicit check-in opening time gets both reminders (45 min before).
    tdep = (datetime.now(MADRID) + timedelta(days=5)).replace(hour=9, minute=0, second=0, microsecond=0)
    opens = tdep - timedelta(hours=48)
    train = {
        "is_booking": True,
        "segments": [{
            "type": "train", "carrier": "Renfe", "number": "AVE 03123", "from": "Madrid", "to": "Granada",
            "departure": tdep.isoformat(), "arrival": (tdep + timedelta(hours=3, minutes=20)).isoformat(),
            "booking_ref": "X7Y8Z9", "checkin_opens": opens.isoformat(),
        }],
    }
    mails = [_mail("r1", "Renfe <venta@renfe.es>", "Confirmación de compra de billete")]
    container, engine = _container_with_mail(tmp_path / "train", mails, llm_fn=lambda *_: json.dumps(train))
    res = engine.sync_travel_from_email()
    assert res["added"][0]["title"] == "Tren: Madrid - Granada (AVE 03123)"
    due = {r["title"]: datetime.fromisoformat(r["due_at"]) for r in container.db.list_reminders("pending")}
    assert due["Sal hacia la estación (AVE 03123 Madrid → Granada)"] == tdep - timedelta(minutes=45)
    assert due["Haz el check-in online (AVE 03123 Madrid → Granada)"] == opens
    notif = container.db.list_notifications(10)["notifications"][0]
    assert notif["title"] == "🚆 Tren añadido al calendario"


def test_travel_hotel_is_all_day_without_reminders(tmp_path: Path) -> None:
    ci = (datetime.now(MADRID) + timedelta(days=10)).date()
    hotel = {"is_booking": True, "segments": [{
        "type": "hotel", "carrier": "Booking.com", "name": "Hotel Alhambra Palace", "address": "Plaza Arquitecto García de Paredes 1, Granada",
        "check_in": ci.isoformat(), "check_out": (ci + timedelta(days=2)).isoformat(), "check_in_time": "15:00", "booking_ref": "4455667788",
    }]}
    mails = [_mail("h1", "Booking.com <noreply@booking.com>", "Tu reserva en Hotel Alhambra Palace está confirmada")]
    container, engine = _container_with_mail(tmp_path, mails, llm_fn=lambda *_: json.dumps(hotel))
    res = engine.sync_travel_from_email()
    assert res["added"][0]["title"] == "Hotel: Hotel Alhambra Palace"
    assert res["added"][0]["start_iso"] == ci.isoformat()
    assert container.db.list_reminders("pending") == []
    assert container.db.list_notifications(5)["notifications"][0]["title"] == "🏨 Alojamiento añadido al calendario"


def test_travel_round_trip_same_day_creates_two_events(tmp_path: Path) -> None:
    dep, arr = _future_flight()
    back_dep = arr.replace(hour=23, minute=0)
    back_arr = (back_dep + timedelta(hours=3)).astimezone(DUBLIN)
    data = json.loads(_flight_json(dep, arr))
    data["segments"].append({**data["segments"][0], "number": "FR7736", "from": "Málaga", "to": "Cork",
                             "from_detail": "", "to_detail": "", "departure": back_dep.isoformat(),
                             "arrival": back_arr.isoformat()})
    mails = [_mail("rt1", RYANAIR_SVC, "C4N9YJ | Confirmación de tu reserva")]
    container, engine = _container_with_mail(tmp_path, mails, llm_fn=lambda *_: json.dumps(data))
    res = engine.sync_travel_from_email()
    assert [a["title"] for a in res["added"]] == ["Vuelo: Cork - Málaga (FR7735)", "Vuelo: Málaga - Cork (FR7736)"]


def test_travel_llm_failure_retries_next_tick(tmp_path: Path) -> None:
    dep, arr = _future_flight()
    state = {"fail": True}

    def flaky(system: str, text: str, max_tokens: int) -> str:
        if state["fail"]:
            raise RuntimeError("503")
        return _flight_json(dep, arr)

    mails = [_mail("f1", RYANAIR_SVC, "C4N9YJ | Confirmación de tu reserva")]
    _container, engine = _container_with_mail(tmp_path, mails, llm_fn=flaky)
    assert engine.sync_travel_from_email()["added_count"] == 0
    state["fail"] = False
    assert engine.sync_travel_from_email()["added_count"] == 1


def test_travel_works_in_mock_mode_without_llm(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))
    engine = container.autonomy_engine
    assert engine.llm_fn is None  # mock mode: rule-based extraction
    # Move the mock Iberia flight to the future so the test doesn't depend on today's date.
    day = (datetime.now(MADRID) + timedelta(days=4)).date()
    months = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre",
              "octubre", "noviembre", "diciembre"]
    iberia = engine.gmail_service._mock_messages[0]
    iberia["body"] = iberia["body"].replace("15 de diciembre de 2026", f"{day.day} de {months[day.month - 1]} de {day.year}")

    res = engine.sync_travel_from_email()
    assert res["added_count"] == 1, res
    added = res["added"][0]
    assert added["title"] == "Vuelo: Madrid - Londres (IB3166)"
    start = datetime.fromisoformat(added["start_iso"])
    assert (start.hour, start.minute) == (10, 30)
    assert start.utcoffset() == MADRID.utcoffset(start.replace(tzinfo=None))
    assert {r["title"] for r in added["reminders"]} == {
        "Sal hacia el aeropuerto (IB3166 Madrid → Londres)",
        "Haz el check-in online (IB3166 Madrid → Londres)",
    }
    # The generic important-mail alert no longer duplicates the flight email.
    gm = engine.triage_important_emails(force=False)
    assert gm["notified_count"] == 0
    assert engine.sync_travel_from_email()["added_count"] == 0


def test_travel_flag_in_config_and_tick(tmp_path: Path) -> None:
    import asyncio

    container = build_app_container(_make_settings(tmp_path))
    assert container.db.get_autonomy_config()["travel_from_email"] is True
    client = TestClient(create_web_app(container))
    patched = client.patch("/api/autonomy", json={"travel_from_email": False}).json()
    assert patched["config"]["travel_from_email"] is False
    tick = asyncio.run(container.autonomy_engine.run_tick(now_monotonic=5000.0))
    assert "travel_email" not in tick["executed"]
    assert container.autonomy_engine.sync_travel_from_email()["status"] == "disabled"


def test_mock_gmail_query_evaluator_understands_operators() -> None:
    gmail = GmailService(use_mock=True)
    ids = lambda q: [m["id"] for m in gmail.search_emails(query=q)["messages"]]  # noqa: E731
    assert ids("hyrox") == ["msg_mock_002"]
    assert ids("newer_than:2d -category:promotions") == ["msg_mock_001", "msg_mock_002", "msg_mock_003"]
    assert ids("{from:ryanair from:iberia}") == ["msg_mock_001"]
    assert ids("from:hetzner OR from:hyrox") == ["msg_mock_002", "msg_mock_003"]
    assert ids('subject:"confirmación vuelo"') == ["msg_mock_001"]
    assert ids("-from:iberia factura") == ["msg_mock_003"]
    msg = gmail.search_emails(query="vuelo")["messages"][0]
    assert "IMPORTANT" in msg["labels"] and msg["list_unsubscribe"] is False
