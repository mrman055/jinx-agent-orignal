"""Inferred memories must be reviewable, and they must not pile up forever."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from src import memory
from src.agents import CompanionAgent
from src.capture import AUTO_IMPORTANCE, MemoryCapture
from src.memory import MAX_AUTO_MEMORIES


@pytest.fixture(autouse=True)
def isolated_memory(tmp_path, monkeypatch):
    monkeypatch.setattr(memory, "DB_PATH", tmp_path / "review.db")


def _fake_extractor(results: list[dict]):
    async def extract(_transcript: str) -> list[dict]:
        return results

    return extract


def _enough_turns(capture: MemoryCapture) -> None:
    from src.capture import MIN_TURNS_FOR_CAPTURE

    for index in range(MIN_TURNS_FOR_CAPTURE):
        capture.note_turn("user", f"substantial conversation line {index}")


@pytest.mark.asyncio
async def test_inferred_memories_expire_unless_kept():
    capture = MemoryCapture(
        extract=_fake_extractor(
            [{"memory": "Vander prefers dark roast", "category": "preference"}]
        )
    )
    _enough_turns(capture)
    await capture.flush()

    stored = memory.get_recent_memories()[0]
    assert stored["source"] == "auto"
    assert stored["expires_at"]
    assert stored["importance"] == AUTO_IMPORTANCE


def test_keeping_an_inferred_memory_makes_it_permanent():
    memory.remember("Vander prefers dark roast", "preference", 3, source="auto")
    stored = memory.get_recent_memories()[0]

    result = memory.keep_memory(stored["id"])

    kept = memory.get_recent_memories()[0]
    assert "kept" in result.lower() or "permanent" in result.lower()
    assert kept["source"] == "user"
    assert kept["expires_at"] is None
    assert kept["importance"] >= 4


def test_discarding_an_inferred_memory_does_not_need_confirmation():
    memory.remember("guessed fact", "fact", 3, source="auto")
    stored = memory.get_recent_memories()[0]

    assert memory.discard_inferred_memory(stored["id"]) is True
    assert memory.get_memory_count() == 0


def test_discard_refuses_to_delete_a_user_memory():
    memory.remember("I told you this", "fact", 4, source="user")
    stored = memory.get_recent_memories()[0]

    assert memory.discard_inferred_memory(stored["id"]) is False
    assert memory.get_memory_count() == 1


def test_keep_refuses_unknown_ids():
    assert "couldn't find" in memory.keep_memory(999).lower()


def test_auto_memories_are_capped():
    for index in range(MAX_AUTO_MEMORIES + 5):
        memory.remember(f"auto fact {index}", "fact", 3, source="auto")

    autos = memory.get_inferred_memories(limit=100)
    assert len(autos) <= MAX_AUTO_MEMORIES


def test_capping_does_not_touch_user_memories():
    memory.remember("dictated fact", "fact", 5, source="user")
    for index in range(MAX_AUTO_MEMORIES + 3):
        memory.remember(f"auto fact {index}", "fact", 3, source="auto")

    assert any(
        item["memory"] == "dictated fact"
        for item in memory.get_recent_memories(limit=50)
    )


def test_inferred_listing_excludes_user_memories():
    memory.remember("dictated", "fact", 5, source="user")
    memory.remember("guessed", "fact", 3, source="auto")

    inferred = memory.get_inferred_memories()
    assert [item["memory"] for item in inferred] == ["guessed"]


@pytest.mark.asyncio
async def test_browse_auto_and_review_tools():
    agent = CompanionAgent(greet_on_enter=False)
    context = MagicMock()

    memory.remember("Vander has a sister named Ama", "person", 3, source="auto")
    memory_id = memory.get_inferred_memories()[0]["id"]

    listed = await agent.jinx_browse_memories(context, scope="inferred")
    assert "Ama" in listed
    assert "inferred" in listed.lower() or "auto" in listed.lower()

    kept = await agent.jinx_review_memory(context, memory_id=memory_id, action="keep")
    assert "kept" in kept.lower() or "permanent" in kept.lower()
    assert memory.get_inferred_memories() == []

    memory.remember("wrong guess", "fact", 3, source="auto")
    other_id = memory.get_inferred_memories()[0]["id"]
    discarded = await agent.jinx_review_memory(
        context, memory_id=other_id, action="discard"
    )
    assert "discard" in discarded.lower() or "forgotten" in discarded.lower()
    assert memory.get_memory_count() == 1


@pytest.mark.asyncio
async def test_review_rejects_unknown_actions():
    agent = CompanionAgent(greet_on_enter=False)
    result = await agent.jinx_review_memory(MagicMock(), memory_id=1, action="eat")
    assert "keep" in result.lower() and "discard" in result.lower()


def test_auto_save_does_not_downgrade_a_user_memory():
    memory.remember("Vander prefers dark roast", "preference", 5, source="user")
    memory.remember("Vander prefers dark roast", "preference", 3, source="auto")

    stored = memory.get_recent_memories()[0]
    assert stored["source"] == "user"
    assert stored["importance"] == 5


def test_session_context_mentions_pending_inferred_count():
    from src.agents.context import build_memory_context

    empty = build_memory_context([], 0)
    assert empty == ""

    noted = build_memory_context([], 3)
    assert "3 inferred facts" in noted
    assert "jinx_review_memory" in noted
    assert "unprompted" in noted
