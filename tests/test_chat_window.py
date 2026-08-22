"""Sliding-window chat history so prompts do not balloon."""

from __future__ import annotations

from livekit.agents.llm import ChatContext

from src.agents.context import copy_chat_for_handoff
from src.chat_window import (
    DEFAULT_MAX_SPOKEN_TURNS,
    spoken_turn_count,
    trim_chat_context,
)


def _history(*, pairs: int, tools: bool = False) -> ChatContext:
    ctx = ChatContext()
    ctx.add_message(role="system", content="You are Jinx.")
    for index in range(pairs):
        ctx.add_message(role="user", content=f"user-{index}")
        if tools:
            ctx.add_message(role="assistant", content=f"checking-{index}")
            # truncate() needs typed function items; spoken count ignores
            # unknown types that are not user/assistant.
        ctx.add_message(role="assistant", content=f"answer-{index}")
    return ctx


def test_trim_is_noop_when_history_is_short():
    ctx = _history(pairs=3)
    original = [item.id for item in ctx.items]
    trim_chat_context(ctx, max_spoken=15)
    assert [item.id for item in ctx.items] == original


def test_trim_keeps_the_last_spoken_turns_and_the_system_prompt():
    ctx = _history(pairs=20)
    assert spoken_turn_count(ctx) == 40

    trim_chat_context(ctx, max_spoken=DEFAULT_MAX_SPOKEN_TURNS)

    assert ctx.items[0].role == "system"
    assert "You are Jinx" in ctx.items[0].text_content
    spoken = [item for item in ctx.items if item.role in {"user", "assistant"}]
    assert len(spoken) == DEFAULT_MAX_SPOKEN_TURNS
    texts = [item.text_content for item in spoken]
    assert texts[-1] == "answer-19"
    assert "user-0" not in texts
    assert "answer-0" not in texts


def test_trim_none_is_safe():
    assert trim_chat_context(None) is None


def test_gemini_window_defaults_to_twelve_spoken_turns(monkeypatch):
    from src.chat_window import max_spoken_turns

    monkeypatch.delenv("JINX_CHAT_TURNS", raising=False)
    assert DEFAULT_MAX_SPOKEN_TURNS == 12
    assert max_spoken_turns() == 12


def test_gemini_window_cannot_inflate_past_twelve(monkeypatch):
    from src.chat_window import max_spoken_turns

    monkeypatch.setenv("JINX_CHAT_TURNS", "15")
    assert max_spoken_turns() == 12


def test_short_turns_do_not_rewrite_chat_context():
    """Rewriting context every turn throws away preemptive LLM/TTS."""

    import asyncio
    from unittest.mock import AsyncMock

    from src.agents import CompanionAgent

    agent = CompanionAgent(greet_on_enter=False)
    agent.update_chat_ctx = AsyncMock()
    ctx = _history(pairs=3)
    asyncio.run(agent.on_user_turn_completed(ctx, ctx.items[-1]))
    agent.update_chat_ctx.assert_not_called()


def test_long_turns_persist_a_trim():
    import asyncio
    from unittest.mock import AsyncMock

    from src.agents import CompanionAgent

    agent = CompanionAgent(greet_on_enter=False)
    agent.update_chat_ctx = AsyncMock()
    ctx = _history(pairs=20)
    asyncio.run(agent.on_user_turn_completed(ctx, ctx.items[-1]))
    agent.update_chat_ctx.assert_awaited()
    assert spoken_turn_count(ctx) == DEFAULT_MAX_SPOKEN_TURNS


def test_trim_compacts_gmail_function_output():
    import json

    from livekit.agents.llm.chat_context import FunctionCallOutput

    ctx = ChatContext()
    ctx.add_message(role="system", content="You are Jinx.")
    ctx.add_message(role="user", content="last email")
    ctx.items.append(
        FunctionCallOutput(
            name="GMAIL_FETCH_EMAILS",
            call_id="c1",
            is_error=False,
            output=json.dumps(
                {
                    "sender": "Ada <ada@example.com>",
                    "subject": "Hello",
                    "date": "Friday",
                    "messageText": "Short body.",
                    "payload": {"body": {"data": "AAAA-MIME"}},
                }
            ),
        )
    )
    trim_chat_context(ctx)
    output = ctx.items[-1].output
    assert "Ada" in output
    assert "AAAA-MIME" not in output


def test_handoff_copy_is_trimmed():
    ctx = _history(pairs=20)
    copied = copy_chat_for_handoff(ctx)
    assert copied.items[0].role != "system"
    assert spoken_turn_count(copied) == DEFAULT_MAX_SPOKEN_TURNS
