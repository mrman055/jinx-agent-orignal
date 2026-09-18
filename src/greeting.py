"""Time-of-day greeting for session start."""

from __future__ import annotations

import os
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

USER_NAME = "Vander"


def local_now() -> datetime:
    """Machine-local time, or JINX_TIMEZONE when set."""

    name = os.getenv("JINX_TIMEZONE", "").strip()
    if name:
        try:
            return datetime.now(ZoneInfo(name))
        except ZoneInfoNotFoundError:
            pass
    return datetime.now().astimezone()


def daypart(hour: int) -> str:
    if hour < 12:
        return "morning"
    if hour < 17:
        return "afternoon"
    return "evening"


def _status_value(item: Any) -> str:
    status = getattr(item, "status", "")
    value = getattr(status, "value", status)
    return str(value or "").lower()


def _task_lines(waiting_tasks: list[Any] | None) -> tuple[list[str], list[str]]:
    finished: list[str] = []
    resuming: list[str] = []
    for item in waiting_tasks or []:
        title = str(getattr(item, "title", "") or "a task").strip()
        status = _status_value(item)
        if status == "completed":
            result = str(getattr(item, "result", "") or "").strip()
            snippet = f"{title}: {result[:180]}" if result else title
            finished.append(snippet)
        elif status in {"queued", "running", "interrupted"}:
            resuming.append(title)
    return finished, resuming


def spoken_companion_greeting(
    *,
    now: datetime | None = None,
    waiting_tasks: list[Any] | None = None,
    missed_reminders: list[Any] | None = None,
) -> str | None:
    """Exact wake line when nothing is waiting. None means use the LLM brief."""

    finished, resuming = _task_lines(waiting_tasks)
    missed = [
        str(getattr(item, "message", "") or getattr(item, "title", "") or "").strip()
        for item in (missed_reminders or [])
    ]
    if finished or resuming or any(missed):
        return None
    part = daypart((now or local_now()).hour)
    return f"Good {part}, boss. What are you working on?"


def build_companion_greet(
    *,
    now: datetime | None = None,
    waiting_tasks: list[Any] | None = None,
    missed_reminders: list[Any] | None = None,
) -> str:
    """Live greeting brief injected at session start."""

    moment = now or local_now()
    part = daypart(moment.hour)
    clock = moment.strftime("%I:%M %p").lstrip("0")
    weekday = moment.strftime("%A")
    finished, resuming = _task_lines(waiting_tasks)
    missed = [
        str(getattr(item, "message", "") or getattr(item, "title", "") or "").strip()
        for item in (missed_reminders or [])
    ]
    missed = [item for item in missed if item]

    lines = [
        "LIVE GREETING CONTEXT",
        f"It is {clock} local time on {weekday} ({part}).",
        f"Address {USER_NAME} as {USER_NAME} or boss. "
        f"Open with Good {part} {USER_NAME}, or Good {part} boss.",
        "Do not introduce yourself as Jinx unless he asks who you are or what you are.",
        "Do not dump features. Do not sound like customer support.",
        "Keep it to two or three spoken sentences.",
    ]
    if finished:
        lines.append(
            "You finished work while he was away. Tell him it is done, briefly:\n- "
            + "\n- ".join(finished)
        )
    if resuming:
        lines.append(
            "These jobs were interrupted and are running again: "
            + ", ".join(resuming)
            + ". Mention that briefly."
        )
    if missed:
        lines.append("Missed reminders to mention once:\n- " + "\n- ".join(missed[:5]))
    if not finished and not resuming and not missed:
        lines.append(
            f'Say exactly this shape (swap only the daypart): '
            f'"Good {part}, boss. What are you working on?" '
            "Do not mention tasks, setup, completion, or systems."
        )
    return "\n".join(lines)
