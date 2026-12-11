"""REST endpoints for spaced-repetition flashcards (web review UI).

Mounted under ``/api/flashcards`` so the global web-security middleware
(``install_web_security``: host allowlist, cross-site write block and optional
``WEB_AUTH_TOKEN``) applies to every route automatically.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from src.core.flashcards import FlashcardService

# Pydantic models live at module level (function-local models + postponed annotations → 422).


class DeckCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    language: str = "fr"
    native_language: str = "es"
    description: str = ""


class CardIn(BaseModel):
    front: str = Field(min_length=1, max_length=500)
    back: str = Field(min_length=1, max_length=500)
    example: str = ""
    example_translation: str = ""
    notes: str = ""
    tags: list[str] = Field(default_factory=list)
    card_type: str = "vocab"


class CardsBulkIn(BaseModel):
    cards: list[CardIn] = Field(min_length=1, max_length=500)


class CardPatch(BaseModel):
    front: str | None = None
    back: str | None = None
    example: str | None = None
    example_translation: str | None = None
    notes: str | None = None
    tags: list[str] | None = None
    card_type: str | None = None
    suspended: bool | None = None


class ReviewIn(BaseModel):
    card_id: int
    grade: Literal["again", "hard", "good", "easy"]
    response_ms: int | None = Field(default=None, ge=0, le=3_600_000)
    deck_id: int | None = None


def build_flashcards_router(container: Any) -> APIRouter:
    """Build the `/api/flashcards` router; the service is read lazily from `container.flashcard_service`."""
    router = APIRouter(prefix="/api/flashcards", tags=["flashcards"])

    def _svc() -> FlashcardService:
        svc = getattr(container, "flashcard_service", None)
        if svc is None:
            raise HTTPException(status_code=503, detail="Flashcards no disponibles.")
        return svc

    def _deck_or_404(svc: FlashcardService, deck_id: int) -> dict[str, Any]:
        deck = svc.get_deck(deck_id)
        if deck is None:
            raise HTTPException(status_code=404, detail="Mazo no encontrado.")
        return deck

    @router.get("/decks")
    def list_decks() -> dict[str, Any]:
        svc = _svc()
        return {"decks": svc.list_decks(with_stats=True), "stats": svc.stats()}

    @router.post("/decks")
    def create_deck(body: DeckCreate) -> dict[str, Any]:
        deck = _svc().create_deck(
            body.name, language=body.language, native_language=body.native_language, description=body.description
        )
        created = bool(deck.pop("created", False))
        return {"status": "created" if created else "exists", "deck": deck}

    @router.get("/decks/{deck_id}/cards")
    def list_cards(deck_id: int) -> dict[str, Any]:
        svc = _svc()
        deck = _deck_or_404(svc, deck_id)
        cards = svc.list_cards(deck_id)
        return {"deck": deck, "cards": cards, "stats": svc.stats(deck_id)}

    @router.post("/decks/{deck_id}/cards")
    def add_cards(deck_id: int, body: CardsBulkIn) -> dict[str, Any]:
        svc = _svc()
        _deck_or_404(svc, deck_id)
        res = svc.add_cards(deck_id, [c.model_dump() for c in body.cards])
        return {"status": "ok", **res}

    @router.delete("/decks/{deck_id}")
    def delete_deck(deck_id: int, confirm: bool = Query(False)) -> dict[str, Any]:
        # Direct user action from the UI; requires an explicit `?confirm=true`.
        svc = _svc()
        _deck_or_404(svc, deck_id)
        if not confirm:
            raise HTTPException(status_code=400, detail="Añade ?confirm=true para borrar el mazo.")
        return svc.delete_deck(deck_id)

    @router.patch("/cards/{card_id}")
    def patch_card(card_id: int, body: CardPatch) -> dict[str, Any]:
        res = _svc().update_card(card_id, **body.model_dump(exclude_unset=True))
        if res.get("status") == "not_found":
            raise HTTPException(status_code=404, detail="Tarjeta no encontrada.")
        if res.get("status") == "duplicate":
            raise HTTPException(status_code=409, detail="Ya existe otra tarjeta con ese anverso en el mazo.")
        return res

    @router.delete("/cards/{card_id}")
    def delete_card(card_id: int) -> dict[str, Any]:
        res = _svc().delete_card(card_id)
        if res.get("status") == "not_found":
            raise HTTPException(status_code=404, detail="Tarjeta no encontrada.")
        return res

    @router.get("/review/next")
    def review_next(deck_id: int | None = Query(None)) -> dict[str, Any]:
        svc = _svc()
        if deck_id is not None:
            _deck_or_404(svc, deck_id)
        return svc.session_payload(deck_id)

    @router.post("/review")
    def review(body: ReviewIn) -> dict[str, Any]:
        svc = _svc()
        res = svc.review(body.card_id, body.grade, response_ms=body.response_ms)
        if res.get("status") == "not_found":
            raise HTTPException(status_code=404, detail="Tarjeta no encontrada.")
        deck_id = body.deck_id
        return {**res, "next": svc.session_payload(deck_id)}

    @router.get("/stats")
    def stats(deck_id: int | None = Query(None)) -> dict[str, Any]:
        return _svc().stats(deck_id)

    @router.get("/cards/{card_id}/audio")
    async def card_audio(card_id: int, side: Literal["front", "example", "back"] = Query("front")) -> FileResponse:
        svc = _svc()
        try:
            path = await svc.audio_for_async(card_id, side)
        except KeyError:
            raise HTTPException(status_code=404, detail="Tarjeta no encontrada.") from None
        except Exception as exc:  # noqa: BLE001 - TTS/network failure
            raise HTTPException(status_code=502, detail=f"No se pudo generar el audio: {str(exc)[:120]}") from exc
        if path is None:
            raise HTTPException(status_code=404, detail="Esta cara de la tarjeta no tiene texto.")
        return FileResponse(
            str(path), media_type="audio/mpeg", headers={"Cache-Control": "private, max-age=604800"}
        )

    return router
