"""
Jinx long-term memory system (v2).

SQLite-backed memory with:
- typed categories
- memory_type classification
- optional TTL / expiry
- search/list filters
- automatic exclusion of expired memories
"""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

from src.semantic import (
    decode_vector,
    embed_text,
    embed_texts,
    encode_vector,
    min_keyword_hits,
    rank_by_similarity,
)
from src.storage.db import database_path, open_sqlite
from src.storage.identity import DEFAULT_USER_ID, current_user_id

DB_PATH = database_path("jinx_memory.db")

# Inferred facts expire unless the user keeps them, so a wrong guess cannot
# live in long-term memory indefinitely.
AUTO_TTL_DAYS = 30
MAX_AUTO_MEMORIES = 40
KEPT_IMPORTANCE = 4

ALLOWED_CATEGORIES = frozenset(
    {
        "general",
        "preference",
        "project",
        "goal",
        "decision",
        "person",
        "location",
        "task",
        "experience",
        "fact",
    }
)

CATEGORY_ALIASES = {
    "pref": "preference",
    "prefs": "preference",
    "preferences": "preference",
    "projects": "project",
    "goals": "goal",
    "decisions": "decision",
    "people": "person",
    "places": "location",
    "tasks": "task",
    "experiences": "experience",
    "facts": "fact",
}

ALLOWED_MEMORY_TYPES = frozenset(
    {
        "fact",
        "preference",
        "project",
        "task",
        "experience",
        "context",
    }
)

CATEGORY_TO_TYPE = {
    "preference": "preference",
    "project": "project",
    "goal": "project",
    "task": "task",
    "experience": "experience",
    "decision": "fact",
    "person": "fact",
    "location": "fact",
    "fact": "fact",
    "general": "context",
}


def _connect() -> sqlite3.Connection:
    connection = open_sqlite(DB_PATH)

    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS memories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            memory TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT 'general',
            importance INTEGER NOT NULL DEFAULT 3,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )

    columns = {
        column["name"]
        for column in connection.execute("PRAGMA table_info(memories)").fetchall()
    }

    if "importance" not in columns:
        connection.execute(
            """
            ALTER TABLE memories
            ADD COLUMN importance INTEGER NOT NULL DEFAULT 3
            """
        )

    if "memory_type" not in columns:
        connection.execute(
            """
            ALTER TABLE memories
            ADD COLUMN memory_type TEXT NOT NULL DEFAULT 'context'
            """
        )

    if "expires_at" not in columns:
        connection.execute(
            """
            ALTER TABLE memories
            ADD COLUMN expires_at TEXT
            """
        )

    if "source" not in columns:
        connection.execute(
            """
            ALTER TABLE memories
            ADD COLUMN source TEXT NOT NULL DEFAULT 'user'
            """
        )

    if "embedding" not in columns:
        connection.execute("ALTER TABLE memories ADD COLUMN embedding BLOB")

    if "user_id" not in columns:
        # Memories saved before user scoping belong to the original single user.
        connection.execute(
            f"""
            ALTER TABLE memories
            ADD COLUMN user_id TEXT NOT NULL DEFAULT '{DEFAULT_USER_ID}'
            """
        )

    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_memories_user ON memories (user_id)"
    )

    connection.commit()
    return connection


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _utcnow_iso() -> str:
    return _utcnow().isoformat()


def _normalize_importance(importance: int) -> int:
    try:
        importance = int(importance)
    except (TypeError, ValueError):
        importance = 3
    return max(1, min(5, importance))


def _normalize_category(category: str) -> str:
    if not category:
        return "general"

    category = str(category).strip().lower()
    category = CATEGORY_ALIASES.get(category, category)
    category = re.sub(r"[^a-z0-9_]+", "_", category).strip("_")

    if not category:
        return "general"

    if category in ALLOWED_CATEGORIES:
        return category

    # Custom categories are allowed but kept compact.
    return category[:40]


def _normalize_memory_type(memory_type: str | None, category: str) -> str:
    if memory_type:
        value = str(memory_type).strip().lower()
        value = re.sub(r"[^a-z0-9_]+", "_", value).strip("_")
        if value in ALLOWED_MEMORY_TYPES:
            return value

    return CATEGORY_TO_TYPE.get(category, "context")


def _compute_expires_at(ttl_days: int | None) -> str | None:
    if ttl_days is None:
        return None

    try:
        days = int(ttl_days)
    except (TypeError, ValueError):
        return None

    if days <= 0:
        return None

    return (_utcnow() + timedelta(days=days)).isoformat()


def _is_expired(expires_at: str | None, *, now: datetime | None = None) -> bool:
    if not expires_at:
        return False

    now = now or _utcnow()
    try:
        expiry = datetime.fromisoformat(expires_at)
    except ValueError:
        return False

    if expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=timezone.utc)

    return expiry <= now


def _active_sql(alias: str = "") -> str:
    prefix = f"{alias}." if alias else ""
    return (
        f"({prefix}expires_at IS NULL OR {prefix}expires_at = '' "
        f"OR {prefix}expires_at > ?)"
    )


def _purge_expired(connection: sqlite3.Connection) -> int:
    cursor = connection.execute(
        """
        DELETE FROM memories
        WHERE user_id = ?
          AND expires_at IS NOT NULL
          AND expires_at != ''
          AND expires_at <= ?
        """,
        (current_user_id(), _utcnow_iso()),
    )
    return int(cursor.rowcount or 0)


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    keys = set(row.keys())
    expires_at = row["expires_at"] if "expires_at" in keys else None
    memory_type = row["memory_type"] if "memory_type" in keys else "context"
    return {
        "id": row["id"],
        "memory": row["memory"],
        "category": row["category"],
        "memory_type": memory_type,
        "importance": row["importance"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "expires_at": expires_at,
        "expired": _is_expired(expires_at),
        "source": row["source"] if "source" in keys else "user",
    }


def remember(
    memory: str,
    category: str = "general",
    importance: int = 3,
    *,
    memory_type: str | None = None,
    ttl_days: int | None = None,
    source: str = "user",
    embed: bool = True,
) -> str:
    """
    Save a memory.

    If an extremely similar memory already exists, update it instead of
    creating another duplicate.

    Set ``embed=False`` to skip the embedding round trip, which keeps the save
    fast when the caller is on the reply path. The memory is still stored and
    keyword-searchable immediately, and :func:`backfill_embeddings` will give
    it a vector shortly afterwards.
    """

    memory = str(memory).strip()
    category = _normalize_category(category)
    importance = _normalize_importance(importance)
    memory_type = _normalize_memory_type(memory_type, category)
    source = "auto" if str(source).strip().lower() == "auto" else "user"
    if source == "auto" and ttl_days is None:
        ttl_days = AUTO_TTL_DAYS
    expires_at = _compute_expires_at(ttl_days)

    if not memory:
        return "I need something meaningful to remember."

    now = _utcnow_iso()
    connection = _connect()

    try:
        existing = connection.execute(
            """
            SELECT id, importance, source, expires_at
            FROM memories
            WHERE user_id = ?
              AND LOWER(TRIM(memory)) = LOWER(TRIM(?))
            LIMIT 1
            """,
            (current_user_id(), memory),
        ).fetchone()

        if existing:
            existing_source = existing["source"] or "user"
            # A guess must never overwrite a fact the user stated.
            if existing_source == "user" and source == "auto":
                connection.commit()
                return "Memory already existed."

            new_importance = max(existing["importance"], importance)
            new_source = "user" if existing_source == "user" else source
            connection.execute(
                """
                UPDATE memories
                SET
                    category = ?,
                    memory_type = ?,
                    importance = ?,
                    expires_at = ?,
                    source = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    category,
                    memory_type,
                    new_importance,
                    expires_at,
                    new_source,
                    now,
                    existing["id"],
                ),
            )
            connection.commit()
            expiry_note = (
                f" Expires in {ttl_days} day(s)." if ttl_days and ttl_days > 0 else ""
            )
            return (
                "Memory already existed. I updated its importance, category, "
                f"and expiry.{expiry_note}"
            )

        # Best-effort: a failed embedding costs recall quality, not the save.
        vector = embed_text(memory) if embed else []

        connection.execute(
            """
            INSERT INTO memories (
                user_id,
                memory,
                category,
                memory_type,
                importance,
                created_at,
                updated_at,
                expires_at,
                source,
                embedding
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                current_user_id(),
                memory,
                category,
                memory_type,
                importance,
                now,
                now,
                expires_at,
                source,
                encode_vector(vector) if vector else None,
            ),
        )
        connection.commit()
        if source == "auto":
            _trim_auto_memories(connection)
            connection.commit()

        if ttl_days and ttl_days > 0:
            return f"Memory saved for {ttl_days} day(s)."
        return "Memory saved."

    finally:
        connection.close()


def search_memories(
    query: str,
    limit: int = 8,
    *,
    category: str | None = None,
    memory_type: str | None = None,
    include_expired: bool = False,
) -> list[dict]:
    """
    Search long-term memory.

    Combines exact keyword matching with meaning-based similarity, so a query
    can find a memory that shares none of its words. Keyword hits are listed
    first because an exact word match is a stronger signal than a close
    embedding.
    """

    query = str(query).strip()
    if not query:
        return []

    limit = max(1, min(int(limit), 50))
    category_filter = _normalize_category(category) if category else None
    type_filter = None
    if memory_type:
        type_filter = _normalize_memory_type(memory_type, category_filter or "general")

    connection = _connect()

    try:
        scope_sql = "user_id = ?"
        scope_params: list[Any] = [current_user_id()]

        if not include_expired:
            scope_sql += f" AND {_active_sql()}"
            scope_params.append(_utcnow_iso())

        if category_filter:
            scope_sql += " AND category = ?"
            scope_params.append(category_filter)

        if type_filter:
            scope_sql += " AND memory_type = ?"
            scope_params.append(type_filter)

        results = _keyword_search(
            connection,
            query=query,
            limit=limit,
            scope_sql=scope_sql,
            scope_params=scope_params,
        )

        # Keyword hits are the stronger signal, so only widen the search when
        # they came up short. Embedding a query that keywords already answered
        # costs an API round trip without changing the outcome.
        enough_keyword_hits = min(limit, min_keyword_hits())

        if len(results) < limit and len(results) < enough_keyword_hits:
            seen = {row["id"] for row in results}
            for row in _semantic_search(
                connection,
                query=query,
                limit=limit - len(results),
                scope_sql=scope_sql,
                scope_params=scope_params,
            ):
                if row["id"] not in seen:
                    results.append(row)

        return results

    finally:
        connection.close()


_SELECT_COLUMNS = """
    id,
    memory,
    category,
    memory_type,
    importance,
    created_at,
    updated_at,
    expires_at,
    source
"""


def _keyword_search(
    connection: sqlite3.Connection,
    *,
    query: str,
    limit: int,
    scope_sql: str,
    scope_params: list[Any],
) -> list[dict]:
    words = [word.lower().strip() for word in query.split() if len(word.strip()) >= 3]
    if not words:
        return []

    conditions: list[str] = []
    parameters: list[Any] = []

    for word in words:
        conditions.append(
            """
            (
                LOWER(memory) LIKE ?
                OR LOWER(category) LIKE ?
                OR LOWER(memory_type) LIKE ?
            )
            """
        )
        pattern = f"%{word}%"
        parameters.extend([pattern, pattern, pattern])

    parameters.extend(scope_params)
    parameters.append(limit)

    rows = connection.execute(
        f"""
        SELECT {_SELECT_COLUMNS}
        FROM memories
        WHERE ({" OR ".join(conditions)}) AND {scope_sql}
        ORDER BY
            importance DESC,
            updated_at DESC
        LIMIT ?
        """,
        parameters,
    ).fetchall()

    return [_row_to_dict(row) for row in rows]


def _semantic_search(
    connection: sqlite3.Connection,
    *,
    query: str,
    limit: int,
    scope_sql: str,
    scope_params: list[Any],
) -> list[dict]:
    query_vector = embed_text(query)
    if not query_vector:
        return []

    rows = connection.execute(
        f"""
        SELECT {_SELECT_COLUMNS}, embedding
        FROM memories
        WHERE {scope_sql} AND embedding IS NOT NULL
        """,
        scope_params,
    ).fetchall()

    candidates = [(row, decode_vector(row["embedding"])) for row in rows]
    ranked = rank_by_similarity(query_vector, candidates)

    return [_row_to_dict(row) for row, _score in ranked[:limit]]


def backfill_embeddings(*, batch_size: int = 50) -> int:
    """
    Give older memories an embedding so they become semantically searchable.

    Returns how many were updated.
    """

    connection = _connect()

    try:
        rows = connection.execute(
            """
            SELECT id, memory FROM memories
            WHERE user_id = ? AND embedding IS NULL
            LIMIT ?
            """,
            (current_user_id(), max(1, int(batch_size))),
        ).fetchall()

        if not rows:
            return 0

        # One request for the whole batch rather than one per memory.
        vectors = embed_texts([row["memory"] for row in rows])

        updated = 0
        for row, vector in zip(rows, vectors, strict=True):
            if not vector:
                continue
            connection.execute(
                "UPDATE memories SET embedding = ? WHERE id = ?",
                (encode_vector(vector), row["id"]),
            )
            updated += 1

        connection.commit()
        return updated

    finally:
        connection.close()


def get_recent_memories(
    limit: int = 10,
    *,
    include_expired: bool = False,
) -> list[dict]:
    """Retrieve recently updated memories."""

    limit = max(1, min(int(limit), 50))
    connection = _connect()

    try:
        where = "user_id = ?"
        parameters: list[Any] = [current_user_id()]
        if not include_expired:
            where += f" AND {_active_sql()}"
            parameters.append(_utcnow_iso())
        parameters.append(limit)

        rows = connection.execute(
            f"""
            SELECT
                id,
                memory,
                category,
                memory_type,
                importance,
                created_at,
                updated_at,
                expires_at,
                source
            FROM memories
            WHERE {where}
            ORDER BY updated_at DESC
            LIMIT ?
            """,
            parameters,
        ).fetchall()

        return [_row_to_dict(row) for row in rows]

    finally:
        connection.close()


def get_important_memories(
    minimum_importance: int = 4,
    limit: int = 10,
    *,
    include_expired: bool = False,
) -> list[dict]:
    """Retrieve high-importance memories."""

    minimum_importance = _normalize_importance(minimum_importance)
    limit = max(1, min(int(limit), 50))
    connection = _connect()

    try:
        where = "user_id = ? AND importance >= ?"
        parameters: list[Any] = [current_user_id(), minimum_importance]
        if not include_expired:
            where += f" AND {_active_sql()}"
            parameters.append(_utcnow_iso())
        parameters.append(limit)

        rows = connection.execute(
            f"""
            SELECT
                id,
                memory,
                category,
                memory_type,
                importance,
                created_at,
                updated_at,
                expires_at,
                source
            FROM memories
            WHERE {where}
            ORDER BY
                importance DESC,
                updated_at DESC
            LIMIT ?
            """,
            parameters,
        ).fetchall()

        return [_row_to_dict(row) for row in rows]

    finally:
        connection.close()


def get_memories_by_category(
    category: str,
    limit: int = 20,
    *,
    include_expired: bool = False,
) -> list[dict]:
    """List memories in one category."""

    category = _normalize_category(category)
    limit = max(1, min(int(limit), 50))
    connection = _connect()

    try:
        where = "user_id = ? AND category = ?"
        parameters: list[Any] = [current_user_id(), category]
        if not include_expired:
            where += f" AND {_active_sql()}"
            parameters.append(_utcnow_iso())
        parameters.append(limit)

        rows = connection.execute(
            f"""
            SELECT
                id,
                memory,
                category,
                memory_type,
                importance,
                created_at,
                updated_at,
                expires_at,
                source
            FROM memories
            WHERE {where}
            ORDER BY
                importance DESC,
                updated_at DESC
            LIMIT ?
            """,
            parameters,
        ).fetchall()

        return [_row_to_dict(row) for row in rows]

    finally:
        connection.close()


def get_memory_count(*, include_expired: bool = False) -> int:
    """Return the number of stored memories."""

    connection = _connect()

    try:
        if include_expired:
            row = connection.execute(
                "SELECT COUNT(*) AS count FROM memories WHERE user_id = ?",
                (current_user_id(),),
            ).fetchone()
        else:
            row = connection.execute(
                "SELECT COUNT(*) AS count FROM memories "
                f"WHERE user_id = ? AND {_active_sql()}",
                (current_user_id(), _utcnow_iso()),
            ).fetchone()
        return int(row["count"])

    finally:
        connection.close()


def set_memory_expiry(memory_id: int, ttl_days: int | None) -> str:
    """Set or clear expiry for a memory."""

    expires_at = _compute_expires_at(ttl_days)
    connection = _connect()

    try:
        cursor = connection.execute(
            """
            UPDATE memories
            SET expires_at = ?, updated_at = ?
            WHERE id = ? AND user_id = ?
            """,
            (expires_at, _utcnow_iso(), memory_id, current_user_id()),
        )
        connection.commit()

        if cursor.rowcount <= 0:
            return f"I couldn't find a stored memory with ID {memory_id}."

        if expires_at is None:
            return f"Memory {memory_id} no longer expires."
        return f"Memory {memory_id} will expire in {ttl_days} day(s)."

    finally:
        connection.close()


def purge_expired_memories() -> int:
    """Delete expired memories and return how many were removed."""

    connection = _connect()
    try:
        deleted = _purge_expired(connection)
        connection.commit()
        return deleted
    finally:
        connection.close()


def list_memory_categories() -> list[str]:
    """Return sorted known category names."""

    return sorted(ALLOWED_CATEGORIES)


def _trim_auto_memories(connection: sqlite3.Connection) -> int:
    """Drop the oldest inferred memories once the cap is exceeded."""

    extra = connection.execute(
        """
        SELECT id FROM memories
        WHERE user_id = ? AND source = 'auto'
        ORDER BY created_at ASC
        """,
        (current_user_id(),),
    ).fetchall()
    overflow = extra[: max(0, len(extra) - MAX_AUTO_MEMORIES)]
    if not overflow:
        return 0
    ids = [row["id"] for row in overflow]
    connection.executemany(
        "DELETE FROM memories WHERE id = ? AND user_id = ?",
        [(memory_id, current_user_id()) for memory_id in ids],
    )
    return len(ids)


def get_inferred_memories(limit: int = 20) -> list[dict]:
    """Return unreviewed auto-captured memories for the current user."""

    limit = max(1, min(int(limit), 50))
    connection = _connect()
    try:
        rows = connection.execute(
            f"""
            SELECT {_SELECT_COLUMNS}
            FROM memories
            WHERE user_id = ? AND source = 'auto' AND {_active_sql()}
            ORDER BY updated_at DESC
            LIMIT ?
            """,
            (current_user_id(), _utcnow_iso(), limit),
        ).fetchall()
        return [_row_to_dict(row) for row in rows]
    finally:
        connection.close()


def count_inferred_memories() -> int:
    connection = _connect()
    try:
        row = connection.execute(
            f"""
            SELECT COUNT(*) AS count FROM memories
            WHERE user_id = ? AND source = 'auto' AND {_active_sql()}
            """,
            (current_user_id(), _utcnow_iso()),
        ).fetchone()
        return int(row["count"])
    finally:
        connection.close()


def keep_memory(memory_id: int) -> str:
    """Promote an inferred memory to a stated, non-expiring fact."""

    connection = _connect()
    try:
        row = connection.execute(
            """
            SELECT id, importance, source FROM memories
            WHERE id = ? AND user_id = ?
            """,
            (memory_id, current_user_id()),
        ).fetchone()
        if row is None:
            return f"I couldn't find a stored memory with ID {memory_id}."

        new_importance = max(int(row["importance"]), KEPT_IMPORTANCE)
        connection.execute(
            """
            UPDATE memories
            SET source = 'user',
                importance = ?,
                expires_at = NULL,
                updated_at = ?
            WHERE id = ? AND user_id = ?
            """,
            (new_importance, _utcnow_iso(), memory_id, current_user_id()),
        )
        connection.commit()
        return f"Kept memory {memory_id}. It is now a permanent fact."
    finally:
        connection.close()


def discard_inferred_memory(memory_id: int) -> bool:
    """Delete a guessed memory. Refuses to touch ones the user stated."""

    connection = _connect()
    try:
        cursor = connection.execute(
            """
            DELETE FROM memories
            WHERE id = ? AND user_id = ? AND source = 'auto'
            """,
            (memory_id, current_user_id()),
        )
        connection.commit()
        return cursor.rowcount > 0
    finally:
        connection.close()


def forget_memory(memory_id: int) -> bool:
    """Delete a specific memory by ID."""

    connection = _connect()

    try:
        cursor = connection.execute(
            """
            DELETE FROM memories
            WHERE id = ? AND user_id = ?
            """,
            (memory_id, current_user_id()),
        )
        connection.commit()
        return cursor.rowcount > 0

    finally:
        connection.close()
