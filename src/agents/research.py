"""Research agent — live web and realtime intelligence."""

from __future__ import annotations

from typing import Any

from livekit.agents import Agent, RunContext, function_tool, llm

from src.agent_instructions import RESEARCH_ON_ENTER, RESEARCH_ROLE
from src.agents.context import (
    build_agent_instructions,
    copy_chat_for_handoff,
    resolve_action_gate,
)
from src.agents.session_state import SessionState
from src.agents.turn_policy import TurnPolicyMixin
from src.persona import RESEARCH_PERSONA_SECTIONS
from src.proactive import ReminderManager, resolve_reminder_manager
from src.safety import ActionGate
from src.tasks import TaskManager, TaskToolsMixin, resolve_task_manager
from src.tools.capability_tools import CapabilityToolsMixin
from src.tools.location_tools import LocationToolsMixin
from src.tools.memory_tools import MemoryToolsMixin
from src.tools.proactive_tools import ProactiveToolsMixin
from src.tools.realtime_tools import RealtimeToolsMixin
from src.tools.registry import build_research_session_tools


class ResearchAgent(
    TurnPolicyMixin,
    TaskToolsMixin,
    MemoryToolsMixin,
    LocationToolsMixin,
    ProactiveToolsMixin,
    CapabilityToolsMixin,
    RealtimeToolsMixin,
    Agent,
):
    """Specialist for live research and realtime lookups."""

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
            role_instructions=RESEARCH_PERSONA_SECTIONS + RESEARCH_ROLE,
            memory_context=memory_context,
        )

        kwargs: dict[str, Any] = {
            "instructions": instructions,
            "tools": build_research_session_tools(),
        }
        if chat_ctx is not None:
            kwargs["chat_ctx"] = copy_chat_for_handoff(chat_ctx)

        super().__init__(**kwargs)

    async def on_enter(self) -> None:
        self._task_manager.bind_session(self.session)
        self._reminder_manager.bind_session(self.session)
        await self.session.generate_reply(
            instructions=RESEARCH_ON_ENTER,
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
    async def transfer_to_apps(self, context: RunContext):
        """Transfer to Apps mode for connected application actions."""

        from src.agents.apps import AppsAgent

        return (
            AppsAgent(
                chat_ctx=self.chat_ctx,
                action_gate=self._action_gate,
                task_manager=self._task_manager,
                reminder_manager=self._reminder_manager,
                memory_context=self._memory_context,
                session_state=self._session_state,
            ),
            "Switching to apps mode",
        )
