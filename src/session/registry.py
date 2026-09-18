"""Handles to the active LiveKit session, exposed for the local HTTP API."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class LiveSessionHandles:
    action_gate: Any | None = None
    task_manager: Any | None = None
    reminder_manager: Any | None = None


_handles: LiveSessionHandles = LiveSessionHandles()


def bind_live_session(
    *,
    action_gate: Any | None = None,
    task_manager: Any | None = None,
    reminder_manager: Any | None = None,
) -> None:
    global _handles
    if action_gate is not None:
        _handles.action_gate = action_gate
    if task_manager is not None:
        _handles.task_manager = task_manager
    if reminder_manager is not None:
        _handles.reminder_manager = reminder_manager


def clear_live_session() -> None:
    global _handles
    _handles = LiveSessionHandles()


def get_action_gate() -> Any | None:
    return _handles.action_gate


def get_task_manager() -> Any | None:
    return _handles.task_manager


def get_reminder_manager() -> Any | None:
    return _handles.reminder_manager
