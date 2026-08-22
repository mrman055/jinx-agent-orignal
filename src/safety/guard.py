"""Wrap MCP / raw tools so consequential calls pass through ActionGate."""

from __future__ import annotations

import inspect
import logging
from typing import Any

from livekit.agents import RunContext, function_tool, mcp
from livekit.agents.llm.tool_context import RawFunctionTool

from src.safety.gate import ActionGate
from src.safety.policy import RiskLevel, classify_tool_name
from src.task_assurance import TASK_CANCELLED, slow_work
from src.tool_payloads import compact_tool_payload

logger = logging.getLogger("agent-Jinx_3932")


def _tool_name(tool: Any) -> str:
    info = getattr(tool, "info", None)
    return str(getattr(info, "name", "")) if info is not None else ""


def guard_tools(
    tools: list[Any],
    *,
    gate: ActionGate,
    allowed_tools: list[str] | None = None,
) -> list[Any]:
    """
    Apply the safety gate to a list of discovered MCP tools.

    Tools outside an explicit allowlist are dropped. Tools that cannot be
    wrapped are only kept when the policy considers them read-only, so an
    unwrappable destructive tool never reaches the model.
    """

    allowed = (
        {name.strip().lower() for name in allowed_tools if name.strip()}
        if allowed_tools
        else None
    )

    guarded: list[Any] = []
    dropped: list[str] = []

    for tool in tools:
        name = _tool_name(tool)

        if allowed is not None and name.lower() not in allowed:
            dropped.append(f"{name} (not in allowlist)")
            continue

        if isinstance(tool, RawFunctionTool):
            guarded.append(wrap_raw_tool(tool, gate))
            continue

        if classify_tool_name(name) == RiskLevel.SAFE:
            guarded.append(tool)
            continue

        dropped.append(f"{name} (unwrappable and not read-only)")

    if dropped:
        logger.warning(
            "[Jinx Safety] Dropped %s MCP tools: %s",
            len(dropped),
            ", ".join(dropped),
        )

    return guarded


def wrap_raw_tool(tool: RawFunctionTool, gate: ActionGate) -> RawFunctionTool:
    """Return a new RawFunctionTool that checks the gate before invoking.

    The wrapper must declare ``raw_arguments`` itself. Copying the original
    MCP callable's signature left that name on inspect.signature while
    get_type_hints() still saw ``*args, **kwargs``, which crashed LiveKit's
    binder with KeyError: 'raw_arguments' (Spotify/Gmail in the 21 Aug
    console session).
    """

    info = tool.info
    tool_name = info.name
    original = tool

    async def guarded(
        raw_arguments: dict[str, Any],
        context: RunContext = None,
    ) -> Any:
        payload = raw_arguments if isinstance(raw_arguments, dict) else {}
        if getattr(getattr(context, "speech_handle", None), "interrupted", False):
            return TASK_CANCELLED

        block = gate.require_confirmation(tool_name, payload)
        if block is not None:
            return block

        try:
            async with slow_work(context, tool_name):
                try:
                    result = original(raw_arguments=payload)
                except TypeError:
                    result = original(payload)
                if inspect.isawaitable(result):
                    result = await result
        except Exception as exc:
            logger.exception("[Jinx Safety] %s failed", tool_name)
            return (
                f"TOOL_FAILED: {tool_name} hit an internal error "
                f"({type(exc).__name__}). This is not proof the account is "
                "disconnected. Tell the user the check failed. Only say they "
                "need to reconnect if a tool result explicitly says "
                "unauthorized or not connected."
            )

        gate._audit_log("executed", tool_name, payload)
        return compact_tool_payload(tool_name, result)

    return function_tool(
        guarded,
        raw_schema=info.raw_schema,
        flags=info.flags,
        on_duplicate=info.on_duplicate,
        duplicate_scope=info.duplicate_scope,
    )


class SafetyGuardedMCPToolset(mcp.MCPToolset):
    """MCPToolset that wraps every discovered tool with ActionGate checks."""

    def __init__(
        self,
        *,
        gate: ActionGate,
        toolset_id: str,
        mcp_server: Any,
        allowed_tools: list[str] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(id=toolset_id, mcp_server=mcp_server, **kwargs)
        self._gate = gate
        self._allowed_tools = allowed_tools

    async def setup(self, *, reload: bool = False):  # type: ignore[override]
        await super().setup(reload=reload)
        discovered = len(self._tools)
        self._tools = guard_tools(
            list(self._tools),
            gate=self._gate,
            allowed_tools=self._allowed_tools,
        )
        logger.info(
            "[Jinx Safety] Guarded %s of %s discovered MCP tools",
            len(self._tools),
            discovered,
        )
        return self
