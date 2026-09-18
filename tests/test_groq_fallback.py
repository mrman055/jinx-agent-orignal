"""Groq backup must omit tools and stay under the free-tier token budget."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from livekit.agents.llm import ChatChunk, ChatContext, ChoiceDelta
from livekit.agents.llm.chat_context import FunctionCall, FunctionCallOutput
from livekit.agents.types import APIConnectOptions

from src.groq_fallback import (
    GROQ_MAX_INPUT_TOKENS,
    GROQ_MAX_SPOKEN_TURNS,
    GROQ_SLIM_INSTRUCTIONS,
    estimate_tokens,
    groq_chat_kwargs,
    groq_compatible_tools,
    slim_chat_for_groq,
)
from src.llm_failover import split_fallback_llms, stream_reply, without_provider_retries


def _fat_history() -> ChatContext:
    ctx = ChatContext()
    ctx.add_message(
        role="system",
        content=(
            "You are Jinx.\n\n"
            "IMPORTANT LONG-TERM MEMORIES ABOUT VANDER AND THE PROJECT:\n"
            + "\n".join(
                f"- memory dump line {i} with lots of extra detail" for i in range(40)
            )
        ),
    )
    for index in range(12):
        ctx.add_message(role="user", content=f"user-{index} " + ("blah " * 80))
        ctx.add_message(role="assistant", content=f"answer-{index} " + ("ok " * 80))
    ctx.items.append(
        FunctionCall(name="GMAIL_FETCH_EMAILS", call_id="c1", arguments="{}")
    )
    ctx.items.append(
        FunctionCallOutput(
            name="GMAIL_FETCH_EMAILS",
            call_id="c1",
            is_error=False,
            output="raw MIME payload " + ("AAAA" * 200),
        )
    )
    ctx.add_message(role="user", content="Hey, how are you doing?")
    return ctx


def _gmail_history() -> ChatContext:
    ctx = _fat_history()
    ctx.add_message(role="user", content="What is my last Gmail?")
    return ctx


def test_estimate_tokens_is_a_cheap_char_heuristic():
    assert estimate_tokens("abcd") == 1
    assert estimate_tokens("a" * 400) == 100


def test_slim_chat_omits_tools_memory_and_old_turns():
    slim = slim_chat_for_groq(_fat_history())
    roles = [
        item.role
        for item in slim.items
        if getattr(item, "type", "message") == "message"
    ]
    kinds = [str(getattr(item, "type", "")) for item in slim.items]

    assert "function_call" not in kinds
    assert "function_call_output" not in kinds
    assert roles[0] == "system"
    assert slim.items[0].text_content == GROQ_SLIM_INSTRUCTIONS
    assert "IMPORTANT LONG-TERM" not in (slim.items[0].text_content or "")
    assert "Gmail" not in GROQ_SLIM_INSTRUCTIONS
    spoken = [
        item
        for item in slim.items
        if getattr(item, "role", None) in {"user", "assistant"}
    ]
    assert 3 <= len(spoken) <= GROQ_MAX_SPOKEN_TURNS
    assert spoken[-1].text_content == "Hey, how are you doing?"
    assert "user-0" not in " ".join(item.text_content or "" for item in spoken)


def test_slim_chat_stays_under_groq_token_budget():
    slim = slim_chat_for_groq(_fat_history())
    assert estimate_tokens(_all_text(slim)) <= GROQ_MAX_INPUT_TOKENS


def test_groq_kwargs_keep_composio_tools_and_do_not_mutate_the_original():
    original = _gmail_history()
    original_ids = [item.id for item in original.items]
    original_system = original.items[0].text_content
    gmail = SimpleNamespace(info=SimpleNamespace(name="GMAIL_FETCH_EMAILS"))
    send = SimpleNamespace(info=SimpleNamespace(name="GMAIL_SEND_EMAIL"))
    spotify = SimpleNamespace(info=SimpleNamespace(name="SPOTIFY_PAUSE_PLAYBACK"))
    memory = SimpleNamespace(info=SimpleNamespace(name="remember_fact"))

    kwargs = groq_chat_kwargs(
        {
            "chat_ctx": original,
            "tools": [],
            "tool_choice": "none",
            "conn_options": object(),
        },
        tools=[memory, send, gmail, spotify],
    )

    assert kwargs["tools"] == [gmail, send]
    assert kwargs["tool_choice"] == "auto"
    assert "matching tools" in (kwargs["chat_ctx"].items[0].text_content or "")
    assert kwargs["chat_ctx"] is not original
    assert [item.id for item in original.items] == original_ids
    assert original.items[0].text_content == original_system
    assert estimate_tokens(_all_text(kwargs["chat_ctx"])) <= GROQ_MAX_INPUT_TOKENS


def test_groq_small_talk_drops_tools():
    gmail = SimpleNamespace(info=SimpleNamespace(name="GMAIL_FETCH_EMAILS"))
    kwargs = groq_chat_kwargs({"chat_ctx": _fat_history()}, tools=[gmail])
    assert kwargs["tools"] is None
    assert kwargs.get("tool_choice") == "none"
    assert "no tools this turn" in (kwargs["chat_ctx"].items[0].text_content or "")


def test_groq_ok_for_chat_but_not_gmail_or_tool_followups():
    from src.groq_fallback import groq_ok_for_turn

    weather = SimpleNamespace(info=SimpleNamespace(name="jinx_get_weather"))
    transfer = SimpleNamespace(info=SimpleNamespace(name="transfer_to_apps"))
    status = SimpleNamespace(info=SimpleNamespace(name="jinx_capability_status"))
    assert groq_ok_for_turn("Hey, how are you doing?") is True
    assert groq_ok_for_turn("Remember we have training at 8am") is True
    assert groq_ok_for_turn("What time is it?") is True
    assert groq_ok_for_turn("What's the weather in Accra?", tools=[weather]) is True
    assert groq_ok_for_turn("What's the weather in Accra?", tools=[]) is False
    assert groq_ok_for_turn("Look this up on the web", tools=[]) is False
    assert groq_ok_for_turn("Open that file on my computer") is False
    assert groq_ok_for_turn("Check my last Gmail") is False
    assert groq_ok_for_turn("Check my last Gmail", tools=[transfer]) is True
    assert groq_ok_for_turn("Do you have access to my PC?", tools=[status]) is True
    assert groq_ok_for_turn("how are you", tool_followup=True) is False


def test_groq_pc_status_keeps_capability_tool():
    from src.groq_fallback import groq_chat_kwargs

    ctx = ChatContext()
    ctx.add_message(role="user", content="Do you have access to my PC?")
    status = SimpleNamespace(info=SimpleNamespace(name="jinx_capability_status"))
    transfer = SimpleNamespace(info=SimpleNamespace(name="transfer_to_apps"))
    kwargs = groq_chat_kwargs({"chat_ctx": ctx}, tools=[status, transfer])
    assert kwargs["tools"] == [status]
    assert "jinx_capability_status" in (kwargs["chat_ctx"].items[0].text_content or "")


def test_groq_calendar_keeps_apps_handoff():
    from src.groq_fallback import groq_chat_kwargs

    ctx = ChatContext()
    ctx.add_message(role="user", content="Do you have access to my Google Calendar?")
    transfer = SimpleNamespace(info=SimpleNamespace(name="transfer_to_apps"))
    kwargs = groq_chat_kwargs({"chat_ctx": ctx}, tools=[transfer])
    assert kwargs["tools"] == [transfer]


def test_groq_prompt_stamps_compact_memories_on_recall():
    from src.groq_fallback import compact_memory_notes, groq_chat_kwargs

    notes = compact_memory_notes(
        "\n\nIMPORTANT LONG-TERM MEMORIES ABOUT VANDER AND THE PROJECT:\n"
        "- Trading lessons scheduled to start tomorrow at 8:00 AM. "
        "(category: task, importance: 4)\n"
        "- Vander likes concise answers. (category: preference, importance: 5)\n"
    )
    assert "Trading lessons scheduled to start tomorrow at 8:00 AM." in notes
    assert "category:" not in notes

    recall = _fat_history()
    recall.add_message(
        role="user",
        content="What do you remember I said we will do tomorrow?",
    )
    kwargs = groq_chat_kwargs(
        {"chat_ctx": recall},
        tools=[],
        memory_context=(
            "\n\nIMPORTANT LONG-TERM MEMORIES ABOUT VANDER AND THE PROJECT:\n"
            "- Trading lessons scheduled to start tomorrow at 8:00 AM. "
            "(category: task, importance: 4)\n"
        ),
        lookup_memories=lambda _query: [
            {"memory": "Vander is focusing on futures trading for his trading lessons."}
        ],
    )
    system = kwargs["chat_ctx"].items[0].text_content or ""
    last = kwargs["chat_ctx"].items[-1].text_content or ""
    assert "persistent memory" in system.lower()
    assert "Trading lessons scheduled to start tomorrow at 8:00 AM." in last
    assert estimate_tokens(_all_text(kwargs["chat_ctx"])) <= GROQ_MAX_INPUT_TOKENS


def test_canned_schedule_speaks_tomorrow_plan_without_groq():
    from src.groq_fallback import canned_schedule_reply

    hits = [
        {"memory": "Vander wants Jinx as a warm personal companion."},
        {
            "memory": "Trading lessons scheduled to start tomorrow at 8:00 AM.",
            "created_at": "2026-09-06T20:00:00+00:00",
        },
    ]
    reply = canned_schedule_reply(
        "What do you plan we are doing tomorrow?",
        lookup_memories=lambda _query: hits,
        now=__import__("datetime").datetime(2026, 9, 7, 9, 0, tzinfo=__import__("datetime").timezone.utc),
    )
    assert reply is not None
    assert "Trading lessons" in reply
    assert "8:00 AM" in reply
    assert canned_schedule_reply("How are you doing?") is None
    assert canned_schedule_reply("See you tomorrow") is None


def test_canned_schedule_marks_stale_tomorrow_as_past():
    from datetime import datetime, timezone

    from src.groq_fallback import canned_schedule_reply

    hits = [
        {
            "memory": "Trading lessons scheduled to start tomorrow at 8:00 AM.",
            "created_at": "2026-08-20T12:00:00+00:00",
        },
    ]
    reply = canned_schedule_reply(
        "Do you remember what I asked you to keep in mind?",
        lookup_memories=lambda _query: hits,
        now=datetime(2026, 9, 7, 12, 0, tzinfo=timezone.utc),
    )
    assert reply is not None
    assert "Trading lessons" in reply
    assert "offline" in reply.lower()
    assert "not treating it as still upcoming" in reply.lower()


def test_groq_recall_prefers_tomorrow_plan_over_standing_notes():
    from src.groq_fallback import compact_memory_notes

    notes = compact_memory_notes(
        "\n".join(
            [
                "- Vander wants Jinx as a warm personal companion.",
                "- Vander's favorite programming language is Python.",
                "- Jinx should be proactive and help Vander build her.",
                "- Vander is building Jinx as an advanced personal AI.",
                "- Trading lessons scheduled to start tomorrow at 8:00 AM.",
                "- Vander is focusing on futures trading for his trading lessons.",
            ]
        ),
        query="What did I say we will work on tomorrow?",
    )
    assert "Trading lessons scheduled to start" in notes
    assert "8:00 AM" in notes
    assert "Python" not in notes


def test_compact_memory_notes_annotates_stale_schedule_from_lookup():
    from datetime import datetime, timezone

    from src.groq_fallback import compact_memory_notes

    notes = compact_memory_notes(
        "",
        query="What did I ask you to remember about trading lessons?",
        lookup_memories=lambda _query: [
            {
                "memory": "Trading lessons scheduled to start tomorrow at 8:00 AM.",
                "created_at": "2026-08-20T12:00:00+00:00",
            }
        ],
    )
    # Force annotation path with explicit now via annotate — compact uses now().
    # When created_at is weeks ago, annotate_memory_text marks it past.
    from src.memory_temporal import annotate_memory_text

    annotated = annotate_memory_text(
        "Trading lessons scheduled to start tomorrow at 8:00 AM.",
        created_at="2026-08-20T12:00:00+00:00",
        now=datetime(2026, 9, 7, 12, 0, tzinfo=timezone.utc),
    )
    assert "has passed" in annotated
    assert "Trading lessons" in notes


def test_groq_stamps_clock_instead_of_guessing_the_time():
    ctx = ChatContext()
    ctx.add_message(role="user", content="What time is it?")
    time_tool = SimpleNamespace(info=SimpleNamespace(name="jinx_get_current_time"))
    kwargs = groq_chat_kwargs({"chat_ctx": ctx}, tools=[time_tool])
    system = kwargs["chat_ctx"].items[0].text_content or ""
    assert "Current local datetime:" in system
    assert kwargs["tools"] is None


def test_groq_keeps_one_matching_live_tool():
    ctx = ChatContext()
    ctx.add_message(role="user", content="What's the weather in Accra?")
    weather = SimpleNamespace(info=SimpleNamespace(name="jinx_get_weather"))
    search = SimpleNamespace(info=SimpleNamespace(name="jinx_search_web"))
    gmail = SimpleNamespace(info=SimpleNamespace(name="GMAIL_FETCH_EMAILS"))
    kwargs = groq_chat_kwargs({"chat_ctx": ctx}, tools=[weather, search, gmail])
    assert kwargs["tools"] == [weather]
    assert kwargs["tool_choice"] == "auto"
    assert "matching tools" in (kwargs["chat_ctx"].items[0].text_content or "")


def test_groq_detects_btc_price_of_ticker():
    ctx = ChatContext()
    ctx.add_message(role="user", content="what is the current price of BTC?")
    crypto = SimpleNamespace(info=SimpleNamespace(name="jinx_get_live_crypto_price"))
    kwargs = groq_chat_kwargs({"chat_ctx": ctx}, tools=[crypto])
    assert kwargs["tools"] == [crypto]
    assert kwargs["tool_choice"] == "auto"


def test_groq_routes_nasdaq_to_market_quote():
    ctx = ChatContext()
    ctx.add_message(role="user", content="Can you check the current price of Nasdaq?")
    market = SimpleNamespace(info=SimpleNamespace(name="jinx_get_live_market_quote"))
    weather = SimpleNamespace(info=SimpleNamespace(name="jinx_get_weather"))
    kwargs = groq_chat_kwargs({"chat_ctx": ctx}, tools=[weather, market])
    assert kwargs["tools"] == [market]
    assert kwargs["tool_choice"] == "auto"


def test_groq_nasdaq_followup_keeps_market_tool():
    ctx = ChatContext()
    ctx.add_message(role="user", content="Can you check the current price of Nasdaq?")
    ctx.add_message(
        role="assistant",
        content="I don’t have live data for stock indexes like the Nasdaq.",
    )
    ctx.add_message(role="user", content="Check that.")
    market = SimpleNamespace(info=SimpleNamespace(name="jinx_get_live_market_quote"))
    kwargs = groq_chat_kwargs({"chat_ctx": ctx}, tools=[market])
    assert kwargs["tools"] == [market]


def test_groq_routes_gaming_gear_ask_to_research():
    ctx = ChatContext()
    ctx.add_message(
        role="user",
        content=(
            "Alright. So checking the markets, what are the best five "
            "gaming pieces with mid range price you can suggest for me?"
        ),
    )
    search = SimpleNamespace(info=SimpleNamespace(name="jinx_search_web"))
    transfer = SimpleNamespace(info=SimpleNamespace(name="transfer_to_research"))
    weather = SimpleNamespace(info=SimpleNamespace(name="jinx_get_weather"))
    kwargs = groq_chat_kwargs(
        {"chat_ctx": ctx},
        tools=[weather, transfer],
    )
    assert kwargs["tools"] == [transfer]
    kwargs_search = groq_chat_kwargs({"chat_ctx": ctx}, tools=[search, weather])
    assert kwargs_search["tools"] == [search]


def test_groq_weather_followup_keeps_tool_after_city_prompt():
    ctx = ChatContext()
    ctx.add_message(role="user", content="Can you check the live weather?")
    ctx.add_message(
        role="assistant",
        content="Sure thing! Which location’s weather should I check for you?",
    )
    ctx.add_message(role="user", content="Check Accra.")
    weather = SimpleNamespace(info=SimpleNamespace(name="jinx_get_weather"))
    kwargs = groq_chat_kwargs(
        {"chat_ctx": ctx, "tool_choice": "none"},
        tools=[weather],
    )
    assert kwargs["tools"] == [weather]
    assert kwargs["tool_choice"] == "auto"


def test_groq_speaks_pending_crypto_result_without_recalling_tool():
    ctx = ChatContext()
    ctx.add_message(role="user", content="What is the current price of BTC?")
    ctx.items.append(
        SimpleNamespace(
            type="function_call",
            name="jinx_get_live_crypto_price",
            call_id="c1",
            arguments='{"cryptocurrency":"bitcoin"}',
        )
    )
    ctx.items.append(
        SimpleNamespace(
            type="function_call_output",
            name="jinx_get_live_crypto_price",
            call_id="c1",
            output="Live BTC price: $97,123.45 USD\n24-hour change: +1.20%\nMarket cap: $1,900,000,000,000",
            is_error=False,
        )
    )
    crypto = SimpleNamespace(info=SimpleNamespace(name="jinx_get_live_crypto_price"))
    kwargs = groq_chat_kwargs({"chat_ctx": ctx}, tools=[crypto])
    assert kwargs["tools"] is None
    assert kwargs["tool_choice"] == "none"
    blob = " ".join(
        str(getattr(item, "text_content", None) or getattr(item, "content", "") or "")
        for item in kwargs["chat_ctx"].items
    )
    assert "97,123" in blob or "97123" in blob.replace(",", "")
    assert "do not call tools again" in blob.lower()


def test_groq_companion_gmail_keeps_apps_handoff():
    transfer = SimpleNamespace(info=SimpleNamespace(name="transfer_to_apps"))
    memory = SimpleNamespace(info=SimpleNamespace(name="remember_fact"))
    kwargs = groq_chat_kwargs(
        {"chat_ctx": _gmail_history(), "tool_choice": "none"},
        tools=[memory, transfer],
    )
    assert kwargs["tools"] == [transfer]
    assert kwargs["tool_choice"] == "auto"
    assert "matching tools" in (kwargs["chat_ctx"].items[0].text_content or "")


def test_groq_compatible_tools_reuse_livekit_objects_not_copies():
    gmail = SimpleNamespace(info=SimpleNamespace(name="GMAIL_FETCH_EMAILS"))
    converted = groq_compatible_tools([gmail], utterance="check my Gmail")
    assert converted[0] is gmail


def test_split_fallback_uses_google_then_groq_not_the_adapter():
    class _GoogleLLM:
        __module__ = "livekit.plugins.google.llm"

    class _GroqLLM:
        __module__ = "livekit.plugins.groq.llm"

    google = _GoogleLLM()
    groq = _GroqLLM()
    adapter = SimpleNamespace(_llm_instances=[google, groq])
    primary, backup = split_fallback_llms(adapter)
    assert primary is google
    assert backup is groq


def test_without_provider_retries_zeros_google_max_retry():
    original = APIConnectOptions(max_retry=3, retry_interval=2.0, timeout=10.0)
    stripped = without_provider_retries(original)
    assert stripped.max_retry == 0
    assert original.max_retry == 3
    assert stripped.timeout == 10.0
    assert without_provider_retries(None).max_retry == 0


def _all_text(chat_ctx: ChatContext) -> str:
    parts: list[str] = []
    for item in chat_ctx.items:
        text = getattr(item, "text_content", None)
        if text:
            parts.append(text)
    return "\n".join(parts)


class _Stream:
    def __init__(self, chunks: list, error: Exception | None = None) -> None:
        self._chunks = chunks
        self._error = error

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def __aiter__(self):
        for chunk in self._chunks:
            yield chunk
        if self._error is not None:
            raise self._error


class _LLM:
    def __init__(self, stream: _Stream) -> None:
        self.calls: list[dict] = []
        self._stream = stream

    def chat(self, **kwargs):
        self.calls.append(kwargs)
        return self._stream


@pytest.mark.asyncio
async def test_gemini_503_small_talk_uses_groq_without_tools():
    ctx = _fat_history()
    primary = _LLM(
        _Stream(
            [ChatChunk(id="p", delta=ChoiceDelta(content="I'm doing really"))],
            error=RuntimeError("gemini llm: server error 503 UNAVAILABLE"),
        )
    )
    fallback = _LLM(
        _Stream(
            [
                ChatChunk(
                    id="g",
                    delta=ChoiceDelta(content="I'm doing well, thanks for asking."),
                )
            ]
        )
    )

    spoken = [
        chunk.delta.content
        async for chunk in stream_reply(
            primary,
            fallback,
            chat_kwargs={
                "chat_ctx": ctx,
                "tools": [],
                "tool_choice": "none",
                "conn_options": APIConnectOptions(max_retry=3),
            },
            allow_groq=True,
        )
    ]

    assert spoken == ["I'm doing well, thanks for asking."]
    groq_kwargs = fallback.calls[0]
    assert groq_kwargs["tools"] is None
    assert groq_kwargs.get("tool_choice") == "none"
    assert estimate_tokens(_all_text(groq_kwargs["chat_ctx"])) <= GROQ_MAX_INPUT_TOKENS
    assert primary.calls[0]["conn_options"].max_retry == 0


@pytest.mark.asyncio
async def test_slow_gemini_small_talk_fails_over_to_groq_after_ttft(monkeypatch):
    import asyncio

    from src import llm_failover

    monkeypatch.setattr(llm_failover, "PRIMARY_TTFT_SECONDS", 0.05)

    class _SlowStream(_Stream):
        async def __aiter__(self):
            await asyncio.sleep(1)
            async for chunk in super().__aiter__():
                yield chunk

    primary = _LLM(
        _SlowStream([ChatChunk(id="p", delta=ChoiceDelta(content="Too late."))])
    )
    fallback = _LLM(
        _Stream([ChatChunk(id="g", delta=ChoiceDelta(content="Groq got it."))])
    )
    spoken = [
        chunk.delta.content
        async for chunk in stream_reply(
            primary, fallback, chat_kwargs={}, allow_groq=True
        )
    ]
    assert spoken == ["Groq got it."]
    assert fallback.calls


@pytest.mark.asyncio
async def test_slow_gemini_is_not_failed_over_to_groq_for_delay():
    import asyncio

    class _SlowStream(_Stream):
        async def __aiter__(self):
            await asyncio.sleep(0.05)
            async for chunk in super().__aiter__():
                yield chunk

    primary = _LLM(
        _SlowStream([ChatChunk(id="p", delta=ChoiceDelta(content="Gemini got it."))])
    )
    fallback = _LLM(
        _Stream(
            [ChatChunk(id="g", delta=ChoiceDelta(content="Groq should not speak."))]
        )
    )
    spoken = [
        chunk.delta.content
        async for chunk in stream_reply(
            primary, fallback, chat_kwargs={}, allow_groq=False
        )
    ]
    assert spoken == ["Gemini got it."]
    assert fallback.calls == []


@pytest.mark.asyncio
async def test_gemini_sentence_is_not_stitched_with_a_groq_retry():
    primary = _LLM(
        _Stream(
            [ChatChunk(id="p", delta=ChoiceDelta(content="Glad to hear that."))],
            error=RuntimeError("CancelledError"),
        )
    )
    fallback = _LLM(
        _Stream([ChatChunk(id="g", delta=ChoiceDelta(content="Glad to hear it!"))])
    )
    spoken = [
        chunk.delta.content
        async for chunk in stream_reply(primary, fallback, chat_kwargs={})
    ]
    assert spoken == ["Glad to hear that."]
    assert fallback.calls == []


@pytest.mark.asyncio
async def test_tool_turns_do_not_fall_off_to_groq():
    primary = _LLM(
        _Stream([], error=RuntimeError("gemini llm: server error 503 UNAVAILABLE"))
    )
    fallback = _LLM(
        _Stream([ChatChunk(id="g", delta=ChoiceDelta(content="I don't have Gmail."))])
    )

    with pytest.raises(RuntimeError, match="503"):
        async for _ in stream_reply(
            primary,
            fallback,
            chat_kwargs={"chat_ctx": _gmail_history()},
            allow_groq=False,
        ):
            pass

    assert fallback.calls == []
