"""Telegram spaced-repetition review flow: `/repaso [mazo]` + inline buttons (callback prefix `fc:`).

Callback data (always < 64 bytes):

* ``fc:s:<deck>``                 start a session (deck 0 = all decks)
* ``fc:a:<card>:<deck>``          show the answer
* ``fc:g:<card>:<1-4>:<deck>``    grade (1 again, 2 hard, 3 good, 4 easy)
* ``fc:e:<deck>``                 finish the session
"""

from __future__ import annotations

import asyncio
import html
import logging
import time
from typing import Any, Callable

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import CallbackQueryHandler, CommandHandler

from src.core.flashcards import GRADES, FlashcardService

logger = logging.getLogger(__name__)

CALLBACK_PREFIX = "fc:"
CALLBACK_PATTERN = r"^fc:(s|a|g|e):[\d:]+$"
_GRADE_BY_DIGIT = {str(i + 1): g for i, g in enumerate(GRADES)}
_GRADE_LABELS = {"again": "❌ Otra vez", "hard": "😬 Difícil", "good": "✅ Bien", "easy": "🚀 Fácil"}
_SESSION_KEY = "fc_session"


def _cb(*parts: Any) -> str:
    data = CALLBACK_PREFIX + ":".join(str(p) for p in parts)
    if len(data.encode("utf-8")) > 64:
        raise ValueError(f"callback_data demasiado largo: {data}")
    return data


def start_keyboard(deck_id: int | None = None, label: str = "▶️ Empezar repaso") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton(label, callback_data=_cb("s", int(deck_id or 0)))]])


def start_inline_keyboard_json(deck_id: int | None = None) -> list[list[dict[str, str]]]:
    """Raw Bot API `inline_keyboard` (for callers that post to Telegram without PTB objects)."""
    return [[{"text": "▶️ Empezar repaso", "callback_data": _cb("s", int(deck_id or 0))}]]


def _front_text(card: dict[str, Any], deck: dict[str, Any] | None, remaining: dict[str, int] | None) -> str:
    deck_name = html.escape((deck or {}).get("name") or "Flashcards")
    lang = html.escape((deck or {}).get("language") or "")
    tag = {"new": "🆕 nueva", "learning": "🔁 aprendiendo", "relearning": "🔁 reaprendiendo", "review": "📅 repaso"}.get(
        card.get("state", ""), ""
    )
    left = ""
    if remaining:
        left = f" · quedan {remaining.get('total', 0)}"
    return f"📚 <b>{deck_name}</b> {('(' + lang + ')') if lang else ''} · {tag}{left}\n\n<b>{html.escape(card['front'])}</b>"


def _answer_text(card: dict[str, Any], deck: dict[str, Any] | None) -> str:
    lines = [_front_text(card, deck, None), "", f"🇪🇸 {html.escape(card['back'])}"]
    if card.get("example"):
        lines.append(f"\n💬 <i>{html.escape(card['example'])}</i>")
        if card.get("example_translation"):
            lines.append(f"   ({html.escape(card['example_translation'])})")
    if card.get("notes"):
        lines.append(f"\n📝 {html.escape(card['notes'])}")
    return "\n".join(lines)


def _answer_keyboard(card_id: int, deck_id: int, intervals: dict[str, str]) -> InlineKeyboardMarkup:
    buttons = [
        InlineKeyboardButton(f"{_GRADE_LABELS[g]} · {intervals.get(g, '')}".strip(" ·"), callback_data=_cb("g", card_id, i + 1, deck_id))
        for i, g in enumerate(GRADES)
    ]
    return InlineKeyboardMarkup(
        [buttons[:2], buttons[2:], [InlineKeyboardButton("⏹ Terminar", callback_data=_cb("e", deck_id))]]
    )


def _front_keyboard(card_id: int, deck_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("👀 Mostrar respuesta", callback_data=_cb("a", card_id, deck_id))],
            [InlineKeyboardButton("⏹ Terminar", callback_data=_cb("e", deck_id))],
        ]
    )


def _due_summary(counts: dict[str, int]) -> str:
    parts = []
    if counts.get("review"):
        parts.append(f"{counts['review']} de repaso")
    if counts.get("learning"):
        parts.append(f"{counts['learning']} aprendiendo")
    if counts.get("new"):
        parts.append(f"{counts['new']} nuevas")
    return ", ".join(parts)


class FlashcardTelegramHandlers:
    """Stateless-ish handlers; per-chat session counters live in ``context.chat_data``."""

    def __init__(
        self,
        flashcard_service: FlashcardService,
        allowed_user_id: int,
        *,
        new_limit_per_day: int = 15,
        send_audio: bool = True,
    ) -> None:
        self.service = flashcard_service
        self.allowed_user_id = int(allowed_user_id)
        self.new_limit_per_day = new_limit_per_day
        self.send_audio = send_audio

    def _is_authorized(self, update: Any) -> bool:
        user = getattr(update, "effective_user", None)
        if user is None or int(user.id) != self.allowed_user_id:
            logger.warning("Flashcards: usuario no autorizado ignorado (user_id=%s)", getattr(user, "id", None))
            return False
        return True

    @staticmethod
    def _session(context: Any) -> dict[str, Any]:
        chat_data = getattr(context, "chat_data", None)
        if chat_data is None:
            chat_data = {}
            try:
                context.chat_data = chat_data
            except AttributeError:
                pass
        return chat_data.setdefault(_SESSION_KEY, {"reviewed": 0, "correct": 0, "again": 0, "current": None, "shown_at": None})

    # ------------------------------------------------------------------ commands
    async def cmd_repaso(self, update: Any, context: Any) -> None:
        if not self._is_authorized(update):
            return
        message = update.effective_message
        deck_id = 0
        query = " ".join(getattr(context, "args", None) or []).strip()
        if query:
            deck = await asyncio.to_thread(self.service.find_deck, query)
            if deck is None:
                decks = await asyncio.to_thread(self.service.list_decks, False)
                names = ", ".join(d["name"] for d in decks) or "ninguno todavía"
                await message.reply_text(f"No encuentro el mazo «{query}». Mazos: {names}.")
                return
            deck_id = int(deck["id"])
        chat_data = getattr(context, "chat_data", None)
        if isinstance(chat_data, dict):
            chat_data.pop(_SESSION_KEY, None)
        await self._send_next(context.bot, update.effective_chat.id, context, deck_id, first=True)

    async def on_callback(self, update: Any, context: Any) -> None:
        if not self._is_authorized(update):
            return
        query = update.callback_query
        if query is None or not query.data or not query.data.startswith(CALLBACK_PREFIX):
            return
        parts = query.data.split(":")[1:]
        action = parts[0] if parts else ""
        try:
            nums = [int(p) for p in parts[1:]]
        except ValueError:
            await query.answer()
            return
        chat_id = update.effective_chat.id
        sess = self._session(context)

        if action == "s":
            await query.answer()
            chat_data = getattr(context, "chat_data", None)
            if isinstance(chat_data, dict):
                chat_data.pop(_SESSION_KEY, None)
            await self._safe_clear_markup(query)
            await self._send_next(context.bot, chat_id, context, nums[0] if nums else 0, first=True)
            return

        if action == "e":
            await query.answer("Sesión terminada")
            await self._safe_clear_markup(query)
            await self._send_end(context.bot, chat_id, context, nums[0] if nums else 0)
            return

        if action == "a" and len(nums) >= 2:
            card_id, deck_id = nums[0], nums[1]
            card = await asyncio.to_thread(self.service.get_card, card_id)
            if card is None:
                await query.answer("Esa tarjeta ya no existe")
                return
            await query.answer()
            deck = await asyncio.to_thread(self.service.get_deck, card["deck_id"])
            intervals = self.service.preview_intervals(card)
            await query.edit_message_text(
                _answer_text(card, deck), parse_mode="HTML", reply_markup=_answer_keyboard(card_id, deck_id, intervals)
            )
            return

        if action == "g" and len(nums) >= 3:
            card_id, digit, deck_id = nums[0], str(nums[1]), nums[2]
            grade = _GRADE_BY_DIGIT.get(digit)
            if grade is None:
                await query.answer()
                return
            if sess.get("current") is not None and sess.get("current") != card_id:
                await query.answer("Esa tarjeta ya está calificada")
                return
            response_ms = None
            if sess.get("shown_at"):
                response_ms = int(min(3_600_000, (time.monotonic() - float(sess["shown_at"])) * 1000))
            res = await asyncio.to_thread(self.service.review, card_id, grade, response_ms)
            if res.get("status") != "reviewed":
                await query.answer("Esa tarjeta ya no existe")
                return
            await query.answer(f"{_GRADE_LABELS[grade]} → {res.get('next_in', '')}")
            sess["reviewed"] = int(sess.get("reviewed", 0)) + 1
            if grade == "again":
                sess["again"] = int(sess.get("again", 0)) + 1
            else:
                sess["correct"] = int(sess.get("correct", 0)) + 1
            sess["current"] = None
            card = res.get("card") or {}
            deck = await asyncio.to_thread(self.service.get_deck, card.get("deck_id", deck_id)) if card else None
            try:
                await query.edit_message_text(
                    _answer_text(card, deck) + f"\n\n{_GRADE_LABELS[grade]} → próxima en {res.get('next_in', '?')}",
                    parse_mode="HTML",
                    reply_markup=None,
                )
            except Exception:  # noqa: BLE001 - "message is not modified" etc.
                await self._safe_clear_markup(query)
            await self._send_next(context.bot, chat_id, context, deck_id)
            return

        await query.answer()

    # ------------------------------------------------------------------ helpers
    @staticmethod
    async def _safe_clear_markup(query: Any) -> None:
        try:
            await query.edit_message_reply_markup(reply_markup=None)
        except Exception:  # noqa: BLE001
            pass

    async def _send_next(self, bot: Any, chat_id: int, context: Any, deck_id: int, *, first: bool = False) -> None:
        payload = await asyncio.to_thread(self.service.session_payload, deck_id or None, self.new_limit_per_day)
        card = payload.get("card")
        sess = self._session(context)
        if card is None:
            if first:
                stats = await asyncio.to_thread(self.service.stats, deck_id or None, self.new_limit_per_day)
                if not stats.get("total"):
                    text = "Aún no tienes flashcards. Pídele a Mr. Che: «hazme flashcards de la casa en francés»."
                else:
                    text = f"🎉 ¡Nada pendiente! Racha: {stats.get('streak_days', 0)} días. Vuelve mañana."
                await bot.send_message(chat_id=chat_id, text=text)
            else:
                await self._send_end(bot, chat_id, context, deck_id)
            return
        sess["current"] = int(card["id"])
        sess["shown_at"] = time.monotonic()
        await bot.send_message(
            chat_id=chat_id,
            text=_front_text(card, payload.get("deck"), payload.get("remaining")),
            parse_mode="HTML",
            reply_markup=_front_keyboard(int(card["id"]), int(deck_id or 0)),
        )
        if self.send_audio:
            await self._send_pronunciation(bot, chat_id, int(card["id"]))

    async def _send_pronunciation(self, bot: Any, chat_id: int, card_id: int) -> None:
        try:
            path = await self.service.audio_for_async(card_id, "front")
        except Exception:  # noqa: BLE001 - TTS is optional
            logger.warning("Flashcards: no se pudo generar audio para la tarjeta %s", card_id, exc_info=True)
            return
        if path is None:
            return
        try:
            with open(path, "rb") as fh:
                await bot.send_voice(chat_id=chat_id, voice=fh)
        except Exception:  # noqa: BLE001 - fall back to a regular audio message
            try:
                with open(path, "rb") as fh:
                    await bot.send_audio(chat_id=chat_id, audio=fh, title="Pronunciación")
            except Exception:  # noqa: BLE001
                logger.warning("Flashcards: no se pudo enviar el audio de la tarjeta %s", card_id, exc_info=True)

    async def _send_end(self, bot: Any, chat_id: int, context: Any, deck_id: int) -> None:
        sess = self._session(context)
        stats = await asyncio.to_thread(self.service.stats, deck_id or None, self.new_limit_per_day)
        reviewed = int(sess.get("reviewed", 0))
        correct = int(sess.get("correct", 0))
        pct = f"{round(100 * correct / reviewed)}%" if reviewed else "—"
        remaining = await asyncio.to_thread(self.service.remaining_counts, deck_id or None, self.new_limit_per_day)
        text = (
            "🏁 <b>Sesión terminada</b>\n"
            f"Tarjetas repasadas: {reviewed} · aciertos: {pct}\n"
            f"Hoy llevas {stats.get('reviewed_today', 0)} repasos · racha {stats.get('streak_days', 0)} días"
        )
        if remaining.get("total"):
            text += f"\nAún quedan {remaining['total']} pendientes ({_due_summary(remaining)})."
            markup: InlineKeyboardMarkup | None = start_keyboard(deck_id, "▶️ Seguir repasando")
        else:
            text += "\n¡Al día! À demain 👋"
            markup = None
        chat_data = getattr(context, "chat_data", None)
        if isinstance(chat_data, dict):
            chat_data.pop(_SESSION_KEY, None)
        await bot.send_message(chat_id=chat_id, text=text, parse_mode="HTML", reply_markup=markup)


def register_flashcard_handlers(
    application: Any,
    flashcard_service: FlashcardService,
    allowed_user_id: int,
    *,
    new_limit_per_day: int = 15,
) -> FlashcardTelegramHandlers:
    """Add `/repaso` and the `fc:` callback handler to a PTB Application (call before the generic text handler)."""
    handlers = FlashcardTelegramHandlers(flashcard_service, allowed_user_id, new_limit_per_day=new_limit_per_day)
    application.add_handler(CommandHandler("repaso", handlers.cmd_repaso))
    application.add_handler(CallbackQueryHandler(handlers.on_callback, pattern=CALLBACK_PATTERN))
    return handlers


# ---------------------------------------------------------------------- schedules integration
def build_review_prompt(flashcard_service: FlashcardService, deck: Any = None, *, new_limit_per_day: int = 15) -> dict[str, Any]:
    """Compute the daily-review reminder (no sending). Returns status/summary/telegram_text/inline_keyboard/deck_id."""
    deck_id: int | None = None
    deck_name = ""
    if deck not in (None, "", 0, "0"):
        found = flashcard_service.find_deck(deck)
        if found is None:
            return {
                "status": "error",
                "summary": f"Mazo '{deck}' no encontrado",
                "telegram_text": "",
                "inline_keyboard": [],
                "deck_id": None,
            }
        deck_id, deck_name = int(found["id"]), found["name"]
    counts = flashcard_service.remaining_counts(deck_id, new_limit_per_day=new_limit_per_day)
    total = int(counts.get("total", 0))
    if total == 0:
        return {
            "status": "skipped",
            "summary": "Sin tarjetas pendientes hoy",
            "telegram_text": "📚 Repaso diario: hoy no tienes tarjetas pendientes. 🎉",
            "inline_keyboard": [],
            "deck_id": deck_id,
            "due": 0,
        }
    stats = flashcard_service.stats(deck_id, new_limit_per_day=new_limit_per_day)
    where = f" en «{deck_name}»" if deck_name else ""
    streak = int(stats.get("streak_days", 0))
    streak_txt = f" Racha actual: {streak} días 🔥" if streak else ""
    command = "/repaso" + (f" {deck_name}" if deck_name else "")
    text = (
        f"📚 Repaso diario: tienes {total} tarjetas{where} ({_due_summary(counts)}).{streak_txt}\n"
        f"Pulsa «Empezar repaso» o escribe {command}"
    )
    return {
        "status": "ok",
        "summary": f"{total} tarjetas pendientes{where}",
        "telegram_text": text,
        "inline_keyboard": start_inline_keyboard_json(deck_id),
        "deck_id": deck_id,
        "due": total,
    }


async def send_review_prompt(bot: Any, chat_id: int, flashcard_service: FlashcardService, deck: Any = None) -> dict[str, Any]:
    """Send "Repaso diario: tienes N tarjetas" with a start button. Returns dict(status, summary, telegram_text)."""
    prompt = await asyncio.to_thread(build_review_prompt, flashcard_service, deck)
    if prompt["status"] != "ok":
        return {k: prompt[k] for k in ("status", "summary", "telegram_text")}
    await bot.send_message(chat_id=chat_id, text=prompt["telegram_text"], reply_markup=start_keyboard(prompt["deck_id"]))
    return {"status": "sent", "summary": prompt["summary"], "telegram_text": prompt["telegram_text"]}


def flashcards_schedule_hook(
    flashcard_service: FlashcardService, *, new_limit_per_day: int = 15
) -> Callable[[dict[str, Any]], dict[str, Any]]:
    """Factory for the schedules module's injectable ``flashcards_hook(params) -> dict``.

    Sync and side-effect free: it does not send anything. ``params`` may include
    ``deck`` (name or id). The result has ``status`` ("ok" | "skipped" | "error"),
    ``summary``, ``telegram_text`` and ``inline_keyboard`` (raw Bot API rows with the
    "Empezar repaso" button, callback ``fc:s:<deck>``) so the sender can attach it.
    """

    def hook(params: dict[str, Any] | None = None) -> dict[str, Any]:
        p = params or {}
        return build_review_prompt(
            flashcard_service, p.get("deck") or p.get("deck_id"), new_limit_per_day=int(p.get("new_limit_per_day") or new_limit_per_day)
        )

    return hook
