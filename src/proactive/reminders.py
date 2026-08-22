"""Proactive reminder / notify bus for Jinx sessions."""

from __future__ import annotations

import asyncio
import logging
import secrets
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from src.proactive.store import ReminderStore

logger = logging.getLogger("agent-Jinx_3932")

NotifyCallback = Callable[["Reminder"], Awaitable[None] | None]

# A reminder older than this is no longer useful to announce on reconnect.
MAX_MISSED_AGE_SECONDS = 24 * 60 * 60


class ReminderStatus(str, Enum):
    SCHEDULED = "scheduled"
    FIRED = "fired"
    MISSED = "missed"
    STALE = "stale"
    CANCELLED = "cancelled"
    FAILED = "failed"


@dataclass
class Reminder:
    id: str
    message: str
    due_at: str
    status: ReminderStatus
    created_at: str
    fired_at: str | None = None
    error: str | None = None


@dataclass
class ReminderManager:
    """
    Reminder scheduler that survives a disconnect.

    In-session fires speak through the bound AgentSession. Reminders that
    come due while nobody is connected are held and reported at the start of
    the next conversation instead.
    """

    on_fire: NotifyCallback | None = None
    max_pending: int = 10
    min_notify_gap_seconds: float = 8.0
    store: Any = field(default_factory=ReminderStore)
    _records: dict[str, Reminder] = field(default_factory=dict)
    _handles: dict[str, asyncio.Task[Any]] = field(default_factory=dict)
    _session: Any | None = field(default=None, repr=False)
    _last_notify_monotonic: float = field(default=0.0, repr=False)

    def bind_session(self, session: Any) -> None:
        self._session = session

    def list_reminders(self) -> list[Reminder]:
        return sorted(
            self._records.values(),
            key=lambda item: item.created_at,
            reverse=True,
        )

    def list_pending(self) -> list[Reminder]:
        return [
            item
            for item in self.list_reminders()
            if item.status == ReminderStatus.SCHEDULED
        ]

    def get(self, reminder_id: str) -> Reminder | None:
        return self._records.get(reminder_id.strip())

    def pending_from_store(self) -> list[Reminder]:
        """Read scheduled reminders from disk without rearranging timers."""

        if self.store is None:
            return []
        try:
            return list(self.store.load_pending())
        except Exception:
            logger.warning(
                "[Jinx Reminders] could not read stored reminders", exc_info=True
            )
            return []

    def schedule(
        self,
        *,
        message: str,
        delay_seconds: float,
    ) -> Reminder:
        message = str(message or "").strip()
        if not message:
            raise ValueError("Reminder message cannot be empty.")

        delay_seconds = float(delay_seconds)
        if delay_seconds < 0:
            raise ValueError("delay_seconds must be >= 0.")

        if len(self.list_pending()) >= self.max_pending:
            raise ValueError(
                f"Reminder limit reached ({self.max_pending} pending). "
                "Cancel one before scheduling another."
            )

        now = _utcnow()
        due = datetime.now(timezone.utc).timestamp() + delay_seconds
        due_iso = datetime.fromtimestamp(due, tz=timezone.utc).isoformat()
        reminder_id = secrets.token_hex(4)
        record = Reminder(
            id=reminder_id,
            message=message,
            due_at=due_iso,
            status=ReminderStatus.SCHEDULED,
            created_at=now,
        )
        self._records[reminder_id] = record
        self._arm(record, delay_seconds)
        self._persist(record)
        logger.info(
            "[Jinx Reminders] scheduled id=%s delay=%ss",
            reminder_id,
            delay_seconds,
        )
        return record

    def _arm(self, record: Reminder, delay_seconds: float) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            # Persistence still happens; the timer starts once a session
            # restores this reminder on a running loop.
            return

        handle = loop.create_task(
            self._wait_and_fire(record.id, delay_seconds),
            name=f"jinx-reminder-{record.id}",
        )
        self._handles[record.id] = handle

    async def cancel(self, reminder_id: str) -> str:
        record = self.get(reminder_id)
        if record is None:
            return f"No reminder found with id '{reminder_id}'."

        if record.status != ReminderStatus.SCHEDULED:
            return (
                f"Reminder {reminder_id} already finished with status "
                f"{record.status.value}."
            )

        handle = self._handles.get(reminder_id)
        if handle is not None and not handle.done():
            handle.cancel()

        record.status = ReminderStatus.CANCELLED
        self._persist(record)
        return f"Cancelled reminder {reminder_id}."

    async def restore(self) -> tuple[list[Reminder], list[Reminder]]:
        """
        Reload stored reminders after a new conversation starts.

        Future reminders are rearmed. Ones that came due while away are
        returned as missed so they can be announced once. Very old ones are
        dropped rather than sprung on the user days later.
        """

        rearmed: list[Reminder] = []
        missed: list[Reminder] = []

        if self.store is None:
            return rearmed, missed

        try:
            pending = list(self.store.load_pending())
        except Exception:
            logger.warning("[Jinx Reminders] restore failed", exc_info=True)
            return rearmed, missed

        now = datetime.now(timezone.utc)
        for record in pending:
            if record.id in self._records:
                continue

            due = _parse_due(record.due_at)
            remaining = (due - now).total_seconds()

            if remaining > 0:
                self._records[record.id] = record
                self._arm(record, remaining)
                rearmed.append(record)
                continue

            age = -remaining
            if age > MAX_MISSED_AGE_SECONDS:
                record.status = ReminderStatus.STALE
                self._persist(record)
                continue

            record.status = ReminderStatus.MISSED
            record.fired_at = _utcnow()
            self._records[record.id] = record
            self._persist(record)
            missed.append(record)

        if rearmed or missed:
            logger.info(
                "[Jinx Reminders] restored rearmed=%s missed=%s",
                len(rearmed),
                len(missed),
            )
        return rearmed, missed

    async def announce_missed(self, missed: list[Reminder]) -> None:
        """Tell the user about reminders that came due while they were away."""

        if not missed:
            return

        session = self._session
        if session is None:
            return

        lines = []
        for record in missed:
            lines.append(f"- {record.message} (due {_age_phrase(record.due_at)})")

        try:
            await session.generate_reply(
                instructions=(
                    "The user just connected. While they were away, these "
                    "reminders came due. Tell them naturally, including how "
                    "long ago each one was due. Do not apologize at length.\n"
                    + "\n".join(lines)
                ),
                allow_interruptions=True,
            )
        except Exception:
            logger.exception("[Jinx Reminders] missed-reminder announcement failed")

    async def _wait_and_fire(self, reminder_id: str, delay_seconds: float) -> None:
        record = self._records[reminder_id]
        try:
            if delay_seconds > 0:
                await asyncio.sleep(delay_seconds)

            # Anti-spam: space spoken notifications apart.
            gap = self.min_notify_gap_seconds
            if gap > 0 and self._last_notify_monotonic > 0:
                elapsed = time.monotonic() - self._last_notify_monotonic
                if elapsed < gap:
                    await asyncio.sleep(gap - elapsed)

            if record.status != ReminderStatus.SCHEDULED:
                return

            record.status = ReminderStatus.FIRED
            record.fired_at = _utcnow()
            self._persist(record)
            self._last_notify_monotonic = time.monotonic()
            await self._emit_fire(record)
        except asyncio.CancelledError:
            if record.status == ReminderStatus.SCHEDULED:
                record.status = ReminderStatus.CANCELLED
                self._persist(record)
            raise
        except Exception as exc:
            logger.exception("[Jinx Reminders] failed id=%s", reminder_id)
            record.status = ReminderStatus.FAILED
            record.error = str(exc)
            self._persist(record)
        finally:
            self._handles.pop(reminder_id, None)

    async def _emit_fire(self, record: Reminder) -> None:
        if self.on_fire is not None:
            try:
                maybe = self.on_fire(record)
                if asyncio.iscoroutine(maybe):
                    await maybe
            except Exception:
                logger.exception("[Jinx Reminders] on_fire callback failed")

        session = self._session
        if session is None:
            return

        try:
            await session.generate_reply(
                instructions=(
                    "A reminder just came due. Tell the user naturally and "
                    "briefly. Reminder message:\n"
                    f"{record.message}"
                ),
                allow_interruptions=True,
            )
        except Exception:
            logger.exception("[Jinx Reminders] spoken notification failed")

    def _persist(self, record: Reminder) -> None:
        if self.store is None:
            return
        try:
            self.store.save(record)
        except Exception:
            logger.warning(
                "[Jinx Reminders] could not persist id=%s",
                record.id,
                exc_info=True,
            )


def resolve_reminder_manager(
    reminder_manager: ReminderManager | None,
) -> ReminderManager:
    return reminder_manager or ReminderManager()


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_due(due_at: str) -> datetime:
    due = datetime.fromisoformat(due_at)
    if due.tzinfo is None:
        due = due.replace(tzinfo=timezone.utc)
    return due


def _age_phrase(due_at: str) -> str:
    due = _parse_due(due_at)
    seconds = max(0, (datetime.now(timezone.utc) - due).total_seconds())
    minutes = int(seconds / 60)
    if minutes < 2:
        return "just now"
    if minutes < 50:
        return f"{minutes} minutes ago"
    hours = round(minutes / 60)
    if hours == 1:
        return "about an hour ago"
    if hours < 36:
        return f"about {hours} hours ago"
    days = round(hours / 24)
    if days == 1:
        return "about a day ago"
    return f"about {days} days ago"
