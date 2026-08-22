"""Durable storage for reminders.

A reminder is a promise, so it should not evaporate because a call ended or
the process restarted. Records live in SQLite alongside memory, scoped to the
same user.

One honest limitation: the agent only runs during a conversation. A reminder
that comes due while nobody is connected cannot be spoken at that moment, so
it is held and reported at the start of the next conversation instead.
"""

from __future__ import annotations

import logging
import secrets
import sqlite3
from datetime import datetime, timezone

from src.storage.db import database_path, open_sqlite
from src.storage.identity import current_user_id

logger = logging.getLogger("agent-Jinx_3932")

DATABASE_NAME = "jinx_reminders.db"


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


class ReminderStore:
    """SQLite-backed reminder records for the current user."""

    def _connect(self) -> sqlite3.Connection:
        # Resolved per call so a changed data directory is honoured.
        connection = open_sqlite(database_path(DATABASE_NAME))
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS reminders (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                message TEXT NOT NULL,
                due_at TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                fired_at TEXT,
                error TEXT
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_reminders_user_status "
            "ON reminders (user_id, status)"
        )
        connection.commit()
        return connection

    def save(self, record) -> None:
        """Insert or update a reminder record."""

        connection = self._connect()
        try:
            connection.execute(
                """
                INSERT INTO reminders (
                    id, user_id, message, due_at, status,
                    created_at, fired_at, error
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    message = excluded.message,
                    due_at = excluded.due_at,
                    status = excluded.status,
                    fired_at = excluded.fired_at,
                    error = excluded.error
                """,
                (
                    record.id,
                    current_user_id(),
                    record.message,
                    record.due_at,
                    _status_value(record.status),
                    record.created_at,
                    record.fired_at,
                    record.error,
                ),
            )
            connection.commit()
        finally:
            connection.close()

    def save_raw(self, *, message: str, due_at: str, status: str = "scheduled") -> str:
        """Insert a reminder directly. Used for restoring and for tests."""

        connection = self._connect()
        reminder_id = secrets.token_hex(4)
        try:
            connection.execute(
                """
                INSERT INTO reminders (
                    id, user_id, message, due_at, status, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    reminder_id,
                    current_user_id(),
                    message,
                    due_at,
                    status,
                    _utcnow(),
                ),
            )
            connection.commit()
        finally:
            connection.close()
        return reminder_id

    def update_status(
        self,
        reminder_id: str,
        status: str,
        *,
        fired_at: str | None = None,
        error: str | None = None,
    ) -> None:
        connection = self._connect()
        try:
            connection.execute(
                """
                UPDATE reminders
                SET status = ?, fired_at = COALESCE(?, fired_at), error = ?
                WHERE id = ? AND user_id = ?
                """,
                (status, fired_at, error, reminder_id, current_user_id()),
            )
            connection.commit()
        finally:
            connection.close()

    def load_pending(self) -> list:
        """Return still-scheduled reminders for the current user."""

        from src.proactive.reminders import Reminder, ReminderStatus

        connection = self._connect()
        try:
            rows = connection.execute(
                """
                SELECT id, message, due_at, status, created_at, fired_at, error
                FROM reminders
                WHERE user_id = ? AND status = 'scheduled'
                ORDER BY due_at ASC
                """,
                (current_user_id(),),
            ).fetchall()
        finally:
            connection.close()

        return [
            Reminder(
                id=row["id"],
                message=row["message"],
                due_at=row["due_at"],
                status=ReminderStatus.SCHEDULED,
                created_at=row["created_at"],
                fired_at=row["fired_at"],
                error=row["error"],
            )
            for row in rows
        ]


def _status_value(status) -> str:
    return getattr(status, "value", str(status))
