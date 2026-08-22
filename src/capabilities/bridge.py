"""Attach LiveKit RPC + participant attributes to capability registration."""

from __future__ import annotations

import json
import logging
from typing import Any

from src.capabilities.apply import apply_registration
from src.capabilities.ingest import RPC_METHOD, ingest_and_apply, ingest_attributes
from src.tools.registry import prune_disabled_tools

logger = logging.getLogger("agent-Jinx_3932")


def attach_capability_bridge(ctx: Any, session: Any) -> None:
    """
    Frontend can register capabilities two ways:

    1. LiveKit RPC method ``jinx.registerCapability`` with a JSON payload
    2. Participant attributes ``jinx.cap.<kind>`` (JSON) or ``jinx.cap.bundle``
    """

    room = getattr(ctx, "room", None)
    if room is None:
        return

    async def refresh() -> None:
        agent = getattr(session, "current_agent", None)
        if agent is not None:
            await prune_disabled_tools(agent)

    local = getattr(room, "local_participant", None)
    if local is not None and hasattr(local, "register_rpc_method"):

        async def handle_register(data: Any) -> str:
            payload = getattr(data, "payload", None) or ""
            logger.info("[Jinx Capabilities] RPC register from frontend")
            applied = ingest_and_apply(payload)
            await refresh()
            return json.dumps(
                {
                    "ok": bool(applied),
                    "applied": [
                        {
                            "kind": item.kind,
                            "usable": item.usable,
                            "reason": item.reason,
                        }
                        for item in applied
                    ],
                }
            )

        try:
            local.register_rpc_method(RPC_METHOD)(handle_register)
        except TypeError:
            local.register_rpc_method(RPC_METHOD, handle_register)

    def on_attributes_changed(changed_attrs: dict[str, str], participant: Any) -> None:
        try:
            records = ingest_attributes(
                dict(getattr(participant, "attributes", {}) or {})
            )
            for record in records:
                apply_registration(record)
            if records:
                logger.info(
                    "[Jinx Capabilities] attributes updated kinds=%s",
                    [item.kind for item in records],
                )
        except Exception:
            logger.warning("[Jinx Capabilities] attribute ingest failed", exc_info=True)

    try:
        room.on("participant_attributes_changed", on_attributes_changed)
    except Exception:
        logger.debug("[Jinx Capabilities] could not listen for attribute changes")

        for rp in list(getattr(room, "remote_participants", {}).values()):
            try:
                records = ingest_attributes(dict(getattr(rp, "attributes", {}) or {}))
                for record in records:
                    apply_registration(record)
            except Exception:
                logger.debug("[Jinx Capabilities] skip existing participant attributes")
