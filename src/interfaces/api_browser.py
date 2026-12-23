"""REST endpoints for Elias's browser: traveler profile, live status, latest screenshot and close."""

from __future__ import annotations

import asyncio
import base64
import json
import time
from typing import Any, AsyncIterator

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response, StreamingResponse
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

    @router.get("/live")
    async def live_view(session_id: str = Query(..., min_length=1, max_length=128)) -> StreamingResponse:
        """SSE of what Elias is doing in this session: page frames and the pointer. View only."""
        svc = _svc()
        return StreamingResponse(
            _live_events(svc, session_id), media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    return router


_LIVE_POLL_SEC = 0.15
_LIVE_IDLE_TICK_SEC = 0.6
_LIVE_KEEPALIVE_SEC = 15.0


async def _live_events(svc: BrowserService, session_id: str) -> AsyncIterator[str]:
    frame_seq = action_seq = -1
    last_state: tuple[bool, str] | None = None
    last_sent = last_frame = time.monotonic()
    svc.live_attach(session_id)
    try:
        while True:
            state = svc.live_state(session_id)
            if state is None:
                return
            event: dict[str, Any] = {}
            now = time.monotonic()
            if (state["open"], state["url"]) != last_state:
                last_state = (state["open"], state["url"])
                event.update(open=state["open"], url=state["url"])
            if state["action_seq"] != action_seq:
                action_seq = state["action_seq"]
                event["action"] = state["action"]
            if state["frame"] and state["frame_seq"] != frame_seq:
                frame_seq, last_frame = state["frame_seq"], now
                event["frame"] = base64.b64encode(state["frame"]).decode("ascii")
            if event:
                last_sent = now
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
            elif now - last_sent > _LIVE_KEEPALIVE_SEC:
                last_sent = now
                yield ": sigo aquí\n\n"
            if state["open"] and now - last_frame > _LIVE_IDLE_TICK_SEC:
                last_frame = now
                await asyncio.to_thread(svc.live_tick, session_id)
            await asyncio.sleep(_LIVE_POLL_SEC)
    finally:
        # The generator may be closing because the client left: do not await here.
        asyncio.get_running_loop().run_in_executor(None, svc.live_detach, session_id)
