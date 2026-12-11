"""Asyncio parallel fan-out helpers for multi-tool and multi-agent execution."""

from __future__ import annotations

import asyncio
import contextvars
from typing import Any, Callable, TypeVar

T = TypeVar("T")


async def gather_callables_async(
    callables: list[Callable[[], T]],
) -> list[T | BaseException]:
    """Run synchronous callables concurrently via `asyncio.gather(..., return_exceptions=True)`."""
    if not callables:
        return []
    if len(callables) == 1:
        try:
            return [await asyncio.to_thread(contextvars.copy_context().run, callables[0])]
        except BaseException as exc:
            return [exc]

    tasks = [
        asyncio.to_thread(contextvars.copy_context().run, fn)
        for fn in callables
    ]
    return await asyncio.gather(*tasks, return_exceptions=True)


def run_parallel_sync(callables: list[Callable[[], T]]) -> list[T | BaseException]:
    """Execute callables concurrently using `asyncio.gather(..., return_exceptions=True)`.

    Safe whether called from a thread without an active event loop or from a worker
    thread inside FastAPI/uvicorn.
    """
    if not callables:
        return []
    if len(callables) == 1:
        try:
            return [callables[0]()]
        except BaseException as exc:
            return [exc]

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(gather_callables_async(callables))

    # If a loop is already running on the current thread, run the gather loop on a helper thread.
    import concurrent.futures

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
        # Propagate contextvars (e.g. current session id) into the helper thread.
        ctx = contextvars.copy_context()
        fut = ex.submit(ctx.run, lambda: asyncio.run(gather_callables_async(callables)))
        return fut.result()
