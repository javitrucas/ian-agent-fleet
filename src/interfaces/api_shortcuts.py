"""iOS Shortcuts ingestion (`POST /api/shortcuts/payment`).

The "Transaction" automation on Javi's iPhone sends each Apple Pay payment here with
``Authorization: Bearer <WEB_AUTH_TOKEN>`` (checked by the web security middleware). Body
(JSON, or a form with the same fields)::

    {"merchant": "Tesco", "amount": "12,50 €", "card": "Revolut", "name": "…", "date": "2026-12-14T13:45:00+00:00"}

Only ``merchant`` and ``amount`` are required. The answer is a short Spanish text the Shortcut
can show as a notification.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import APIRouter, HTTPException, Request


async def _read_payload(request: Request) -> dict[str, Any]:
    raw = await request.body()
    if not raw:
        return {}
    ctype = request.headers.get("content-type", "").lower()
    if "form" in ctype:
        form = await request.form()
        return {k: str(v) for k, v in form.items()}
    try:
        data = json.loads(raw.decode("utf-8", errors="replace"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="El cuerpo debe ser JSON.") from exc
    if not isinstance(data, dict):
        raise HTTPException(status_code=400, detail="El cuerpo debe ser un objeto JSON.")
    return data


def build_shortcuts_router(container: Any) -> APIRouter:
    router = APIRouter()

    @router.post("/api/shortcuts/payment")
    async def ingest_apple_pay_payment(request: Request) -> dict[str, Any]:
        svc = getattr(container, "expenses_autofill", None)
        if svc is None:
            raise HTTPException(status_code=503, detail="El registro de pagos no está disponible.")
        payload = await _read_payload(request)
        result = await asyncio.to_thread(svc.ingest_payment, payload)
        if not result.get("ok"):
            raise HTTPException(status_code=400, detail=result.get("message") or "Pago no válido.")
        return result

    return router
