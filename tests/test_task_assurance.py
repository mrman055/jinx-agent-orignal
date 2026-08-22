"""Universal task assurance: ack before slow work, no raw TTS dumps."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.agents.session_state import SessionState
from src.task_assurance import (
    acknowledgement_for,
    classify_task,
    is_slow_external_tool,
    looks_like_slow_external_request,
    play_acknowledgement,
    progress_for,
    slow_work,
    start_turn_acknowledgement,
    user_safe_failure,
)


def test_fast_chat_does_not_need_progress():
    assert not looks_like_slow_external_request("What is 5 + 5?")
    assert not looks_like_slow_external_request("How are you?")
    assert not looks_like_slow_external_request("Thanks")
    assert not looks_like_slow_external_request("Remember that I ship on Fridays")
    assert not looks_like_slow_external_request("What time is it?")


def test_slow_requests_cover_gmail_web_crypto_and_research():
    assert looks_like_slow_external_request(
        "Jinx, check my last Gmail and tell me what it's about."
    )
    assert looks_like_slow_external_request(
        "Find me five budget-friendly gaming laptops and recommend the best one."
    )
    assert looks_like_slow_external_request("What's Bitcoin trading at right now?")
    assert looks_like_slow_external_request("Find the latest news about NVIDIA.")
    assert looks_like_slow_external_request(
        "Open this website and tell me what they're offering. https://example.com"
    )


def test_acknowledgements_vary_by_task_and_are_not_one_phrase():
    gmail = acknowledgement_for("Check my last email")
    laptops = acknowledgement_for(
        "Find me five budget-friendly gaming laptops and recommend the best one."
    )
    bitcoin = acknowledgement_for("What's Bitcoin trading at right now?")
    news = acknowledgement_for("Find the latest news about NVIDIA.")
    url = acknowledgement_for("Open this website and tell me what they're offering.")
    assert "email" in gmail.lower() or "inbox" in gmail.lower()
    assert laptops != gmail
    assert (
        "bitcoin" in bitcoin.lower()
        or "crypto" in bitcoin.lower()
        or "price" in bitcoin.lower()
    )
    assert (
        "report" in news.lower()
        or "information" in news.lower()
        or "coverage" in news.lower()
    )
    assert "page" in url.lower() or "website" in url.lower()
    assert (
        classify_task("Find five gaming laptops under $800 and recommend one")
        == "product"
    )


def test_slow_tool_names_are_universal_not_gmail_only():
    assert is_slow_external_tool("GMAIL_FETCH_EMAILS")
    assert is_slow_external_tool("GMAIL_TRASH_EMAIL")
    assert is_slow_external_tool("jinx_search_web")
    assert is_slow_external_tool("jinx_read_webpage")
    assert is_slow_external_tool("jinx_get_live_crypto_price")
    assert is_slow_external_tool("jinx_get_weather")
    assert is_slow_external_tool("WHATSAPP_SEND_MESSAGE")
    assert not is_slow_external_tool("jinx_get_current_time")
    assert not is_slow_external_tool("jinx_recall")
    assert not is_slow_external_tool("transfer_to_apps")
    assert not is_slow_external_tool("SPOTIFY_PAUSE_PLAYBACK")
    assert not is_slow_external_tool("jinx_confirm_pending_action")


def test_failures_stay_spoken_and_hide_internals():
    gmail = user_safe_failure("GMAIL_FETCH_EMAILS", "check my last email")
    web = user_safe_failure("jinx_search_web", "search the internet")
    assert "Gmail" in gmail
    assert "traceback" not in gmail.lower()
    assert "json" not in web.lower()
    assert "try" in web.lower()


def test_progress_is_one_brief_line():
    line = progress_for("Find five gaming laptops", "jinx_search_web")
    assert (
        "searching" in line.lower()
        or "compare" in line.lower()
        or "looking" in line.lower()
    )
    assert line.count(".") <= 2


@pytest.mark.asyncio
async def test_early_ack_uses_say_without_adding_to_chat_history():
    session = MagicMock()
    handle = object()
    session.say.return_value = handle
    agent = SimpleNamespace(session=session, _session_state=SessionState())

    line = start_turn_acknowledgement(
        agent, "Jinx, check my last Gmail and tell me what it's about."
    )

    assert line
    session.say.assert_called_once()
    kwargs = session.say.call_args.kwargs
    assert kwargs["add_to_chat_ctx"] is False
    assert agent._session_state.ack_handle is handle
    assert agent._session_state.latest_user_text.startswith("Jinx, check")


@pytest.mark.asyncio
async def test_fast_turn_does_not_speak_an_ack():
    session = MagicMock()
    agent = SimpleNamespace(session=session, _session_state=SessionState())
    assert start_turn_acknowledgement(agent, "What is 5 + 5?") is None
    session.say.assert_not_called()


@pytest.mark.asyncio
async def test_tool_waits_for_existing_ack_before_work():
    handle = SimpleNamespace(wait_for_playout=AsyncMock())
    state = SessionState()
    state.ack_handle = handle
    state.ack_line = "Got it. I'll check your latest email now."
    state.latest_user_text = "check my last email"
    session = SimpleNamespace(
        current_agent=SimpleNamespace(_session_state=state), say=MagicMock()
    )
    context = SimpleNamespace(
        session=session,
        speech_handle=SimpleNamespace(interrupted=False),
        wait_for_playout=AsyncMock(),
        with_filler=None,
    )

    line = await play_acknowledgement(context, "GMAIL_FETCH_EMAILS")

    handle.wait_for_playout.assert_awaited()
    session.say.assert_not_called()
    assert "email" in (line or "").lower() or "inbox" in (line or "").lower()


@pytest.mark.asyncio
async def test_second_tool_in_the_same_turn_does_not_double_ack():
    handle = SimpleNamespace(wait_for_playout=AsyncMock())
    state = SessionState()
    state.ack_handle = handle
    state.ack_line = "Sure. I'll search for a few good options and compare them."
    state.latest_user_text = "Find five gaming laptops and recommend one"
    session = SimpleNamespace(
        current_agent=SimpleNamespace(_session_state=state), say=MagicMock()
    )
    context = SimpleNamespace(
        session=session,
        speech_handle=SimpleNamespace(interrupted=False),
        wait_for_playout=AsyncMock(),
        with_filler=None,
    )

    await play_acknowledgement(context, "jinx_search_web")
    await play_acknowledgement(context, "jinx_read_webpage")

    session.say.assert_not_called()
    assert handle.wait_for_playout.await_count == 2


@pytest.mark.asyncio
async def test_interrupted_turn_does_not_start_a_new_ack():
    context = SimpleNamespace(
        session=SimpleNamespace(say=MagicMock()),
        speech_handle=SimpleNamespace(interrupted=True),
    )
    assert await play_acknowledgement(context, "GMAIL_FETCH_EMAILS") is None
    context.session.say.assert_not_called()


@pytest.mark.asyncio
async def test_slow_work_opens_a_single_filler_scope():
    calls: list[tuple[str, float, int]] = []

    class Filler:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

    def with_filler(message, *, delay, max_steps):
        calls.append((message, delay, max_steps))
        return Filler()

    state = SessionState()
    state.latest_user_text = "What's Bitcoin trading at right now?"
    context = SimpleNamespace(
        session=SimpleNamespace(
            current_agent=SimpleNamespace(_session_state=state),
            say=MagicMock(return_value=SimpleNamespace(wait_for_playout=AsyncMock())),
        ),
        speech_handle=SimpleNamespace(interrupted=False),
        wait_for_playout=AsyncMock(),
        with_filler=with_filler,
    )

    async with slow_work(context, "jinx_get_live_crypto_price"):
        pass

    assert len(calls) == 1
    assert calls[0][2] == 1
    assert calls[0][1] == 4.5
