"""Fire-and-forget background tasks that are not lost mid-run.

The event loop keeps only a weak reference to a task made with
`asyncio.create_task`, so a task nobody holds on to can be garbage-collected
before it finishes (see the asyncio docs). `spawn` keeps each task in a set
until it is done.
"""
import asyncio
import logging
from typing import Coroutine, Set

import anyio

_tasks: Set[asyncio.Task] = set()
log = logging.getLogger(__name__)


def _done(task: asyncio.Task) -> None:
    _tasks.discard(task)
    if not task.cancelled() and task.exception() is not None:
        log.warning("Background task failed: %r", task.exception())


def _start(coro: Coroutine) -> asyncio.Task:
    task = asyncio.create_task(coro)
    _tasks.add(task)
    task.add_done_callback(_done)
    return task


def spawn(coro: Coroutine) -> asyncio.Task:
    """Run `coro` in the background, holding a reference until it ends.
    Also from a plain `def` route (G 9.1: FastAPI runs those in its thread
    pool): the task is then started on the event loop."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return anyio.from_thread.run_sync(_start, coro)
    return _start(coro)
