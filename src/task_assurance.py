"""Spoken progress around slow external work — not Gmail-only.

LiveKit path this module is built for:

1. ``on_user_turn_completed`` may ``session.say`` an acknowledgement
   (``add_to_chat_ctx=False``) so TTS starts while Gemini is still choosing
   tools. Docs: https://docs.livekit.io/agents/logic/nodes/#fast-pre-response
2. The tool then ``wait_for_playout`` on that handle so HTTP/MCP does not
   start until the line has reached the user's ears.
   Docs: https://docs.livekit.io/agents/logic/tools/definition/#using-speech-in-tool-calls
3. ``RunContext.with_filler`` may speak ONE progress line if the session
   stays idle. Docs: https://docs.livekit.io/agents/logic/tools/async/#filler-speech

Fast local turns (chat, memory, time, Spotify pause) skip all of this.
Raw tool JSON never goes to TTS; compact payloads and canned Gmail stay
in ``turn_policy`` / ``tool_payloads``.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, nullcontext
from typing import Any

from src.safety.policy import _is_reversible_spotify_playback, _normalize, _tokens

logger = logging.getLogger("agent-Jinx_3932")

PROGRESS_DELAY_S = 4.5
TASK_CANCELLED = (
    "TOOL_CANCELLED: The user interrupted. Ignore this result and follow "
    "the new request. Do not mention the old task."
)
TASK_ASSURANCE_HINT = (
    "A short spoken acknowledgement may already be playing. Do not repeat "
    "it. Call the tools you need. After they return, answer the user's "
    "original request in natural speech. Never read raw JSON, MIME, URLs, "
    "IDs, headers, stack traces, or tool names aloud. If a tool fails, say "
    "you could not get that information and offer to try again."
)

_FAST_NATIVE = frozenset(
    {
        "end_call",
        "jinx_browse_memories",
        "jinx_cancel_pending_action",
        "jinx_cancel_reminder",
        "jinx_clear_home_location",
        "jinx_confirm_pending_action",
        "jinx_forget",
        "jinx_get_current_time",
        "jinx_get_home_location",
        "jinx_list_background_tasks",
        "jinx_list_devices",
        "jinx_get_device_state",
        "jinx_list_pending_actions",
        "jinx_list_reminders",
        "jinx_purge_expired_memories",
        "jinx_recall",
        "jinx_remember",
        "jinx_review_memory",
        "jinx_set_home_location",
        "jinx_set_memory_expiry",
        "jinx_set_reminder",
        "jinx_list_allowed_computer_roots",
        "jinx_list_directory",
    }
)

_SLOW_REQUEST_MARKERS = (
    "gmail",
    "email",
    "inbox",
    "unread",
    "search",
    "look up",
    "look it up",
    "look this up",
    "look that up",
    "research",
    "website",
    "webpage",
    "http",
    "www.",
    "bitcoin",
    "crypto",
    "btc",
    "news",
    "weather",
    "nvidia",
    "laptop",
    "recommend",
    "compare",
    "find me",
    "find five",
    "latest",
    "check my",
    "what's happening",
    "whats happening",
    "what is bitcoin",
    "what's bitcoin",
    "whats bitcoin",
    "product",
    "price of",
)

_FAST_REQUEST_MARKERS = (
    "how are you",
    "thank",
    "what is 5",
    "what's 5",
    "whats 5",
    "what time",
    "what's the time",
    "remember that",
    "recall",
)

_ACKS = {
    "gmail": (
        "Got it. I'll check your latest email now.",
        "Sure, I'll look at your inbox.",
        "Okay, I'll check that email for you.",
    ),
    "web": (
        "Got it. I'll look into that for you.",
        "Sure, I'll search for that now.",
        "Okay, I'll check the latest information.",
    ),
    "product": (
        "Okay, I'll compare some good options for you.",
        "Sure. I'll search for a few good options and compare them.",
        "Got it. I'll look for matches and compare them.",
    ),
    "crypto": (
        "Sure, I'll check the current Bitcoin data.",
        "Okay, I'll check the live crypto price.",
        "Got it. I'll look up the current price.",
    ),
    "news": (
        "I'll check the latest reports.",
        "Okay, I'll check the latest information about that.",
        "Sure, I'll look up the recent coverage.",
    ),
    "url": (
        "Okay, I'll look through that page for you.",
        "Sure, I'll check the website.",
        "Got it. I'll read that page now.",
    ),
    "weather": (
        "Sure, I'll check the weather.",
        "Okay, I'll look up the current weather.",
        "Got it. I'll get the live weather for you.",
    ),
    "generic": (
        "Got it. I'll take care of that now.",
        "Sure, I'm on it.",
        "Okay, I'll check that for you.",
    ),
}

_PROGRESS = {
    "gmail": "Just a moment, I'm checking your inbox now.",
    "web": "I'm looking through the latest information.",
    "product": "Give me a moment while I compare the results.",
    "crypto": "I'm checking the current data for you.",
    "news": "I'm searching for the most relevant reports.",
    "url": "I'm still reading that page.",
    "weather": "I'm checking the current weather now.",
    "generic": "Just a moment, I'm checking that now.",
}


def classify_task(user_text: str, tool_name: str = "") -> str:
    blob = f"{user_text} {tool_name}".lower()
    if any(token in blob for token in ("gmail", "email", "inbox")):
        return "gmail"
    if any(token in blob for token in ("bitcoin", "crypto", "btc", "ethereum")):
        return "crypto"
    if "weather" in blob:
        return "weather"
    if any(
        token in blob for token in ("http://", "https://", "www.", "website", "webpage")
    ):
        return "url"
    if "news" in blob or "nvidia" in blob:
        return "news"
    if any(
        token in blob
        for token in (
            "laptop",
            "recommend",
            "compare",
            "budget",
            "find me",
            "find five",
        )
    ):
        return "product"
    if any(token in blob for token in ("search", "look up", "research", "internet")):
        return "web"
    name = _normalize(tool_name)
    if "search" in name or "web" in name:
        return "web"
    if "gmail" in name:
        return "gmail"
    return "generic"


def _pick(options: tuple[str, ...], seed: str) -> str:
    if not options:
        return "Okay, I'll check that for you."
    return options[sum(ord(char) for char in seed) % len(options)]


def acknowledgement_for(user_text: str, tool_name: str = "") -> str:
    kind = classify_task(user_text, tool_name)
    seed = f"{user_text}|{tool_name}|{kind}"
    return _pick(_ACKS[kind], seed)


def progress_for(user_text: str, tool_name: str = "") -> str:
    kind = classify_task(user_text, tool_name)
    return _PROGRESS[kind]


def looks_like_slow_external_request(text: str) -> bool:
    lowered = " ".join(str(text or "").lower().split())
    if not lowered:
        return False
    if any(marker in lowered for marker in _FAST_REQUEST_MARKERS):
        return False
    return any(marker in lowered for marker in _SLOW_REQUEST_MARKERS)


def is_slow_external_tool(tool_name: str) -> bool:
    name = _normalize(tool_name)
    if not name:
        return False
    if name.startswith("transfer_to_"):
        return False
    if name in _FAST_NATIVE:
        return False
    return not _is_reversible_spotify_playback(_tokens(name))


def user_safe_failure(tool_name: str, user_text: str = "") -> str:
    kind = classify_task(user_text, tool_name)
    if kind == "gmail":
        return (
            "I couldn't access your Gmail right now. I can try again. "
            "This is not proof the account is disconnected."
        )
    if kind in {"web", "news", "product", "url"}:
        return "I wasn't able to retrieve that information reliably. I can try another source."
    return "I couldn't retrieve that information right now. I can try again."


def resolve_session_state(context: Any) -> Any | None:
    session = getattr(context, "session", None) if context is not None else None
    agent = getattr(session, "current_agent", None) if session is not None else None
    if agent is None and session is not None:
        agent = getattr(session, "agent", None)
    if agent is None:
        return None
    return getattr(agent, "_session_state", None)


def current_user_text(context: Any, fallback: str = "") -> str:
    state = resolve_session_state(context)
    text = str(getattr(state, "latest_user_text", "") or "").strip()
    return text or fallback


async def _await_handle(handle: Any, context: Any) -> None:
    if handle is None:
        return
    wait = getattr(handle, "wait_for_playout", None)
    if wait is None:
        return
    try:
        await wait()
    except RuntimeError:
        fallback = getattr(context, "wait_for_playout", None)
        if fallback is not None:
            await fallback()


async def play_acknowledgement(
    context: Any,
    tool_name: str,
    *,
    user_text: str = "",
) -> str | None:
    """Speak (or wait for) one acknowledgement before slow work starts."""

    if not is_slow_external_tool(tool_name):
        return None

    interrupted = getattr(getattr(context, "speech_handle", None), "interrupted", False)
    if interrupted:
        return None

    text = current_user_text(context, user_text)
    state = resolve_session_state(context)
    handle = getattr(state, "ack_handle", None) if state is not None else None
    if handle is not None:
        await _await_handle(handle, context)
        return getattr(state, "ack_line", None)

    line = acknowledgement_for(text, tool_name)
    session = getattr(context, "session", None) if context is not None else None
    say = getattr(session, "say", None)
    if say is None:
        return line
    try:
        spoken = say(line, add_to_chat_ctx=False)
    except RuntimeError:
        logger.debug("task assurance say() skipped; session is not running")
        return line
    if state is not None:
        state.ack_handle = spoken
        state.ack_line = line
        state.assurance_acked = True
    await _await_handle(spoken, context)
    return line


def start_turn_acknowledgement(agent: Any, user_text: str) -> str | None:
    """Kick TTS immediately on a likely-slow turn. Do not await the handle."""

    state = getattr(agent, "_session_state", None)
    if state is not None:
        state.latest_user_text = user_text
        state.ack_handle = None
        state.ack_line = None
        state.assurance_acked = False

    if not looks_like_slow_external_request(user_text):
        return None

    line = acknowledgement_for(user_text)
    session = None
    try:
        session = agent.session
    except RuntimeError:
        session = None
    say = getattr(session, "say", None)
    if say is None:
        if state is not None:
            state.ack_line = line
            state.assurance_acked = True
        return line
    try:
        handle = say(line, add_to_chat_ctx=False)
    except RuntimeError:
        if state is not None:
            state.ack_line = line
            state.assurance_acked = True
        return line
    if state is not None:
        state.ack_handle = handle
        state.ack_line = line
        state.assurance_acked = True
    return line


@asynccontextmanager
async def slow_work(
    context: Any,
    tool_name: str,
    *,
    user_text: str = "",
) -> AsyncIterator[None]:
    """Wait until the ack has played, then run work with at most one filler."""

    if context is not None and getattr(
        getattr(context, "speech_handle", None), "interrupted", False
    ):
        yield
        return

    await play_acknowledgement(context, tool_name, user_text=user_text)

    filler = nullcontext()
    if context is not None and is_slow_external_tool(tool_name):
        with_filler = getattr(context, "with_filler", None)
        if with_filler is not None:
            text = current_user_text(context, user_text)
            filler = with_filler(
                progress_for(text, tool_name),
                delay=PROGRESS_DELAY_S,
                max_steps=1,
            )
    async with filler:
        yield
