"""Durable preferences that should survive even if a call is force-killed."""

from __future__ import annotations

from src.memory import forget_memory, get_memories_by_category, remember

STALE_STANDING_MEMORIES = (
    "Vander wants fast replies on ordinary chat: one short spoken sentence, "
    "no stalling, and do not turn small talk into work.",
)

FAST_REPLIES_MEMORY = (
    "Vander wants Jinx as a warm personal companion, not a FAQ chatbot. "
    "Keep spoken replies snappy, but chat back, offer a next step when it "
    "helps, and do not flatten every turn into a one-line answer."
)

_STANDING: tuple[tuple[str, str, int], ...] = ((FAST_REPLIES_MEMORY, "preference", 5),)


def ensure_standing_memories() -> int:
    """Save standing preferences if they are not already in long-term memory."""

    stale = {item.strip() for item in STALE_STANDING_MEMORIES}
    for item in get_memories_by_category("preference", limit=50):
        text = str(item.get("memory", "")).strip()
        if text in stale:
            forget_memory(int(item["id"]))

    existing = {
        str(item.get("memory", "")).strip()
        for item in get_memories_by_category("preference", limit=50)
    }
    added = 0
    for text, category, importance in _STANDING:
        if text in existing:
            continue
        remember(text, category, importance, source="user", embed=False)
        added += 1
    return added
