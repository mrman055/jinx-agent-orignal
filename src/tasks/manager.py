"""Background task manager for long-running Jinx work."""

from __future__ import annotations

import asyncio
import logging
import secrets
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from src.tasks.store import TaskStore

logger = logging.getLogger("agent-Jinx_3932")

NotifyCallback = Callable[["BackgroundTask"], Awaitable[None] | None]
ResumeCallback = Callable[[str, dict[str, Any]], Awaitable[str]]


class TaskStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    INTERRUPTED = "interrupted"


@dataclass
class BackgroundTask:
    id: str
    title: str
    kind: str
    status: TaskStatus
    created_at: str
    updated_at: str
    result: str | None = None
    error: str | None = None
    progress: str = ""
    payload: dict[str, Any] = field(default_factory=dict)
    announced: bool = False


@dataclass
class TaskManager:
    """
    Background job tracker that outlives a single conversation.

    Work still runs as asyncio tasks during a call. Because LiveKit jobs are
    separate processes that exit on hangup, unfinished work is persisted and
    resumed at the start of the next conversation rather than silently dying.
    """

    on_complete: NotifyCallback | None = None
    store: Any = field(default_factory=TaskStore)
    resume: ResumeCallback | None = None
    _records: dict[str, BackgroundTask] = field(default_factory=dict)
    _handles: dict[str, asyncio.Task[Any]] = field(default_factory=dict)
    _session: Any | None = field(default=None, repr=False)
    _shutting_down: bool = field(default=False, repr=False)

    def bind_session(self, session: Any) -> None:
        """Attach the live AgentSession used for completion announcements."""

        self._session = session

    def list_tasks(self) -> list[BackgroundTask]:
        return sorted(
            self._records.values(),
            key=lambda item: item.created_at,
            reverse=True,
        )

    def get(self, task_id: str) -> BackgroundTask | None:
        return self._records.get(task_id.strip())

    def start(
        self,
        *,
        title: str,
        kind: str,
        work: Callable[[], Awaitable[str]],
        payload: dict[str, Any] | None = None,
    ) -> BackgroundTask:
        """Queue and immediately schedule background work."""

        now = _utcnow()
        task_id = secrets.token_hex(4)
        record = BackgroundTask(
            id=task_id,
            title=title.strip() or "Background task",
            kind=kind,
            status=TaskStatus.QUEUED,
            created_at=now,
            updated_at=now,
            progress="Queued",
            payload=dict(payload or {}),
        )
        self._records[task_id] = record
        self._persist(record)
        self._arm(task_id, work)
        logger.info("[Jinx Tasks] started id=%s title=%s kind=%s", task_id, title, kind)
        return record

    async def cancel(self, task_id: str) -> str:
        record = self.get(task_id)
        if record is None:
            return f"No background task found with id '{task_id}'."

        if record.status in {
            TaskStatus.COMPLETED,
            TaskStatus.FAILED,
            TaskStatus.CANCELLED,
        }:
            return f"Task {task_id} already finished with status {record.status.value}."

        handle = self._handles.get(task_id)
        if handle is not None and not handle.done():
            handle.cancel()

        record.status = TaskStatus.CANCELLED
        record.updated_at = _utcnow()
        record.progress = "Cancelled"
        record.announced = True
        self._persist(record)
        return f"Cancelled background task {task_id} ({record.title})."

    async def restore(self) -> list[BackgroundTask]:
        """
        Reload work from a previous conversation.

        Completed results that were never spoken are returned so the new
        session can announce them. Interrupted jobs are re-queued when a
        resume callback and payload are available.
        """

        waiting: list[BackgroundTask] = []
        try:
            unfinished = list(self.store.list_unfinished()) if self.store else []
            unannounced = list(self.store.list_unannounced()) if self.store else []
        except Exception:
            logger.warning("[Jinx Tasks] could not restore stored tasks", exc_info=True)
            return []

        seen: set[str] = set(self._records)
        for record in unfinished + unannounced:
            if record.id in seen:
                continue
            seen.add(record.id)
            self._records[record.id] = record
            waiting.append(record)

            if record.status in {
                TaskStatus.QUEUED,
                TaskStatus.RUNNING,
                TaskStatus.INTERRUPTED,
            }:
                self._resume_record(record)

        if waiting:
            logger.info("[Jinx Tasks] restored %s task(s)", len(waiting))
        return waiting

    async def mark_announced(self, task_id: str) -> None:
        record = self.get(task_id)
        if record is not None:
            record.announced = True
            self._persist(record)
            return
        if self.store is None:
            return
        try:
            self.store.mark_announced(task_id)
        except Exception:
            logger.warning(
                "[Jinx Tasks] could not mark announced id=%s", task_id, exc_info=True
            )

    async def announce_waiting(self, waiting: list[BackgroundTask]) -> None:
        """Tell the user about research that finished or will resume."""

        if not waiting:
            return
        session = self._session
        if session is None:
            return

        completed = [
            item
            for item in waiting
            if item.status is TaskStatus.COMPLETED and item.result
        ]
        resuming = [
            item
            for item in waiting
            if item.status
            in {TaskStatus.QUEUED, TaskStatus.RUNNING, TaskStatus.INTERRUPTED}
        ]

        parts: list[str] = []
        if completed:
            summaries = "\n".join(
                f"- {item.title}: {item.result[:800]}" for item in completed
            )
            parts.append(
                "These background jobs finished while the user was away. "
                "Tell them the results naturally, without reading IDs:\n" + summaries
            )
        if resuming:
            titles = ", ".join(item.title for item in resuming)
            parts.append(
                "These jobs were interrupted when the last call ended and are "
                f"running again now: {titles}. Mention that briefly."
            )
        if not parts:
            return

        try:
            await session.generate_reply(
                instructions="\n\n".join(parts),
                allow_interruptions=True,
            )
            for item in completed:
                await self.mark_announced(item.id)
        except Exception:
            logger.exception("[Jinx Tasks] waiting-task announcement failed")

    async def shutdown(self) -> None:
        """
        Stop in-flight work because the conversation — and this process — ended.

        Finished tasks are left alone. Running ones are marked interrupted
        so the next session can resume them instead of implying the user
        asked to cancel.
        """

        self._shutting_down = True
        now = _utcnow()
        for record in self._records.values():
            if record.status in {TaskStatus.QUEUED, TaskStatus.RUNNING}:
                record.status = TaskStatus.INTERRUPTED
                record.progress = "Interrupted"
                record.updated_at = now
                self._persist(record)

        handles = [handle for handle in self._handles.values() if not handle.done()]
        for handle in handles:
            handle.cancel()
        if handles:
            await asyncio.gather(*handles, return_exceptions=True)

    def _resume_record(self, record: BackgroundTask) -> None:
        if self.resume is None or not record.payload:
            return

        kind = record.kind
        payload = dict(record.payload)

        async def work() -> str:
            return await self.resume(kind, payload)

        self._arm(record.id, work)

    def _arm(self, task_id: str, work: Callable[[], Awaitable[str]]) -> None:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return

        handle = asyncio.create_task(
            self._run(task_id, work),
            name=f"jinx-bg-{task_id}",
        )
        self._handles[task_id] = handle

    async def _run(
        self,
        task_id: str,
        work: Callable[[], Awaitable[str]],
    ) -> None:
        record = self._records[task_id]
        record.status = TaskStatus.RUNNING
        record.updated_at = _utcnow()
        record.progress = "Running"
        self._persist(record)

        try:
            result = await work()
            record.status = TaskStatus.COMPLETED
            record.result = result
            record.progress = "Completed"
            record.updated_at = _utcnow()
            self._persist(record)
            await self._emit_complete(record)
        except asyncio.CancelledError:
            if self._shutting_down:
                record.status = TaskStatus.INTERRUPTED
                record.progress = "Interrupted"
            else:
                record.status = TaskStatus.CANCELLED
                record.progress = "Cancelled"
                record.announced = True
            record.updated_at = _utcnow()
            self._persist(record)
            raise
        except Exception as exc:
            logger.exception("[Jinx Tasks] failed id=%s", task_id)
            record.status = TaskStatus.FAILED
            record.error = str(exc)
            record.progress = "Failed"
            record.updated_at = _utcnow()
            self._persist(record)
            await self._emit_complete(record)
        finally:
            self._handles.pop(task_id, None)

    def _persist(self, record: BackgroundTask) -> None:
        if self.store is None:
            return
        try:
            self.store.save(record)
        except Exception:
            logger.warning(
                "[Jinx Tasks] could not persist id=%s", record.id, exc_info=True
            )

    async def _emit_complete(self, record: BackgroundTask) -> None:
        if self.on_complete is not None:
            try:
                maybe = self.on_complete(record)
                if asyncio.iscoroutine(maybe):
                    await maybe
            except Exception:
                logger.exception("[Jinx Tasks] on_complete callback failed")

        session = self._session
        if session is None:
            return

        try:
            if record.status == TaskStatus.COMPLETED:
                instructions = (
                    "A background task finished successfully. Tell the user "
                    f"naturally that '{record.title}' is done. Summarize this "
                    f"result briefly in spoken language:\n{record.result}"
                )
            elif record.status == TaskStatus.FAILED:
                instructions = (
                    "A background task failed. Tell the user honestly that "
                    f"'{record.title}' failed. Error: {record.error}"
                )
            else:
                return

            await session.generate_reply(
                instructions=instructions,
                allow_interruptions=True,
            )
            if record.status == TaskStatus.COMPLETED:
                record.announced = True
                self._persist(record)
        except Exception:
            logger.exception("[Jinx Tasks] completion announcement failed")


def resolve_task_manager(task_manager: TaskManager | None) -> TaskManager:
    return task_manager or TaskManager()


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()
