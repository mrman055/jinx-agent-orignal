"""Companion agent — conversation, memory, routing, and background tasks."""

from __future__ import annotations

from typing import Any

from livekit.agents import Agent, RunContext, function_tool, llm

from src.agent_instructions import COMPANION_RETURN, COMPANION_ROLE
from src.agents.context import (
    build_agent_instructions,
    copy_chat_for_handoff,
    resolve_action_gate,
)
from src.agents.session_state import SessionState
from src.agents.turn_policy import TurnPolicyMixin
from src.greeting import build_companion_greet, spoken_companion_greeting
from src.proactive import ReminderManager, resolve_reminder_manager
from src.safety import ActionGate, SafetyToolsMixin
from src.tasks import TaskManager, TaskStatus, TaskToolsMixin, resolve_task_manager
from src.thinking import SIMPLE_PLAN
from src.tools.capability_tools import CapabilityToolsMixin
from src.tools.computer_tools import ComputerToolsMixin
from src.tools.device_tools import DeviceToolsMixin
from src.tools.location_tools import LocationToolsMixin
from src.tools.memory_tools import MemoryToolsMixin
from src.tools.proactive_tools import ProactiveToolsMixin
from src.tools.realtime_tools import (
    CryptoToolsMixin,
    MarketToolsMixin,
    TimeToolsMixin,
    WeatherToolsMixin,
)
from src.tools.registry import build_companion_session_tools, prune_disabled_tools


class CompanionAgent(
    TurnPolicyMixin,
    TaskToolsMixin,
    SafetyToolsMixin,
    MemoryToolsMixin,
    LocationToolsMixin,
    ComputerToolsMixin,
    DeviceToolsMixin,
    ProactiveToolsMixin,
    CapabilityToolsMixin,
    TimeToolsMixin,
    WeatherToolsMixin,
    CryptoToolsMixin,
    MarketToolsMixin,
    Agent,
):
    """Primary Jinx persona: chat, memory, background jobs, and handoffs."""

    _pending_turn = SIMPLE_PLAN

    def __init__(
        self,
        *,
        instructions: str | None = None,
        chat_ctx: llm.ChatContext | None = None,
        action_gate: ActionGate | None = None,
        task_manager: TaskManager | None = None,
        reminder_manager: ReminderManager | None = None,
        memory_context: str = "",
        greet_on_enter: bool = True,
        session_state: SessionState | None = None,
    ) -> None:
        self._action_gate = resolve_action_gate(action_gate)
        self._task_manager = resolve_task_manager(task_manager)
        self._reminder_manager = resolve_reminder_manager(reminder_manager)
        self._memory_context = memory_context
        self._greet_on_enter = greet_on_enter
        self._session_state = session_state or SessionState()

        if instructions is None:
            instructions = build_agent_instructions(
                role_instructions=COMPANION_ROLE,
                memory_context=memory_context,
                persona="full",
            )
        elif "COMPANION MODE" not in instructions:
            instructions = instructions + COMPANION_ROLE
            if "SAFETY AND CONFIRMATION" not in instructions:
                from src.agent_instructions import SAFETY_INSTRUCTIONS

                instructions = instructions + SAFETY_INSTRUCTIONS

        kwargs: dict[str, Any] = {
            "instructions": instructions,
            "tools": build_companion_session_tools(),
        }
        if chat_ctx is not None:
            kwargs["chat_ctx"] = copy_chat_for_handoff(chat_ctx)

        super().__init__(**kwargs)

    async def on_enter(self) -> None:
        await prune_disabled_tools(self)
        self._task_manager.bind_session(self.session)
        self._reminder_manager.bind_session(self.session)

        _, missed = await self._reminder_manager.restore()
        waiting_tasks = await self._task_manager.restore()

        if not self._greet_on_enter:
            await self.session.generate_reply(
                instructions=COMPANION_RETURN,
                allow_interruptions=True,
            )
            if missed:
                await self._reminder_manager.announce_missed(missed)
            if waiting_tasks:
                await self._task_manager.announce_waiting(waiting_tasks)
            return

        # Groq paraphrases greeting briefs ("no tasks…"). Speak the empty
        # wake line verbatim; only LLM the brief when work is waiting.
        exact = spoken_companion_greeting(
            waiting_tasks=waiting_tasks,
            missed_reminders=missed,
        )
        if exact:
            await self.session.say(exact, allow_interruptions=True)
        else:
            greet = build_companion_greet(
                waiting_tasks=waiting_tasks,
                missed_reminders=missed,
            )
            await self.session.generate_reply(
                instructions=greet,
                allow_interruptions=True,
            )
        for item in waiting_tasks:
            if item.status is TaskStatus.COMPLETED:
                await self._task_manager.mark_announced(item.id)

    @function_tool
    async def transfer_to_research(self, context: RunContext):
        """
        Transfer to Research mode for live web search, webpage reading,
        or other multi-step realtime investigation.
        """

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

    @function_tool
    async def transfer_to_apps(self, context: RunContext):
        """
        Transfer to Apps mode for connected applications via Composio
        (email, messaging, Spotify, and other authorized apps).
        """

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
