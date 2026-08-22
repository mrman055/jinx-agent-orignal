"""Opt-in home location tools for Jinx (mixin)."""

from __future__ import annotations

import logging

from livekit.agents import RunContext, function_tool

from src import location as location_store
from src.storage.db import run_db

logger = logging.getLogger("agent-Jinx_3932")


class LocationToolsMixin:
    """Home-location preference tools."""

    @function_tool
    async def jinx_set_home_location(
        self,
        context: RunContext,
        label: str,
        query: str = "",
        notes: str = "",
    ) -> str:
        """
        Save the user's opt-in home / default location.

        Only use when the user clearly wants Jinx to remember where they are
        based for weather and nearby help. `query` should be a city or place
        name suitable for weather lookup (defaults to label).
        """

        logger.info("[Jinx Location] set home label=%s query=%s", label, query)
        try:
            return await run_db(
                location_store.set_home_location,
                label=label,
                query=query,
                notes=notes,
            )
        except Exception as exc:
            logger.exception("Home location save failed")
            return f"I couldn't save your home location. Error: {exc}"

    @function_tool
    async def jinx_get_home_location(
        self,
        context: RunContext,
    ) -> str:
        """Return the saved opt-in home location, if any."""

        try:
            home = await run_db(location_store.get_home_location)
            if not home:
                return (
                    "No home location is saved yet. The user can set one with "
                    "jinx_set_home_location when they want opt-in location help."
                )
            notes = f" Notes: {home['notes']}" if home.get("notes") else ""
            return (
                f"Saved home location: {home['label']} "
                f"(lookup: {home['query']}).{notes}"
            )
        except Exception as exc:
            logger.exception("Home location read failed")
            return f"I couldn't read the home location. Error: {exc}"

    @function_tool
    async def jinx_clear_home_location(
        self,
        context: RunContext,
    ) -> str:
        """
        Clear the saved home location.

        Requires safety confirmation. Only use when the user asks to remove it.
        """

        gate = getattr(self, "_action_gate", None)
        if gate is not None:
            block = gate.require_confirmation("jinx_clear_home_location", {})
            if block is not None:
                return block

        try:
            deleted = await run_db(location_store.clear_home_location)
            if gate is not None:
                gate._audit_log("executed", "jinx_clear_home_location", {})
            if deleted:
                return "Home location cleared."
            return "There was no home location saved."
        except Exception as exc:
            logger.exception("Home location clear failed")
            return f"I couldn't clear the home location. Error: {exc}"
