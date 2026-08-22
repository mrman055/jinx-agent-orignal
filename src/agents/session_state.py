"""Shared conversation flags that must survive specialist handoffs."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class SessionState:
    """Per-call state. Pass the same instance across Companion / Research / Apps."""

    asked_to_repeat: bool = False
    latest_user_text: str = ""
    ack_handle: object | None = None
    ack_line: str | None = None
    assurance_acked: bool = False
