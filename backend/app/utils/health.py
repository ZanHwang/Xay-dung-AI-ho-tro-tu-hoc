"""Health checks.

`/health` (Render's probe, called every few seconds while the service runs)
answers from the process alone: probing the database there kept Neon awake
for as long as Render was, and a slow Neon or Qdrant could make Render
restart a server that was fine. `/health/deep` checks both, for a person
checking a deploy; it reports ok / error per part and logs the details
instead of showing error text (which can name hosts) to anyone who asks.
"""
import logging

import httpx
from sqlalchemy import text
from starlette.concurrency import run_in_threadpool

from app.config import settings
from app.database import engine

log = logging.getLogger(__name__)


def _ping_database() -> None:
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))


async def check_database() -> str:
    try:
        # A worker thread: a slow database must not stall other requests.
        await run_in_threadpool(_ping_database)
        return "ok"
    except Exception:  # noqa: BLE001 - reported as "error", details in the log
        log.exception("Health check: database unreachable")
        return "error"


async def check_qdrant() -> str:
    try:
        headers = {"api-key": settings.qdrant_api_key} if settings.qdrant_api_key else {}
        async with httpx.AsyncClient() as client:
            response = await client.get(f"{settings.qdrant_url}/collections", timeout=5.0, headers=headers)
        if response.status_code == 200:
            return "ok"
        log.warning("Health check: Qdrant returned HTTP %s", response.status_code)
    except Exception:  # noqa: BLE001
        log.exception("Health check: Qdrant unreachable")
    return "error"


async def get_deep_health() -> dict:
    database, qdrant = await check_database(), await check_qdrant()
    return {
        "status": "healthy" if database == qdrant == "ok" else "degraded",
        "components": {"database": database, "qdrant": qdrant},
    }
