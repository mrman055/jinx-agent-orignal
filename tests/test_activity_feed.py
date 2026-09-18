"""Unit tests for chat-bar activity packet helpers."""

from __future__ import annotations

from types import SimpleNamespace

from src.activity_feed import _summarize_output, label_for_tool


def test_label_for_known_tools():
    assert label_for_tool("jinx_set_reminder") == "Setting a reminder"
    assert label_for_tool("jinx_get_weather") == "Looking up the weather"


def test_summarize_includes_tool_snippet_for_time():
    output = SimpleNamespace(is_error=False, output="It is 3:42 PM local time.")
    text = _summarize_output("jinx_get_current_time", output)
    assert text.startswith("Checking the time:")
    assert "3:42" in text


def test_summarize_marks_errors():
    output = SimpleNamespace(is_error=True, output="boom")
    assert _summarize_output("jinx_set_reminder", output) == "Setting a reminder — failed"
