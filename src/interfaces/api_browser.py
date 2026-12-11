"""REST endpoints for Elias's browser: traveler profile, live status, latest screenshot and close."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict

from src.tools.browser import BrowserService


class TravelerProfilePayload(BaseModel):
    """Traveler profile body. Extra keys are forwarded so the service can reject document/payment fields."""

    model_config = ConfigDict(extra="allow")

    first_name: str | None = None
    last_name: str | None = None
    email: str | None = None
    phone: str | None = None
    birth_date: str | None = None
    nationality: str | None = None
    home_airport: str | None = None
    preferred_currency: str | None = None
    notes: str | None = None


class BrowserCloseRequest(BaseModel):
    session_id: str | None = None


def build_browser_router(container: Any) -> APIRouter:
    """Router for /api/browser/*. Returns 503 when the container has no browser service."""
    router = APIRouter(prefix="/api/browser", tags=["browser"])

    def _svc() -> BrowserService:
        svc = getattr(container, "browser_service", None)
        if svc is None:
            raise HTTPException(status_code=503, detail="El navegador de Elias no está configurado.")
        return svc

    @router.get("/profile")
    async def get_profile() -> dict[str, Any]:
        svc = _svc()
        return {"profile": svc.get_profile()}

    @router.put("/profile")
    async def put_profile(payload: TravelerProfilePayload) -> dict[str, Any]:
        svc = _svc()
        data = payload.model_dump(exclude_none=True)
        try:
            saved = svc.set_profile(data)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"status": "saved", "profile": saved}

    @router.get("/status")
    async def get_status() -> dict[str, Any]:
        svc = _svc()
        return await asyncio.to_thread(svc.status)

    @router.post("/close")
    async def close_browser(payload: BrowserCloseRequest | None = None) -> dict[str, Any]:
        svc = _svc()
        if payload is not None and payload.session_id:
            res = await asyncio.to_thread(svc.close_session, payload.session_id)
        else:
            await asyncio.to_thread(svc.close_all)
            res = {"status": "closed", "message": "Navegador cerrado."}
        return {**res, "browser": await asyncio.to_thread(svc.status)}

    @router.get("/screenshot")
    async def get_screenshot(
        session_id: str = Query("", description="Sesión concreta (por defecto la última usada)."),
        fresh: bool = Query(True, description="Capturar de nuevo si la pestaña sigue abierta."),
    ) -> Response:
        svc = _svc()
        png = await asyncio.to_thread(svc.latest_screenshot, session_id or None, fresh=fresh)
        if not png:
            raise HTTPException(status_code=404, detail="No hay ninguna captura del navegador todavía.")
        return Response(content=png, media_type="image/png", headers={"Cache-Control": "no-store"})

    return router
