"""Background embedding work.

Saving a memory should not wait on an embedding API call, so the save writes
the row immediately and hands the vector work to a background task. Failures
here are logged and dropped: a memory without an embedding is still fully
usable through keyword search.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable

from src.memory import backfill_embeddings
from src.storage.db import run_db

logger = logging.getLogger("agent-Jinx_3932")

# Tasks are held so the event loop cannot garbage-collect them mid-flight.
_pending: set[asyncio.Task] = set()


def schedule_backfill(*, _run: Callable[[], int] | None = None) -> asyncio.Task | None:
    """
    Embed any memories still missing a vector, without blocking the caller.

    Returns None when there is no running loop, in which case the next session
    start will pick the work up instead.
    """

    work = _run or backfill_embeddings

    async def _worker() -> None:
        try:
            updated = await run_db(work)
            if updated:
                logger.debug("[Jinx Memory] Embedded %s memories", updated)
        except Exception:
            logger.warning("Background embedding failed", exc_info=True)

    try:
        task = asyncio.create_task(_worker())
    except RuntimeError:
        return None

    _pending.add(task)
    task.add_done_callback(_pending.discard)
    return task


async def wait_for_pending() -> None:
    """Wait for scheduled embedding work. Used at shutdown and in tests."""

    while _pending:
        await asyncio.gather(*tuple(_pending), return_exceptions=True)
