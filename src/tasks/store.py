"""Durable storage for background tasks.

LiveKit runs each conversation in its own process and kills that process
shortly after hangup, so in-flight asyncio work cannot actually keep running.
What *can* survive is the record: the query, the status, and any result that
finished before the process died. The next conversation resumes or reports it.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from typing import Any

from src.storage.db import database_path, open_sqlite
from src.storage.identity import current_user_id

logger = logging.getLogger("agent-Jinx_3932")

DATABASE_NAME = "jinx_tasks.db"


class TaskStore:
    """SQLite/Postgres-backed background task records for the current user."""

    def _connect(self) -> sqlite3.Connection:
        connection = open_sqlite(database_path(DATABASE_NAME))
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                title TEXT NOT NULL,
                kind TEXT NOT NULL,
                status TEXT NOT NULL,
                payload TEXT,
                result TEXT,
                error TEXT,
                progress TEXT,
                announced INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_tasks_user_status "
            "ON tasks (user_id, status)"
        )
        connection.commit()
        return connection

    def save(self, record) -> None:
        connection = self._connect()
        try:
            connection.execute(
                """
                INSERT INTO tasks (
                    id, user_id, title, kind, status, payload, result, error,
                    progress, announced, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    title = excluded.title,
                    kind = excluded.kind,
                    status = excluded.status,
                    payload = excluded.payload,
                    result = excluded.result,
                    error = excluded.error,
                    progress = excluded.progress,
                    announced = excluded.announced,
                    updated_at = excluded.updated_at
                """,
                (
                    record.id,
                    current_user_id(),
                    record.title,
                    record.kind,
                    _status_value(record.status),
                    json.dumps(record.payload or {}),
                    record.result,
                    record.error,
                    record.progress,
                    1 if getattr(record, "announced", False) else 0,
                    record.created_at,
                    record.updated_at,
                ),
            )
            connection.commit()
        finally:
            connection.close()

    def get(self, task_id: str):
        connection = self._connect()
        try:
            row = connection.execute(
                """
                SELECT * FROM tasks
                WHERE id = ? AND user_id = ?
                """,
                (task_id, current_user_id()),
            ).fetchone()
        finally:
            connection.close()
        return _row_to_task(row) if row is not None else None

    def list_recent(self, limit: int = 50) -> list:
        limit = max(1, min(int(limit), 200))
        connection = self._connect()
        try:
            rows = connection.execute(
                """
                SELECT * FROM tasks
                WHERE user_id = ?
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (current_user_id(), limit),
            ).fetchall()
        finally:
            connection.close()
        return [_row_to_task(row) for row in rows]

    def list_unfinished(self) -> list:
        return self._list_by_status(("queued", "running", "interrupted"))

    def list_unannounced(self) -> list:
        connection = self._connect()
        try:
            rows = connection.execute(
                """
                SELECT * FROM tasks
                WHERE user_id = ? AND status = 'completed' AND announced = 0
                ORDER BY created_at ASC
                """,
                (current_user_id(),),
            ).fetchall()
        finally:
            connection.close()
        return [_row_to_task(row) for row in rows]

    def mark_announced(self, task_id: str) -> None:
        connection = self._connect()
        try:
            connection.execute(
                """
                UPDATE tasks
                SET announced = 1
                WHERE id = ? AND user_id = ?
                """,
                (task_id, current_user_id()),
            )
            connection.commit()
        finally:
            connection.close()

    def _list_by_status(self, statuses: tuple[str, ...]) -> list:
        placeholders = ", ".join("?" for _ in statuses)
        connection = self._connect()
        try:
            rows = connection.execute(
                f"""
                SELECT * FROM tasks
                WHERE user_id = ? AND status IN ({placeholders})
                ORDER BY created_at ASC
                """,
                (current_user_id(), *statuses),
            ).fetchall()
        finally:
            connection.close()
        return [_row_to_task(row) for row in rows]


def _status_value(status) -> str:
    return getattr(status, "value", str(status))


def _row_to_task(row: Any):
    from src.tasks.manager import BackgroundTask, TaskStatus

    payload_raw = row["payload"] or "{}"
    try:
        payload = json.loads(payload_raw)
    except (TypeError, json.JSONDecodeError):
        payload = {}
    if not isinstance(payload, dict):
        payload = {}

    announced = row["announced"]
    return BackgroundTask(
        id=row["id"],
        title=row["title"],
        kind=row["kind"],
        status=TaskStatus(row["status"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        result=row["result"],
        error=row["error"],
        progress=row["progress"] or "",
        payload=payload,
        announced=bool(announced),
    )
