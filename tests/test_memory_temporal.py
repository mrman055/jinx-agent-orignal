"""Past-due schedule memories must not be treated as still upcoming."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from src.memory_temporal import (
    annotate_memory_text,
    infer_event_date,
    schedule_spoken_reply,
)


def test_infer_tomorrow_from_created_at():
    created = datetime(2026, 8, 20, 12, 0, tzinfo=timezone.utc)
    assert infer_event_date(
        "Trading lessons scheduled to start tomorrow at 8:00 AM.",
        created_at=created,
    ) == created.date() + timedelta(days=1)


def test_annotate_marks_past_tomorrow_plan():
    created = datetime(2026, 8, 20, 12, 0, tzinfo=timezone.utc)
    now = datetime(2026, 9, 7, 12, 0, tzinfo=timezone.utc)
    text = annotate_memory_text(
        "Trading lessons scheduled to start tomorrow at 8:00 AM.",
        created_at=created,
        now=now,
    )
    assert "has passed" in text
    assert "Do not treat this as still upcoming" in text
    assert "tomorrow" not in text.lower()


def test_schedule_spoken_reply_admits_offline_miss():
    created = datetime(2026, 8, 20, 12, 0, tzinfo=timezone.utc)
    now = datetime(2026, 9, 7, 12, 0, tzinfo=timezone.utc)
    reply = schedule_spoken_reply(
        {
            "memory": "Trading lessons scheduled to start tomorrow at 8:00 AM.",
            "created_at": created.isoformat(),
        },
        now=now,
    )
    assert reply is not None
    assert "Trading lessons" in reply
    assert "offline" in reply.lower()
    assert "not treating it as still upcoming" in reply.lower()


def test_schedule_spoken_reply_keeps_same_day_plan_current():
    created = datetime(2026, 9, 6, 20, 0, tzinfo=timezone.utc)
    now = datetime(2026, 9, 7, 9, 0, tzinfo=timezone.utc)
    reply = schedule_spoken_reply(
        {
            "memory": "Trading lessons scheduled to start tomorrow at 8:00 AM.",
            "created_at": created.isoformat(),
        },
        now=now,
    )
    assert reply is not None
    assert "today" in reply.lower()
    assert "offline" not in reply.lower()
