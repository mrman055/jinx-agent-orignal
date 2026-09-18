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
GROQ_APP_PREFIXES = (
    "gmail_",
    "spotify_",
    "whatsapp_",
    "googlecalendar_",
    "googledrive_",
)
GROQ_HANDOFF_NAMES = frozenset(
    {"transfer_to_apps", "transfer_to_research", "transfer_to_companion"}
)
GROQ_LOCAL_TOOL_BY_KIND = {
    "time": "jinx_get_current_time",
    "weather": "jinx_get_weather",
    "web": "jinx_search_web",
    "crypto": "jinx_get_live_crypto_price",
    "market": "jinx_get_live_market_quote",
    "capability": "jinx_capability_status",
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
GROQ_STATUS_NOTE = (
    " For PC or Home Assistant readiness, call jinx_capability_status. "
    "For Calendar/Gmail/Spotify access, transfer_to_apps. Do not invent a denial."
)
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


DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"


def build_groq_llm() -> Any | None:
    """Optional last-resort voice LLM. Off unless JINX_USE_GROQ=true."""

    import logging
    import os

    log = logging.getLogger("agent-Jinx_3932")
    enabled = os.getenv("JINX_USE_GROQ", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    if not enabled:
        return None
    if not os.getenv("GROQ_API_KEY", "").strip():
        log.warning("[Jinx LLM] JINX_USE_GROQ is on but GROQ_API_KEY is empty")
        return None
    try:
        from livekit.plugins import groq
    except RuntimeError as exc:
        # Job runners are not the main thread; agent.py must import groq first.
        log.warning(
            "[Jinx LLM] livekit.plugins.groq import failed (%s). "
            "Import groq on the main thread before the job starts.",
            exc,
        )
        return None
    except Exception:
        log.warning("[Jinx LLM] livekit.plugins.groq import failed", exc_info=True)
        return None

    model = os.getenv("JINX_GROQ_MODEL", DEFAULT_GROQ_MODEL).strip() or DEFAULT_GROQ_MODEL
    if model.startswith("groq/"):
        model = model.split("/", 1)[1]
    try:
        instance = groq.LLM(model=model)
    except Exception:
        log.warning("[Jinx LLM] groq.LLM(%s) failed", model, exc_info=True)
        return None
    log.info("[Jinx LLM] Groq ready model=%s module=%s", model, type(instance).__module__)
    return instance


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
    """Copy a short prompt. Does not mutate the Gemini context."""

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


def _pending_tool_results(chat_ctx: object | None) -> list[tuple[str, str]]:
    """Latest unanswered tool outputs (name, text), newest last."""

    if chat_ctx is None:
        return []
    results: list[tuple[str, str]] = []
    saw_output = False
    for item in reversed(list(getattr(chat_ctx, "items", []) or [])):
        kind = str(getattr(item, "type", "") or "")
        if kind == "function_call_output":
            saw_output = True
            name = str(getattr(item, "name", "") or "tool")
            text = str(getattr(item, "output", "") or "").strip()
            if text:
                results.append((name, text))
            continue
        if kind == "function_call" and saw_output:
            continue
        role = str(getattr(item, "role", "") or "")
        if role in {"user", "assistant"}:
            if not saw_output:
                return []
            break
        if saw_output:
            break
    results.reverse()
    return results[-3:]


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
    status_hint: bool = False,
) -> None:
    if not chat_ctx.items:
        return
    note = GROQ_WITH_TOOLS_NOTE if has_tools else GROQ_NO_TOOLS_NOTE
    if memory_notes:
        note += GROQ_MEMORY_NOTE
    if status_hint and has_tools:
        note += GROQ_STATUS_NOTE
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

    from src.memory_temporal import annotate_memory_record, annotate_memory_text

    facts: list[str] = []
    seen: set[str] = set()

    def _add(raw: str, *, created_at: Any = None) -> None:
        fact = annotate_memory_text(
            str(raw or "").split("(category:")[0].strip().strip("- ").strip(),
            created_at=created_at,
        )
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
                _add(
                    str(item.get("memory") or ""),
                    created_at=item.get("created_at") or item.get("updated_at"),
                )
            else:
                _add(annotate_memory_record(str(item)))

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
    has_schedule = any(
        marker in lowered
        for marker in (
            "tomorrow",
            "today",
            "next week",
            "lesson",
            "remind",
            "keep in mind",
            "scheduled",
            "plan we",
            "we are doing",
        )
    )
    if not has_schedule:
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
            "did i",
            "do you",
        )
    )


def canned_schedule_reply(
    utterance: str,
    *,
    lookup_memories: Any | None = None,
    now: Any | None = None,
) -> str | None:
    """Speak a saved schedule plan without treating past dates as still upcoming."""

    if not looks_like_schedule_question(utterance):
        return None
    lookup = lookup_memories
    if lookup is None:
        from src.memory import search_memories as lookup
    try:
        hits = list(lookup("tomorrow") or [])
    except Exception:
        hits = []
    if not hits:
        try:
            hits = list(lookup(str(utterance or "")) or [])
        except Exception:
            hits = []

    from src.memory_temporal import is_schedule_like, schedule_spoken_reply

    ranked: list[Any] = []
    seen: set[str] = set()
    for item in hits:
        raw = item.get("memory") if isinstance(item, dict) else item
        fact = str(raw or "").split("(category:")[0].strip()
        key = fact.lower()
        if not fact or key in seen:
            continue
        seen.add(key)
        ranked.append(item if isinstance(item, dict) else {"memory": fact})
    ranked = [item for item in ranked if is_schedule_like(
        str(item.get("memory") if isinstance(item, dict) else item)
    )] or ranked
    if not ranked:
        return None
    return schedule_spoken_reply(ranked[0], now=now)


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
    kind = _live_kind(utterance)
    if kind in GROQ_BLOCKED_KINDS:
        return False
    if kind == "time":
        return True
    if kind == "capability":
        return bool(groq_compatible_tools(tools, utterance=utterance))
    if kind in GROQ_LOCAL_TOOL_BY_KIND:
        return bool(groq_compatible_tools(tools, utterance=utterance))
    if _app_kind(utterance):
        return bool(groq_compatible_tools(tools, utterance=utterance))
    return True


def _capability_status_ask(utterance: str) -> bool:
    lowered = " ".join(str(utterance or "").lower().split())
    if not lowered:
        return False
    if "capability" in lowered or "home assistant" in lowered:
        return True
    accessish = any(
        phrase in lowered
        for phrase in (
            "access to my pc",
            "access to my computer",
            "access to the pc",
            "access to the computer",
            "control my pc",
            "control my computer",
            "use my pc",
            "use my computer",
            "pc access",
            "computer access",
            "can you use my pc",
            "can you use my computer",
            "do you have access",
        )
    )
    if accessish and any(word in lowered for word in ("pc", "computer", "folder", "file")):
        return True
    if accessish and "calendar" not in lowered and "gmail" not in lowered:
        # "do you have access" alone — prefer capability check over denial
        return "spotify" not in lowered and "whatsapp" not in lowered
    return False


def _live_kind(utterance: str) -> str | None:
    lowered = " ".join(str(utterance or "").lower().split())
    if _capability_status_ask(utterance):
        return "capability"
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
        word in lowered
        for word in (
            "bitcoin",
            "ethereum",
            "crypto",
            "btc",
            "eth",
            "solana",
            "dogecoin",
            "doge",
        )
    ):
        return "crypto"
    if any(
        word in lowered
        for word in (
            "nasdaq",
            "s&p",
            "s & p",
            "sp500",
            "s&p 500",
            "s and p",
            "dow jones",
            "djia",
            "stock price",
            "share price",
            "stock index",
            "market index",
            "stock quote",
            "index price",
        )
    ):
        return "market"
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
            "research",
            "look up",
            "what should i buy",
            "what should i get",
            "recommend",
            "suggest for me",
            "suggest some",
            "best five",
            "best 5",
            "top five",
            "top 5",
            "mid range",
            "mid-range",
            "midrange",
            "gaming pc",
            "gaming pcs",
            "gaming piece",
            "gaming pieces",
            "gaming gear",
            "gaming laptop",
            "checking the market",
            "check the market",
            "checking the markets",
            "check the markets",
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
    if any(
        word in lowered
        for word in ("google calendar", "calendar", "gcal", "my schedule")
    ):
        return "googlecalendar"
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
        if live == "capability":
            return []
        # Companion used to lack crypto; fall back to Research handoff.
        return [
            tool
            for tool in tools
            if _tool_name(tool).lower() == "transfer_to_research"
        ][:1]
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
            if "FETCH" in name or "GET" in name or "FIND" in name or "LIST" in name:
                return 0
            if "SEND" in name or "CREATE" in name:
                return 2
            return 1

        matching.sort(key=_rank)
        return matching[:GROQ_MAX_TOOLS]

    if kind in {"gmail", "spotify", "whatsapp", "googlecalendar"}:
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


def _tool_utterance(chat_ctx: object | None, utterance: str = "") -> str:
    """Keep short follow-ups tied to the live ask (e.g. \"Check Accra.\")."""

    latest = str(utterance or "").strip() or _latest_user_text(chat_ctx)
    if _live_kind(latest):
        return latest
    if chat_ctx is None:
        return latest
    hints: list[str] = []
    for item in reversed(list(getattr(chat_ctx, "items", []) or [])[-10:]):
        role = str(getattr(item, "role", "") or "")
        text = _item_text(item).strip()
        if not text:
            continue
        if role == "assistant":
            hints.append(text)
            lowered = text.lower()
            if _live_kind(text) or any(
                marker in lowered
                for marker in (
                    "which location",
                    "which city",
                    "which area",
                    "what city",
                    "forecast for",
                    "weather",
                    "bitcoin",
                    "btc",
                    "crypto",
                    "nasdaq",
                    "s&p",
                    "dow",
                    "stock",
                    "index",
                    "yahoo finance",
                    "market quote",
                )
            ):
                break
            continue
        if role == "user" and text != latest and hints:
            break
    if not hints:
        return latest
    return f"{' '.join(reversed(hints))} {latest}".strip()


def groq_chat_kwargs(
    chat_kwargs: dict[str, Any],
    *,
    tools: Any | None = None,
    memory_context: str = "",
    lookup_memories: Any | None = None,
) -> dict[str, Any]:
    """Slim chat plus the Composio tools that match this turn."""

    kwargs = dict(chat_kwargs)
    original_ctx = kwargs.get("chat_ctx")
    pending = _pending_tool_results(original_ctx)
    kwargs["chat_ctx"] = slim_chat_for_groq(original_ctx)
    utterance = _latest_user_text(kwargs["chat_ctx"])
    tool_ask = _tool_utterance(kwargs["chat_ctx"], utterance)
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

    # After a tool ran, Groq must see the result and speak — not call again.
    # slim_chat drops function_call_output, which caused crypto tool loops.
    if pending:
        blobs = []
        for name, text in pending:
            snippet = " ".join(str(text).split())
            if len(snippet) > 500:
                snippet = snippet[:497].rstrip() + "…"
            blobs.append(f"{name}: {snippet}")
        kwargs["chat_ctx"].add_message(
            role="system",
            content=(
                "Live tool results are ready. Speak them naturally to Vander now. "
                "Do not call tools again. Do not say you lack live data.\n"
                + "\n".join(blobs)
            ),
        )
        _stamp_groq_system(
            kwargs["chat_ctx"],
            has_tools=False,
            memory_notes=notes,
            clock_note="",
            status_hint=False,
        )
        if notes:
            kwargs["chat_ctx"].add_message(
                role="system",
                content=f"Persistent memory (this is true): {notes}",
            )
        _fit_token_budget(kwargs["chat_ctx"])
        kwargs["tools"] = None
        kwargs["tool_choice"] = "none"
        return kwargs

    attached = groq_compatible_tools(
        tools if tools is not None else kwargs.get("tools"),
        utterance=tool_ask,
    )
    _stamp_groq_system(
        kwargs["chat_ctx"],
        has_tools=bool(attached),
        memory_notes=notes,
        clock_note=groq_clock_note(utterance),
        status_hint=_capability_status_ask(utterance) or bool(_app_kind(utterance)),
    )
    if notes:
        kwargs["chat_ctx"].add_message(
            role="system",
            content=f"Persistent memory (this is true): {notes}",
        )
        _fit_token_budget(kwargs["chat_ctx"])
    if attached:
        kwargs["tools"] = attached
        # auto (not required): required made gpt-oss re-call forever when
        # follow-up turns lost tool outputs in the slim prompt.
        kwargs["tool_choice"] = "auto"
        return kwargs
    kwargs["tools"] = None
    kwargs["tool_choice"] = "none"
    return kwargs
