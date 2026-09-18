"""Temporal awareness for schedule-like memories.

Relative words like "tomorrow" were true when the memory was saved. If Jinx
was offline when that day arrived, recall must not treat the plan as still
upcoming.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Any

_TOMORROW = re.compile(r"\btomorrow\b", re.IGNORECASE)
_TODAY = re.compile(r"\btoday\b", re.IGNORECASE)
_NEXT_WEEK = re.compile(r"\bnext week\b", re.IGNORECASE)
_ISO_DATE = re.compile(r"\b(20\d{2})-(\d{2})-(\d{2})\b")


def parse_created_at(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    text = str(value).strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def infer_event_date(memory_text: str, *, created_at: Any) -> date | None:
    """Best-effort calendar day for a schedule-like memory."""

    text = str(memory_text or "")
    created = parse_created_at(created_at)
    created_day = created.astimezone().date() if created else date.today()

    iso = _ISO_DATE.search(text)
    if iso:
        try:
            return date(int(iso.group(1)), int(iso.group(2)), int(iso.group(3)))
        except ValueError:
            pass

    if _TOMORROW.search(text):
        return created_day + timedelta(days=1)
    if _TODAY.search(text):
        return created_day
    if _NEXT_WEEK.search(text):
        return created_day + timedelta(days=7)
    return None


def is_schedule_like(memory_text: str) -> bool:
    text = str(memory_text or "").lower()
    return bool(
        _TOMORROW.search(text)
        or _TODAY.search(text)
        or _NEXT_WEEK.search(text)
        or _ISO_DATE.search(text)
        or "remind" in text
        or "scheduled" in text
        or "lesson" in text
    )


def annotate_memory_text(
    memory_text: str,
    *,
    created_at: Any = None,
    now: datetime | None = None,
) -> str:
    """Rewrite or annotate a memory so past due dates are obvious to the LLM."""

    text = str(memory_text or "").strip()
    if not text:
        return text

    event_day = infer_event_date(text, created_at=created_at)
    if event_day is None:
        return text

    current = (now or datetime.now().astimezone()).astimezone().date()
    created = parse_created_at(created_at)
    saved_bit = ""
    if created is not None:
        saved_bit = f" (saved {created.astimezone().date().isoformat()})"

    if event_day < current:
        days = (current - event_day).days
        age = "1 day" if days == 1 else f"{days} days"
        cleaned = _TOMORROW.sub("the next day", text)
        cleaned = _TODAY.sub("that day", cleaned)
        cleaned = _NEXT_WEEK.sub("the following week", cleaned)
        return (
            f"{cleaned.rstrip('.')}{saved_bit}. "
            f"That date ({event_day.isoformat()}) has passed ({age} ago). "
            f"Do not treat this as still upcoming."
        )

    if event_day == current:
        return (
            f"{text.rstrip('.')}{saved_bit}. "
            f"That plan is for today ({event_day.isoformat()})."
        )

    return f"{text.rstrip('.')}{saved_bit}."


def annotate_memory_record(
    item: dict[str, Any] | str,
    *,
    now: datetime | None = None,
) -> str:
    if isinstance(item, str):
        return annotate_memory_text(item, now=now)
    text = str(item.get("memory") or "")
    return annotate_memory_text(
        text,
        created_at=item.get("created_at") or item.get("updated_at"),
        now=now,
    )


def schedule_spoken_reply(
    item: dict[str, Any] | str,
    *,
    now: datetime | None = None,
) -> str | None:
    """Voice-friendly answer for a schedule memory (upcoming or past)."""

    if isinstance(item, str):
        text = item
        created_at = None
    else:
        text = str(item.get("memory") or "")
        created_at = item.get("created_at") or item.get("updated_at")

    if not text.strip():
        return None

    event_day = infer_event_date(text, created_at=created_at)
    current = (now or datetime.now().astimezone()).astimezone().date()
    cleaned = _TOMORROW.sub("the next day", text)
    cleaned = _TODAY.sub("that day", cleaned)
    cleaned = cleaned.rstrip(".")

    if event_day is None:
        return f"{cleaned}."

    if event_day < current:
        days = (current - event_day).days
        age = "a day" if days == 1 else f"{days} days"
        return (
            f"You told me earlier: {cleaned}. "
            f"That was for {event_day.isoformat()}, which was {age} ago, "
            f"and I was offline so I could not remind you then. "
            f"I am not treating it as still upcoming."
        )

    if event_day == current:
        return (
            f"You asked me to keep this in mind for today: {cleaned}."
        )

    return f"You asked me to keep this in mind: {cleaned}."
