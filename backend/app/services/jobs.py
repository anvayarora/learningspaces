"""Bounded in-process job runner with retries.

P0 runs a single API worker. Background work is deliberately small and bounded so
it cannot exhaust the 887 MiB VPS. A durable queue (for example Redis streams) is
a later step; the interface here isolates that change.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

logger = logging.getLogger(__name__)

T = TypeVar("T")


class TaskRunner:
    def __init__(self, max_concurrency: int = 2) -> None:
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._tasks: set[asyncio.Task] = set()

    async def _run(self, operation: Callable[[], Awaitable[Any]]) -> None:
        async with self._semaphore:
            try:
                await operation()
            except Exception:
                logger.exception("background job failed")

    def submit(self, operation: Callable[[], Awaitable[Any]]) -> None:
        task = asyncio.create_task(self._run(operation))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def shutdown(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()

    @property
    def pending(self) -> int:
        return len(self._tasks)


async def with_retries[T](
    operation: Callable[[], Awaitable[T]], *, attempts: int = 3, base_delay: float = 0.2
) -> T:
    """Retry an idempotent operation with exponential backoff."""
    last_error: Exception | None = None
    for attempt in range(attempts):
        try:
            return await operation()
        except Exception as exc:  # noqa: BLE001 - retried then re-raised
            last_error = exc
            if attempt < attempts - 1:
                await asyncio.sleep(base_delay * (2**attempt))
    assert last_error is not None
    raise last_error
