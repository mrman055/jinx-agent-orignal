"""Tools for starting and managing background Jinx tasks."""

from __future__ import annotations

import logging

from livekit.agents import RunContext, function_tool
from livekit.agents.llm import ToolFlag

from src.tasks.manager import TaskManager
from src.tools.web_ops import search_web

logger = logging.getLogger("agent-Jinx_3932")


class TaskToolsMixin:
    """Requires ``self._task_manager`` (set by agent constructors)."""

    @function_tool(flags=ToolFlag.CANCELLABLE)
    async def jinx_start_background_research(
        self,
        context: RunContext,
        query: str,
        title: str = "",
    ) -> str:
        """
        Start live web research in the background so conversation can continue.

        Use when the user asks you to research something while still talking,
        or when the work may take more than a few seconds. Acknowledge first,
        then let the background job finish and notify the user.
        """

        manager: TaskManager | None = getattr(self, "_task_manager", None)
        if manager is None:
            return "Background task manager is unavailable."

        try:
            manager.bind_session(self.session)
        except RuntimeError:
            # Unit tests / pre-session calls can still queue work.
            logger.debug("No active session; skip bind for background research")

        job_title = title.strip() or f"Research: {query.strip()[:60]}"

        await context.update(
            f"I'll research '{query}' in the background and let you know when "
            "it's ready. We can keep talking in the meantime."
        )

        async def work() -> str:
            return await search_web(query)

        record = manager.start(
            title=job_title,
            kind="research",
            work=work,
            payload={"query": query.strip()},
        )

        logger.info(
            "[Jinx Tasks] background research queued id=%s query=%s",
            record.id,
            query,
        )
        return (
            f"Background research started. task_id={record.id}. "
            "Continue helping the user without waiting for it."
        )

    @function_tool
    async def jinx_list_background_tasks(
        self,
        context: RunContext,
    ) -> str:
        """List background tasks and their current status."""

        manager: TaskManager | None = getattr(self, "_task_manager", None)
        if manager is None:
            return "Background task manager is unavailable."

        tasks = manager.list_tasks()
        if not tasks:
            return "There are no background tasks yet."

        lines = [
            (f"{item.id}: [{item.status.value}] {item.title} ({item.progress})")
            for item in tasks[:20]
        ]
        return "Background tasks:\n" + "\n".join(lines)

    @function_tool
    async def jinx_get_background_task_status(
        self,
        context: RunContext,
        task_id: str,
    ) -> str:
        """Get status/result for one background task by id."""

        manager: TaskManager | None = getattr(self, "_task_manager", None)
        if manager is None:
            return "Background task manager is unavailable."

        record = manager.get(task_id)
        if record is None:
            return f"No background task found with id '{task_id}'."

        parts = [
            f"task_id={record.id}",
            f"title={record.title}",
            f"status={record.status.value}",
            f"progress={record.progress}",
        ]
        if record.result:
            parts.append(f"result={record.result[:1500]}")
        if record.error:
            parts.append(f"error={record.error}")
        return "\n".join(parts)

    @function_tool
    async def jinx_cancel_background_task(
        self,
        context: RunContext,
        task_id: str,
    ) -> str:
        """Cancel a running or queued background task."""

        manager: TaskManager | None = getattr(self, "_task_manager", None)
        if manager is None:
            return "Background task manager is unavailable."

        return await manager.cancel(task_id)
