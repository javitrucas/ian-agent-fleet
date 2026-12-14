"""Read-only chat helpers: per-turn trace lookup and full-text message search.

Mounted from ``create_web_app`` like the other feature routers, so the global
``WEB_AUTH_TOKEN`` middleware protects it the same way.
"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException, Query

from src.core.langfuse_export import redact_secrets

_TEXT_KEYS = ("detail", "name", "user_message", "error")


def _redact_trace(trace: dict[str, Any]) -> dict[str, Any]:
    out = dict(trace)
    for key in _TEXT_KEYS:
        if isinstance(out.get(key), str):
            out[key] = redact_secrets(out[key])
    spans: list[dict[str, Any]] = []
    for span in out.get("spans") or []:
        if not isinstance(span, dict):
            continue
        clean = dict(span)
        for key in _TEXT_KEYS:
            if isinstance(clean.get(key), str):
                clean[key] = redact_secrets(clean[key])
        spans.append(clean)
    out["spans"] = spans
    return out


def build_chat_extras_router(container: Any) -> APIRouter:
    router = APIRouter(tags=["chat"])

    @router.get("/api/turns/{turn_id}")
    async def get_turn(turn_id: str) -> dict[str, Any]:
        trace = await asyncio.to_thread(container.db.get_turn_trace, turn_id)
        if trace is None:
            raise HTTPException(status_code=404, detail="Turno no encontrado.")
        return _redact_trace(trace)

    @router.get("/api/messages/search")
    async def search_messages(
        q: str = Query("", max_length=200),
        limit: int = Query(30, ge=1, le=100),
    ) -> dict[str, Any]:
        results = await asyncio.to_thread(container.db.search_messages, q, limit=limit)
        for item in results:
            item["snippet"] = redact_secrets(item.get("snippet", ""))
        return {"query": q, "results": results}

    return router
