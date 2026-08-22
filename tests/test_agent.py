"""Contract tests for DefaultAgent instructions and memory tools."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

import src.memory as memory
from src.agent import DefaultAgent
from src.capture import turn_from_conversation_item
from src.persona import JINX_INSTRUCTIONS


@pytest.fixture
def isolated_memory(tmp_path, monkeypatch):
    monkeypatch.setattr(memory, "DB_PATH", tmp_path / "agent_memory.db")
    return memory


def test_handoff_items_without_text_content_are_skipped():
    class AgentHandoff:
        type = "agent_handoff"

    assert turn_from_conversation_item(AgentHandoff()) is None
    assert turn_from_conversation_item(None) is None


def test_spoken_chat_items_are_captured():
    item = type("ChatMessage", (), {"role": "assistant", "text_content": "Hey."})()
    assert turn_from_conversation_item(item) == ("assistant", "Hey.")


def test_instructions_are_not_duplicated():
    memory_context = "\n\nIMPORTANT LONG-TERM MEMORIES:\n- Vander likes concise answers"

    agent = DefaultAgent(
        instructions=JINX_INSTRUCTIONS + memory_context,
        greet_on_enter=False,
    )

    assert (
        agent.instructions.count(
            "You are Jinx, the user's advanced personal AI companion."
        )
        == 1
    )
    assert "Vander likes concise answers" in agent.instructions


def test_default_instructions_use_persona_once():
    agent = DefaultAgent(greet_on_enter=False)

    assert agent.instructions.startswith(JINX_INSTRUCTIONS)
    assert "SAFETY AND CONFIRMATION" in agent.instructions
    assert "COMPANION MODE" in agent.instructions
    assert agent.instructions.count("Your name is Jinx.") == 1


@pytest.mark.asyncio
async def test_jinx_important_memories_tool(isolated_memory):
    isolated_memory.remember("Critical preference: keep replies short", "preference", 5)
    isolated_memory.remember("Temporary scratch note", "general", 2)

    agent = DefaultAgent(instructions=JINX_INSTRUCTIONS, greet_on_enter=False)
    context = MagicMock()

    result = await agent.jinx_browse_memories(
        context,
        scope="important",
        minimum_importance=4,
    )

    assert "Critical preference" in result
    assert "Temporary scratch note" not in result


@pytest.mark.asyncio
async def test_jinx_remember_and_recall_tools(isolated_memory):
    agent = DefaultAgent(instructions=JINX_INSTRUCTIONS, greet_on_enter=False)
    context = MagicMock()

    save_result = await agent.jinx_remember(
        context,
        memory="Vander is building Jinx on LiveKit",
        category="project",
        importance=4,
    )
    assert "saved" in save_result.lower()

    recall_result = await agent.jinx_recall(
        context,
        query="LiveKit Jinx",
        category="project",
    )
    assert "building Jinx" in recall_result
    assert "project" in recall_result

    ttl_result = await agent.jinx_remember(
        context,
        memory="Temporary sprint note for this week",
        category="task",
        importance=3,
        ttl_days=7,
    )
    assert "7" in ttl_result

    by_cat = await agent.jinx_browse_memories(
        context,
        scope="category",
        category="task",
    )
    assert "sprint note" in by_cat
