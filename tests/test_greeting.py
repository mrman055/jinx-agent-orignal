"""Time-of-day greeting: Vander / boss, no self-intro unless asked."""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from src.greeting import (
    build_companion_greet,
    daypart,
    local_now,
    spoken_companion_greeting,
)


def test_daypart_splits_morning_afternoon_evening():
    assert daypart(7) == "morning"
    assert daypart(11) == "morning"
    assert daypart(12) == "afternoon"
    assert daypart(16) == "afternoon"
    assert daypart(17) == "evening"
    assert daypart(22) == "evening"


def test_afternoon_greet_uses_time_and_addresses_vander_or_boss():
    now = datetime(2026, 8, 22, 15, 4, tzinfo=ZoneInfo("Asia/Singapore"))
    text = build_companion_greet(now=now)
    lowered = text.lower()
    assert "afternoon" in lowered
    assert "15:04" in text or "3:04" in text
    assert "vander" in lowered
    assert "boss" in lowered
    assert "do not introduce" in lowered
    assert "i'm jinx" not in lowered.split("do not")[0]


def test_morning_greet_asks_about_the_day_when_nothing_is_waiting():
    now = datetime(2026, 8, 22, 8, 10, tzinfo=ZoneInfo("Asia/Singapore"))
    text = build_companion_greet(now=now, waiting_tasks=[], missed_reminders=[])
    lowered = text.lower()
    assert "morning" in lowered
    assert "what are you working on" in lowered
    assert "do not mention tasks" in lowered


def test_spoken_greeting_is_exact_when_nothing_waiting():
    now = datetime(2026, 8, 22, 8, 10, tzinfo=ZoneInfo("Asia/Singapore"))
    assert (
        spoken_companion_greeting(now=now, waiting_tasks=[], missed_reminders=[])
        == "Good morning, boss. What are you working on?"
    )


def test_spoken_greeting_defers_to_llm_when_work_finished():
    done = SimpleNamespace(
        status=SimpleNamespace(value="completed"),
        title="LiveKit research",
        result="Found three options.",
    )
    assert (
        spoken_companion_greeting(waiting_tasks=[done], missed_reminders=[]) is None
    )


def test_greet_reports_finished_work_instead_of_an_empty_hello():
    now = datetime(2026, 8, 22, 19, 20, tzinfo=ZoneInfo("Asia/Singapore"))
    done = SimpleNamespace(
        status=SimpleNamespace(value="completed"),
        title="LiveKit research",
        result="Found three options.",
    )
    text = build_companion_greet(now=now, waiting_tasks=[done])
    lowered = text.lower()
    assert "evening" in lowered
    assert "livekit research" in lowered
    assert "done" in lowered or "finished" in lowered


def test_local_now_is_timezone_aware():
    now = local_now()
    assert now.tzinfo is not None
