"""Opt-in home location preferences for Jinx."""

from __future__ import annotations

import sqlite3
from typing import Any

from src.storage.db import database_path, open_sqlite
from src.storage.identity import DEFAULT_USER_ID, current_user_id

DB_PATH = database_path("jinx_prefs.db")


def _connect() -> sqlite3.Connection:
    connection = open_sqlite(DB_PATH)
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS preferences (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )

    columns = {
        column["name"]
        for column in connection.execute("PRAGMA table_info(preferences)").fetchall()
    }

    if "user_id" not in columns:
        # SQLite cannot widen a PRIMARY KEY in place, so the scoped table is
        # built alongside and the original single-user rows are carried over.
        connection.execute(
            f"""
            CREATE TABLE IF NOT EXISTS preferences_scoped (
                user_id TEXT NOT NULL DEFAULT '{DEFAULT_USER_ID}',
                key TEXT NOT NULL,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (user_id, key)
            )
            """
        )
        connection.execute(
            f"""
            INSERT OR IGNORE INTO preferences_scoped (user_id, key, value, updated_at)
            SELECT '{DEFAULT_USER_ID}', key, value, updated_at FROM preferences
            """
        )
        connection.execute("DROP TABLE preferences")
        connection.execute("ALTER TABLE preferences_scoped RENAME TO preferences")

    connection.commit()
    return connection


def _utcnow_iso() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


def set_home_location(
    *,
    label: str,
    query: str = "",
    notes: str = "",
) -> str:
    """
    Save the user's opt-in home / default place.

    `query` is what weather/nearby tools should search for when no place
    is given (e.g. city name). Defaults to `label` when empty.
    """

    label = str(label or "").strip()
    query = str(query or "").strip() or label
    notes = str(notes or "").strip()

    if not label:
        return "I need a label for your home location (for example 'Home')."

    if not query:
        return "I need a place name to use for weather and nearby lookups."

    payload = {
        "label": label,
        "query": query,
        "notes": notes,
    }

    import json

    connection = _connect()
    try:
        connection.execute(
            """
            INSERT INTO preferences (user_id, key, value, updated_at)
            VALUES (?, 'home_location', ?, ?)
            ON CONFLICT(user_id, key) DO UPDATE SET
                value = excluded.value,
                updated_at = excluded.updated_at
            """,
            (current_user_id(), json.dumps(payload), _utcnow_iso()),
        )
        connection.commit()
    finally:
        connection.close()

    return f"Home location saved as '{label}' ({query})."


def get_home_location() -> dict[str, Any] | None:
    """Return the saved home location dict, or None."""

    import json

    connection = _connect()
    try:
        row = connection.execute(
            "SELECT value FROM preferences WHERE user_id = ? AND key = 'home_location'",
            (current_user_id(),),
        ).fetchone()
        if not row:
            return None
        data = json.loads(row["value"])
        if not isinstance(data, dict):
            return None
        return {
            "label": str(data.get("label", "")),
            "query": str(data.get("query", "")),
            "notes": str(data.get("notes", "")),
        }
    except (json.JSONDecodeError, TypeError, KeyError):
        return None
    finally:
        connection.close()


def clear_home_location() -> bool:
    """Remove the saved home location. Returns True if something was deleted."""

    connection = _connect()
    try:
        cursor = connection.execute(
            "DELETE FROM preferences WHERE user_id = ? AND key = 'home_location'",
            (current_user_id(),),
        )
        connection.commit()
        return cursor.rowcount > 0
    finally:
        connection.close()


def resolve_place(requested: str) -> str:
    """
    Resolve a place string for weather/nearby tools.

    Empty requested place falls back to the opt-in home location query.
    """

    requested = str(requested or "").strip()
    if requested:
        return requested

    home = get_home_location()
    if home and home.get("query"):
        return str(home["query"])
    return ""
