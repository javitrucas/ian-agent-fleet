"""Tests for spaced-repetition flashcards: scheduler, caps, dedupe, stats, audio, API, agent and Telegram flow."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.core.database import Database
from src.core.flashcards import FlashcardService, format_interval, normalize_text
from src.interfaces.api_flashcards import build_flashcards_router
from src.interfaces.telegram_flashcards import (
    CALLBACK_PATTERN,
    FlashcardTelegramHandlers,
    _answer_keyboard,
    _front_keyboard,
    flashcards_schedule_hook,
    send_review_prompt,
    start_keyboard,
)


class Clock:
    def __init__(self, start: datetime) -> None:
        self.t = start

    def __call__(self) -> datetime:
        return self.t

    def advance(self, **kw: float) -> None:
        self.t = self.t + timedelta(**kw)


class FakeTTS:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    async def __call__(self, text: str, voice: str) -> bytes:
        self.calls.append((text, voice))
        return b"ID3-fake-mp3:" + text.encode()


@pytest.fixture()
def clock() -> Clock:
    # 10:00 Madrid time (UTC+1 in December)
    return Clock(datetime(2026, 12, 11, 9, 0, tzinfo=timezone.utc))


@pytest.fixture()
def tts() -> FakeTTS:
    return FakeTTS()


@pytest.fixture()
def svc(tmp_path: Path, clock: Clock, tts: FakeTTS) -> FlashcardService:
    db = Database(tmp_path / "fc.db")
    return FlashcardService(db, "Europe/Madrid", tmp_path / "data", tts_factory=tts, now_fn=clock, enable_fuzz=False)


def _deck_with(svc: FlashcardService, n: int = 3, name: str = "Francés - Casa") -> int:
    deck = svc.create_deck(name, language="fr")
    cards = [{"front": f"le mot {i}", "back": f"la palabra {i}"} for i in range(n)]
    svc.add_cards(deck["id"], cards)
    return deck["id"]


# ---------------------------------------------------------------- scheduler
def test_learning_steps_and_graduation(svc: FlashcardService, clock: Clock) -> None:
    deck_id = _deck_with(svc, 1)
    card = svc.list_cards(deck_id)[0]
    assert svc.preview_intervals(card) == {"again": "1 min", "hard": "6 min", "good": "10 min", "easy": "4 d"}

    res = svc.review(card["id"], "good")
    assert res["card"]["state"] == "learning" and res["card"]["learning_step"] == 1
    assert res["next_in"] == "10 min"
    card = res["card"]
    assert svc.preview_intervals(card) == {"again": "1 min", "hard": "10 min", "good": "1 d", "easy": "4 d"}

    res = svc.review(card["id"], "again")
    assert res["card"]["state"] == "learning" and res["card"]["learning_step"] == 0

    svc.review(card["id"], "good")
    res = svc.review(card["id"], "good")
    assert res["card"]["state"] == "review"
    assert res["card"]["interval_days"] == 1.0
    assert res["card"]["ease"] == 2.5
    assert res["card"]["reps"] == 4


def test_easy_on_new_graduates_to_four_days(svc: FlashcardService) -> None:
    card = svc.list_cards(_deck_with(svc, 1))[0]
    res = svc.review(card["id"], "easy")
    assert res["card"]["state"] == "review" and res["card"]["interval_days"] == 4.0
    assert res["next_in"] == "4 d"


def _review_card(svc: FlashcardService, ivl: float = 10.0, ease: float = 2.5) -> dict:
    card = svc.list_cards(_deck_with(svc, 1, name=f"d{ivl}{ease}"))[0]
    return {**card, "state": "review", "interval_days": ivl, "ease": ease}


def test_review_grades_math(svc: FlashcardService) -> None:
    card = _review_card(svc)
    again = svc.schedule(card, "again")
    assert again.state == "relearning" and again.interval_days == 5 and again.lapses == 1
    assert again.ease == pytest.approx(2.3) and again.due_in_minutes == 10

    hard = svc.schedule(card, "hard")
    assert hard.state == "review" and hard.interval_days == 12 and hard.ease == pytest.approx(2.35)

    good = svc.schedule(card, "good")
    assert good.interval_days == 25 and good.ease == 2.5

    easy = svc.schedule(card, "easy")
    assert easy.interval_days == round(10 * 2.5 * 1.3) and easy.ease == pytest.approx(2.65)

    assert svc.preview_intervals(card) == {"again": "10 min", "hard": "12 d", "good": "25 d", "easy": "1,1 mes"}


def test_ease_floor_and_min_interval(svc: FlashcardService) -> None:
    card = _review_card(svc, ivl=1.0, ease=1.35)
    again = svc.schedule(card, "again")
    assert again.ease == 1.3 and again.interval_days == 1
    hard = svc.schedule(card, "hard")
    assert hard.ease == 1.3 and hard.interval_days == 2  # always > previous interval
    assert svc.schedule(card, "good").interval_days >= 3


def test_relearning_graduates_back(svc: FlashcardService) -> None:
    card = {**_review_card(svc), "state": "relearning", "interval_days": 5.0, "learning_step": 0}
    assert svc.schedule(card, "again").due_in_minutes == 10
    assert svc.schedule(card, "hard").state == "relearning"
    good = svc.schedule(card, "good")
    assert good.state == "review" and good.interval_days == 5
    assert svc.schedule(card, "easy").interval_days == 6


def test_review_persists_lapse(svc: FlashcardService, clock: Clock) -> None:
    card = svc.list_cards(_deck_with(svc, 1))[0]
    svc.review(card["id"], "easy")  # review, 4 d
    clock.advance(days=4)
    res = svc.review(card["id"], "again")
    assert res["card"]["state"] == "relearning" and res["card"]["lapses"] == 1
    assert res["card"]["interval_days"] == 2


def test_fuzz_is_deterministic_and_bounded(tmp_path: Path, clock: Clock) -> None:
    svc = FlashcardService(Database(tmp_path / "z.db"), "Europe/Madrid", tmp_path, now_fn=clock, enable_fuzz=True)
    card = {**_review_card(svc, ivl=20.0), "reps": 5}
    a = svc.schedule(card, "good").interval_days
    b = svc.schedule(card, "good").interval_days
    assert a == b
    assert 48 <= a <= 52
    small = {**card, "interval_days": 1.0}
    assert svc.schedule(small, "hard").interval_days == 2  # < 3 d: no fuzz


def test_invalid_grade(svc: FlashcardService) -> None:
    card = svc.list_cards(_deck_with(svc, 1))[0]
    with pytest.raises(ValueError):
        svc.review(card["id"], "perfect")


def test_format_interval() -> None:
    assert format_interval(0.5) == "<1 min"
    assert format_interval(10) == "10 min"
    assert format_interval(180) == "3 h"
    assert format_interval(1440 * 4) == "4 d"


# ---------------------------------------------------------------- caps / due / dedupe
def test_new_card_daily_cap_with_timezone(tmp_path: Path, tts: FakeTTS) -> None:
    # 23:30 Madrid on Dec 11 == 22:30 UTC
    clock = Clock(datetime(2026, 12, 11, 22, 30, tzinfo=timezone.utc))
    svc = FlashcardService(Database(tmp_path / "c.db"), "Europe/Madrid", tmp_path, tts_factory=tts, now_fn=clock, enable_fuzz=False)
    deck_id = _deck_with(svc, 10)
    due = svc.due_cards(deck_id, new_limit_per_day=3)
    assert len(due) == 3 and all(c["state"] == "new" for c in due)
    for c in due:
        svc.review(c["id"], "easy")
    assert svc.due_cards(deck_id, new_limit_per_day=3) == []
    assert svc.stats(deck_id, new_limit_per_day=3)["new_available_today"] == 0

    # 00:10 Madrid on Dec 12 == 23:10 UTC Dec 11: a new local day although UTC is still Dec 11
    clock.advance(minutes=40)
    assert len(svc.due_cards(deck_id, new_limit_per_day=3)) == 3


def test_due_order_learning_then_review_then_new(svc: FlashcardService, clock: Clock) -> None:
    deck_id = _deck_with(svc, 4)
    cards = svc.list_cards(deck_id)
    svc.review(cards[0]["id"], "easy")  # review in 4 d
    svc.review(cards[1]["id"], "again")  # learning in 1 min
    clock.advance(days=4)
    due = svc.due_cards(deck_id)
    assert [c["id"] for c in due[:2]] == [cards[1]["id"], cards[0]["id"]]
    assert {c["state"] for c in due[2:]} == {"new"}


def test_next_card_learns_ahead_and_suspended_hidden(svc: FlashcardService) -> None:
    deck_id = _deck_with(svc, 1)
    card = svc.list_cards(deck_id)[0]
    svc.review(card["id"], "good")  # learning, due in 10 min
    assert svc.due_cards(deck_id) == []
    assert svc.next_card(deck_id)["id"] == card["id"]  # learn-ahead
    svc.suspend_card(card["id"])
    assert svc.next_card(deck_id) is None


def test_dedupe_accent_insensitive_and_decks(svc: FlashcardService) -> None:
    deck = svc.create_deck("Francés - Comida")
    again = svc.create_deck("frances - comida ")
    assert again["id"] == deck["id"] and again["created"] is False
    res = svc.add_cards(
        deck["id"],
        [
            {"front": "le café", "back": "el café"},
            {"front": "Le Cafe", "back": "el café (dup)"},
            {"front": "la pomme", "back": "la manzana", "tags": "fruta, comida"},
            {"front": "", "back": "x"},
        ],
    )
    assert len(res["created"]) == 2 and len(res["duplicates"]) == 1 and len(res["errors"]) == 1
    assert res["created"][1]["tags"] == ["fruta", "comida"]
    assert svc.add_card(deck["id"], "LE CAFÉ!", "dup")["status"] == "duplicate"
    assert normalize_text("  Où   est-ce ? ") == "ou est-ce"
    pomme = res["created"][1]
    assert svc.update_card(pomme["id"], front="le café")["status"] == "duplicate"
    upd = svc.update_card(pomme["id"], notes="f. /pɔm/", back="manzana")
    assert upd["status"] == "updated" and upd["card"]["notes"] == "f. /pɔm/"
    assert svc.find_deck("comida")["id"] == deck["id"]
    assert svc.find_deck(str(deck["id"]))["id"] == deck["id"]
    assert svc.delete_card(pomme["id"])["status"] == "deleted"
    assert svc.delete_deck(deck["id"])["cards_deleted"] == 1
    assert svc.list_decks() == []


# ---------------------------------------------------------------- stats
def test_stats_streak_and_retention(svc: FlashcardService, clock: Clock) -> None:
    deck_id = _deck_with(svc, 3)
    cards = svc.list_cards(deck_id)
    for c in cards:
        svc.review(c["id"], "easy")  # review in 4 d
    clock.advance(days=1)
    svc.review(cards[0]["id"], "good")
    clock.advance(days=1)
    svc.review(cards[1]["id"], "again")
    svc.review(cards[2]["id"], "good")

    st = svc.stats()
    assert st["streak_days"] == 3 and st["studied_today"] is True
    assert st["reviewed_today"] == 2
    assert st["retention_30d"] == pytest.approx(2 / 3, abs=1e-3)
    assert st["learning"] == 1 and st["review"] == 2 and st["new"] == 0
    assert st["per_deck"][0]["deck_id"] == deck_id and st["per_deck"][0]["total"] == 3

    clock.advance(days=1)  # nothing reviewed today yet: streak still alive from yesterday
    assert svc.stats()["streak_days"] == 3
    clock.advance(days=1)
    assert svc.stats()["streak_days"] == 0


# ---------------------------------------------------------------- audio
def test_audio_cached_with_language_voices(svc: FlashcardService, tts: FakeTTS) -> None:
    deck = svc.create_deck("Francés - Animales", language="fr")
    card = svc.add_card(deck["id"], "le chat (m.)", "el gato", example="Le chat dort.")["card"]
    p1 = asyncio.run(svc.audio_for_async(card["id"], "front"))
    p2 = svc.audio_for(card["id"], "front")
    assert p1 == p2 and p1.is_file() and p1.parent.name == "flashcards_audio" and p1.suffix == ".mp3"
    assert tts.calls == [("le chat", "fr-FR-DeniseNeural")]
    svc.audio_for(card["id"], "example")
    svc.audio_for(card["id"], "back")
    assert tts.calls[1] == ("Le chat dort.", "fr-FR-DeniseNeural")
    assert tts.calls[2] == ("el gato", "es-ES-ElviraNeural")
    assert svc.voice_for("it") == "it-IT-ElsaNeural"
    card2 = svc.add_card(deck["id"], "le chien", "el perro")["card"]
    assert svc.audio_for(card2["id"], "example") is None
    with pytest.raises(KeyError):
        svc.audio_for(9999)


def test_export_to_vault(svc: FlashcardService) -> None:
    calls: list[dict] = []

    class Vault:
        def upsert_note(self, **kw):
            calls.append(kw)
            return {"status": "created", "path": f"{kw['folder']}/{kw['title']}.md"}

    deck_id = _deck_with(svc, 2)
    res = svc.export_to_vault(Vault(), deck_id)
    assert res["status"] == "created"
    assert calls[0]["folder"] == "Idiomas/Francés" and calls[0]["title"] == "Flashcards - Francés - Casa"
    assert "| le mot 0 | la palabra 0 |" in calls[0]["content"]


# ---------------------------------------------------------------- API
def _client(svc: FlashcardService | None, token: str = "") -> TestClient:
    from src.interfaces.web_security import install_web_security

    app = FastAPI()
    install_web_security(app, auth_token=token)
    app.include_router(build_flashcards_router(SimpleNamespace(flashcard_service=svc)))
    return TestClient(app)


def test_api_endpoints(svc: FlashcardService, tts: FakeTTS) -> None:
    client = _client(svc)
    r = client.post("/api/flashcards/decks", json={"name": "Francés - Viajes", "language": "fr"})
    assert r.status_code == 200 and r.json()["status"] == "created"
    deck_id = r.json()["deck"]["id"]

    r = client.post(
        f"/api/flashcards/decks/{deck_id}/cards",
        json={"cards": [{"front": "la gare", "back": "la estación", "example": "Je vais à la gare."}, {"front": "le billet", "back": "el billete"}]},
    )
    assert r.status_code == 200 and len(r.json()["created"]) == 2

    r = client.get("/api/flashcards/decks")
    body = r.json()
    assert body["decks"][0]["counts"]["new"] == 2 and "streak_days" in body["stats"]

    cards = client.get(f"/api/flashcards/decks/{deck_id}/cards").json()["cards"]
    card_id = cards[0]["id"]

    nxt = client.get("/api/flashcards/review/next", params={"deck_id": deck_id}).json()
    assert nxt["card"]["id"] == card_id and nxt["intervals"]["easy"] == "4 d" and nxt["remaining"]["new"] == 2

    r = client.post("/api/flashcards/review", json={"card_id": card_id, "grade": "easy", "response_ms": 1200, "deck_id": deck_id})
    assert r.status_code == 200 and r.json()["card"]["state"] == "review"
    assert r.json()["next"]["card"]["id"] == cards[1]["id"]
    assert client.post("/api/flashcards/review", json={"card_id": card_id, "grade": "meh"}).status_code == 422
    assert client.post("/api/flashcards/review", json={"card_id": 999, "grade": "good"}).status_code == 404

    r = client.patch(f"/api/flashcards/cards/{card_id}", json={"notes": "f."})
    assert r.status_code == 200 and r.json()["card"]["notes"] == "f."
    assert client.patch(f"/api/flashcards/cards/{card_id}", json={"front": "le billet"}).status_code == 409

    r = client.get(f"/api/flashcards/cards/{card_id}/audio", params={"side": "front"})
    assert r.status_code == 200 and r.headers["content-type"] == "audio/mpeg" and r.content.startswith(b"ID3")
    assert client.get(f"/api/flashcards/cards/{cards[1]['id']}/audio", params={"side": "example"}).status_code == 404

    assert client.get("/api/flashcards/stats").json()["reviewed_today"] == 1
    assert client.delete(f"/api/flashcards/cards/{card_id}").status_code == 200
    assert client.delete(f"/api/flashcards/cards/{card_id}").status_code == 404
    assert client.delete(f"/api/flashcards/decks/{deck_id}").status_code == 400
    assert client.delete(f"/api/flashcards/decks/{deck_id}", params={"confirm": "true"}).json()["status"] == "deleted"
    assert client.get(f"/api/flashcards/decks/{deck_id}/cards").status_code == 404


def test_api_503_and_auth(svc: FlashcardService) -> None:
    assert _client(None).get("/api/flashcards/decks").status_code == 503
    secured = _client(svc, token="s3cret-token")
    assert secured.get("/api/flashcards/decks").status_code == 401
    ok = secured.get("/api/flashcards/decks", headers={"Authorization": "Bearer s3cret-token"})
    assert ok.status_code == 200


# ---------------------------------------------------------------- agent
def _settings(tmp_path: Path):
    from src.config import Settings

    return Settings(
        telegram_bot_token="",
        telegram_allowed_user_id=555,
        gemini_api_key="",
        gemini_model="gemini-2.5-flash-lite",
        orchestrator_model="gemini-2.5-flash-lite",
        specialist_model="gemini-2.5-flash-lite",
        max_output_tokens=1024,
        max_history_messages=12,
        max_tool_iterations=6,
        thinking_budget=0,
        use_mock_google=True,
        use_mock_llm=True,
        google_credentials_path=tmp_path / "creds.json",
        google_token_path=tmp_path / "tok.json",
        google_calendar_id="primary",
        expenses_sheet_id="mock",
        expenses_sheet_range="Gastos!A1:F200",
        timezone="Europe/Madrid",
        vault_path=tmp_path / "vault_demo",
        db_path=tmp_path / "data" / "demo.db",
        git_user_name="Agente",
        git_user_email="agente@local.demo",
        log_level="INFO",
    )


def test_teacher_agent_tools(svc: FlashcardService, tmp_path: Path) -> None:
    from src.agents.teacher_agent import TEACHER_GATED_TOOLS, build_teacher_agent

    saved: list[dict] = []

    class Vault:
        def upsert_note(self, **kw):
            saved.append(kw)
            return {"status": "created"}

    class Memory:
        def get_prompt_block(self, scope: str, query_text: str = "") -> str:
            return "\nPREFS: nivel A2"

        def save_fact_memory(self, **kw):
            saved.append(kw)
            return {"status": "saved"}

    agent = build_teacher_agent(svc, SimpleNamespace(), svc.db, _settings(tmp_path), memory_store=Memory(), vault_service=Vault())
    assert agent.name == "teacher"
    names = {t.name for t in agent.tools}
    assert {
        "create_deck", "add_flashcards", "list_decks", "get_due_cards", "review_card", "flashcard_stats",
        "edit_flashcard", "delete_flashcard", "delete_deck", "save_lesson_note", "remember_student_level",
        "export_deck_to_vault",
    } <= names
    prompt = agent.system_prompt_builder()
    assert "Mr. Che" in prompt and "PREFS: nivel A2" in prompt and "le / la / l'" in prompt

    tools = {t.name: t.func for t in agent.tools}
    out = tools["add_flashcards"](deck="Francés - Casa", cards=[{"front": "la maison", "back": "la casa"}, {"front": "La Maison", "back": "x"}])
    assert out["created"] == 1 and out["duplicates_skipped"] == ["La Maison"]
    due = tools["get_due_cards"](deck="Francés - Casa")
    assert due["count"] == 1 and due["cards"][0]["intervals"]["good"] == "10 min"
    assert tools["review_card"](card_id=due["cards"][0]["id"], grade="good")["status"] == "reviewed"
    deck_id = out["deck"]["id"]
    preview = tools["delete_deck"](deck_id=deck_id)  # not gated yet in confirmations.py: preview only
    assert preview["status"] in {"confirmation_required"} or "confirmation_id" in preview
    assert svc.get_deck(deck_id) is not None
    assert TEACHER_GATED_TOOLS == {"delete_deck"}

    tools["save_lesson_note"](title="Passé composé", content="...", language="fr")
    assert saved[-1]["folder"] == "Idiomas/Francés/Lecciones"
    tools["remember_student_level"](language="fr", level="a2", notes="falla el género")
    assert saved[-1]["fact_key"] == "nivel_idioma_fr" and "A2" in saved[-1]["summary"]


# ---------------------------------------------------------------- telegram
def test_callback_data_under_64_bytes() -> None:
    import re

    big = 2**31 - 1
    markups = [_front_keyboard(big, big), _answer_keyboard(big, big, {"again": "1 min"}), start_keyboard(big)]
    for m in markups:
        for row in m.inline_keyboard:
            for b in row:
                assert len(b.callback_data.encode()) < 64
                assert re.match(CALLBACK_PATTERN, b.callback_data)


def _tg_fakes(user_id: int = 555):
    bot = SimpleNamespace(send_message=AsyncMock(), send_voice=AsyncMock(), send_audio=AsyncMock())
    context = SimpleNamespace(bot=bot, chat_data={}, args=[])
    msg = SimpleNamespace(reply_text=AsyncMock())

    def update(data: str | None = None):
        query = None
        if data is not None:
            query = SimpleNamespace(
                data=data, answer=AsyncMock(), edit_message_text=AsyncMock(), edit_message_reply_markup=AsyncMock()
            )
        return SimpleNamespace(
            effective_user=SimpleNamespace(id=user_id),
            effective_chat=SimpleNamespace(id=42),
            effective_message=msg,
            callback_query=query,
        )

    return bot, context, msg, update


def test_telegram_review_flow(svc: FlashcardService, tts: FakeTTS) -> None:
    deck_id = _deck_with(svc, 2)
    handlers = FlashcardTelegramHandlers(svc, 555)
    bot, context, _msg, update = _tg_fakes()

    async def run() -> None:
        context.args = ["casa"]
        await handlers.cmd_repaso(update(), context)
        assert bot.send_message.await_count == 1
        kw = bot.send_message.await_args.kwargs
        assert "le mot 0" in kw["text"]
        first_id = context.chat_data["fc_session"]["current"]
        assert kw["reply_markup"].inline_keyboard[0][0].callback_data == f"fc:a:{first_id}:{deck_id}"
        assert bot.send_voice.await_count == 1

        up = update(f"fc:a:{first_id}:{deck_id}")
        await handlers.on_callback(up, context)
        edit = up.callback_query.edit_message_text.await_args
        assert "la palabra 0" in edit.args[0]
        grade_buttons = [b for row in edit.kwargs["reply_markup"].inline_keyboard for b in row]
        assert grade_buttons[2].callback_data == f"fc:g:{first_id}:3:{deck_id}"
        assert "10 min" in grade_buttons[2].text

        up = update(f"fc:g:{first_id}:4:{deck_id}")
        await handlers.on_callback(up, context)
        assert svc.get_card(first_id)["state"] == "review"
        assert "le mot 1" in bot.send_message.await_args.kwargs["text"]

        # stale double-click on the already graded card is ignored
        up = update(f"fc:g:{first_id}:1:{deck_id}")
        await handlers.on_callback(up, context)
        assert svc.get_card(first_id)["state"] == "review"

        second_id = context.chat_data["fc_session"]["current"]
        await handlers.on_callback(update(f"fc:g:{second_id}:4:{deck_id}"), context)
        end_text = bot.send_message.await_args.kwargs["text"]
        assert "Sesión terminada" in end_text and "2" in end_text and "100%" in end_text

        # end button
        await handlers.cmd_repaso(update(), context)
        await handlers.on_callback(update(f"fc:e:{deck_id}"), context)
        assert "¡Nada pendiente!" in bot.send_message.await_args_list[-2].kwargs["text"]
        assert "Sesión terminada" in bot.send_message.await_args.kwargs["text"]

    context.args = []
    asyncio.run(run())


def test_telegram_unauthorized_and_unknown_deck(svc: FlashcardService) -> None:
    _deck_with(svc, 1)
    handlers = FlashcardTelegramHandlers(svc, 555)
    bot, context, msg, update = _tg_fakes(user_id=999)

    async def run() -> None:
        await handlers.cmd_repaso(update(), context)
        await handlers.on_callback(update("fc:s:0"), context)
        assert bot.send_message.await_count == 0
        bot2, ctx2, msg2, upd2 = _tg_fakes()
        ctx2.args = ["alemán"]
        await handlers.cmd_repaso(upd2(), ctx2)
        assert "No encuentro" in msg2.reply_text.await_args.args[0]

    asyncio.run(run())


def test_schedule_hook_and_prompt(svc: FlashcardService) -> None:
    hook = flashcards_schedule_hook(svc)
    assert hook({})["status"] == "skipped"
    deck_id = _deck_with(svc, 3)
    res = hook({"deck": "Francés - Casa"})
    assert res["status"] == "ok" and "tienes 3 tarjetas" in res["telegram_text"]
    assert res["inline_keyboard"][0][0]["callback_data"] == f"fc:s:{deck_id}"
    assert hook({"deck": "nope"})["status"] == "error"

    bot = SimpleNamespace(send_message=AsyncMock())
    out = asyncio.run(send_review_prompt(bot, 42, svc))
    assert out["status"] == "sent" and "Repaso diario" in out["telegram_text"]
    assert bot.send_message.await_args.kwargs["reply_markup"].inline_keyboard[0][0].callback_data == "fc:s:0"


def test_speech_for_text_voices_per_language(svc: FlashcardService, tts: FakeTTS) -> None:
    from src.core.flashcards import normalize_language

    expected = {
        "en": "en-GB-SoniaNeural",
        "fr": "fr-FR-DeniseNeural",
        "it": "it-IT-ElsaNeural",
        "de": "de-DE-KatjaNeural",
        "ja": "ja-JP-NanamiNeural",
        "zh": "zh-CN-XiaoxiaoNeural",
        "es": "es-ES-ElviraNeural",
    }
    for lang, voice in expected.items():
        path, used = svc.speech_for_text(f"hola {lang}", lang)
        assert used == voice and path.read_bytes().startswith(b"ID3-fake-mp3")
    assert svc.voice_for("ja", "male") == "ja-JP-KeitaNeural"
    assert normalize_language("Japonés") == "ja" and normalize_language("zh-CN") == "zh" and normalize_language("jp") == "ja"
    # cache hit: no second synthesis
    n = len(tts.calls)
    svc.speech_for_text("hola ja", "ja")
    assert len(tts.calls) == n
    with pytest.raises(ValueError):
        svc.speech_for_text("ciao", "ko")
    with pytest.raises(ValueError):
        svc.speech_for_text("   ", "fr")


def test_teacher_speak_text_tool_attaches_audio_artifact(svc: FlashcardService) -> None:
    from src.agents.teacher_agent import _build_speech_tool
    from src.tools.graphics import current_artifacts_var

    tool = _build_speech_tool(svc)
    bucket: list = []
    token = current_artifacts_var.set(bucket)
    try:
        res = tool.func(text="おはようございます", language="japonés", voice="female", slow=True)
    finally:
        current_artifacts_var.reset(token)
    assert res["status"] == "ok" and res["language"] == "ja" and res["voice"] == "ja-JP-NanamiNeural"
    assert len(bucket) == 1
    art = bucket[0]
    assert art.kind == "audio" and "<audio" in art.html and art.spec["agent"] == "teacher"
    assert art.spec["audio_b64"]
    bad = tool.func(text="안녕", language="ko")
    assert bad["status"] == "error"
