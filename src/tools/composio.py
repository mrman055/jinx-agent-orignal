"""Optional Composio MCP toolset builder (safety-gated)."""

from __future__ import annotations

import logging
import os
from typing import Any

from livekit.agents import mcp

from src.config import COMPOSIO_API_KEY, COMPOSIO_MCP_URL
from src.safety.gate import ActionGate
from src.safety.guard import SafetyGuardedMCPToolset
from src.tool_payloads import compact_mcp_tool_result

logger = logging.getLogger("agent-Jinx_3932")

# Empty / all / * means do not pass allowed_tools to MCPServerHTTP, so every
# tool the Composio MCP server exposes is loaded. Restrict in the Composio
# developer account, or set COMPOSIO_ALLOWED_TOOLS to a comma-separated list.
# https://docs.livekit.io/agents/logic/tools/mcp/#server-level-filtering
_ALL_SENTINELS = frozenset({"*", "all"})


def resolve_composio_allowed_tools(raw: str | None = None) -> list[str] | None:
    """
    Resolve an optional local Composio tool filter.

    Empty, ``all``, or ``*`` loads every tool from the MCP server. A
    comma-separated list is the only in-agent restrict.
    """

    text = (raw if raw is not None else os.getenv("COMPOSIO_ALLOWED_TOOLS", "")).strip()
    if not text or text.lower() in _ALL_SENTINELS:
        return None
    return [item.strip() for item in text.split(",") if item.strip()]


def build_composio_toolset(gate: ActionGate | None = None) -> Any | None:
    """
    Return a safety-guarded MCPToolset when Composio is configured.

    Consequential tools require ActionGate confirmation before execution.
    Tool names are filtered with MCPServerHTTP.allowed_tools
    (https://docs.livekit.io/agents/logic/tools/mcp/).
    """

    if not (COMPOSIO_MCP_URL and COMPOSIO_API_KEY):
        return None

    allowed_tools = resolve_composio_allowed_tools()
    if allowed_tools:
        logger.info("Composio MCP tool filtering enabled: %s", allowed_tools)
    else:
        logger.info("Composio MCP tool filtering disabled: loading every MCP tool")

    composio_kwargs: dict[str, Any] = {
        "url": COMPOSIO_MCP_URL,
        "headers": {
            "x-api-key": COMPOSIO_API_KEY,
            "Accept": "application/json, text/event-stream",
        },
    }

    if allowed_tools:
        composio_kwargs["allowed_tools"] = allowed_tools

    composio_kwargs["tool_result_resolver"] = compact_mcp_tool_result

    action_gate = gate or ActionGate()

    return SafetyGuardedMCPToolset(
        gate=action_gate,
        toolset_id="Jinx3932-Composio",
        mcp_server=mcp.MCPServerHTTP(**composio_kwargs),
        # Re-applied locally so the allowlist holds even if the MCP server
        # ignores the allowed_tools hint.
        allowed_tools=allowed_tools,
    )
