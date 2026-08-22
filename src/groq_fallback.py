"""Slim Groq prompts so the backup stays under the free TPM cap.

Chat history is shortened; Composio tool *definitions* stay attached so Groq
can look up Gmail the same way Gemini does. Groq's plugin is OpenAI-
compatible, so LiveKit FunctionTool/MCP tools are reused, not duplicated.

Docs: https://docs.livekit.io/agents/models/llm/groq/
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from livekit.agents.llm import ChatContext

from src.chat_window import spoken_turn_count, trim_chat_context

GROQ_MAX_SPOKEN_TURNS = 4
GROQ_MAX_INPUT_TOKENS = 1500
GROQ_MAX_TOOLS = 4
GROQ_APP_PREFIXES = ("gmail_", "spotify_", "whatsapp_")
GROQ_HANDOFF_NAMES = frozenset(
    {"transfer_to_apps", "transfer_to_research", "transfer_to_companion"}
)
GROQ_LOCAL_TOOL_BY_KIND = {
    "time": "jinx_get_current_time",
    "weather": "jinx_get_weather",
    "web": "jinx_search_web",
    "crypto": "jinx_get_live_crypto_price",
}
GROQ_BLOCKED_KINDS = frozenset({"computer", "device", "reminder"})
GROQ_SLIM_INSTRUCTIONS = (
    "You are Jinx, Vander's voice companion. Warm, concise, honest. "
    "Speak naturally. No markdown or lists."
)
GROQ_WITH_TOOLS_NOTE = (
    " You have matching tools this turn. Call them. Never say you lack "
    "access if a matching tool is listed."
)
GROQ_NO_TOOLS_NOTE = (
    " You have no tools this turn. Answer in speech only. Do not call tools."
)
GROQ_MAX_MEMORY_CHARS = 400
_RECALL_MARKERS = (
    "remember",
    "recall",
    "what did i",
    "what i said",
    "had in mind",
    "we will do",
    "we will work",
    "work on tomorrow",
    "for tomorrow",
    "talking tomorrow",
)
_QUERY_STOP = frozenset(
    [
        "a",
        "an",
        "the",
        "for",
        "to",
        "of",
        "on",
        "in",
        "at",
        "is",
        "are",
        "was",
        "were",
        "we",
        "i",
        "you",
        "did",
        "say",
        "what",
        "what's",
        "that",
        "this",
        "my",
        "me",
        "be",
        "and",
        "or",
    ]
)
GROQ_MEMORY_NOTE = (
    " You have persistent memory in the last note. Use it. "
    "Never say you have no memory."
)


def estimate_tokens(text: str) -> int:
    """Cheap char heuristic (~4 characters per token)."""

    if not text:
        return 0
    return (len(text) + 3) // 4


def _item_text(item: object) -> str:
    return str(getattr(item, "text_content", None) or "")


def _context_text(chat_ctx: ChatContext) -> str:
    return "\n".join(_item_text(item) for item in chat_ctx.items)


def _is_spoken(item: object) -> bool:
    kind = str(getattr(item, "type", "") or "")
    if kind in {"function_call", "function_call_output"}:
        return False
    return str(getattr(item, "role", "") or "") in {"user", "assistant"}


def slim_chat_for_groq(chat_ctx: object | None) -> ChatContext:
    """Copy a short, tool-free prompt. Does not mutate the Gemini context."""

    slim = ChatContext()
    slim.add_message(role="system", content=GROQ_SLIM_INSTRUCTIONS)
    if chat_ctx is None:
        return slim

    for item in getattr(chat_ctx, "items", []) or []:
        if not _is_spoken(item):
            continue
        text = _item_text(item).strip()
        if not text:
            continue
        role = str(getattr(item, "role", "") or "user")
        slim.add_message(role=role, content=text)

    trim_chat_context(slim, max_spoken=GROQ_MAX_SPOKEN_TURNS)
    _fit_token_budget(slim)
    return slim


def _fit_token_budget(chat_ctx: ChatContext) -> None:
    """Drop oldest spoken turns, then clip the last user line if needed."""

    while (
        estimate_tokens(_context_text(chat_ctx)) > GROQ_MAX_INPUT_TOKENS
        and spoken_turn_count(chat_ctx) > 1
    ):
        items = list(chat_ctx.items)
        drop_at = next(
            (index for index, item in enumerate(items) if _is_spoken(item)),
            None,
        )
        if drop_at is None:
            break
        chat_ctx.items.pop(drop_at)

    overflow = estimate_tokens(_context_text(chat_ctx)) - GROQ_MAX_INPUT_TOKENS
    if overflow <= 0:
        return
    last = next((item for item in reversed(chat_ctx.items) if _is_spoken(item)), None)
    if last is None:
        return
    text = _item_text(last)
    keep_chars = max(0, len(text) - overflow * 4)
    last.content = [text[-keep_chars:].lstrip() if keep_chars else text[-120:].lstrip()]


def _stamp_groq_system(
    chat_ctx: ChatContext,
    *,
    has_tools: bool,
    memory_notes: str = "",
    clock_note: str = "",
) -> None:
    if not chat_ctx.items:
        return
    note = GROQ_WITH_TOOLS_NOTE if has_tools else GROQ_NO_TOOLS_NOTE
    if memory_notes:
        note += GROQ_MEMORY_NOTE
    facts = ""
    clock = f" {clock_note}" if clock_note else ""
    chat_ctx.items[0].content = [GROQ_SLIM_INSTRUCTIONS + note + facts + clock]


def looks_like_recall(text: str) -> bool:
    lowered = " ".join(str(text or "").lower().split())
    return any(marker in lowered for marker in _RECALL_MARKERS)


def compact_memory_notes(
    memory_context: str = "",
    *,
    query: str = "",
    lookup_memories: Any | None = None,
    max_chars: int = GROQ_MAX_MEMORY_CHARS,
) -> str:
    """A short fact list Groq can speak from. Not the full Gemini prompt."""

    facts: list[str] = []
    seen: set[str] = set()

    def _add(raw: str) -> None:
        fact = str(raw or "").split("(category:")[0].strip().strip("- ").strip()
        key = fact.lower()
        if not fact or key in seen:
            return
        seen.add(key)
        facts.append(fact)

    if query and not looks_like_recall(query):
        return ""

    for line in str(memory_context or "").splitlines():
        stripped = line.strip()
        if stripped.startswith("- "):
            _add(stripped[2:])

    if query and looks_like_recall(query):
        lookup = lookup_memories
        if lookup is None:
            from src.memory import search_memories as lookup
        try:
            hits = lookup(query) or []
        except Exception:
            hits = []
        for item in hits:
            if isinstance(item, dict):
                _add(str(item.get("memory") or ""))
            else:
                _add(str(item))

    if query:
        words = {
            word
            for word in query.lower().replace("?", "").split()
            if word not in _QUERY_STOP and len(word) > 2
        }
        if words:
            facts.sort(
                key=lambda fact: sum(1 for word in words if word in fact.lower()),
                reverse=True,
            )
            relevant = [
                fact
                for fact in facts
                if sum(1 for word in words if word in fact.lower()) > 0
            ]
            if relevant:
                facts = relevant

    blob = "; ".join(facts[:4])
    if len(blob) <= max_chars:
        return blob
    return blob[: max(0, max_chars - 1)].rsplit(";", 1)[0].strip()


def looks_like_schedule_question(text: str) -> bool:
    lowered = " ".join(str(text or "").lower().split())
    if "tomorrow" not in lowered:
        return False
    return any(
        marker in lowered
        for marker in (
            "what",
            "remember",
            "plan",
            "doing",
            "work",
            "asked",
            "recall",
        )
    )


def canned_schedule_reply(
    utterance: str,
    *,
    lookup_memories: Any | None = None,
) -> str | None:
    """Speak a saved tomorrow plan. Groq must not invent one."""

    if not looks_like_schedule_question(utterance):
        return None
    lookup = lookup_memories
    if lookup is None:
        from src.memory import search_memories as lookup
    try:
        hits = list(lookup("tomorrow") or [])
    except Exception:
        hits = []
    facts: list[str] = []
    seen: set[str] = set()
    for item in hits:
        raw = item.get("memory") if isinstance(item, dict) else item
        fact = str(raw or "").split("(category:")[0].strip()
        key = fact.lower()
        if not fact or key in seen:
            continue
        seen.add(key)
        facts.append(fact)
    ranked = [fact for fact in facts if "tomorrow" in fact.lower()] or facts
    if not ranked:
        return None
    return f"{ranked[0].rstrip('.')}."


def _tool_name(tool: object) -> str:
    return str(
        getattr(getattr(tool, "info", None), "name", None)
        or getattr(tool, "name", None)
        or tool
        or ""
    )


def groq_clock_note(utterance: str = "") -> str:
    """Local machine clock. Groq must not guess the time."""

    if _live_kind(utterance) != "time":
        return ""
    now = datetime.now().astimezone()
    return f"Current local datetime: {now.strftime('%A, %B %d, %Y, %I:%M %p %Z')}."


def groq_ok_for_turn(
    utterance: str = "",
    *,
    tool_followup: bool = False,
    tools: Any | None = None,
) -> bool:
    """Groq may cover chat delay. It must not take turns it cannot actually do."""

    if tool_followup:
        return False
    if _app_kind(utterance):
        return False
    kind = _live_kind(utterance)
    if kind in GROQ_BLOCKED_KINDS:
        return False
    if kind == "time":
        return True
    if kind in GROQ_LOCAL_TOOL_BY_KIND:
        return bool(groq_compatible_tools(tools, utterance=utterance))
    return True


def _live_kind(utterance: str) -> str | None:
    lowered = " ".join(str(utterance or "").lower().split())
    if any(
        word in lowered
        for word in (
            "weather",
            "temperature",
            "forecast",
            "how hot",
            "how cold",
        )
    ):
        return "weather"
    if any(
        word in lowered for word in ("bitcoin", "ethereum", "crypto price", "btc price")
    ):
        return "crypto"
    if any(
        word in lowered
        for word in (
            "what time",
            "what's the time",
            "whats the time",
            "current time",
            "the date",
            "what date",
            "what's the date",
            "whats the date",
            "what is the time",
        )
    ):
        return "time"
    if any(
        word in lowered
        for word in (
            "search the web",
            "look it up",
            "look this up",
            "look that up",
            "on the internet",
            "the news",
            "latest news",
        )
    ):
        return "web"
    if any(
        word in lowered
        for word in (
            "open the file",
            "open that file",
            "read the file",
            "local file",
            "directory",
            "on my computer",
        )
    ):
        return "computer"
    if any(word in lowered for word in ("home assistant", "turn on the", "the lights")):
        return "device"
    if "remind me" in lowered or "set a reminder" in lowered:
        return "reminder"
    return None


def _app_kind(utterance: str) -> str | None:
    lowered = utterance.lower()
    if any(word in lowered for word in ("gmail", "email", "inbox", "mail")):
        return "gmail"
    if any(word in lowered for word in ("whatsapp", "whats app")):
        return "whatsapp"
    if any(word in lowered for word in ("spotify", "music", "song", "pause", "skip")):
        return "spotify"
    return None


def groq_compatible_tools(tools: Any, *, utterance: str = "") -> list[Any]:
    """Keep matching Composio tools, or a handoff, so Groq can act without 413s.

    Companion mode has transfer_to_apps, not GMAIL_*. Claiming Gmail tools
    while sending tool_choice none makes gpt-oss 400 and go silent.
    """

    if not tools:
        return []
    live = _live_kind(utterance)
    wanted = GROQ_LOCAL_TOOL_BY_KIND.get(live or "")
    if live == "time":
        return []
    if wanted:
        for tool in tools:
            if _tool_name(tool).lower() == wanted:
                return [tool]
        return []
    composio: list[Any] = []
    handoffs: list[Any] = []
    for tool in tools:
        if tool is None:
            continue
        name = _tool_name(tool).lower()
        if "thought_signature" in name:
            continue
        if name in GROQ_HANDOFF_NAMES:
            handoffs.append(tool)
        elif name.startswith(GROQ_APP_PREFIXES):
            composio.append(tool)

    kind = _app_kind(utterance)
    if kind is None:
        return []
    matching = [
        tool for tool in composio if _tool_name(tool).lower().startswith(f"{kind}_")
    ]
    if matching:

        def _rank(tool: object) -> int:
            name = _tool_name(tool).upper()
            if "FETCH" in name or "GET" in name:
                return 0
            if "SEND" in name:
                return 2
            return 1

        matching.sort(key=_rank)
        return matching[:GROQ_MAX_TOOLS]

    if kind in {"gmail", "spotify", "whatsapp"}:
        return [
            tool for tool in handoffs if _tool_name(tool).lower() == "transfer_to_apps"
        ][:1]
    return []


def _latest_user_text(chat_ctx: object | None) -> str:
    if chat_ctx is None:
        return ""
    for item in reversed(getattr(chat_ctx, "items", []) or []):
        if str(getattr(item, "role", "") or "") != "user":
            continue
        text = _item_text(item).strip()
        if text:
            return text
    return ""


def groq_chat_kwargs(
    chat_kwargs: dict[str, Any],
    *,
    tools: Any | None = None,
    memory_context: str = "",
    lookup_memories: Any | None = None,
) -> dict[str, Any]:
    """Slim chat plus the Composio tools that match this turn."""

    kwargs = dict(chat_kwargs)
    kwargs["chat_ctx"] = slim_chat_for_groq(kwargs.get("chat_ctx"))
    utterance = _latest_user_text(kwargs["chat_ctx"])
    attached = groq_compatible_tools(
        tools if tools is not None else kwargs.get("tools"),
        utterance=utterance,
    )
    extra = kwargs.get("extra_kwargs")
    if isinstance(extra, dict):
        kwargs["extra_kwargs"] = {
            key: value
            for key, value in extra.items()
            if key not in {"thinking_config", "reasoning_effort"}
        }
    notes = compact_memory_notes(
        memory_context,
        query=utterance,
        lookup_memories=lookup_memories,
    )
    _stamp_groq_system(
        kwargs["chat_ctx"],
        has_tools=bool(attached),
        memory_notes=notes,
        clock_note=groq_clock_note(utterance),
    )
    if notes:
        kwargs["chat_ctx"].add_message(
            role="system",
            content=f"Persistent memory (this is true): {notes}",
        )
        _fit_token_budget(kwargs["chat_ctx"])
    if attached:
        kwargs["tools"] = attached
        choice = kwargs.get("tool_choice")
        if choice in {None, "none", ""}:
            kwargs["tool_choice"] = "auto"
        return kwargs
    kwargs["tools"] = None
    kwargs.pop("tool_choice", None)
    return kwargs
