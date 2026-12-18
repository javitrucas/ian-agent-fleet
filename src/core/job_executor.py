"""Execution plane: a bounded worker pool, real (cooperative) cancellation and a subagent cap.

Before, every background agent run and every schedule started its own daemon thread: nothing
limited how many ran at once on a 2-vCPU / 4 GB VPS, and "cancel" only flipped a flag that the
agent loops never read. This module fixes both without any new dependency:

* :class:`JobExecutor` runs jobs on at most ``max_workers`` threads, lowest ``priority`` first
  (FIFO inside a priority). Workers are started on demand and exit when idle, so an idle
  assistant keeps no extra threads.
* A job id is bound to the running thread through :data:`current_job_var`. Agent loops call
  :func:`cancel_requested` at every step and stop cleanly. Cancelling a job also cancels the
  subagents it spawned (their parent is recorded when they start).
* :func:`subagent_slot` is a process-wide semaphore that caps concurrent subagents.

Jobs interrupted by a restart are still *not* resumed automatically: a half-finished agent may
already have sent an e-mail or created an event, so the user decides whether to relaunch.
"""

from __future__ import annotations

import contextlib
import contextvars
import itertools
import logging
import queue
import threading
from typing import Callable, Iterator

logger = logging.getLogger(__name__)

current_job_var: contextvars.ContextVar[str] = contextvars.ContextVar("current_job_id", default="")

PRIORITY_INTERACTIVE = 2  # something the user is waiting for
PRIORITY_DEFAULT = 5  # delegated background work
PRIORITY_SCHEDULED = 7  # unattended scheduled prompts

_state_lock = threading.Lock()
_cancelled: set[str] = set()
_parents: dict[str, str] = {}


def register_child(child_job_id: str, parent_job_id: str) -> None:
    if child_job_id and parent_job_id and child_job_id != parent_job_id:
        with _state_lock:
            _parents[child_job_id] = parent_job_id


def request_cancel(job_id: str) -> None:
    """Mark a job (and, through the parent links, everything it spawned) as cancelled."""
    if not job_id:
        return
    with _state_lock:
        _cancelled.add(job_id)


def is_cancelled(job_id: str) -> bool:
    """True when the job or any of its ancestors was cancelled."""
    seen: set[str] = set()
    with _state_lock:
        current = job_id
        while current and current not in seen:
            if current in _cancelled:
                return True
            seen.add(current)
            current = _parents.get(current, "")
    return False


def forget(job_id: str) -> None:
    """Drop bookkeeping for a finished job so the registries stay small."""
    with _state_lock:
        _cancelled.discard(job_id)
        _parents.pop(job_id, None)
        for child in [c for c, p in _parents.items() if p == job_id]:
            _parents.pop(child, None)


def cancel_requested() -> bool:
    """Called by agent loops at every step: should the current job stop?"""
    job_id = current_job_var.get()
    return bool(job_id) and is_cancelled(job_id)


class JobExecutor:
    """Priority queue served by a bounded, lazily started thread pool."""

    def __init__(self, max_workers: int = 3, *, name: str = "jobs", idle_seconds: float = 20.0) -> None:
        self.max_workers = max(1, int(max_workers))
        self.name = name
        self._idle = idle_seconds
        self._queue: queue.PriorityQueue[tuple[int, int, Callable[[], None]]] = queue.PriorityQueue()
        self._seq = itertools.count()
        self._lock = threading.Lock()
        self._workers = 0
        self._running = 0

    def configure(self, max_workers: int) -> None:
        with self._lock:
            self.max_workers = max(1, int(max_workers))

    def submit(self, fn: Callable[[], None], *, priority: int = PRIORITY_DEFAULT) -> None:
        ctx = contextvars.copy_context()
        self._queue.put((int(priority), next(self._seq), lambda: ctx.run(fn)))
        with self._lock:
            idle = self._workers - self._running
            if self._workers < self.max_workers and idle < self._queue.qsize():
                self._workers += 1
                threading.Thread(target=self._loop, daemon=True, name=f"{self.name}-worker").start()

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {"queued": self._queue.qsize(), "running": self._running, "max_workers": self.max_workers}

    def _loop(self) -> None:
        try:
            while True:
                try:
                    _, _, work = self._queue.get(timeout=self._idle)
                except queue.Empty:
                    return
                with self._lock:
                    self._running += 1
                try:
                    work()
                except Exception:  # noqa: BLE001 - one bad job must not kill the worker
                    logger.exception("Error no controlado en un trabajo de %s", self.name)
                finally:
                    with self._lock:
                        self._running -= 1
        finally:
            with self._lock:
                self._workers -= 1


# One shared pool for background agents and scheduled prompts.
background_executor = JobExecutor(max_workers=3, name="bg")

_subagent_sem = threading.BoundedSemaphore(4)
_subagent_limit = 4


def configure_limits(*, max_background_jobs: int, max_parallel_subagents: int) -> None:
    global _subagent_sem, _subagent_limit
    background_executor.configure(max_background_jobs)
    if max_parallel_subagents != _subagent_limit:
        _subagent_limit = max(1, int(max_parallel_subagents))
        _subagent_sem = threading.BoundedSemaphore(_subagent_limit)


@contextlib.contextmanager
def subagent_slot(timeout: float = 180.0) -> Iterator[bool]:
    """Hold one of the global subagent slots; yields False if none became free in ``timeout`` s."""
    sem = _subagent_sem
    got = sem.acquire(timeout=timeout)
    try:
        yield got
    finally:
        if got:
            sem.release()
