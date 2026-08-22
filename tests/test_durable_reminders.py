"""Phase 12 — reminders and background work that outlive a disconnect."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from src.proactive import ReminderManager, ReminderStatus
from src.proactive.store import ReminderStore
from src.storage.identity import use_user


def _iso(offset_seconds: float) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=offset_seconds)).isoformat()


@pytest.fixture
def store():
    return ReminderStore()


# --------------------------------------------------------------------------
# The store itself
# --------------------------------------------------------------------------


def test_a_scheduled_reminder_is_written_to_disk(store):
    manager = ReminderManager(store=store, min_notify_gap_seconds=0)
    manager.schedule(message="take the bread out", delay_seconds=3600)

    assert len(store.load_pending()) == 1
    assert store.load_pending()[0].message == "take the bread out"


def test_a_fresh_manager_sees_reminders_from_a_previous_session(store):
    first = ReminderManager(store=store, min_notify_gap_seconds=0)
    first.schedule(message="call the dentist", delay_seconds=3600)

    second = ReminderManager(store=ReminderStore(), min_notify_gap_seconds=0)

    assert [r.message for r in second.pending_from_store()] == ["call the dentist"]


def test_reminders_are_scoped_to_the_user(store):
    with use_user("alice"):
        ReminderManager(store=ReminderStore()).schedule(
            message="alice's thing", delay_seconds=3600
        )

    with use_user("bob"):
        assert ReminderStore().load_pending() == []

    with use_user("alice"):
        assert len(ReminderStore().load_pending()) == 1


def test_cancelling_clears_it_from_disk_too(store):
    manager = ReminderManager(store=store, min_notify_gap_seconds=0)
    record = manager.schedule(message="cancel me", delay_seconds=3600)

    asyncio.run(manager.cancel(record.id))

    assert store.load_pending() == []


@pytest.mark.asyncio
async def test_firing_clears_it_from_disk(store):
    manager = ReminderManager(store=store, min_notify_gap_seconds=0)
    manager.schedule(message="fire now", delay_seconds=0)

    await asyncio.sleep(0.05)

    assert store.load_pending() == []


# --------------------------------------------------------------------------
# Restoring after a disconnect
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_future_reminder_is_rearmed_not_lost(store):
    ReminderManager(store=store, min_notify_gap_seconds=0).schedule(
        message="still to come", delay_seconds=3600
    )

    revived = ReminderManager(store=ReminderStore(), min_notify_gap_seconds=0)
    rearmed, missed = await revived.restore()

    assert [r.message for r in rearmed] == ["still to come"]
    assert missed == []
    assert len(revived.list_pending()) == 1


@pytest.mark.asyncio
async def test_a_reminder_that_came_due_while_away_is_reported_as_missed(store):
    store.save_raw(
        message="this was due while you were gone",
        due_at=_iso(-120),
    )

    revived = ReminderManager(store=ReminderStore(), min_notify_gap_seconds=0)
    rearmed, missed = await revived.restore()

    assert rearmed == []
    assert [r.message for r in missed] == ["this was due while you were gone"]


@pytest.mark.asyncio
async def test_a_missed_reminder_is_not_delivered_twice(store):
    store.save_raw(message="only once", due_at=_iso(-120))

    first = ReminderManager(store=ReminderStore(), min_notify_gap_seconds=0)
    _, missed = await first.restore()
    assert len(missed) == 1

    second = ReminderManager(store=ReminderStore(), min_notify_gap_seconds=0)
    _, missed_again = await second.restore()
    assert missed_again == []


@pytest.mark.asyncio
async def test_very_stale_reminders_are_dropped_rather_than_announced(store):
    store.save_raw(message="from last month", due_at=_iso(-60 * 60 * 24 * 30))
    store.save_raw(message="from an hour ago", due_at=_iso(-3600))

    revived = ReminderManager(store=ReminderStore(), min_notify_gap_seconds=0)
    _, missed = await revived.restore()

    assert [r.message for r in missed] == ["from an hour ago"]


@pytest.mark.asyncio
async def test_restore_is_harmless_when_nothing_is_stored(store):
    manager = ReminderManager(store=ReminderStore(), min_notify_gap_seconds=0)

    assert await manager.restore() == ([], [])


@pytest.mark.asyncio
async def test_a_rearmed_reminder_still_fires(store):
    store.save_raw(message="fires soon", due_at=_iso(0.15))

    revived = ReminderManager(store=ReminderStore(), min_notify_gap_seconds=0)
    fired: list[str] = []
    revived.on_fire = lambda record: fired.append(record.message)

    await revived.restore()
    await asyncio.sleep(0.4)

    assert fired == ["fires soon"]


# --------------------------------------------------------------------------
# Announcing what was missed
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_missed_reminders_are_announced_once_with_their_age():
    from unittest.mock import AsyncMock, MagicMock

    manager = ReminderManager(store=ReminderStore(), min_notify_gap_seconds=0)
    manager.store.save_raw(message="take the bread out", due_at=_iso(-3600))

    session = MagicMock()
    session.generate_reply = AsyncMock()
    manager.bind_session(session)

    _, missed = await manager.restore()
    await manager.announce_missed(missed)

    session.generate_reply.assert_awaited_once()
    said = session.generate_reply.await_args.kwargs["instructions"]
    assert "take the bread out" in said
    assert "hour" in said.lower(), "the user should hear how late it is"


@pytest.mark.asyncio
async def test_nothing_is_announced_when_nothing_was_missed():
    from unittest.mock import AsyncMock, MagicMock

    manager = ReminderManager(store=ReminderStore(), min_notify_gap_seconds=0)
    session = MagicMock()
    session.generate_reply = AsyncMock()
    manager.bind_session(session)

    await manager.announce_missed([])

    session.generate_reply.assert_not_awaited()


# --------------------------------------------------------------------------
# Storage must never break the conversation
# --------------------------------------------------------------------------


def test_scheduling_still_works_when_the_store_fails():
    class BrokenStore:
        def save(self, *args, **kwargs):
            raise RuntimeError("disk is full")

        def update_status(self, *args, **kwargs):
            raise RuntimeError("disk is full")

    manager = ReminderManager(store=BrokenStore(), min_notify_gap_seconds=0)
    record = manager.schedule(message="still scheduled", delay_seconds=3600)

    assert record.status is ReminderStatus.SCHEDULED
    assert len(manager.list_pending()) == 1


@pytest.mark.asyncio
async def test_restore_survives_a_broken_store():
    class BrokenStore:
        def load_pending(self):
            raise RuntimeError("database is corrupt")

    manager = ReminderManager(store=BrokenStore(), min_notify_gap_seconds=0)

    assert await manager.restore() == ([], [])


def test_manager_works_with_no_store_at_all():
    manager = ReminderManager(store=None, min_notify_gap_seconds=0)
    record = manager.schedule(message="in memory only", delay_seconds=3600)

    assert record.status is ReminderStatus.SCHEDULED


# --------------------------------------------------------------------------
# Background tasks interrupted by a disconnect
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_unfinished_tasks_are_marked_interrupted_at_shutdown():
    from src.tasks import TaskManager, TaskStatus

    manager = TaskManager()

    async def never_finishes() -> str:
        await asyncio.sleep(60)
        return "done"

    record = manager.start(title="long research", kind="research", work=never_finishes)
    await asyncio.sleep(0.05)

    await manager.shutdown()

    assert manager.get(record.id).status is TaskStatus.INTERRUPTED


@pytest.mark.asyncio
async def test_shutdown_leaves_finished_tasks_alone():
    from src.tasks import TaskManager, TaskStatus

    manager = TaskManager()

    async def quick() -> str:
        return "all done"

    record = manager.start(title="quick one", kind="research", work=quick)
    await asyncio.sleep(0.05)

    await manager.shutdown()

    assert manager.get(record.id).status is TaskStatus.COMPLETED
    assert manager.get(record.id).result == "all done"


@pytest.mark.asyncio
async def test_shutdown_is_safe_with_no_tasks():
    from src.tasks import TaskManager

    await TaskManager().shutdown()
