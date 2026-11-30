"""Server-sent events for answers that appear piece by piece.

A route hands `stream_events` a coroutine that does the work and reports
through `emit(event, data)`; the client reads `event:`/`data:` frames as they
come. Any failure becomes one final `error` event with a sentence written for
the user (the HTTP status is already 200 once streaming has started).
"""
import asyncio
import json
import logging
from typing import Any, AsyncIterator, Awaitable, Callable

from fastapi import HTTPException
from fastapi.responses import StreamingResponse

from app.ai.errors import AIAccountError, AIUnavailableError

logger = logging.getLogger(__name__)

Emit = Callable[[str, Any], Awaitable[None]]

GENERIC_ERROR = "Đã có lỗi khi trả lời. Bạn thử lại nhé."


def frame(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


def error_message(exc: BaseException) -> str:
    if isinstance(exc, (AIAccountError, AIUnavailableError)):
        return str(exc)
    if isinstance(exc, HTTPException) and isinstance(exc.detail, str):
        return exc.detail
    return GENERIC_ERROR


async def _events(work: Callable[[Emit], Awaitable[None]]) -> AsyncIterator[str]:
    queue: "asyncio.Queue[str | None]" = asyncio.Queue()

    async def emit(event: str, data: Any) -> None:
        await queue.put(frame(event, data))

    async def run() -> None:
        try:
            await work(emit)
        except Exception as exc:  # noqa: BLE001 - reported to the client below
            if not isinstance(exc, (AIAccountError, AIUnavailableError, HTTPException)):
                logger.exception("Streamed answer failed")
            await queue.put(frame("error", {"message": error_message(exc)}))
        finally:
            await queue.put(None)

    task = asyncio.create_task(run())
    try:
        while True:
            item = await queue.get()
            if item is None:
                break
            yield item
    finally:
        # The client went away (closed the tab, navigated): stop the work too.
        if not task.done():
            task.cancel()


def stream_events(work: Callable[[Emit], Awaitable[None]]) -> StreamingResponse:
    return StreamingResponse(
        _events(work),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",  # proxies: pass each piece on at once
        },
    )
