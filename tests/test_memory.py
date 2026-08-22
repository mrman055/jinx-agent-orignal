"""Deterministic tests for Jinx long-term memory (v2)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import src.memory as memory


def test_remember_search_and_forget(tmp_path, monkeypatch):
    monkeypatch.setattr(memory, "DB_PATH", tmp_path / "test_memory.db")

    assert memory.remember("Vander prefers calm replies", "preference", 4) == (
        "Memory saved."
    )
    assert memory.get_memory_count() == 1

    hits = memory.search_memories("calm preference")
    assert len(hits) == 1
    assert "calm replies" in hits[0]["memory"]
    assert hits[0]["importance"] == 4
    assert hits[0]["memory_type"] == "preference"

    memory_id = hits[0]["id"]
    assert memory.forget_memory(memory_id) is True
    assert memory.get_memory_count() == 0


def test_duplicate_memory_updates_instead_of_inserting(tmp_path, monkeypatch):
    monkeypatch.setattr(memory, "DB_PATH", tmp_path / "test_memory.db")

    memory.remember("Ship Jinx to LiveKit Cloud", "project", 3)
    result = memory.remember("Ship Jinx to LiveKit Cloud", "project", 5)

    assert "updated" in result.lower()
    assert memory.get_memory_count() == 1

    important = memory.get_important_memories(minimum_importance=4)
    assert len(important) == 1
    assert important[0]["importance"] == 5


def test_important_memories_respect_minimum(tmp_path, monkeypatch):
    monkeypatch.setattr(memory, "DB_PATH", tmp_path / "test_memory.db")

    memory.remember("Low priority note about lunch", "general", 2)
    memory.remember("Core goal: personal AI companion", "project", 5)
    memory.remember("Nice-to-have UI polish", "project", 3)

    important = memory.get_important_memories(minimum_importance=4, limit=10)

    assert len(important) == 1
    assert "personal AI companion" in important[0]["memory"]


def test_recent_memories_order(tmp_path, monkeypatch):
    monkeypatch.setattr(memory, "DB_PATH", tmp_path / "test_memory.db")

    memory.remember("First memory about architecture", "project", 3)
    memory.remember("Second memory about testing", "project", 3)

    recent = memory.get_recent_memories(limit=10)
    assert len(recent) == 2
    assert "testing" in recent[0]["memory"]


def test_category_aliases_and_filter(tmp_path, monkeypatch):
    monkeypatch.setattr(memory, "DB_PATH", tmp_path / "test_memory.db")

    memory.remember("Likes concise answers", "prefs", 4)
    memory.remember("Building Jinx", "projects", 4)

    prefs = memory.get_memories_by_category("preference")
    assert len(prefs) == 1
    assert prefs[0]["category"] == "preference"

    hits = memory.search_memories("concise", category="preference")
    assert len(hits) == 1
    assert "concise" in hits[0]["memory"]


def test_ttl_hides_and_purges_expired(tmp_path, monkeypatch):
    monkeypatch.setattr(memory, "DB_PATH", tmp_path / "test_memory.db")

    memory.remember("Temp meeting note", "task", 3, ttl_days=1)
    stored = memory.get_recent_memories(limit=1)[0]
    assert stored["expires_at"]

    # Force expiry in the past.
    past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    connection = memory._connect()
    connection.execute(
        "UPDATE memories SET expires_at = ? WHERE id = ?",
        (past, stored["id"]),
    )
    connection.commit()
    connection.close()

    assert memory.search_memories("meeting") == []
    assert memory.get_memory_count() == 0
    assert memory.get_memory_count(include_expired=True) == 1

    deleted = memory.purge_expired_memories()
    assert deleted == 1
    assert memory.get_memory_count(include_expired=True) == 0


def test_standing_fast_replies_preference_is_saved_once(tmp_path, monkeypatch):
    monkeypatch.setattr(memory, "DB_PATH", tmp_path / "test_memory.db")
    from src.standing import FAST_REPLIES_MEMORY, ensure_standing_memories

    first = ensure_standing_memories()
    second = ensure_standing_memories()
    assert first >= 1
    assert second == 0

    important = memory.get_important_memories(minimum_importance=4)
    texts = [item["memory"] for item in important]
    assert FAST_REPLIES_MEMORY in texts
    assert memory.get_memory_count() == 1


def test_standing_replaces_the_old_faq_speed_preference(tmp_path, monkeypatch):
    monkeypatch.setattr(memory, "DB_PATH", tmp_path / "test_memory.db")
    from src.standing import (
        FAST_REPLIES_MEMORY,
        STALE_STANDING_MEMORIES,
        ensure_standing_memories,
    )

    stale = STALE_STANDING_MEMORIES[0]
    memory.remember(stale, "preference", 5, source="user", embed=False)
    ensure_standing_memories()
    texts = [
        item["memory"] for item in memory.get_important_memories(minimum_importance=4)
    ]
    assert stale not in texts
    assert FAST_REPLIES_MEMORY in texts


def test_set_memory_expiry(tmp_path, monkeypatch):
    monkeypatch.setattr(memory, "DB_PATH", tmp_path / "test_memory.db")

    memory.remember("Permanent preference", "preference", 4)
    memory_id = memory.get_recent_memories(limit=1)[0]["id"]

    msg = memory.set_memory_expiry(memory_id, 7)
    assert "expire" in msg.lower()
    assert memory.get_recent_memories(limit=1)[0]["expires_at"]

    cleared = memory.set_memory_expiry(memory_id, None)
    assert "no longer expires" in cleared.lower()
    assert memory.get_recent_memories(limit=1)[0]["expires_at"] is None
