"""Durable capability registrations filled in from the frontend."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from src.storage.db import database_path, open_sqlite
from src.storage.identity import current_user_id

logger = logging.getLogger("agent-Jinx_3932")

DATABASE_NAME = "jinx_capabilities.db"


@dataclass
class CapabilityRecord:
    kind: str
    enabled: bool
    settings: dict[str, Any] = field(default_factory=dict)
    source: str = "frontend"
    updated_at: str = ""
    user_id: str = ""


class CapabilityStore:
    """SQLite/Postgres-backed capability registrations for the current user."""

    def _connect(self) -> Any:
        connection = open_sqlite(database_path(DATABASE_NAME))
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS capabilities (
                user_id TEXT NOT NULL,
                kind TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 0,
                settings TEXT,
                source TEXT NOT NULL DEFAULT 'frontend',
                updated_at TEXT NOT NULL,
                PRIMARY KEY (user_id, kind)
            )
            """
        )
        connection.commit()
        return connection

    def save(
        self,
        *,
        kind: str,
        enabled: bool,
        settings: dict[str, Any] | None = None,
        source: str = "frontend",
    ) -> CapabilityRecord:
        now = datetime.now(timezone.utc).isoformat()
        user_id = current_user_id()
        record = CapabilityRecord(
            kind=kind,
            enabled=bool(enabled),
            settings=dict(settings or {}),
            source=source or "frontend",
            updated_at=now,
            user_id=user_id,
        )
        connection = self._connect()
        try:
            connection.execute(
                """
                INSERT INTO capabilities (
                    user_id, kind, enabled, settings, source, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id, kind) DO UPDATE SET
                    enabled = excluded.enabled,
                    settings = excluded.settings,
                    source = excluded.source,
                    updated_at = excluded.updated_at
                """,
                (
                    user_id,
                    record.kind,
                    1 if record.enabled else 0,
                    json.dumps(record.settings),
                    record.source,
                    record.updated_at,
                ),
            )
            connection.commit()
        finally:
            connection.close()
        logger.info(
            "[Jinx Capabilities] saved kind=%s enabled=%s source=%s",
            record.kind,
            record.enabled,
            record.source,
        )
        return record

    def get(self, kind: str) -> CapabilityRecord | None:
        connection = self._connect()
        try:
            row = connection.execute(
                """
                SELECT user_id, kind, enabled, settings, source, updated_at
                FROM capabilities
                WHERE user_id = ? AND kind = ?
                """,
                (current_user_id(), kind),
            ).fetchone()
        finally:
            connection.close()
        return _row_to_record(row)

    def list_all(self) -> list[CapabilityRecord]:
        connection = self._connect()
        try:
            rows = connection.execute(
                """
                SELECT user_id, kind, enabled, settings, source, updated_at
                FROM capabilities
                WHERE user_id = ?
                ORDER BY kind
                """,
                (current_user_id(),),
            ).fetchall()
        finally:
            connection.close()
        return [item for item in (_row_to_record(row) for row in rows) if item]


def _row_to_record(row: Any) -> CapabilityRecord | None:
    if row is None:
        return None
    mapping = dict(row) if not isinstance(row, dict) else row
    raw_settings = mapping.get("settings") or "{}"
    try:
        settings = (
            json.loads(raw_settings)
            if isinstance(raw_settings, str)
            else dict(raw_settings)
        )
    except json.JSONDecodeError:
        settings = {}
    enabled = mapping.get("enabled")
    return CapabilityRecord(
        kind=str(mapping.get("kind") or ""),
        enabled=bool(int(enabled)) if not isinstance(enabled, bool) else enabled,
        settings=settings,
        source=str(mapping.get("source") or "frontend"),
        updated_at=str(mapping.get("updated_at") or ""),
        user_id=str(mapping.get("user_id") or ""),
    )
