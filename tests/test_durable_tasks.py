"""Background research must survive hanging up by persisting and resuming."""

from __future__ import annotations

import asyncio

import pytest

from src.storage.identity import use_user
from src.tasks import TaskManager, TaskStatus
from src.tasks.store import TaskStore


@pytest.fixture
def store():
    return TaskStore()


@pytest.mark.asyncio
async def test_a_started_task_is_written_to_disk(store):
    manager = TaskManager(store=store)

    async def work() -> str:
        return "done"

    record = manager.start(
        title="LiveKit research",
        kind="research",
        work=work,
        payload={"query": "LiveKit agents"},
    )
    await asyncio.sleep(0.05)

    saved = store.get(record.id)
    assert saved is not None
    assert saved.title == "LiveKit research"
    assert saved.payload == {"query": "LiveKit agents"}
    assert saved.status is TaskStatus.COMPLETED
    assert saved.result == "done"


@pytest.mark.asyncio
async def test_interrupted_research_is_resumed_on_the_next_session(store):
    first = TaskManager(store=store)

    async def never_finishes() -> str:
        await asyncio.sleep(60)
        return "should not finish in this session"

    record = first.start(
        title="LiveKit research",
        kind="research",
        work=never_finishes,
        payload={"query": "LiveKit agents"},
    )
    await asyncio.sleep(0.02)
    await first.shutdown()
    assert store.get(record.id).status is TaskStatus.INTERRUPTED

    resumed_results: list[str] = []

    async def resume(kind: str, payload: dict) -> str:
        assert kind == "research"
        assert payload["query"] == "LiveKit agents"
        resumed_results.append("resumed findings")
        return "resumed findings"

    second = TaskManager(store=TaskStore(), resume=resume)
    waiting = await second.restore()
    assert any(item.id == record.id for item in waiting)

    for _ in range(50):
        current = second.get(record.id)
        if current is not None and current.status is TaskStatus.COMPLETED:
            break
        await asyncio.sleep(0.02)
    else:
        raise AssertionError("interrupted research was not resumed")

    assert second.get(record.id).result == "resumed findings"
    assert resumed_results == ["resumed findings"]


@pytest.mark.asyncio
async def test_completed_unheard_results_are_reported_next_session(store):
    first = TaskManager(store=store)

    async def work() -> str:
        return "here are the findings"

    record = first.start(
        title="LiveKit research",
        kind="research",
        work=work,
        payload={"query": "LiveKit"},
    )
    await asyncio.sleep(0.05)
    await first.shutdown()

    second = TaskManager(store=TaskStore())
    waiting = await second.restore()
    ready = [item for item in waiting if item.status is TaskStatus.COMPLETED]
    assert [item.id for item in ready] == [record.id]
    assert ready[0].result == "here are the findings"

    await second.mark_announced(record.id)
    later = TaskManager(store=TaskStore())
    again = await later.restore()
    assert again == []


@pytest.mark.asyncio
async def test_tasks_are_scoped_to_the_user(store):
    manager = TaskManager(store=store)

    async def work() -> str:
        return "ok"

    with use_user("alice"):
        manager.start(
            title="alice job",
            kind="research",
            work=work,
            payload={"query": "a"},
        )

    with use_user("bob"):
        assert TaskStore().list_unfinished() == []
        assert TaskStore().list_unannounced() == []

    with use_user("alice"):
        assert (
            len(TaskStore().list_unfinished()) + len(TaskStore().list_unannounced())
            >= 1
        )


@pytest.mark.asyncio
async def test_restore_survives_a_broken_store():
    class BrokenStore:
        def list_unfinished(self):
            raise RuntimeError("database is corrupt")

        def list_unannounced(self):
            raise RuntimeError("database is corrupt")

    manager = TaskManager(store=BrokenStore())
    assert await manager.restore() == []
