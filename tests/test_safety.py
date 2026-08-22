"""Phase 2 safety gate tests."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from livekit.agents import function_tool

import src.memory as memory
from src.agent import DefaultAgent
from src.agent_instructions import SAFETY_INSTRUCTIONS
from src.persona import JINX_INSTRUCTIONS
from src.safety.gate import ActionGate
from src.safety.guard import wrap_raw_tool
from src.safety.policy import RiskLevel, classify_tool_name


def test_policy_classifies_common_tools():
    assert classify_tool_name("jinx_search_web") == RiskLevel.SAFE
    assert classify_tool_name("jinx_recall") == RiskLevel.SAFE
    assert classify_tool_name("jinx_forget") == RiskLevel.CONFIRM
    assert classify_tool_name("GMAIL_SEND_EMAIL") == RiskLevel.CONFIRM
    assert classify_tool_name("GMAIL_TRASH_EMAIL") == RiskLevel.CONFIRM
    assert classify_tool_name("GMAIL_FETCH_EMAILS") == RiskLevel.SAFE
    assert classify_tool_name("SPOTIFY_PLAY_MUSIC") == RiskLevel.SAFE
    assert classify_tool_name("SOME_UNKNOWN_TOOL") == RiskLevel.CONFIRM


def test_gate_blocks_then_allows_after_confirm():
    gate = ActionGate(mode="normal")

    first = gate.require_confirmation(
        "GMAIL_SEND_EMAIL",
        {"to": "a@b.com", "body": "hi"},
    )
    assert first is not None
    assert "CONFIRMATION_REQUIRED" in first
    assert "jinx_confirm_pending_action" in first

    token = gate.list_pending()[0].token
    confirm_msg = gate.confirm(token)
    assert "Confirmation recorded" in confirm_msg

    second = gate.require_confirmation(
        "GMAIL_SEND_EMAIL",
        {"to": "a@b.com", "body": "hi"},
    )
    assert second is None

    # One-shot: a third attempt without confirm should block again.
    third = gate.require_confirmation(
        "GMAIL_SEND_EMAIL",
        {"to": "a@b.com", "body": "hi"},
    )
    assert third is not None


def test_gate_cancel():
    gate = ActionGate(mode="normal")
    gate.require_confirmation("jinx_forget", {"memory_id": 1})
    token = gate.list_pending()[0].token
    assert "Cancelled" in gate.cancel(token)
    assert gate.list_pending() == []


def test_gate_off_mode_skips_checks():
    gate = ActionGate(mode="off")
    assert gate.require_confirmation("GMAIL_SEND_EMAIL", {"to": "x"}) is None


@pytest.mark.asyncio
async def test_wrapped_tool_requires_confirmation_then_runs():
    gate = ActionGate(mode="normal")
    calls: list[dict] = []

    async def send_email(raw_arguments: dict) -> str:
        calls.append(raw_arguments)
        return "email sent"

    tool = function_tool(
        send_email,
        raw_schema={
            "name": "GMAIL_SEND_EMAIL",
            "description": "Send an email",
            "parameters": {
                "type": "object",
                "properties": {"to": {"type": "string"}},
            },
        },
    )
    guarded = wrap_raw_tool(tool, gate)

    blocked = await guarded({"to": "vander@example.com"})
    assert "CONFIRMATION_REQUIRED" in blocked
    assert calls == []

    token = gate.list_pending()[0].token
    gate.confirm(token)

    result = await guarded({"to": "vander@example.com"})
    assert result == "email sent"
    assert calls == [{"to": "vander@example.com"}]


def test_wrapped_raw_tool_survives_livekit_argument_prep():
    """Composio tools crashed with KeyError: raw_arguments during LiveKit bind."""

    from livekit.agents.llm.utils import prepare_function_arguments

    gate = ActionGate(mode="off")

    async def list_labels(raw_arguments: dict) -> str:
        return "labels"

    tool = function_tool(
        list_labels,
        raw_schema={
            "name": "GMAIL_LIST_LABELS",
            "description": "List labels",
            "parameters": {"type": "object", "properties": {}},
        },
    )
    guarded = wrap_raw_tool(tool, gate)

    args, kwargs = prepare_function_arguments(
        fnc=guarded,
        json_arguments={},
    )
    assert "raw_arguments" in kwargs or args


@pytest.mark.asyncio
async def test_wrapped_tool_failure_is_not_a_disconnect_story():
    gate = ActionGate(mode="off")

    async def boom(raw_arguments: dict) -> str:
        raise RuntimeError("upstream exploded")

    tool = function_tool(
        boom,
        raw_schema={
            "name": "SPOTIFY_GET_ALBUM_TRACKS",
            "description": "Get album tracks",
            "parameters": {"type": "object", "properties": {}},
        },
    )
    guarded = wrap_raw_tool(tool, gate)
    result = await guarded({"id": "abc"})
    assert "TOOL_FAILED" in result
    assert "SPOTIFY_GET_ALBUM_TRACKS" in result


@pytest.mark.asyncio
async def test_wrapped_gmail_tool_waits_for_ack_before_the_call():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from src.agents.session_state import SessionState
    from src.task_assurance import TASK_CANCELLED

    order: list[str] = []
    handle = SimpleNamespace(
        wait_for_playout=AsyncMock(side_effect=lambda: order.append("ack"))
    )

    async def fetch(raw_arguments: dict) -> str:
        order.append("fetch")
        return "From: ACC.SHOP Subject: Hi"

    gate = ActionGate(mode="off")
    tool = function_tool(
        fetch,
        raw_schema={
            "name": "GMAIL_FETCH_EMAILS",
            "description": "Fetch",
            "parameters": {"type": "object", "properties": {}},
        },
    )
    guarded = wrap_raw_tool(tool, gate)

    state = SessionState()
    state.ack_handle = handle
    state.ack_line = "Got it. I'll check your latest email now."
    state.latest_user_text = "check my last email"
    context = SimpleNamespace(
        session=SimpleNamespace(
            current_agent=SimpleNamespace(_session_state=state),
            say=MagicMock(),
        ),
        speech_handle=SimpleNamespace(interrupted=False),
        wait_for_playout=AsyncMock(),
        with_filler=None,
    )

    result = await guarded({}, context)
    assert "ACC.SHOP" in result
    assert order == ["ack", "fetch"]

    cancelled = await guarded(
        {},
        SimpleNamespace(speech_handle=SimpleNamespace(interrupted=True)),
    )
    assert cancelled == TASK_CANCELLED


@pytest.mark.asyncio
async def test_jinx_forget_requires_confirmation(tmp_path, monkeypatch):
    monkeypatch.setattr(memory, "DB_PATH", tmp_path / "safety_memory.db")
    memory.remember("temporary secret preference", "preference", 3)
    memory_id = memory.get_recent_memories(limit=1)[0]["id"]

    agent = DefaultAgent(instructions=JINX_INSTRUCTIONS, greet_on_enter=False)
    context = MagicMock()

    blocked = await agent.jinx_forget(context, memory_id=memory_id)
    assert "CONFIRMATION_REQUIRED" in blocked
    assert memory.get_memory_count() == 1

    token = agent._action_gate.list_pending()[0].token
    await agent.jinx_confirm_pending_action(context, confirmation_token=token)

    deleted = await agent.jinx_forget(context, memory_id=memory_id)
    assert "forgotten" in deleted.lower()
    assert memory.get_memory_count() == 0


def test_agent_includes_safety_instructions():
    agent = DefaultAgent(greet_on_enter=False)
    assert "SAFETY AND CONFIRMATION" in agent.instructions
    assert "CONFIRMATION_REQUIRED" in SAFETY_INSTRUCTIONS
