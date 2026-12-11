"""Spaced-repetition flashcards (Anki-like SM-2) for Mr. Che, the language teacher agent.

Owns its own SQLite tables through ``Database.ensure_schema()`` / ``Database.transaction()``.
Times are stored as UTC ISO-8601 strings (``YYYY-MM-DDTHH:MM:SS+00:00``) so they compare
lexicographically; "today" (daily new-card cap, streaks, reviewed today) is computed in
the user's timezone.

Scheduler summary
-----------------
* new / learning: steps 1 min → 10 min → graduate to 1 d (good) — or 4 d straight away (easy).
  ``hard`` repeats the current step (6 min on the first step, like Anki).
* review: again → relearning (10 min step), lapses+1, ease−0.20, interval×0.5 (min 1 d);
  hard → interval×1.2, ease−0.15; good → interval×ease; easy → interval×ease×1.3, ease+0.15.
  Ease never drops below 1.3. Intervals ≥ 3 d get a small deterministic fuzz (per card id + reps).
* relearning: again/hard repeat the 10 min step; good graduates back to review with the
  (already halved) interval; easy graduates with interval + 1 d.
"""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import json
import logging
import random
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from src.core.database import Database

logger = logging.getLogger(__name__)

GRADES = ("again", "hard", "good", "easy")
CARD_TYPES = ("vocab", "phrase", "grammar", "conjugation")
STATES = ("new", "learning", "review", "relearning")

LEARNING_STEPS_MIN: tuple[float, ...] = (1.0, 10.0)
RELEARNING_STEPS_MIN: tuple[float, ...] = (10.0,)
GRADUATING_INTERVAL_D = 1.0
EASY_INTERVAL_D = 4.0
STARTING_EASE = 2.5
MIN_EASE = 1.3
LAPSE_INTERVAL_FACTOR = 0.5
HARD_FACTOR = 1.2
EASY_BONUS = 1.3
LEARN_AHEAD_MIN = 20.0

# Neural edge-tts voices per language. Extend freely (key = ISO 639-1 code).
LANGUAGE_VOICES: dict[str, str] = {
    "fr": "fr-FR-DeniseNeural",
    "es": "es-ES-ElviraNeural",
    "en": "en-GB-SoniaNeural",
    "it": "it-IT-ElsaNeural",
    "de": "de-DE-KatjaNeural",
    "pt": "pt-PT-RaquelNeural",
    "ja": "ja-JP-NanamiNeural",
    "zh": "zh-CN-XiaoxiaoNeural",
}
# Male alternative per language (used when the teacher asks for voice="male").
ALT_LANGUAGE_VOICES: dict[str, str] = {
    "fr": "fr-FR-HenriNeural",
    "es": "es-ES-AlvaroNeural",
    "en": "en-GB-RyanNeural",
    "it": "it-IT-DiegoNeural",
    "de": "de-DE-ConradNeural",
    "pt": "pt-PT-DuarteNeural",
    "ja": "ja-JP-KeitaNeural",
    "zh": "zh-CN-YunxiNeural",
}
# Common aliases the LLM may send instead of ISO 639-1 codes.
LANGUAGE_ALIASES: dict[str, str] = {
    "jp": "ja", "cn": "zh", "ch": "zh", "gb": "en", "uk": "en", "us": "en", "ge": "de",
    "frances": "fr", "francés": "fr", "french": "fr", "ingles": "en", "inglés": "en", "english": "en",
    "italiano": "it", "italian": "it", "aleman": "de", "alemán": "de", "german": "de", "deutsch": "de",
    "japones": "ja", "japonés": "ja", "japanese": "ja", "chino": "zh", "mandarin": "zh", "mandarín": "zh",
    "chinese": "zh", "espanol": "es", "español": "es", "spanish": "es", "portugues": "pt", "portugués": "pt",
}
SPEECH_MAX_CHARS = 600


def normalize_language(language: str | None, default: str = "es") -> str:
    """Map 'fr-FR', 'Japonés', 'jp'... to an ISO 639-1 code we have voices for (or the raw code)."""
    raw = (language or "").strip().lower()
    if not raw:
        return default
    if raw in LANGUAGE_ALIASES:
        return LANGUAGE_ALIASES[raw]
    base = raw.replace("_", "-").split("-")[0]
    return LANGUAGE_ALIASES.get(base, base)

LANGUAGE_NAMES_ES: dict[str, str] = {
    "fr": "Francés",
    "es": "Español",
    "en": "Inglés",
    "it": "Italiano",
    "de": "Alemán",
    "pt": "Portugués",
    "ja": "Japonés",
    "zh": "Chino",
}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS flashcard_decks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    name_norm TEXT NOT NULL,
    language TEXT NOT NULL DEFAULT 'fr',
    native_language TEXT NOT NULL DEFAULT 'es',
    description TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_flashcard_decks_name ON flashcard_decks(name_norm);

CREATE TABLE IF NOT EXISTS flashcards (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    deck_id INTEGER NOT NULL REFERENCES flashcard_decks(id) ON DELETE CASCADE,
    front TEXT NOT NULL,
    front_norm TEXT NOT NULL,
    back TEXT NOT NULL,
    example TEXT NOT NULL DEFAULT '',
    example_translation TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT '[]',
    card_type TEXT NOT NULL DEFAULT 'vocab',
    state TEXT NOT NULL DEFAULT 'new',
    due_at TEXT NOT NULL,
    interval_days REAL NOT NULL DEFAULT 0,
    ease REAL NOT NULL DEFAULT 2.5,
    reps INTEGER NOT NULL DEFAULT 0,
    lapses INTEGER NOT NULL DEFAULT 0,
    learning_step INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    suspended INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_flashcards_deck ON flashcards(deck_id, front_norm);
CREATE INDEX IF NOT EXISTS idx_flashcards_due ON flashcards(state, due_at);

CREATE TABLE IF NOT EXISTS flashcard_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    card_id INTEGER NOT NULL,
    deck_id INTEGER,
    reviewed_at TEXT NOT NULL,
    grade TEXT NOT NULL,
    prev_state TEXT NOT NULL DEFAULT '',
    prev_interval REAL NOT NULL DEFAULT 0,
    new_interval REAL NOT NULL DEFAULT 0,
    response_ms INTEGER
);
CREATE INDEX IF NOT EXISTS idx_flashcard_reviews_time ON flashcard_reviews(reviewed_at);
CREATE INDEX IF NOT EXISTS idx_flashcard_reviews_card ON flashcard_reviews(card_id);
"""

_CARD_EDITABLE = ("front", "back", "example", "example_translation", "notes", "tags", "card_type", "suspended")

TTSFactory = Callable[[str, str], "bytes | Awaitable[bytes]"]


def normalize_text(text: str) -> str:
    """Accent/case/whitespace-insensitive key used for dedupe (``Café `` == ``cafe``)."""
    decomposed = unicodedata.normalize("NFKD", str(text or ""))
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    stripped = stripped.replace("’", "'").lower()
    stripped = re.sub(r"\s+", " ", stripped).strip()
    return stripped.strip(" .!?¡¿,;:")


def format_interval(minutes: float) -> str:
    """Human label for a scheduling interval in minutes ("<1 min", "10 min", "3 h", "4 d", "2,1 mes")."""
    if minutes < 1:
        return "<1 min"
    if minutes < 60:
        return f"{int(round(minutes))} min"
    if minutes < 60 * 24:
        return f"{int(round(minutes / 60))} h"
    days = minutes / (60 * 24)
    if days < 30:
        return f"{int(round(days))} d"
    if days < 365:
        return f"{days / 30:.1f} mes".replace(".", ",")
    return f"{days / 365:.1f} a".replace(".", ",")


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def _parse(value: str) -> datetime:
    dt = datetime.fromisoformat(value)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _speech_text(text: str) -> str:
    """Remove hints in parentheses/brackets and Markdown so TTS only reads the target text."""
    clean = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", text or "")
    clean = clean.replace("**", "").replace("__", "").replace("`", "").replace("*", "")
    return re.sub(r"\s+", " ", clean).strip()


@dataclass(frozen=True)
class ScheduleResult:
    """Outcome of applying a grade to a card (pure, no DB)."""

    state: str
    interval_days: float
    ease: float
    learning_step: int
    lapses: int
    due_in_minutes: float


class FlashcardService:
    """Decks, cards, SM-2 scheduling, stats and cached pronunciation audio."""

    def __init__(
        self,
        db: Database,
        timezone_name: str,
        data_dir: Path | str,
        tts_factory: TTSFactory | None = None,
        *,
        now_fn: Callable[[], datetime] | None = None,
        enable_fuzz: bool = True,
    ) -> None:
        self.db = db
        try:
            self.tz = ZoneInfo(timezone_name or "Europe/Madrid")
        except ZoneInfoNotFoundError:
            self.tz = ZoneInfo("UTC")
        self.data_dir = Path(data_dir)
        self.audio_dir = self.data_dir / "flashcards_audio"
        self.tts_factory = tts_factory or _edge_tts_mp3
        self._now_fn = now_fn or (lambda: datetime.now(timezone.utc))
        self.enable_fuzz = enable_fuzz
        self.db.ensure_schema(_SCHEMA)

    # ------------------------------------------------------------------ time helpers
    def now(self) -> datetime:
        n = self._now_fn()
        return n if n.tzinfo else n.replace(tzinfo=timezone.utc)

    def _local_today(self) -> date:
        return self.now().astimezone(self.tz).date()

    def _local_day_bounds_utc(self, day: date) -> tuple[str, str]:
        start = datetime.combine(day, time.min, tzinfo=self.tz)
        end = start + timedelta(days=1)
        return _iso(start), _iso(end)

    # ------------------------------------------------------------------ rows
    @staticmethod
    def _deck_row(row: Any) -> dict[str, Any]:
        d = dict(row)
        d.pop("name_norm", None)
        return d

    @staticmethod
    def _card_row(row: Any) -> dict[str, Any]:
        d = dict(row)
        d.pop("front_norm", None)
        try:
            d["tags"] = json.loads(d.get("tags") or "[]")
        except (TypeError, ValueError):
            d["tags"] = []
        d["suspended"] = bool(d.get("suspended"))
        return d

    # ------------------------------------------------------------------ decks
    def create_deck(
        self, name: str, language: str = "fr", native_language: str = "es", description: str = ""
    ) -> dict[str, Any]:
        """Create a deck, or return the existing one with the same (accent-insensitive) name."""
        clean = re.sub(r"\s+", " ", str(name or "")).strip()
        if not clean:
            raise ValueError("El mazo necesita un nombre.")
        norm = normalize_text(clean)
        lang = (language or "fr").strip().lower()[:5] or "fr"
        native = (native_language or "es").strip().lower()[:5] or "es"
        with self.db.transaction() as conn:
            row = conn.execute("SELECT * FROM flashcard_decks WHERE name_norm = ?", (norm,)).fetchone()
            if row is not None:
                return {**self._deck_row(row), "created": False}
            cur = conn.execute(
                "INSERT INTO flashcard_decks (name, name_norm, language, native_language, description, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (clean, norm, lang, native, str(description or ""), _iso(self.now())),
            )
            row = conn.execute("SELECT * FROM flashcard_decks WHERE id = ?", (cur.lastrowid,)).fetchone()
        return {**self._deck_row(row), "created": True}

    def get_deck(self, deck_id: int) -> dict[str, Any] | None:
        with self.db.transaction() as conn:
            row = conn.execute("SELECT * FROM flashcard_decks WHERE id = ?", (int(deck_id),)).fetchone()
        return self._deck_row(row) if row else None

    def find_deck(self, deck: int | str | None) -> dict[str, Any] | None:
        """Resolve a deck by id (int or numeric string) or by accent-insensitive name."""
        if deck is None or (isinstance(deck, str) and not deck.strip()):
            return None
        if isinstance(deck, int) or (isinstance(deck, str) and deck.strip().isdigit()):
            found = self.get_deck(int(deck))
            if found:
                return found
        norm = normalize_text(str(deck))
        with self.db.transaction() as conn:
            row = conn.execute("SELECT * FROM flashcard_decks WHERE name_norm = ?", (norm,)).fetchone()
            if row is None:
                row = conn.execute(
                    "SELECT * FROM flashcard_decks WHERE name_norm LIKE ? ORDER BY id LIMIT 1", (f"%{norm}%",)
                ).fetchone()
        return self._deck_row(row) if row else None

    def list_decks(self, with_stats: bool = True) -> list[dict[str, Any]]:
        with self.db.transaction() as conn:
            rows = conn.execute("SELECT * FROM flashcard_decks ORDER BY name_norm").fetchall()
        decks = [self._deck_row(r) for r in rows]
        if with_stats:
            per_deck = self._deck_counts()
            for d in decks:
                d["counts"] = per_deck.get(d["id"], self._empty_counts())
        return decks

    def update_deck(self, deck_id: int, **fields: Any) -> dict[str, Any] | None:
        allowed = {k: v for k, v in fields.items() if k in {"name", "language", "native_language", "description"} and v is not None}
        if not allowed:
            return self.get_deck(deck_id)
        if "name" in allowed:
            allowed["name"] = re.sub(r"\s+", " ", str(allowed["name"])).strip()
            allowed["name_norm"] = normalize_text(allowed["name"])
        sets = ", ".join(f"{k} = ?" for k in allowed)
        with self.db.transaction() as conn:
            conn.execute(f"UPDATE flashcard_decks SET {sets} WHERE id = ?", (*allowed.values(), int(deck_id)))
        return self.get_deck(deck_id)

    def delete_deck(self, deck_id: int) -> dict[str, Any]:
        deck = self.get_deck(deck_id)
        if deck is None:
            return {"status": "not_found", "deck_id": deck_id}
        with self.db.transaction() as conn:
            ids = [r[0] for r in conn.execute("SELECT id FROM flashcards WHERE deck_id = ?", (int(deck_id),))]
            conn.execute("DELETE FROM flashcard_reviews WHERE deck_id = ?", (int(deck_id),))
            conn.execute("DELETE FROM flashcards WHERE deck_id = ?", (int(deck_id),))
            conn.execute("DELETE FROM flashcard_decks WHERE id = ?", (int(deck_id),))
        return {"status": "deleted", "deck": deck, "cards_deleted": len(ids)}

    # ------------------------------------------------------------------ cards
    def get_card(self, card_id: int) -> dict[str, Any] | None:
        with self.db.transaction() as conn:
            row = conn.execute("SELECT * FROM flashcards WHERE id = ?", (int(card_id),)).fetchone()
        return self._card_row(row) if row else None

    def list_cards(self, deck_id: int, include_suspended: bool = True) -> list[dict[str, Any]]:
        sql = "SELECT * FROM flashcards WHERE deck_id = ?"
        if not include_suspended:
            sql += " AND suspended = 0"
        with self.db.transaction() as conn:
            rows = conn.execute(sql + " ORDER BY id", (int(deck_id),)).fetchall()
        return [self._card_row(r) for r in rows]

    def add_card(self, deck_id: int, front: str, back: str, **extra: Any) -> dict[str, Any]:
        """Add one card. Returns ``{"status": "created"|"duplicate", "card": ...}``."""
        res = self.add_cards(deck_id, [{"front": front, "back": back, **extra}])
        if res["created"]:
            return {"status": "created", "card": res["created"][0]}
        if res["duplicates"]:
            return {"status": "duplicate", "card": res["duplicates"][0]}
        return {"status": "error", "message": (res["errors"] or ["Tarjeta inválida"])[0]}

    def add_cards(self, deck_id: int, cards: list[dict[str, Any]]) -> dict[str, Any]:
        """Bulk add with dedupe on the normalized front (per deck, and within the batch)."""
        if self.get_deck(deck_id) is None:
            raise KeyError(f"Mazo {deck_id} no existe")
        now = _iso(self.now())
        created: list[dict[str, Any]] = []
        duplicates: list[dict[str, Any]] = []
        errors: list[str] = []
        with self.db.transaction() as conn:
            existing = {
                r["front_norm"]: r["id"]
                for r in conn.execute("SELECT id, front_norm FROM flashcards WHERE deck_id = ?", (int(deck_id),))
            }
            new_ids: list[int] = []
            for raw in cards or []:
                if not isinstance(raw, dict):
                    errors.append(f"Formato inválido: {raw!r}")
                    continue
                front = str(raw.get("front") or "").strip()
                back = str(raw.get("back") or "").strip()
                if not front or not back:
                    errors.append(f"Falta anverso o reverso: {front or back or '?'}")
                    continue
                norm = normalize_text(front)
                if norm in existing:
                    duplicates.append({"id": existing[norm], "front": front})
                    continue
                card_type = str(raw.get("card_type") or "vocab").strip().lower()
                if card_type not in CARD_TYPES:
                    card_type = "vocab"
                tags = raw.get("tags") or []
                if isinstance(tags, str):
                    tags = [t.strip() for t in tags.split(",") if t.strip()]
                cur = conn.execute(
                    "INSERT INTO flashcards (deck_id, front, front_norm, back, example, example_translation, notes,"
                    " tags, card_type, state, due_at, interval_days, ease, reps, lapses, learning_step,"
                    " created_at, updated_at, suspended)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'new', ?, 0, ?, 0, 0, 0, ?, ?, 0)",
                    (
                        int(deck_id),
                        front,
                        norm,
                        back,
                        str(raw.get("example") or "").strip(),
                        str(raw.get("example_translation") or "").strip(),
                        str(raw.get("notes") or "").strip(),
                        json.dumps([str(t) for t in tags], ensure_ascii=False),
                        card_type,
                        now,
                        STARTING_EASE,
                        now,
                        now,
                    ),
                )
                existing[norm] = int(cur.lastrowid)
                new_ids.append(int(cur.lastrowid))
            if new_ids:
                marks = ",".join("?" * len(new_ids))
                rows = conn.execute(f"SELECT * FROM flashcards WHERE id IN ({marks}) ORDER BY id", new_ids).fetchall()
                created = [self._card_row(r) for r in rows]
        return {"created": created, "duplicates": duplicates, "errors": errors}

    def update_card(self, card_id: int, **fields: Any) -> dict[str, Any]:
        card = self.get_card(card_id)
        if card is None:
            return {"status": "not_found", "card_id": card_id}
        updates: dict[str, Any] = {}
        for key in _CARD_EDITABLE:
            if key not in fields or fields[key] is None:
                continue
            val = fields[key]
            if key == "tags":
                if isinstance(val, str):
                    val = [t.strip() for t in val.split(",") if t.strip()]
                val = json.dumps([str(t) for t in val], ensure_ascii=False)
            elif key == "suspended":
                val = 1 if val else 0
            elif key == "card_type":
                val = str(val).strip().lower()
                if val not in CARD_TYPES:
                    continue
            else:
                val = str(val).strip()
                if key in {"front", "back"} and not val:
                    continue
            updates[key] = val
        if "front" in updates:
            norm = normalize_text(updates["front"])
            with self.db.transaction() as conn:
                clash = conn.execute(
                    "SELECT id FROM flashcards WHERE deck_id = ? AND front_norm = ? AND id != ?",
                    (card["deck_id"], norm, int(card_id)),
                ).fetchone()
            if clash is not None:
                return {"status": "duplicate", "card_id": card_id, "existing_id": clash[0]}
            updates["front_norm"] = norm
        if not updates:
            return {"status": "unchanged", "card": card}
        updates["updated_at"] = _iso(self.now())
        sets = ", ".join(f"{k} = ?" for k in updates)
        with self.db.transaction() as conn:
            conn.execute(f"UPDATE flashcards SET {sets} WHERE id = ?", (*updates.values(), int(card_id)))
        return {"status": "updated", "card": self.get_card(card_id)}

    def suspend_card(self, card_id: int, suspended: bool = True) -> dict[str, Any]:
        return self.update_card(card_id, suspended=suspended)

    def delete_card(self, card_id: int) -> dict[str, Any]:
        card = self.get_card(card_id)
        if card is None:
            return {"status": "not_found", "card_id": card_id}
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM flashcard_reviews WHERE card_id = ?", (int(card_id),))
            conn.execute("DELETE FROM flashcards WHERE id = ?", (int(card_id),))
        return {"status": "deleted", "card": card}

    # ------------------------------------------------------------------ scheduler (pure)
    def _fuzz(self, card_id: int, reps: int, interval: float) -> float:
        if not self.enable_fuzz or interval < 3:
            return interval
        spread = 1 if interval < 7 else max(1, int(round(interval * 0.05)))
        rng = random.Random(f"{card_id}:{reps}")
        return float(max(1, interval + rng.randint(-spread, spread)))

    def schedule(self, card: dict[str, Any], grade: str) -> ScheduleResult:
        """Pure SM-2/Anki scheduling for `card` with `grade` (no persistence)."""
        grade = str(grade).strip().lower()
        if grade not in GRADES:
            raise ValueError(f"Nota inválida '{grade}'. Usa again|hard|good|easy.")
        state = card.get("state") or "new"
        ease = float(card.get("ease") or STARTING_EASE)
        ivl = float(card.get("interval_days") or 0)
        step = int(card.get("learning_step") or 0)
        lapses = int(card.get("lapses") or 0)
        cid = int(card.get("id") or 0)
        reps = int(card.get("reps") or 0)

        def graduate(days: float) -> ScheduleResult:
            # No fuzz on graduation so the buttons always read "1 d" / "4 d".
            return ScheduleResult("review", days, ease, 0, lapses, days * 1440)

        if state in ("new", "learning"):
            steps = LEARNING_STEPS_MIN
            step = min(step, len(steps) - 1) if state == "learning" else 0
            if grade == "again":
                return ScheduleResult("learning", 0.0, ease, 0, lapses, steps[0])
            if grade == "hard":
                delay = (steps[0] + steps[1]) / 2 if step == 0 and len(steps) > 1 else steps[step]
                return ScheduleResult("learning", 0.0, ease, step, lapses, delay)
            if grade == "good":
                if step + 1 < len(steps):
                    return ScheduleResult("learning", 0.0, ease, step + 1, lapses, steps[step + 1])
                return graduate(GRADUATING_INTERVAL_D)
            return graduate(EASY_INTERVAL_D)

        if state == "relearning":
            steps = RELEARNING_STEPS_MIN
            step = min(step, len(steps) - 1)
            base = max(1.0, ivl)
            if grade in ("again", "hard"):
                s = 0 if grade == "again" else step
                return ScheduleResult("relearning", base, ease, s, lapses, steps[s])
            if grade == "good":
                if step + 1 < len(steps):
                    return ScheduleResult("relearning", base, ease, step + 1, lapses, steps[step + 1])
                return ScheduleResult("review", base, ease, 0, lapses, base * 1440)
            new_ivl = base + 1
            return ScheduleResult("review", new_ivl, ease, 0, lapses, new_ivl * 1440)

        # review
        ivl = max(1.0, ivl)
        if grade == "again":
            new_ivl = max(1.0, round(ivl * LAPSE_INTERVAL_FACTOR))
            new_ease = max(MIN_EASE, round(ease - 0.20, 4))
            return ScheduleResult("relearning", new_ivl, new_ease, 0, lapses + 1, RELEARNING_STEPS_MIN[0])
        hard_ivl = max(ivl + 1, round(ivl * HARD_FACTOR))
        if grade == "hard":
            new_ivl = self._fuzz(cid, reps, hard_ivl)
            return ScheduleResult("review", new_ivl, max(MIN_EASE, round(ease - 0.15, 4)), 0, lapses, new_ivl * 1440)
        good_ivl = max(hard_ivl + 1, round(ivl * ease))
        if grade == "good":
            new_ivl = self._fuzz(cid, reps, good_ivl)
            return ScheduleResult("review", new_ivl, ease, 0, lapses, new_ivl * 1440)
        easy_ivl = max(good_ivl + 1, round(ivl * ease * EASY_BONUS))
        new_ivl = self._fuzz(cid, reps, easy_ivl)
        return ScheduleResult("review", new_ivl, round(ease + 0.15, 4), 0, lapses, new_ivl * 1440)

    def preview_intervals(self, card: dict[str, Any]) -> dict[str, str]:
        """Labels for the four grade buttons, e.g. ``{"again": "1 min", "hard": "6 min", "good": "10 min", "easy": "4 d"}``."""
        return {g: format_interval(self.schedule(card, g).due_in_minutes) for g in GRADES}

    # ------------------------------------------------------------------ reviewing
    def review(self, card_id: int, grade: str, response_ms: int | None = None) -> dict[str, Any]:
        """Apply `grade` to a card, persist the new schedule and log the review."""
        card = self.get_card(card_id)
        if card is None:
            return {"status": "not_found", "card_id": card_id}
        result = self.schedule(card, grade)
        now = self.now()
        due = now + timedelta(minutes=result.due_in_minutes)
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE flashcards SET state = ?, due_at = ?, interval_days = ?, ease = ?, reps = reps + 1,"
                " lapses = ?, learning_step = ?, updated_at = ? WHERE id = ?",
                (
                    result.state,
                    _iso(due),
                    result.interval_days,
                    result.ease,
                    result.lapses,
                    result.learning_step,
                    _iso(now),
                    int(card_id),
                ),
            )
            conn.execute(
                "INSERT INTO flashcard_reviews (card_id, deck_id, reviewed_at, grade, prev_state, prev_interval,"
                " new_interval, response_ms) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    int(card_id),
                    card["deck_id"],
                    _iso(now),
                    str(grade).strip().lower(),
                    card["state"],
                    float(card.get("interval_days") or 0),
                    result.interval_days,
                    int(response_ms) if response_ms is not None else None,
                ),
            )
        updated = self.get_card(card_id) or {}
        return {
            "status": "reviewed",
            "card": updated,
            "grade": str(grade).strip().lower(),
            "next_in": format_interval(result.due_in_minutes),
            "due_at": _iso(due),
        }

    def _new_reviewed_today(self, conn: Any, deck_id: int | None) -> int:
        start, end = self._local_day_bounds_utc(self._local_today())
        sql = (
            "SELECT COUNT(DISTINCT card_id) FROM flashcard_reviews"
            " WHERE prev_state = 'new' AND reviewed_at >= ? AND reviewed_at < ?"
        )
        params: list[Any] = [start, end]
        if deck_id is not None:
            sql += " AND deck_id = ?"
            params.append(int(deck_id))
        return int(conn.execute(sql, params).fetchone()[0])

    def due_cards(
        self,
        deck_id: int | None = None,
        limit: int = 20,
        new_limit_per_day: int = 15,
        *,
        learn_ahead_minutes: float = 0.0,
    ) -> list[dict[str, Any]]:
        """Cards to study now: due learning → due reviews (whole local day) → new (daily cap)."""
        now = self.now()
        now_iso = _iso(now)
        ahead_iso = _iso(now + timedelta(minutes=learn_ahead_minutes))
        _, end_of_day = self._local_day_bounds_utc(self._local_today())
        deck_sql = " AND deck_id = ?" if deck_id is not None else ""
        deck_params: list[Any] = [int(deck_id)] if deck_id is not None else []
        limit = max(1, int(limit))
        with self.db.transaction() as conn:
            learning = conn.execute(
                "SELECT * FROM flashcards WHERE suspended = 0 AND state IN ('learning', 'relearning')"
                f" AND due_at <= ?{deck_sql} ORDER BY due_at, id LIMIT ?",
                (ahead_iso, *deck_params, limit),
            ).fetchall()
            reviews = conn.execute(
                f"SELECT * FROM flashcards WHERE suspended = 0 AND state = 'review' AND due_at < ?{deck_sql}"
                " ORDER BY due_at, id LIMIT ?",
                (end_of_day, *deck_params, limit),
            ).fetchall()
            new_left = max(0, int(new_limit_per_day) - self._new_reviewed_today(conn, deck_id))
            news = (
                conn.execute(
                    f"SELECT * FROM flashcards WHERE suspended = 0 AND state = 'new'{deck_sql} ORDER BY id LIMIT ?",
                    (*deck_params, new_left),
                ).fetchall()
                if new_left
                else []
            )
        # Learning cards strictly due first; the learn-ahead ones go last.
        strictly = [r for r in learning if r["due_at"] <= now_iso]
        ahead = [r for r in learning if r["due_at"] > now_iso]
        ordered = [*strictly, *reviews, *news, *ahead]
        return [self._card_row(r) for r in ordered[:limit]]

    def next_card(self, deck_id: int | None = None, new_limit_per_day: int = 15) -> dict[str, Any] | None:
        """Next card for a review session (allows learning cards due within 20 min when nothing else is due)."""
        cards = self.due_cards(deck_id, limit=1, new_limit_per_day=new_limit_per_day)
        if not cards:
            cards = self.due_cards(
                deck_id, limit=1, new_limit_per_day=new_limit_per_day, learn_ahead_minutes=LEARN_AHEAD_MIN
            )
        return cards[0] if cards else None

    def session_payload(self, deck_id: int | None = None, new_limit_per_day: int = 15) -> dict[str, Any]:
        """Next card + button previews + remaining counts (used by web and Telegram)."""
        card = self.next_card(deck_id, new_limit_per_day=new_limit_per_day)
        remaining = self.remaining_counts(deck_id, new_limit_per_day=new_limit_per_day)
        if card is None:
            return {"card": None, "intervals": {}, "remaining": remaining, "deck": None}
        deck = self.get_deck(card["deck_id"])
        return {"card": card, "intervals": self.preview_intervals(card), "remaining": remaining, "deck": deck}

    def remaining_counts(self, deck_id: int | None = None, new_limit_per_day: int = 15) -> dict[str, int]:
        cards = self.due_cards(deck_id, limit=10_000, new_limit_per_day=new_limit_per_day)
        counts = {"new": 0, "learning": 0, "review": 0}
        for c in cards:
            key = "learning" if c["state"] in ("learning", "relearning") else c["state"]
            counts[key] = counts.get(key, 0) + 1
        counts["total"] = len(cards)
        return counts

    # ------------------------------------------------------------------ stats
    @staticmethod
    def _empty_counts() -> dict[str, int]:
        return {"total": 0, "new": 0, "learning": 0, "review": 0, "suspended": 0, "due_today": 0}

    def _deck_counts(self, deck_id: int | None = None) -> dict[int, dict[str, int]]:
        _, end_of_day = self._local_day_bounds_utc(self._local_today())
        now_iso = _iso(self.now())
        sql = (
            "SELECT deck_id,"
            " COUNT(*) AS total,"
            " SUM(CASE WHEN state = 'new' AND suspended = 0 THEN 1 ELSE 0 END) AS new,"
            " SUM(CASE WHEN state IN ('learning','relearning') AND suspended = 0 THEN 1 ELSE 0 END) AS learning,"
            " SUM(CASE WHEN state = 'review' AND suspended = 0 THEN 1 ELSE 0 END) AS review,"
            " SUM(CASE WHEN suspended = 1 THEN 1 ELSE 0 END) AS suspended,"
            " SUM(CASE WHEN suspended = 0 AND ((state = 'review' AND due_at < ?)"
            "   OR (state IN ('learning','relearning') AND due_at <= ?)) THEN 1 ELSE 0 END) AS due_today"
            " FROM flashcards"
        )
        params: list[Any] = [end_of_day, now_iso]
        if deck_id is not None:
            sql += " WHERE deck_id = ?"
            params.append(int(deck_id))
        sql += " GROUP BY deck_id"
        with self.db.transaction() as conn:
            rows = conn.execute(sql, params).fetchall()
        return {
            int(r["deck_id"]): {k: int(r[k] or 0) for k in ("total", "new", "learning", "review", "suspended", "due_today")}
            for r in rows
        }

    def _review_days(self, deck_id: int | None) -> set[date]:
        sql = "SELECT reviewed_at FROM flashcard_reviews"
        params: list[Any] = []
        if deck_id is not None:
            sql += " WHERE deck_id = ?"
            params.append(int(deck_id))
        with self.db.transaction() as conn:
            rows = conn.execute(sql, params).fetchall()
        return {_parse(r[0]).astimezone(self.tz).date() for r in rows}

    def stats(self, deck_id: int | None = None, new_limit_per_day: int = 15) -> dict[str, Any]:
        """Global (or per-deck) dashboard: due today, states, reviewed today, streak and 30-day retention."""
        per_deck = self._deck_counts(deck_id)
        totals = self._empty_counts()
        for counts in per_deck.values():
            for k, v in counts.items():
                totals[k] += v

        today = self._local_today()
        start, end = self._local_day_bounds_utc(today)
        since_30 = _iso(self.now() - timedelta(days=30))
        deck_sql = " AND deck_id = ?" if deck_id is not None else ""
        deck_params: list[Any] = [int(deck_id)] if deck_id is not None else []
        with self.db.transaction() as conn:
            reviewed_today = int(
                conn.execute(
                    f"SELECT COUNT(*) FROM flashcard_reviews WHERE reviewed_at >= ? AND reviewed_at < ?{deck_sql}",
                    (start, end, *deck_params),
                ).fetchone()[0]
            )
            ret_row = conn.execute(
                "SELECT COUNT(*) AS n, SUM(CASE WHEN grade != 'again' THEN 1 ELSE 0 END) AS ok"
                f" FROM flashcard_reviews WHERE prev_state = 'review' AND reviewed_at >= ?{deck_sql}",
                (since_30, *deck_params),
            ).fetchone()
            new_left = max(0, int(new_limit_per_day) - self._new_reviewed_today(conn, deck_id))

        days = self._review_days(deck_id)
        streak = 0
        cursor = today if today in days else today - timedelta(days=1)
        while cursor in days:
            streak += 1
            cursor -= timedelta(days=1)

        n = int(ret_row["n"] or 0)
        retention = round(int(ret_row["ok"] or 0) / n, 3) if n else None
        new_today = min(totals["new"], new_left)
        decks_meta = {d["id"]: d for d in self.list_decks(with_stats=False)}
        return {
            "due_today": totals["due_today"] + new_today,
            "due_reviews": totals["due_today"],
            "new_available_today": new_today,
            "new": totals["new"],
            "learning": totals["learning"],
            "review": totals["review"],
            "suspended": totals["suspended"],
            "total": totals["total"],
            "reviewed_today": reviewed_today,
            "streak_days": streak,
            "studied_today": today in days,
            "retention_30d": retention,
            "reviews_30d": n,
            "per_deck": [
                {"deck_id": did, "name": decks_meta.get(did, {}).get("name", "?"), **counts}
                for did, counts in sorted(per_deck.items())
            ],
        }

    # ------------------------------------------------------------------ audio
    def voice_for(self, language: str, gender: str = "female") -> str:
        lang = normalize_language(language)
        if (gender or "").lower().startswith(("m", "h")) and lang in ALT_LANGUAGE_VOICES:
            return ALT_LANGUAGE_VOICES[lang]
        return LANGUAGE_VOICES.get(lang, LANGUAGE_VOICES["es"])

    async def speech_for_text_async(
        self, text: str, language: str = "fr", gender: str = "female", slow: bool = False
    ) -> tuple[Path, str]:
        """Cached mp3 for free text in a given language (Mr. Che's `speak_text`). Returns (path, voice)."""
        clean = _speech_text(text)[:SPEECH_MAX_CHARS].strip()
        if not clean:
            raise ValueError("No hay texto que pronunciar.")
        lang = normalize_language(language, default="fr")
        if lang not in LANGUAGE_VOICES:
            supported = ", ".join(sorted(LANGUAGE_VOICES))
            raise ValueError(f"Idioma '{language}' sin voz disponible. Usa uno de: {supported}.")
        voice = self.voice_for(lang, gender)
        rate = "-25%" if slow else "-8%"
        path = self._audio_path(f"{rate}|{clean}", voice)
        if path.is_file() and path.stat().st_size > 0:
            return path, voice
        if self.tts_factory is _edge_tts_mp3:
            produced = _edge_tts_mp3(clean, voice, rate=rate)
        else:
            produced = self.tts_factory(clean, voice)
        audio = await produced if inspect.isawaitable(produced) else produced
        if not audio:
            raise RuntimeError("El motor de voz no devolvió audio.")
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(bytes(audio))
        tmp.replace(path)
        return path, voice

    def speech_for_text(
        self, text: str, language: str = "fr", gender: str = "female", slow: bool = False
    ) -> tuple[Path, str]:
        """Sync wrapper for :meth:`speech_for_text_async`, safe even if a loop runs on this thread."""
        coro_factory = lambda: self.speech_for_text_async(text, language, gender, slow)  # noqa: E731
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(coro_factory())
        import concurrent.futures

        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(lambda: asyncio.run(coro_factory())).result()

    def _audio_target(self, card_id: int, side: str) -> tuple[str, str]:
        card = self.get_card(card_id)
        if card is None:
            raise KeyError(f"Tarjeta {card_id} no existe")
        deck = self.get_deck(card["deck_id"]) or {}
        target_lang = deck.get("language") or "fr"
        native_lang = deck.get("native_language") or "es"
        side = (side or "front").lower()
        if side == "front":
            return _speech_text(card["front"]), self.voice_for(target_lang)
        if side == "example":
            return _speech_text(card.get("example") or ""), self.voice_for(target_lang)
        if side == "back":
            return _speech_text(card["back"]), self.voice_for(native_lang)
        raise ValueError("side debe ser 'front', 'example' o 'back'")

    def _audio_path(self, text: str, voice: str) -> Path:
        digest = hashlib.sha256(f"{voice}|{text}".encode("utf-8")).hexdigest()[:32]
        return self.audio_dir / f"{digest}.mp3"

    async def audio_for_async(self, card_id: int, side: str = "front") -> Path | None:
        """Path to the cached mp3 pronunciation for a card side (generated on first use)."""
        text, voice = self._audio_target(card_id, side)
        if not text:
            return None
        path = self._audio_path(text, voice)
        if path.is_file() and path.stat().st_size > 0:
            return path
        produced = self.tts_factory(text, voice)
        audio = await produced if inspect.isawaitable(produced) else produced
        if not audio:
            return None
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(bytes(audio))
        tmp.replace(path)
        return path

    def audio_for(self, card_id: int, side: str = "front") -> Path | None:
        """Sync wrapper for :meth:`audio_for_async` (do not call from inside a running event loop)."""
        return asyncio.run(self.audio_for_async(card_id, side))

    # ------------------------------------------------------------------ vault export
    def export_to_vault(self, vault_service: Any, deck_id: int) -> dict[str, Any]:
        """Write/refresh `Idiomas/<Idioma>/Flashcards - <deck>.md` with a table of the deck's cards."""
        from src.core.vault_provenance import requested_writer

        deck = self.get_deck(deck_id)
        if deck is None:
            return {"status": "not_found", "deck_id": deck_id}
        language_name = LANGUAGE_NAMES_ES.get(deck["language"], deck["language"].upper())
        cards = self.list_cards(deck_id)

        def cell(value: str) -> str:
            return str(value or "").replace("|", "\\|").replace("\n", " ").strip()

        lines = [
            f"Mazo **{deck['name']}** ({language_name} → {LANGUAGE_NAMES_ES.get(deck['native_language'], deck['native_language'])}). "
            f"{len(cards)} tarjetas. Repásalas en la web o con `/repaso` en Telegram.",
            "",
            "| # | " + language_name + " | Español | Ejemplo | Notas | Estado |",
            "|---|---|---|---|---|---|",
        ]
        for idx, c in enumerate(cards, 1):
            example = cell(c.get("example"))
            if c.get("example_translation"):
                example = f"{example} — _{cell(c['example_translation'])}_"
            lines.append(
                f"| {idx} | {cell(c['front'])} | {cell(c['back'])} | {example} | {cell(c.get('notes'))} | {c['state']} |"
            )
        with requested_writer("teacher"):
            res = vault_service.upsert_note(
                folder=f"Idiomas/{language_name}",
                title=f"Flashcards - {deck['name']}",
                content="\n".join(lines),
                tags=["idiomas", deck["language"], "flashcards"],
                summary=f"Flashcards del mazo {deck['name']}",
                mode="replace_body",
            )
        return res if isinstance(res, dict) else {"status": "ok", "result": res}


async def _edge_tts_mp3(text: str, voice: str, rate: str = "-8%") -> bytes:
    """Default TTS backend: edge-tts neural voice → raw mp3 bytes."""
    import edge_tts

    communicate = edge_tts.Communicate(text, voice, rate=rate)
    chunks = bytearray()
    async for chunk in communicate.stream():
        if chunk.get("type") == "audio":
            chunks.extend(chunk["data"])
    return bytes(chunks)
