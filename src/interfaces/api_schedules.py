"""REST API for agent schedules (`/api/schedules`). Mounted with ``app.include_router(build_schedules_router(container))``."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from src.core.schedules import ScheduleError, ScheduleNotFound, ScheduleService


# Request models MUST live at module level: with `from __future__ import annotations`,
# function-local models are unresolvable by FastAPI and every request turns into a 422.
class ScheduleCreateRequest(BaseModel):
    name: str
    prompt: str = ""
    kind: str
    spec: dict[str, Any] | None = None
    time: str | None = None
    weekdays: list[int] | None = None
    at: str | None = None
    every_minutes: int | None = None
    start: str | None = None
    end: str | None = None
    cron: str | None = None
    agent: str = "orchestrator"
    action: str = "prompt"
    params: dict[str, Any] | None = None
    enabled: bool = True
    deliver_telegram: bool = True
    deliver_web: bool = True


class ScheduleUpdateRequest(BaseModel):
    name: str | None = None
    prompt: str | None = None
    kind: str | None = None
    spec: dict[str, Any] | None = None
    time: str | None = None
    weekdays: list[int] | None = None
    at: str | None = None
    every_minutes: int | None = None
    start: str | None = None
    end: str | None = None
    cron: str | None = None
    agent: str | None = None
    action: str | None = None
    params: dict[str, Any] | None = None
    enabled: bool | None = None
    deliver_telegram: bool | None = None
    deliver_web: bool | None = None


def build_schedules_router(container: Any) -> APIRouter:
    """Router for `/api/schedules`; reads ``container.schedule_service`` lazily (503 if missing)."""
    router = APIRouter(prefix="/api/schedules", tags=["schedules"])

    def _svc() -> ScheduleService:
        svc = getattr(container, "schedule_service", None)
        if svc is None:
            raise HTTPException(status_code=503, detail="Servicio de programaciones no disponible.")
        return svc

    async def _call(fn: Any, *args: Any, **kwargs: Any) -> Any:
        try:
            return await asyncio.to_thread(fn, *args, **kwargs)
        except ScheduleNotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ScheduleError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("")
    async def list_schedules() -> dict[str, Any]:
        svc = _svc()
        items = await asyncio.to_thread(lambda: [svc.to_public(s) for s in svc.list()])
        return {"schedules": items, "timezone": svc.timezone_name}

    @router.get("/preview")
    async def preview_schedule(
        kind: str = Query(...),
        time: str = Query(""),
        weekdays: str = Query("", description="Lista separada por comas, 0=lunes … 6=domingo."),
        at: str = Query(""),
        every_minutes: int = Query(0),
        start: str = Query(""),
        end: str = Query(""),
        cron: str = Query(""),
        count: int = Query(5, ge=1, le=20),
    ) -> dict[str, Any]:
        svc = _svc()
        spec: dict[str, Any] = {
            "time": time,
            "weekdays": weekdays,
            "at": at,
            "every_minutes": every_minutes,
            "start": start,
            "end": end,
            "cron": cron,
        }
        spec = {k: v for k, v in spec.items() if v not in ("", 0, None)}
        result = await _call(svc.preview, kind.strip().lower(), spec, count)
        return {**result, "timezone": svc.timezone_name}

    @router.post("")
    async def create_schedule(payload: ScheduleCreateRequest) -> dict[str, Any]:
        svc = _svc()
        sched = await _call(svc.create, payload.model_dump(exclude_none=True), created_by="web")
        return {"schedule": svc.to_public(sched)}

    @router.get("/{schedule_id}")
    async def get_schedule(schedule_id: str) -> dict[str, Any]:
        svc = _svc()
        sched = await asyncio.to_thread(svc.get, schedule_id)
        if sched is None:
            raise HTTPException(status_code=404, detail="Programación no encontrada.")
        return {"schedule": svc.to_public(sched)}

    @router.patch("/{schedule_id}")
    async def update_schedule(schedule_id: str, payload: ScheduleUpdateRequest) -> dict[str, Any]:
        svc = _svc()
        sched = await _call(svc.update, schedule_id, payload.model_dump(exclude_none=True))
        return {"schedule": svc.to_public(sched)}

    @router.delete("/{schedule_id}")
    async def delete_schedule(schedule_id: str) -> dict[str, Any]:
        svc = _svc()
        deleted = await asyncio.to_thread(svc.delete, schedule_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Programación no encontrada.")
        return {"status": "deleted", "id": schedule_id}

    @router.post("/{schedule_id}/run")
    async def run_schedule_now(schedule_id: str) -> dict[str, Any]:
        svc = _svc()
        loop = asyncio.get_running_loop()
        try:
            res = await asyncio.to_thread(svc.run_now, schedule_id, loop=loop)
        except ScheduleNotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ScheduleError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return res

    @router.get("/{schedule_id}/runs")
    async def list_schedule_runs(schedule_id: str, limit: int = Query(20, ge=1, le=200)) -> dict[str, Any]:
        svc = _svc()
        if await asyncio.to_thread(svc.get, schedule_id) is None:
            raise HTTPException(status_code=404, detail="Programación no encontrada.")
        runs = await asyncio.to_thread(svc.list_runs, schedule_id, limit)
        return {"runs": runs}

    return router
