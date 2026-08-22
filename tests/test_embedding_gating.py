"""Embedding work should happen when it earns its keep, not on every call."""

from __future__ import annotations

import asyncio
from unittest.mock import MagicMock

import pytest

from src import memory
from src.semantic import set_embedder


class CountingEmbedder:
    """Records how often the embedding API would actually be hit."""

    def __init__(self, vectors: dict[str, list[float]] | None = None) -> None:
        self._vectors = vectors or {}
        self.calls = 0
        self.embedded: list[str] = []

    def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls += 1
        self.embedded.extend(texts)
        return [self._vectors.get(text.strip().lower(), [1.0, 0.0]) for text in texts]


@pytest.fixture(autouse=True)
def isolated_memory(tmp_path, monkeypatch):
    monkeypatch.setattr(memory, "DB_PATH", tmp_path / "gating.db")


@pytest.fixture
def counting():
    embedder = CountingEmbedder()
    set_embedder(embedder)
    return embedder


# --------------------------------------------------------------------------
# Recall only reaches for embeddings when keywords fall short
# --------------------------------------------------------------------------


def test_no_embedding_call_when_keywords_already_answered(counting):
    for index in range(4):
        memory.remember(f"kubernetes cluster note {index}", "project", 3, embed=False)

    counting.calls = 0
    hits = memory.search_memories("kubernetes")

    assert len(hits) >= 3
    assert counting.calls == 0, "paid for an embedding the keywords did not need"


def test_embedding_is_used_when_keywords_find_nothing(counting):
    memory.remember("espresso every morning", "preference", 4)
    counting.calls = 0

    memory.search_memories("caffeine")

    assert counting.calls == 1, "semantic search should have run"


def test_embedding_is_used_when_keywords_find_too_little(counting):
    memory.remember("kubernetes cluster note", "project", 3)
    counting.calls = 0

    memory.search_memories("kubernetes")

    assert counting.calls == 1, "one weak keyword hit should still widen the search"


def test_gating_threshold_is_configurable(counting, monkeypatch):
    monkeypatch.setenv("JINX_SEMANTIC_MIN_KEYWORD_HITS", "1")

    memory.remember("kubernetes cluster note", "project", 3)
    counting.calls = 0

    memory.search_memories("kubernetes")

    assert counting.calls == 0, "one hit should now be enough to skip semantic search"


# --------------------------------------------------------------------------
# Saving does not wait for an embedding
# --------------------------------------------------------------------------


def test_saving_without_embedding_still_stores_the_memory(counting):
    memory.remember("saved fast", "general", 3, embed=False)

    assert counting.calls == 0
    assert memory.get_memory_count() == 1


def test_backfill_picks_up_memories_saved_without_embeddings(counting):
    memory.remember("saved fast", "general", 3, embed=False)
    counting.calls = 0

    assert memory.backfill_embeddings() == 1
    assert counting.calls == 1, "backfill should batch into a single request"
    assert memory.backfill_embeddings() == 0, "nothing left to embed"


@pytest.mark.asyncio
async def test_remember_tool_does_not_wait_for_the_embedding(counting):
    """The user should not wait on an API call to hear 'saved'."""

    from src.agents import CompanionAgent

    agent = CompanionAgent(greet_on_enter=False)
    counting.calls = 0

    result = await agent.jinx_remember(MagicMock(), memory="remember this quickly")

    assert "saved" in result.lower()
    assert counting.calls == 0, "embedding ran on the reply path"


@pytest.mark.asyncio
async def test_scheduled_backfill_eventually_embeds_the_memory(counting):
    from src.agents import CompanionAgent
    from src.embedding_worker import wait_for_pending

    agent = CompanionAgent(greet_on_enter=False)
    await agent.jinx_remember(MagicMock(), memory="remember this quickly")

    await wait_for_pending()

    assert counting.calls >= 1
    assert memory.backfill_embeddings() == 0, "memory was left without an embedding"


@pytest.mark.asyncio
async def test_a_failing_background_embedding_does_not_surface(counting):
    from src.agents import CompanionAgent
    from src.embedding_worker import wait_for_pending

    class BrokenEmbedder:
        def embed(self, texts):
            raise RuntimeError("embedding API is down")

    set_embedder(BrokenEmbedder())

    agent = CompanionAgent(greet_on_enter=False)
    result = await agent.jinx_remember(MagicMock(), memory="still fine")

    await wait_for_pending()

    assert "saved" in result.lower()
    assert memory.get_memory_count() == 1


# --------------------------------------------------------------------------
# Capture skips calls too short to be worth an LLM round trip
# --------------------------------------------------------------------------


def _fake_extractor(results: list[dict]):
    async def extract(_transcript: str) -> list[dict]:
        return results

    return extract


@pytest.mark.asyncio
async def test_capture_skips_a_very_short_call():
    from src.capture import MemoryCapture

    called = False

    async def extract(_transcript: str) -> list[dict]:
        nonlocal called
        called = True
        return [{"memory": "something", "category": "fact"}]

    capture = MemoryCapture(extract=extract)
    capture.note_turn("user", "hey")
    capture.note_turn("assistant", "hi there")

    assert await capture.flush() == 0
    assert not called, "spent an LLM call on a two-line exchange"


@pytest.mark.asyncio
async def test_capture_runs_for_a_real_conversation():
    from src.capture import MIN_TURNS_FOR_CAPTURE, MemoryCapture

    capture = MemoryCapture(
        extract=_fake_extractor([{"memory": "Vander runs at dawn", "category": "fact"}])
    )
    for index in range(MIN_TURNS_FOR_CAPTURE):
        capture.note_turn("user", f"a substantial thing I said number {index}")

    assert await capture.flush() == 1


@pytest.mark.asyncio
async def test_short_call_buffer_is_still_cleared():
    """A skipped flush must not leave turns to be re-processed later."""

    from src.capture import MemoryCapture

    capture = MemoryCapture(extract=_fake_extractor([]))
    capture.note_turn("user", "hey")

    await capture.flush()

    assert capture.pending_turns == 0


@pytest.mark.asyncio
async def test_pending_embeddings_never_raise_into_the_caller():
    from src.embedding_worker import schedule_backfill, wait_for_pending

    def explode() -> int:
        raise RuntimeError("database is locked")

    schedule_backfill(_run=explode)
    await asyncio.wait_for(wait_for_pending(), timeout=2)
