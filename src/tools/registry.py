"""
Tool registry for Jinx capabilities.

Phase 3: different session tool packs per agent role.
"""

from __future__ import annotations

from typing import Any

from livekit.agents.beta.tools import EndCallTool

from src.safety.gate import ActionGate
from src.tools.composio import build_composio_toolset


class ToolRegistry:
    """Simple registry used to assemble tools without hard-coding in agents."""

    def __init__(self) -> None:
        self._tools: list[Any] = []

    def register(self, tool: Any) -> Any:
        self._tools.append(tool)
        return tool

    def extend(self, tools: list[Any]) -> None:
        self._tools.extend(tools)

    def all(self) -> list[Any]:
        return list(self._tools)


def _end_call_tool() -> EndCallTool:
    return EndCallTool(
        extra_description="",
        end_instructions="Thank the user for their time and say goodbye.",
        delete_room=False,
    )


def build_companion_session_tools() -> list[Any]:
    """Companion: EndCall only. Native tools come from mixins."""

    registry = ToolRegistry()
    registry.register(_end_call_tool())
    return registry.all()


def build_research_session_tools() -> list[Any]:
    """Research: EndCall only. Realtime/memory tools come from mixins."""

    registry = ToolRegistry()
    registry.register(_end_call_tool())
    return registry.all()


def build_apps_session_tools(gate: ActionGate | None = None) -> list[Any]:
    """Apps: EndCall + safety-gated Composio MCP."""

    action_gate = gate or ActionGate()
    registry = ToolRegistry()
    registry.register(_end_call_tool())

    composio = build_composio_toolset(gate=action_gate)
    if composio is not None:
        registry.register(composio)

    return registry.all()


def build_session_tools(gate: ActionGate | None = None) -> list[Any]:
    """
    Backward-compatible full tool pack (companion+apps style).

    Prefer role-specific builders for new agents.
    """

    return build_apps_session_tools(gate=gate)


COMPUTER_TOOL_NAMES = (
    "jinx_list_allowed_computer_roots",
    "jinx_list_directory",
    "jinx_read_local_file",
    "jinx_open_local_path",
    "jinx_open_allowed_app",
    "jinx_copy_local_path",
    "jinx_move_local_path",
    "jinx_delete_local_path",
    "jinx_rename_local_path",
)

DEVICE_TOOL_NAMES = (
    "jinx_list_devices",
    "jinx_get_device_state",
    "jinx_call_device_service",
)


def disabled_tool_names() -> set[str]:
    """Names of tools whose underlying feature is switched off."""

    from src.computer import config as computer_config
    from src.devices import config as devices_config

    disabled: set[str] = set()
    if not computer_config.COMPUTER_ENABLED:
        disabled.update(COMPUTER_TOOL_NAMES)
    if not devices_config.HA_ENABLED:
        disabled.update(DEVICE_TOOL_NAMES)
    return disabled


def enabled_tools(tools: list[Any]) -> list[Any]:
    """
    Filter out tools whose underlying feature is switched off.

    Their schemas would otherwise be sent on every request only to answer
    "that isn't enabled", which costs latency and muddies tool selection.
    """

    disabled = disabled_tool_names()
    if not disabled:
        return list(tools)

    kept = []
    for tool in tools:
        info = getattr(tool, "info", None)
        name = getattr(info, "name", None) if info is not None else None
        if name in disabled:
            continue
        kept.append(tool)

    return kept


async def prune_disabled_tools(agent: Any) -> None:
    """Apply :func:`enabled_tools` to an agent that is entering a session.

    Keep a snapshot of the original tool list so a later frontend
    registration can put computer/device tools back.
    """

    if not hasattr(agent, "_all_tools"):
        agent._all_tools = list(agent.tools)
    kept = enabled_tools(agent._all_tools)
    await agent.update_tools(kept)


COMPANION_TOOL_NAMES = (
    "jinx_recall",
    "jinx_browse_memories",
    "jinx_review_memory",
    "jinx_remember",
    "jinx_set_memory_expiry",
    "jinx_purge_expired_memories",
    "jinx_forget",
    "jinx_get_current_time",
    "jinx_get_weather",
    "jinx_get_live_crypto_price",
    "jinx_get_live_market_quote",
    "jinx_set_home_location",
    "jinx_get_home_location",
    "jinx_clear_home_location",
    "jinx_list_allowed_computer_roots",
    "jinx_list_directory",
    "jinx_read_local_file",
    "jinx_open_local_path",
    "jinx_open_allowed_app",
    "jinx_copy_local_path",
    "jinx_move_local_path",
    "jinx_delete_local_path",
    "jinx_rename_local_path",
    "jinx_list_devices",
    "jinx_get_device_state",
    "jinx_call_device_service",
    "jinx_set_reminder",
    "jinx_list_reminders",
    "jinx_cancel_reminder",
    "jinx_confirm_pending_action",
    "jinx_cancel_pending_action",
    "jinx_list_pending_actions",
    "jinx_start_background_research",
    "jinx_list_background_tasks",
    "jinx_get_background_task_status",
    "jinx_cancel_background_task",
    "jinx_capability_status",
    "transfer_to_research",
    "transfer_to_apps",
)

RESEARCH_TOOL_NAMES = (
    "jinx_recall",
    "jinx_browse_memories",
    "jinx_review_memory",
    "jinx_remember",
    "jinx_set_memory_expiry",
    "jinx_purge_expired_memories",
    "jinx_forget",
    "jinx_get_current_time",
    "jinx_set_home_location",
    "jinx_get_home_location",
    "jinx_clear_home_location",
    "jinx_set_reminder",
    "jinx_list_reminders",
    "jinx_cancel_reminder",
    "jinx_search_web",
    "jinx_read_webpage",
    "jinx_get_weather",
    "jinx_get_live_crypto_price",
    "jinx_get_live_market_quote",
    "jinx_start_background_research",
    "jinx_list_background_tasks",
    "jinx_get_background_task_status",
    "jinx_cancel_background_task",
    "jinx_capability_status",
    "transfer_to_companion",
    "transfer_to_apps",
)

APPS_TOOL_NAMES = (
    "jinx_recall",
    "jinx_browse_memories",
    "jinx_review_memory",
    "jinx_remember",
    "jinx_set_memory_expiry",
    "jinx_purge_expired_memories",
    "jinx_forget",
    "jinx_list_devices",
    "jinx_get_device_state",
    "jinx_call_device_service",
    "jinx_set_reminder",
    "jinx_list_reminders",
    "jinx_cancel_reminder",
    "jinx_confirm_pending_action",
    "jinx_cancel_pending_action",
    "jinx_list_pending_actions",
    "jinx_capability_status",
    "transfer_to_companion",
    "transfer_to_research",
)
