"""Confirmation tools exposed to the LLM."""

from __future__ import annotations

import logging

from livekit.agents import RunContext, function_tool

logger = logging.getLogger("agent-Jinx_3932")


class SafetyToolsMixin:
    """Requires ``self._action_gate`` (set by DefaultAgent)."""

    @function_tool
    async def jinx_confirm_pending_action(
        self,
        context: RunContext,
        confirmation_token: str,
    ) -> str:
        """
        Confirm a pending consequential action after the user clearly agrees.

        Only call this when the user has explicitly approved the pending action.
        After confirmation, retry the original tool with the same arguments.
        """

        gate = getattr(self, "_action_gate", None)
        if gate is None:
            return "Safety gate is unavailable."

        logger.info("[Jinx Safety] confirm token=%s", confirmation_token)
        return gate.confirm(confirmation_token)

    @function_tool
    async def jinx_cancel_pending_action(
        self,
        context: RunContext,
        confirmation_token: str,
    ) -> str:
        """
        Cancel a pending consequential action when the user declines.
        """

        gate = getattr(self, "_action_gate", None)
        if gate is None:
            return "Safety gate is unavailable."

        logger.info("[Jinx Safety] cancel token=%s", confirmation_token)
        return gate.cancel(confirmation_token)

    @function_tool
    async def jinx_list_pending_actions(
        self,
        context: RunContext,
    ) -> str:
        """List consequential actions waiting for user confirmation."""

        gate = getattr(self, "_action_gate", None)
        if gate is None:
            return "Safety gate is unavailable."

        pending = gate.list_pending()
        if not pending:
            return "There are no pending actions waiting for confirmation."

        lines = [f"token={item.token}: {item.summary}" for item in pending]
        return "Pending actions:\n" + "\n".join(lines)
