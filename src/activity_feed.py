"""Live activity summaries for the Jinx chat bar (via LiveKit data packets)."""

from __future__ import annotations

import json
import logging
import time
from typing import Any

logger = logging.getLogger("agent-Jinx_3932")

_ROOM: Any | None = None
# ChatPanel companion key is the label lowercased ("jinx"), not zoey.
_AGENT_SLUG = "jinx"

_TOOL_LABELS: dict[str, str] = {
    "jinx_get_current_time": "Checking the time",
    "jinx_get_weather": "Looking up the weather",
    "jinx_search_web": "Searching the web",
    "jinx_read_webpage": "Reading a webpage",
    "jinx_get_live_crypto_price": "Checking crypto prices",
    "jinx_get_live_market_quote": "Checking market quotes",
    "jinx_capability_status": "Checking PC and device access",
    "jinx_set_reminder": "Setting a reminder",
    "jinx_list_reminders": "Listing reminders",
    "jinx_cancel_reminder": "Cancelling a reminder",
    "jinx_remember": "Saving a memory",
    "jinx_recall": "Searching memory",
    "jinx_browse_memories": "Browsing memories",
    "jinx_list_allowed_computer_roots": "Listing allowed PC folders",
    "jinx_list_directory": "Listing a folder",
    "jinx_read_local_file": "Reading a local file",
    "jinx_open_local_path": "Opening a local path",
    "jinx_open_allowed_app": "Opening an allowed app",
    "transfer_to_apps": "Switching to Apps mode",
    "transfer_to_research": "Switching to Research mode",
    "transfer_to_companion": "Returning to Companion mode",
}


def bind_room(room: Any | None) -> None:
    global _ROOM
    _ROOM = room


def clear_room() -> None:
    global _ROOM
    _ROOM = None


def label_for_tool(name: str) -> str:
    key = str(name or "").strip()
    if not key:
        return "Working"
    if key in _TOOL_LABELS:
        return _TOOL_LABELS[key]
    lowered = key.lower()
    if lowered.startswith("gmail_"):
        return "Working with Gmail"
    if lowered.startswith("googlecalendar_"):
        return "Working with Google Calendar"
    if lowered.startswith("spotify_"):
        return "Working with Spotify"
    if lowered.startswith("whatsapp_"):
        return "Working with WhatsApp"
    if lowered.startswith("jinx_"):
        return key.replace("jinx_", "").replace("_", " ").capitalize()
    return key.replace("_", " ")


async def publish_activity(
    *,
    phase: str,
    text: str,
    tool: str = "",
) -> None:
    """Send a chat-bar status packet. Also emits legacy tool_executing/tool_done."""

    room = _ROOM
    if room is None:
        return
    local = getattr(room, "local_participant", None)
    if local is None or not hasattr(local, "publish_data"):
        return

    payload = {
        "type": "jinx_activity",
        "phase": phase,
        "text": text,
        "tool": tool,
        "agentSlug": _AGENT_SLUG,
        "ts": int(time.time() * 1000),
    }
    encoded = json.dumps(payload, ensure_ascii=True).encode("utf-8")
    legacy = b"tool_executing" if phase == "executing" else b"tool_done"
    try:
        await local.publish_data(legacy, reliable=True)
        await local.publish_data(encoded, reliable=True)
        logger.info("[Jinx Activity] %s %s", phase, text)
    except Exception:
        logger.warning("[Jinx Activity] publish failed", exc_info=True)


async def publish_chat(*, role: str, text: str) -> None:
    """Mirror a spoken turn into the chat panel."""

    cleaned = str(text or "").strip()
    if not cleaned:
        return
    room = _ROOM
    if room is None:
        return
    local = getattr(room, "local_participant", None)
    if local is None or not hasattr(local, "publish_data"):
        return

    payload = {
        "type": "jinx_chat",
        "role": "user" if role == "user" else "assistant",
        "text": cleaned[:1200],
        "agentSlug": _AGENT_SLUG,
        "ts": int(time.time() * 1000),
    }
    try:
        await local.publish_data(
            json.dumps(payload, ensure_ascii=True).encode("utf-8"),
            reliable=True,
        )
        logger.info("[Jinx Activity] chat %s %s", role, cleaned[:80])
    except Exception:
        logger.warning("[Jinx Activity] chat publish failed", exc_info=True)


def _summarize_output(name: str, output: Any) -> str:
    label = label_for_tool(name)
    if output is None:
        return f"{label} — done"
    if bool(getattr(output, "is_error", False)):
        return f"{label} — failed"
    raw = getattr(output, "output", None)
    if raw is None:
        raw = output
    text = str(raw or "").strip()
    if not text:
        return f"{label} — done"
    lowered = text.lower()
    if "cancelled" in lowered or "tool_cancelled" in lowered:
        return f"{label} — cancelled"
    # Keep chat lines short; voice still speaks the full answer.
    snippet = " ".join(text.split())
    if len(snippet) > 140:
        snippet = snippet[:137].rstrip() + "…"
    if name in {
        "jinx_get_current_time",
        "jinx_get_weather",
        "jinx_get_live_crypto_price",
        "jinx_get_live_market_quote",
        "jinx_set_reminder",
        "jinx_list_reminders",
        "jinx_cancel_reminder",
        "jinx_capability_status",
        "jinx_remember",
        "jinx_recall",
    }:
        return f"{label}: {snippet}"
    return f"{label} — done"


async def publish_tools_started(calls: list[Any]) -> None:
    for call in calls:
        name = str(getattr(call, "name", "") or "")
        await publish_activity(
            phase="executing",
            text=label_for_tool(name),
            tool=name,
        )


async def publish_tools_finished(calls: list[Any], outputs: list[Any] | None = None) -> None:
    outputs = outputs or []
    for index, call in enumerate(calls):
        name = str(getattr(call, "name", "") or "")
        output = outputs[index] if index < len(outputs) else None
        text = _summarize_output(name, output)
        phase = "failed" if "— failed" in text else "complete"
        await publish_activity(phase=phase, text=text, tool=name)
