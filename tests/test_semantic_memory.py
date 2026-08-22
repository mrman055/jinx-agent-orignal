"""Phase 11 — semantic memory search and automatic fact capture."""

from __future__ import annotations

import math
from unittest.mock import MagicMock

import pytest

from src import memory
from src.semantic import (
    FakeEmbedder,
    cosine_similarity,
    decode_vector,
    encode_vector,
    set_embedder,
)


@pytest.fixture(autouse=True)
def isolated_memory(tmp_path, monkeypatch):
    monkeypatch.setattr(memory, "DB_PATH", tmp_path / "semantic.db")
    yield


@pytest.fixture
def embedder():
    """A deterministic embedder keyed on meaning, not spelling."""

    fake = FakeEmbedder(
        {
            "coffee": [1.0, 0.0, 0.0],
            "espresso": [0.95, 0.1, 0.0],
            "caffeine": [0.9, 0.2, 0.0],
            "morning drink": [0.85, 0.2, 0.1],
            "kubernetes": [0.0, 1.0, 0.0],
            "container orchestration": [0.05, 0.95, 0.0],
            "sailing": [0.0, 0.0, 1.0],
        }
    )
    set_embedder(fake)
    return fake


# --------------------------------------------------------------------------
# Vector plumbing
# --------------------------------------------------------------------------


def test_vectors_survive_a_database_round_trip():
    original = [0.1, -0.25, 0.75]
    restored = decode_vector(encode_vector(original))

    assert len(restored) == 3
    for a, b in zip(original, restored, strict=True):
        assert math.isclose(a, b, abs_tol=1e-6)


def test_cosine_similarity_bounds():
    assert math.isclose(cosine_similarity([1, 0], [1, 0]), 1.0, abs_tol=1e-6)
    assert math.isclose(cosine_similarity([1, 0], [0, 1]), 0.0, abs_tol=1e-6)
    assert cosine_similarity([1, 0], [-1, 0]) < 0


def test_cosine_similarity_handles_empty_and_mismatched_vectors():
    assert cosine_similarity([], []) == 0.0
    assert cosine_similarity([1, 0], [1, 0, 0]) == 0.0
    assert cosine_similarity([0, 0], [1, 0]) == 0.0


# --------------------------------------------------------------------------
# Semantic recall
# --------------------------------------------------------------------------


def test_finds_a_memory_that_shares_no_words_with_the_query(embedder):
    """The whole point: 'caffeine' should find the espresso memory."""

    memory.remember("espresso", "preference", 4)
    memory.remember("sailing", "experience", 3)

    hits = memory.search_memories("caffeine")

    assert hits, "semantic search returned nothing"
    assert hits[0]["memory"] == "espresso"


def test_unrelated_memories_are_not_returned(embedder):
    memory.remember("sailing", "experience", 3)

    assert memory.search_memories("kubernetes") == []


def test_keyword_matches_still_win_when_they_are_exact(embedder):
    memory.remember("kubernetes", "project", 3)
    memory.remember("container orchestration", "project", 3)

    hits = memory.search_memories("kubernetes")

    assert hits[0]["memory"] == "kubernetes"


def test_results_are_not_duplicated_across_both_strategies(embedder):
    memory.remember("coffee", "preference", 3)

    hits = memory.search_memories("coffee")
    ids = [hit["id"] for hit in hits]

    assert len(ids) == len(set(ids))


def test_short_queries_still_work(embedder):
    """Keyword search ignored words under three characters entirely."""

    memory.remember("espresso", "preference", 4)

    assert memory.search_memories("coffee") != []


# --------------------------------------------------------------------------
# Degradation — memory must never break because embeddings are unavailable
# --------------------------------------------------------------------------


def test_search_falls_back_to_keywords_without_an_embedder():
    set_embedder(None)
    memory.remember("Vander is building Jinx on LiveKit", "project", 4)

    assert memory.search_memories("LiveKit") != []


def test_disabling_the_embedder_stops_it_being_rebuilt(monkeypatch):
    """set_embedder(None) must mean off, not 'resolve one from the env'."""

    from src import semantic

    built = False

    class Tripwire:
        def __init__(self, *args, **kwargs):
            nonlocal built
            built = True

    monkeypatch.setattr(semantic, "GoogleEmbedder", Tripwire)
    set_embedder(None)

    assert semantic.get_embedder() is None
    assert semantic.embed_text("anything") == []
    assert not built, "a provider client was created while disabled"


def test_env_flag_can_disable_semantic_memory(monkeypatch):
    from src import semantic

    monkeypatch.setenv("JINX_SEMANTIC_MEMORY", "false")
    semantic.reset_embedder()

    assert semantic.get_embedder() is None


def test_saving_works_when_the_embedder_raises():
    class BrokenEmbedder:
        def embed(self, texts):
            raise RuntimeError("embedding API is down")

    set_embedder(BrokenEmbedder())

    assert "saved" in memory.remember("keeps working anyway", "fact", 3).lower()
    assert memory.get_memory_count() == 1


def test_search_works_when_the_embedder_raises():
    memory.remember("Vander is building Jinx on LiveKit", "project", 4)

    class BrokenEmbedder:
        def embed(self, texts):
            raise RuntimeError("embedding API is down")

    set_embedder(BrokenEmbedder())

    assert memory.search_memories("LiveKit") != []


def test_memories_saved_before_embeddings_are_backfilled(embedder):
    """Existing memories must become searchable, not stay invisible."""

    set_embedder(None)
    memory.remember("espresso", "preference", 4)

    set_embedder(embedder)
    memory.backfill_embeddings()

    assert memory.search_memories("caffeine") != []


# --------------------------------------------------------------------------
# Scoping still holds
# --------------------------------------------------------------------------


def test_semantic_search_respects_user_scoping(embedder):
    from src.storage.identity import use_user

    with use_user("alice"):
        memory.remember("espresso", "preference", 4)

    with use_user("bob"):
        assert memory.search_memories("caffeine") == []


def test_semantic_search_excludes_expired_memories(embedder):
    memory.remember("espresso", "preference", 4, ttl_days=1)
    stored = memory.get_recent_memories(include_expired=True)[0]

    connection = memory._connect()
    connection.execute(
        "UPDATE memories SET expires_at = ? WHERE id = ?",
        ("2000-01-01T00:00:00+00:00", stored["id"]),
    )
    connection.commit()
    connection.close()

    assert memory.search_memories("caffeine") == []


# --------------------------------------------------------------------------
# Automatic fact capture
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_capture_saves_facts_the_user_never_asked_to_store():
    from src.capture import MemoryCapture

    extracted = [
        {"memory": "Vander's sister is named Ama", "category": "person"},
        {"memory": "Vander is allergic to peanuts", "category": "fact"},
    ]

    capture = MemoryCapture(extract=_fake_extractor(extracted))
    _hold_a_conversation(capture)

    saved = await capture.flush()

    assert saved == 2
    assert memory.search_memories("Ama") != []


@pytest.mark.asyncio
async def test_capture_never_stores_secrets():
    from src.capture import MemoryCapture

    extracted = [
        {"memory": "Vander's api key is sk-live-123456", "category": "fact"},
        {"memory": "Vander's password is hunter2", "category": "fact"},
        {"memory": "Vander lives in Accra", "category": "location"},
    ]

    capture = MemoryCapture(extract=_fake_extractor(extracted))
    _hold_a_conversation(capture)

    saved = await capture.flush()

    assert saved == 1
    stored = " ".join(m["memory"] for m in memory.get_recent_memories())
    assert "hunter2" not in stored
    assert "sk-live-123456" not in stored
    assert "Accra" in stored


@pytest.mark.asyncio
async def test_capture_does_nothing_without_conversation():
    from src.capture import MemoryCapture

    capture = MemoryCapture(extract=_fake_extractor([{"memory": "x", "category": "f"}]))

    assert await capture.flush() == 0


@pytest.mark.asyncio
async def test_capture_survives_an_extractor_failure():
    from src.capture import MemoryCapture

    async def broken(_transcript: str) -> list[dict]:
        raise RuntimeError("LLM unavailable")

    capture = MemoryCapture(extract=broken)
    _hold_a_conversation(capture)

    assert await capture.flush() == 0


@pytest.mark.asyncio
async def test_capture_marks_memories_as_automatic():
    """Auto-captured facts must be distinguishable from ones you dictated."""

    from src.capture import MemoryCapture

    capture = MemoryCapture(
        extract=_fake_extractor([{"memory": "Vander runs at dawn", "category": "fact"}])
    )
    _hold_a_conversation(capture)
    await capture.flush()

    stored = memory.get_recent_memories()[0]

    assert stored["source"] == "auto"
    assert stored["importance"] <= 3, "inferred facts should not outrank stated ones"


@pytest.mark.asyncio
async def test_noting_a_turn_only_buffers_it():
    """Nothing expensive may happen while the user waits for a reply."""

    from src.capture import MemoryCapture

    capture = MemoryCapture(extract=_fake_extractor([{"memory": "x", "category": "f"}]))
    _hold_a_conversation(capture)

    assert capture.pending_turns > 0
    assert memory.get_memory_count() == 0, "extraction ran during the turn"


@pytest.mark.asyncio
async def test_buffer_is_capped_for_long_conversations():
    from src.capture import MAX_BUFFERED_TURNS, MemoryCapture

    capture = MemoryCapture(extract=_fake_extractor([]))
    for _ in range(MAX_BUFFERED_TURNS + 25):
        capture.note_turn("user", "a line of conversation")

    assert capture.pending_turns == MAX_BUFFERED_TURNS


def test_capture_buffer_survives_a_killed_session():
    from src.capture import MemoryCapture, buffer_path

    first = MemoryCapture()
    first.note_turn("user", "Vander likes fast replies from Jinx")
    first.note_turn("assistant", "Got it.")
    assert buffer_path().exists()

    orphan = MemoryCapture(persist=False)
    assert orphan.recover_turns() == 2
    assert not buffer_path().exists()

    live = MemoryCapture()
    live.note_turn("user", "new session")
    assert live.pending_turns == 1
    assert orphan.pending_turns == 2


def _fake_extractor(results: list[dict]):
    async def extract(_transcript: str) -> list[dict]:
        return results

    return extract


def _hold_a_conversation(capture) -> None:
    """Enough back-and-forth to clear the minimum for extraction."""

    from src.capture import MIN_TURNS_FOR_CAPTURE

    for index in range(MIN_TURNS_FOR_CAPTURE):
        role = "user" if index % 2 == 0 else "assistant"
        capture.note_turn(role, f"a substantial line of conversation {index}")


@pytest.mark.asyncio
async def test_agent_flushes_capture_on_shutdown():
    from src.capture import MemoryCapture

    capture = MemoryCapture(
        extract=_fake_extractor(
            [{"memory": "Vander prefers dark mode", "category": "preference"}]
        )
    )
    _hold_a_conversation(capture)

    session = MagicMock()
    capture.bind_session(session)

    assert await capture.flush() == 1
    assert capture.pending_turns == 0
