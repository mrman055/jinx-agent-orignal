"""Trim Jinx chat history so LLM prompts stay short.

LiveKit ``ChatContext.truncate`` keeps the last N items and re-inserts the
system prompt. We count *spoken* turns (user + assistant) so 12 exchanges
survive even when tool calls sit between them. Tool outputs are compacted
on every turn so a Gmail MIME dump cannot linger in the window.

Docs: https://docs.livekit.io/agents/logic/chat-context/
"""

from __future__ import annotations

import os
from typing import Any

from src.tool_payloads import compact_tool_payload

DEFAULT_MAX_SPOKEN_TURNS = 12


def max_spoken_turns() -> int:
    raw = os.getenv("JINX_CHAT_TURNS", "").strip()
    if not raw:
        return DEFAULT_MAX_SPOKEN_TURNS
    try:
        value = int(raw)
    except ValueError:
        return DEFAULT_MAX_SPOKEN_TURNS
    return max(4, min(value, 12))


def _items(chat_ctx: object) -> list[Any]:
    items = getattr(chat_ctx, "items", None)
    if items is None:
        return []
    return list(items)


def _is_spoken(item: object) -> bool:
    kind = str(getattr(item, "type", "") or "")
    if kind in {"function_call", "function_call_output"}:
        return False
    return str(getattr(item, "role", "") or "") in {"user", "assistant"}


def spoken_turn_count(chat_ctx: object) -> int:
    return sum(1 for item in _items(chat_ctx) if _is_spoken(item))


def compact_tool_outputs(chat_ctx: object | None) -> None:
    """Rewrite oversized function results already sitting in history."""

    if chat_ctx is None:
        return
    for item in _items(chat_ctx):
        if str(getattr(item, "type", "") or "") != "function_call_output":
            continue
        output = getattr(item, "output", None)
        if not isinstance(output, str) or not output:
            continue
        name = str(getattr(item, "name", "") or "")
        compacted = compact_tool_payload(name, output)
        if compacted != output:
            item.output = compacted


def trim_chat_context(chat_ctx: object | None, *, max_spoken: int | None = None):
    """Keep the last ``max_spoken`` user/assistant messages. No-op if small."""

    if chat_ctx is None:
        return chat_ctx
    compact_tool_outputs(chat_ctx)
    truncate = getattr(chat_ctx, "truncate", None)
    if not callable(truncate):
        return chat_ctx

    limit = max_spoken if max_spoken is not None else max_spoken_turns()
    items = _items(chat_ctx)
    spoken_at = [index for index, item in enumerate(items) if _is_spoken(item)]
    if len(spoken_at) <= limit:
        return chat_ctx

    keep_from = spoken_at[-limit]
    truncate(max_items=len(items) - keep_from)
    return chat_ctx
