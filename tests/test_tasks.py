"""Phase 4 background task manager tests."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.agents import CompanionAgent
from src.tasks import TaskManager, TaskStatus


@pytest.mark.asyncio
async def test_task_manager_completes_and_lists():
    completed: list[str] = []

    async def on_complete(record):
        completed.append(record.id)

    manager = TaskManager(on_complete=on_complete)

    async def work() -> str:
        await asyncio.sleep(0.05)
        return "research done"

    record = manager.start(title="Test research", kind="research", work=work)
    assert record.status in {TaskStatus.QUEUED, TaskStatus.RUNNING}

    for _ in range(50):
        current = manager.get(record.id)
        assert current is not None
        if current.status == TaskStatus.COMPLETED:
            break
        await asyncio.sleep(0.02)
    else:
        raise AssertionError("task did not complete")

    finished = manager.get(record.id)
    assert finished is not None
    assert finished.result == "research done"
    assert record.id in completed
    assert any(item.id == record.id for item in manager.list_tasks())


@pytest.mark.asyncio
async def test_task_manager_cancel():
    manager = TaskManager()

    async def work() -> str:
        await asyncio.sleep(10)
        return "should not finish"

    record = manager.start(title="Slow job", kind="research", work=work)
    message = await manager.cancel(record.id)
    assert "Cancelled" in message

    current = manager.get(record.id)
    assert current is not None
    assert current.status == TaskStatus.CANCELLED


@pytest.mark.asyncio
async def test_task_manager_failure():
    manager = TaskManager()

    async def work() -> str:
        raise RuntimeError("boom")

    record = manager.start(title="Broken", kind="research", work=work)

    for _ in range(50):
        current = manager.get(record.id)
        assert current is not None
        if current.status == TaskStatus.FAILED:
            break
        await asyncio.sleep(0.02)
    else:
        raise AssertionError("task did not fail")

    failed = manager.get(record.id)
    assert failed is not None
    assert "boom" in (failed.error or "")


@pytest.mark.asyncio
async def test_companion_background_research_tool(monkeypatch):
    manager = TaskManager()
    agent = CompanionAgent(task_manager=manager, greet_on_enter=False)

    async def fake_search(query: str) -> str:
        return f"results for {query}"

    monkeypatch.setattr("src.tasks.tools.search_web", fake_search)

    context = MagicMock()
    context.update = AsyncMock()

    result = await agent.jinx_start_background_research(
        context,
        query="LiveKit agents",
        title="LiveKit research",
    )
    assert "Background research started" in result
    assert "task_id=" in result
    context.update.assert_awaited()

    listed = await agent.jinx_list_background_tasks(context)
    assert "LiveKit research" in listed

    task_id = manager.list_tasks()[0].id
    for _ in range(50):
        status = manager.get(task_id)
        assert status is not None
        if status.status == TaskStatus.COMPLETED:
            break
        await asyncio.sleep(0.02)

    detail = await agent.jinx_get_background_task_status(context, task_id=task_id)
    assert "completed" in detail
    assert "results for LiveKit agents" in detail
