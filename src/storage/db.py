"""Database connections and off-thread execution.

Voice agents cannot afford a blocked event loop, so every database call goes
through :func:`run_db`, which hands the work to a worker thread.

Local runs keep SQLite files under ``JINX_DATA_DIR`` (the repo ``data/``
folder by default). LiveKit Cloud agent disks are ephemeral and not shared
between replicas, so a Cloud deploy should set ``JINX_DATABASE_URL`` to a
Postgres database instead. Secrets are injected as environment variables:
https://docs.livekit.io/deploy/agents/secrets/
https://docs.livekit.io/deploy/custom/deployments/
"""

from __future__ import annotations

import asyncio
import logging
import os
import sqlite3
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, TypeVar

from src.storage.sql import adapt_sql, database_url, uses_postgres

_T = TypeVar("_T")

logger = logging.getLogger("agent-Jinx_3932")

BASE_DIR = Path(__file__).resolve().parent.parent.parent

# Long enough to ride out a concurrent write from another tool call.
BUSY_TIMEOUT_MS = 5000


def resolve_data_dir() -> Path:
    """Return the directory holding Jinx databases, creating it if needed."""

    configured = os.getenv("JINX_DATA_DIR", "").strip()
    directory = Path(configured).expanduser() if configured else BASE_DIR / "data"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def database_path(filename: str) -> Path:
    return resolve_data_dir() / filename


def running_in_container() -> bool:
    """True when this process is likely a Cloud/K8s agent container."""

    return Path("/.dockerenv").exists() or bool(os.getenv("KUBERNETES_SERVICE_HOST"))


def ephemeral_storage_warning() -> str | None:
    """
    Warn when memory would vanish on the next redeploy.

    Local console/`dev` runs are fine: SQLite files live on the laptop.
    LiveKit Cloud containers have ephemeral disks, so they need Postgres
    (``JINX_DATABASE_URL``) or an explicitly mounted ``JINX_DATA_DIR``.
    """

    if uses_postgres():
        return None
    if os.getenv("JINX_DATA_DIR", "").strip():
        return None
    if not running_in_container():
        return None
    return (
        "This agent is running in a container without durable storage. "
        "LiveKit Cloud disks are ephemeral, so memory and reminders will "
        "reset on every redeploy. Set JINX_DATABASE_URL to a Postgres "
        "database (recommended) or mount JINX_DATA_DIR on durable storage."
    )


def open_sqlite(path: Path | str) -> Any:
    """
    Open a connection.

    The name is historical: locally this is still SQLite. When
    ``JINX_DATABASE_URL`` is set, every caller shares that Postgres database
    and the file path is ignored.
    """

    if uses_postgres():
        return _open_postgres()

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(path, timeout=BUSY_TIMEOUT_MS / 1000)
    connection.row_factory = sqlite3.Row
    # WAL lets reads continue while a write is in flight, which matters when
    # several tool calls touch memory during the same turn.
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
    return connection


def _open_postgres() -> _PostgresConnection:
    try:
        import psycopg
        from psycopg.rows import dict_row
    except ImportError as exc:
        raise RuntimeError(
            "JINX_DATABASE_URL is set but psycopg is not installed. "
            "Run: uv add 'psycopg[binary]'"
        ) from exc

    raw = psycopg.connect(database_url(), row_factory=dict_row)
    return _PostgresConnection(raw)


class _EmptyCursor:
    rowcount = 0

    def fetchone(self) -> None:
        return None

    def fetchall(self) -> list:
        return []


class _PostgresConnection:
    """Duck-types enough of sqlite3.Connection for Jinx stores."""

    def __init__(self, connection: Any) -> None:
        self._connection = connection

    def execute(self, sql: str, params: Sequence[Any] = ()) -> Any:
        statement, values = adapt_sql(sql, params, dialect="postgres")
        if not statement:
            return _EmptyCursor()
        return self._connection.execute(statement, values)

    def executemany(self, sql: str, seq_of_params: Sequence[Sequence[Any]]) -> Any:
        statement, _ = adapt_sql(sql, (), dialect="postgres")
        if not statement:
            return _EmptyCursor()
        return self._connection.executemany(statement, list(seq_of_params))

    def commit(self) -> None:
        self._connection.commit()

    def close(self) -> None:
        self._connection.close()


async def run_db(func: Callable[..., _T], *args: Any, **kwargs: Any) -> _T:
    """
    Run a blocking database call in a worker thread.

    ``asyncio.to_thread`` copies the current context, so the active user set by
    :func:`src.storage.identity.use_user` still applies inside the worker.
    """

    return await asyncio.to_thread(func, *args, **kwargs)
