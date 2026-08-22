"""Resume background work that a previous LiveKit job process could not finish."""

from __future__ import annotations

from typing import Any

from src.tools.web_ops import search_web


async def resume_background_work(kind: str, payload: dict[str, Any]) -> str:
    """Rebuild a job from its stored kind and payload."""

    if kind == "research":
        query = str(payload.get("query", "")).strip()
        if not query:
            raise ValueError("Stored research is missing a query.")
        return await search_web(query)

    raise ValueError(f"I don't know how to resume a '{kind}' background task.")
