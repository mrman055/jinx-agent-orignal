"""Phase 3 handoff / specialist agent contract tests."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from src.agents import AppsAgent, CompanionAgent, ResearchAgent
from src.proactive import ReminderManager
from src.safety import ActionGate
from src.tasks import TaskManager
from src.tools.registry import (
    APPS_TOOL_NAMES,
    COMPANION_TOOL_NAMES,
    RESEARCH_TOOL_NAMES,
)


def _tool_names(agent) -> set[str]:
    names: set[str] = set()
    for tool in agent.tools:
        info = getattr(tool, "info", None)
        if info is not None and getattr(info, "name", None):
            names.add(info.name)
    return names


def test_companion_has_routing_not_web_search():
    agent = CompanionAgent(greet_on_enter=False)
    names = _tool_names(agent)

    for name in COMPANION_TOOL_NAMES:
        assert name in names, f"Companion missing {name}"

    assert "jinx_search_web" not in names
    assert "jinx_get_weather" in names
    assert "jinx_get_current_time" in names
    assert "transfer_to_research" in names
    assert "transfer_to_apps" in names


def test_research_has_web_tools_not_apps_confirm_only():
    agent = ResearchAgent()
    names = _tool_names(agent)

    for name in RESEARCH_TOOL_NAMES:
        assert name in names, f"Research missing {name}"

    assert "jinx_search_web" in names
    assert "transfer_to_companion" in names
    assert "jinx_confirm_pending_action" not in names


def test_apps_has_safety_and_routing():
    agent = AppsAgent()
    names = _tool_names(agent)

    for name in APPS_TOOL_NAMES:
        assert name in names, f"Apps missing {name}"

    assert "jinx_confirm_pending_action" in names
    assert "jinx_search_web" not in names


@pytest.mark.asyncio
async def test_companion_handoff_returns_research_agent():
    gate = ActionGate()
    tasks = TaskManager()
    reminders = ReminderManager()
    companion = CompanionAgent(
        action_gate=gate,
        task_manager=tasks,
        reminder_manager=reminders,
        memory_context="mem",
        greet_on_enter=False,
    )

    result = await companion.transfer_to_research(MagicMock())
    agent, message = result

    assert isinstance(agent, ResearchAgent)
    assert agent._action_gate is gate
    assert agent._task_manager is tasks
    assert agent._reminder_manager is reminders
    assert agent._memory_context == "mem"
    assert "research" in message.lower()
    assert agent._session_state is companion._session_state


@pytest.mark.asyncio
async def test_research_handoff_returns_companion_without_full_greeting_flag():
    gate = ActionGate()
    tasks = TaskManager()
    research = ResearchAgent(
        action_gate=gate,
        task_manager=tasks,
        memory_context="mem",
    )

    result = await research.transfer_to_companion(MagicMock())
    agent, message = result

    assert isinstance(agent, CompanionAgent)
    assert agent._action_gate is gate
    assert agent._task_manager is tasks
    assert agent._greet_on_enter is False
    assert "companion" in message.lower()
    assert agent._session_state is research._session_state


@pytest.mark.asyncio
async def test_apps_handoff_returns_research_agent():
    gate = ActionGate()
    tasks = TaskManager()
    apps = AppsAgent(action_gate=gate, task_manager=tasks)

    result = await apps.transfer_to_research(MagicMock())
    agent, message = result

    assert isinstance(agent, ResearchAgent)
    assert agent._action_gate is gate
    assert agent._task_manager is tasks
    assert "research" in message.lower()
