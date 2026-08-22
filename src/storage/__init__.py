"""Storage layer: durable SQLite access and per-user scoping."""

from src.storage.db import open_sqlite, resolve_data_dir, run_db
from src.storage.identity import (
    DEFAULT_USER_ID,
    current_user_id,
    normalize_user_id,
    set_current_user,
    use_user,
)

__all__ = [
    "DEFAULT_USER_ID",
    "current_user_id",
    "normalize_user_id",
    "open_sqlite",
    "resolve_data_dir",
    "run_db",
    "set_current_user",
    "use_user",
]
