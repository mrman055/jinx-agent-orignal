"""Who Jinx is currently talking to.

Memory and preferences are scoped per user so a shared deployment cannot leak
one person's history into another's conversation. The active user is held in a
context variable, which keeps concurrent sessions in the same worker process
isolated from each other.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar, Token

DEFAULT_USER_ID = "default"

_current_user: ContextVar[str] = ContextVar("jinx_user_id", default=DEFAULT_USER_ID)


def normalize_user_id(user_id: str | None) -> str:
    """Reduce a participant identity to a stable, storable key."""

    if not user_id:
        return DEFAULT_USER_ID

    cleaned = re.sub(r"[^a-z0-9._-]+", "-", str(user_id).strip().lower()).strip("-")
    return cleaned[:64] or DEFAULT_USER_ID


def current_user_id() -> str:
    return _current_user.get()


def set_current_user(user_id: str | None) -> Token[str]:
    """Set the active user for this context. Returns a token for resetting."""

    return _current_user.set(normalize_user_id(user_id))


@contextmanager
def use_user(user_id: str | None) -> Iterator[str]:
    token = set_current_user(user_id)
    try:
        yield current_user_id()
    finally:
        _current_user.reset(token)
