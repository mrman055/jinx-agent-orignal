"""Apps agent — Composio-connected application actions."""

from __future__ import annotations

from typing import Any

from livekit.agents import Agent, RunContext, function_tool, llm

from src.agent_instructions import APPS_ON_ENTER, APPS_ROLE
from src.agents.context import (
    build_agent_instructions,
    copy_chat_for_handoff,
    resolve_action_gate,
)
from src.agents.session_state import SessionState
from src.agents.turn_policy import TurnPolicyMixin
from src.persona import APPS_PERSONA_SECTIONS
from src.proactive import ReminderManager, resolve_reminder_manager
from src.safety import ActionGate, SafetyToolsMixin
from src.tasks import TaskManager, resolve_task_manager
from src.tools.capability_tools import CapabilityToolsMixin
from src.tools.device_tools import DeviceToolsMixin
from src.tools.memory_tools import MemoryToolsMixin
from src.tools.proactive_tools import ProactiveToolsMixin
from src.tools.registry import build_apps_session_tools, prune_disabled_tools


class AppsAgent(
    TurnPolicyMixin,
    SafetyToolsMixin,
    MemoryToolsMixin,
    DeviceToolsMixin,
    ProactiveToolsMixin,
    CapabilityToolsMixin,
    Agent,
):
    """Specialist for authorized app actions through Composio."""

    def __init__(
        self,
        *,
        chat_ctx: llm.ChatContext | None = None,
        action_gate: ActionGate | None = None,
        task_manager: TaskManager | None = None,
        reminder_manager: ReminderManager | None = None,
        memory_context: str = "",
        session_state: SessionState | None = None,
    ) -> None:
        self._action_gate = resolve_action_gate(action_gate)
        self._task_manager = resolve_task_manager(task_manager)
        self._reminder_manager = resolve_reminder_manager(reminder_manager)
        self._memory_context = memory_context
        self._session_state = session_state or SessionState()

        instructions = build_agent_instructions(
            role_instructions=APPS_PERSONA_SECTIONS + APPS_ROLE,
            memory_context=memory_context,
        )

        kwargs: dict[str, Any] = {
            "instructions": instructions,
            "tools": build_apps_session_tools(gate=self._action_gate),
        }
        if chat_ctx is not None:
            kwargs["chat_ctx"] = copy_chat_for_handoff(chat_ctx)

        super().__init__(**kwargs)

    async def on_enter(self) -> None:
        await prune_disabled_tools(self)
        self._task_manager.bind_session(self.session)
        self._reminder_manager.bind_session(self.session)
        await self.session.generate_reply(
            instructions=APPS_ON_ENTER,
            allow_interruptions=True,
        )

    @function_tool
    async def transfer_to_companion(self, context: RunContext):
        """Return to Companion mode for general conversation and memory."""

        from src.agents.companion import CompanionAgent

        return (
            CompanionAgent(
                chat_ctx=self.chat_ctx,
                action_gate=self._action_gate,
                task_manager=self._task_manager,
                reminder_manager=self._reminder_manager,
                memory_context=self._memory_context,
                greet_on_enter=False,
                session_state=self._session_state,
            ),
            "Returning to companion mode",
        )

    @function_tool
    async def transfer_to_research(self, context: RunContext):
        """Transfer to Research mode for live web and realtime lookups."""

        from src.agents.research import ResearchAgent

        return (
            ResearchAgent(
                chat_ctx=self.chat_ctx,
                action_gate=self._action_gate,
                task_manager=self._task_manager,
                reminder_manager=self._reminder_manager,
                memory_context=self._memory_context,
                session_state=self._session_state,
            ),
            "Switching to research mode",
        )
