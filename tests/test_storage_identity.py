"""Phase 8 — durable storage, per-user scoping, and off-thread DB access."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import time
from unittest.mock import MagicMock

import pytest

from src import location, memory
from src.storage import db as storage_db
from src.storage.identity import (
    DEFAULT_USER_ID,
    current_user_id,
    normalize_user_id,
    use_user,
)


@pytest.fixture(autouse=True)
def isolated_databases(tmp_path, monkeypatch):
    monkeypatch.setattr(memory, "DB_PATH", tmp_path / "memory.db")
    monkeypatch.setattr(location, "DB_PATH", tmp_path / "prefs.db")
    yield


# --------------------------------------------------------------------------
# Storage configuration
# --------------------------------------------------------------------------


def test_data_dir_follows_env_override(tmp_path, monkeypatch):
    target = tmp_path / "elsewhere"
    monkeypatch.setenv("JINX_DATA_DIR", str(target))

    resolved = storage_db.resolve_data_dir()

    assert resolved == target
    assert resolved.is_dir()


def test_data_dir_defaults_to_repo_data_folder(monkeypatch):
    monkeypatch.delenv("JINX_DATA_DIR", raising=False)

    assert storage_db.resolve_data_dir().name == "data"


def test_connections_use_wal_and_busy_timeout(tmp_path):
    path = tmp_path / "pragma.db"

    with storage_db.open_sqlite(path) as connection:
        journal = connection.execute("PRAGMA journal_mode").fetchone()[0]
        timeout = connection.execute("PRAGMA busy_timeout").fetchone()[0]

    assert journal.lower() == "wal"
    assert timeout >= 3000


def test_open_sqlite_creates_parent_directories(tmp_path):
    path = tmp_path / "nested" / "deeper" / "jinx.db"

    with storage_db.open_sqlite(path) as connection:
        connection.execute("CREATE TABLE t (id INTEGER)")

    assert path.exists()


# --------------------------------------------------------------------------
# Off-thread execution
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_run_db_executes_off_the_event_loop():
    """A slow DB call must not stop the loop from making progress."""

    ticks = 0

    async def heartbeat() -> None:
        nonlocal ticks
        for _ in range(20):
            await asyncio.sleep(0.005)
            ticks += 1

    def slow_query() -> str:
        time.sleep(0.06)
        return "done"

    beat = asyncio.create_task(heartbeat())
    result = await storage_db.run_db(slow_query)
    await beat

    assert result == "done"
    assert ticks > 1, "event loop was blocked while the query ran"


@pytest.mark.asyncio
async def test_run_db_propagates_arguments_and_errors():
    def add(a: int, b: int = 0) -> int:
        return a + b

    assert await storage_db.run_db(add, 2, b=3) == 5

    def boom() -> None:
        raise sqlite3.OperationalError("locked")

    with pytest.raises(sqlite3.OperationalError):
        await storage_db.run_db(boom)


# --------------------------------------------------------------------------
# Identity
# --------------------------------------------------------------------------


def test_user_defaults_and_normalization():
    assert current_user_id() == DEFAULT_USER_ID
    assert normalize_user_id("  Vander-3932 ") == "vander-3932"
    assert normalize_user_id("") == DEFAULT_USER_ID
    assert normalize_user_id(None) == DEFAULT_USER_ID


def test_use_user_scopes_and_restores():
    with use_user("alice"):
        assert current_user_id() == "alice"
        with use_user("bob"):
            assert current_user_id() == "bob"
        assert current_user_id() == "alice"

    assert current_user_id() == DEFAULT_USER_ID


@pytest.mark.asyncio
async def test_user_scope_is_isolated_across_concurrent_tasks():
    seen: dict[str, str] = {}

    async def record(name: str) -> None:
        with use_user(name):
            await asyncio.sleep(0.01)
            seen[name] = current_user_id()

    await asyncio.gather(record("alice"), record("bob"))

    assert seen == {"alice": "alice", "bob": "bob"}


# --------------------------------------------------------------------------
# Per-user memory scoping
# --------------------------------------------------------------------------


def test_memories_are_isolated_between_users():
    with use_user("alice"):
        memory.remember("alice likes pour-over coffee", "preference", 5)

    with use_user("bob"):
        memory.remember("bob likes espresso", "preference", 5)
        assert memory.get_memory_count() == 1
        assert "espresso" in memory.get_recent_memories()[0]["memory"]
        assert memory.search_memories("pour-over") == []

    with use_user("alice"):
        assert memory.get_memory_count() == 1
        assert memory.search_memories("pour-over") != []


def test_same_text_can_belong_to_two_users():
    """Dedupe must not collapse identical memories across different people."""

    with use_user("alice"):
        memory.remember("birthday is in March", "fact", 4)
    with use_user("bob"):
        memory.remember("birthday is in March", "fact", 4)

    with use_user("alice"):
        assert memory.get_memory_count() == 1
    with use_user("bob"):
        assert memory.get_memory_count() == 1


def test_forget_cannot_reach_another_users_memory():
    with use_user("alice"):
        memory.remember("alice private note", "general", 3)
        alice_id = memory.get_recent_memories()[0]["id"]

    with use_user("bob"):
        assert memory.forget_memory(alice_id) is False

    with use_user("alice"):
        assert memory.get_memory_count() == 1


def _expire_in_the_past(memory_id: int) -> None:
    past = "2000-01-01T00:00:00+00:00"
    connection = memory._connect()
    connection.execute(
        "UPDATE memories SET expires_at = ? WHERE id = ?",
        (past, memory_id),
    )
    connection.commit()
    connection.close()


def test_purge_only_affects_the_current_user():
    with use_user("alice"):
        memory.remember("alice temporary", "general", 3, ttl_days=1)
        _expire_in_the_past(memory.get_recent_memories(include_expired=True)[0]["id"])

    with use_user("bob"):
        memory.remember("bob temporary", "general", 3, ttl_days=1)
        _expire_in_the_past(memory.get_recent_memories(include_expired=True)[0]["id"])
        assert memory.purge_expired_memories() == 1

    with use_user("alice"):
        assert memory.get_memory_count(include_expired=True) == 1


def test_existing_rows_are_backfilled_to_the_default_user(tmp_path, monkeypatch):
    """Upgrading must not orphan memories saved before user scoping existed."""

    legacy = tmp_path / "legacy.db"
    connection = sqlite3.connect(legacy)
    connection.execute(
        """
        CREATE TABLE memories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            memory TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT 'general',
            importance INTEGER NOT NULL DEFAULT 3,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    connection.execute(
        "INSERT INTO memories (memory, category, importance, created_at, updated_at)"
        " VALUES ('legacy fact', 'fact', 5, '2026-01-01', '2026-01-01')"
    )
    connection.commit()
    connection.close()

    monkeypatch.setattr(memory, "DB_PATH", legacy)

    assert memory.get_memory_count() == 1
    assert memory.get_recent_memories()[0]["memory"] == "legacy fact"


# --------------------------------------------------------------------------
# Per-user location preferences
# --------------------------------------------------------------------------


def test_home_location_is_per_user():
    with use_user("alice"):
        location.set_home_location(label="Home", query="Accra")
    with use_user("bob"):
        assert location.get_home_location() is None
        location.set_home_location(label="Home", query="Lagos")

    with use_user("alice"):
        assert location.get_home_location()["query"] == "Accra"
    with use_user("bob"):
        assert location.get_home_location()["query"] == "Lagos"


def test_clearing_one_users_location_leaves_others_alone():
    with use_user("alice"):
        location.set_home_location(label="Home", query="Accra")
    with use_user("bob"):
        location.set_home_location(label="Home", query="Lagos")
        assert location.clear_home_location() is True

    with use_user("alice"):
        assert location.get_home_location()["query"] == "Accra"


# --------------------------------------------------------------------------
# Tools stay non-blocking and user-scoped
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_memory_tools_are_user_scoped():
    from src.agents import CompanionAgent

    agent = CompanionAgent(greet_on_enter=False)
    context = MagicMock()

    with use_user("alice"):
        await agent.jinx_remember(context, memory="alice adores synthwave")

    # "synthwave" echoes back in the not-found reply, so assert on stored text.
    with use_user("bob"):
        recalled = await agent.jinx_recall(context, query="synthwave")

    assert "adores" not in recalled.lower()

    with use_user("alice"):
        recalled = await agent.jinx_recall(context, query="synthwave")

    assert "adores" in recalled.lower()


@pytest.mark.asyncio
async def test_memory_tool_does_not_block_the_event_loop(monkeypatch):
    from src.agents import CompanionAgent

    original = memory.search_memories

    def slow_search(*args, **kwargs):
        time.sleep(0.06)
        return original(*args, **kwargs)

    monkeypatch.setattr(memory, "search_memories", slow_search)

    agent = CompanionAgent(greet_on_enter=False)
    ticks = 0

    async def heartbeat() -> None:
        nonlocal ticks
        for _ in range(20):
            await asyncio.sleep(0.005)
            ticks += 1

    beat = asyncio.create_task(heartbeat())
    await agent.jinx_recall(MagicMock(), query="anything at all")
    await beat

    assert ticks > 1, "jinx_recall blocked the event loop"


# --------------------------------------------------------------------------
# Session identity resolution
# --------------------------------------------------------------------------


def _ctx_with_participant(identity: str) -> MagicMock:
    participant = MagicMock()
    participant.identity = identity

    ctx = MagicMock()

    async def wait_for_participant():
        return participant

    ctx.wait_for_participant = wait_for_participant
    return ctx


@pytest.mark.asyncio
async def test_single_user_is_the_default(monkeypatch):
    """Existing memories must keep working without any new configuration."""

    from src.agent import _resolve_user_id

    monkeypatch.delenv("JINX_MULTI_USER", raising=False)
    monkeypatch.delenv("JINX_USER_ID", raising=False)

    assert await _resolve_user_id(_ctx_with_participant("Vander-3932")) == ""


@pytest.mark.asyncio
async def test_multi_user_mode_scopes_to_the_participant(monkeypatch):
    from src.agent import _resolve_user_id

    monkeypatch.setenv("JINX_MULTI_USER", "true")
    monkeypatch.delenv("JINX_USER_ID", raising=False)

    assert await _resolve_user_id(_ctx_with_participant("Vander-3932")) == "Vander-3932"


@pytest.mark.asyncio
async def test_pinned_user_id_wins(monkeypatch):
    from src.agent import _resolve_user_id

    monkeypatch.setenv("JINX_MULTI_USER", "true")
    monkeypatch.setenv("JINX_USER_ID", "vander")

    assert await _resolve_user_id(_ctx_with_participant("someone-else")) == "vander"


@pytest.mark.asyncio
async def test_identity_resolution_gives_up_rather_than_hanging(monkeypatch):
    """A room with no remote participant must not stall the greeting."""

    import src.agent as agent_module

    monkeypatch.setenv("JINX_MULTI_USER", "true")
    monkeypatch.delenv("JINX_USER_ID", raising=False)
    monkeypatch.setattr(agent_module, "PARTICIPANT_WAIT_SECONDS", 0.05)

    ctx = MagicMock()

    async def never_joins():
        await asyncio.sleep(10)

    ctx.wait_for_participant = never_joins

    started = time.monotonic()
    assert await agent_module._resolve_user_id(ctx) == ""
    assert time.monotonic() - started < 1.0


# --------------------------------------------------------------------------
# Durable audit trail
# --------------------------------------------------------------------------


def test_audit_events_are_emitted_as_structured_json(caplog):
    from src.safety.gate import ActionGate

    gate = ActionGate(mode="normal")
    with caplog.at_level("INFO", logger="jinx.audit"):
        gate.require_confirmation("GMAIL_SEND_EMAIL", {"to": "a@b.com"})

    records = [r for r in caplog.records if r.name == "jinx.audit"]
    assert records, "no audit record emitted"

    payload = json.loads(records[-1].getMessage())
    assert payload["event"] == "confirm_required"
    assert payload["tool"] == "GMAIL_SEND_EMAIL"
    assert payload["user_id"] == DEFAULT_USER_ID
    assert "timestamp" in payload


def test_audit_payload_records_the_active_user():
    from src.safety.gate import ActionGate

    gate = ActionGate(mode="normal")
    with use_user("alice"):
        gate.require_confirmation("GMAIL_SEND_EMAIL", {"to": "a@b.com"})

    assert gate.audit_entries()[-1].user_id == "alice"


def test_audit_arguments_are_not_written_to_logs(caplog):
    """Argument values can contain personal content; keys only in the log."""

    from src.safety.gate import ActionGate

    gate = ActionGate(mode="normal")
    with caplog.at_level("INFO", logger="jinx.audit"):
        gate.require_confirmation(
            "GMAIL_SEND_EMAIL",
            {"body": "my bank password is hunter2"},
        )

    text = "\n".join(r.getMessage() for r in caplog.records if r.name == "jinx.audit")
    assert "hunter2" not in text
    assert "body" in text
