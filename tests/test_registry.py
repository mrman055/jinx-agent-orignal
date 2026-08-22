"""Phase 1 modularization contract tests."""

from __future__ import annotations

from src.agent import DefaultAgent
from src.text_utils import clean_html_text, truncate_text
from src.tools.registry import COMPANION_TOOL_NAMES, build_session_tools


def test_native_tool_names_are_registered_on_agent():
    agent = DefaultAgent(greet_on_enter=False)
    discovered = {
        getattr(tool, "info", None).name
        for tool in agent.tools
        if getattr(tool, "info", None) is not None
    }

    for name in COMPANION_TOOL_NAMES:
        assert name in discovered, f"Missing companion tool: {name}"

    # Research-only tools should not live on the companion agent.
    assert "jinx_search_web" not in discovered


def test_session_tools_include_end_call():
    tools = build_session_tools()
    assert len(tools) >= 1
    # EndCallTool is always first in the registry assembly.
    assert tools[0].__class__.__name__ == "EndCallTool"


def test_text_utils_clean_and_truncate():
    assert clean_html_text("<p>Hello <b>Jinx</b></p>") == "Hello Jinx"
    assert truncate_text("abc", max_chars=10) == "abc"
    assert "truncated" in truncate_text("x" * 50, max_chars=10).lower()
