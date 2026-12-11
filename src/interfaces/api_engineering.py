"""REST endpoints for el Taller de Valencia (autonomous engineering tasks)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field


class EngineeringTaskCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=140)
    instructions: str = Field(..., min_length=10, max_length=20000)
    base_branch: str = Field("main", max_length=100)


class EngineeringTaskFeedback(BaseModel):
    feedback: str = Field(..., min_length=3, max_length=20000)


class EngineeringTaskMerge(BaseModel):
    method: str = "squash"
    force: bool = False


def build_engineering_router(container: Any) -> APIRouter:
    """Router for ``/api/engineering``; the service lives at ``container.engineering_service``."""
    router = APIRouter(prefix="/api/engineering", tags=["engineering"])

    def _svc() -> Any:
        svc = getattr(container, "engineering_service", None)
        if svc is None:
            raise HTTPException(status_code=503, detail="El Taller de ingeniería no está disponible.")
        return svc

    def _task_or_404(svc: Any, task_id: str) -> dict[str, Any]:
        task = svc.get_task(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail=f"No existe la tarea {task_id}.")
        return task

    @router.get("/tasks")
    async def list_tasks(status: str = "", limit: int = 50) -> dict[str, Any]:
        svc = _svc()
        tasks = await run_in_threadpool(svc.list_tasks, status, max(1, min(200, int(limit))))
        return {"tasks": tasks, "active": sum(1 for t in tasks if t.get("active"))}

    @router.get("/tasks/{task_id}")
    async def get_task(task_id: str) -> dict[str, Any]:
        svc = _svc()
        return await run_in_threadpool(_task_or_404, svc, task_id)

    @router.get("/tasks/{task_id}/diff")
    async def get_task_diff(task_id: str, format: str = "json") -> Any:  # noqa: A002 - query param name
        svc = _svc()
        try:
            res = await run_in_threadpool(svc.get_task_diff, task_id)
        except KeyError:
            raise HTTPException(status_code=404, detail=f"No existe la tarea {task_id}.") from None
        if format == "text":
            return PlainTextResponse(res.get("diff") or "")
        return res

    @router.post("/tasks")
    async def create_task(body: EngineeringTaskCreate) -> dict[str, Any]:
        # The web button is the user's explicit confirmation: no extra gate here.
        svc = _svc()
        try:
            return await run_in_threadpool(
                lambda: svc.start_task(body.title, body.instructions, body.base_branch or "main", session_id="web:taller")
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None

    @router.post("/tasks/{task_id}/continue")
    async def continue_task(task_id: str, body: EngineeringTaskFeedback) -> dict[str, Any]:
        svc = _svc()
        try:
            return await run_in_threadpool(svc.continue_task, task_id, body.feedback)
        except KeyError:
            raise HTTPException(status_code=404, detail=f"No existe la tarea {task_id}.") from None
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None

    @router.post("/tasks/{task_id}/merge")
    async def merge_task(task_id: str, body: EngineeringTaskMerge | None = None) -> dict[str, Any]:
        svc = _svc()
        opts = body or EngineeringTaskMerge()
        res = await run_in_threadpool(
            lambda: svc.merge_task(task_id, method=opts.method, confirmed=True, force=bool(opts.force))
        )
        if res.get("status") != "merged":
            raise HTTPException(status_code=409, detail=str(res.get("message") or "No se pudo mergear."))
        return res

    @router.post("/tasks/{task_id}/discard")
    async def discard_task(task_id: str) -> dict[str, Any]:
        svc = _svc()
        res = await run_in_threadpool(lambda: svc.discard_task(task_id, confirmed=True))
        if res.get("status") != "discarded":
            raise HTTPException(status_code=409, detail=str(res.get("message") or "No se pudo descartar."))
        return res

    @router.post("/tasks/{task_id}/cancel")
    async def cancel_task(task_id: str) -> dict[str, Any]:
        svc = _svc()
        try:
            return await run_in_threadpool(svc.cancel_task, task_id)
        except KeyError:
            raise HTTPException(status_code=404, detail=f"No existe la tarea {task_id}.") from None

    return router
