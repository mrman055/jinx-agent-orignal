"""Smart-home device tools for Jinx (mixin)."""

from __future__ import annotations

import logging

from livekit.agents import RunContext, function_tool

from src.devices.service import get_device_service

logger = logging.getLogger("agent-Jinx_3932")


class DeviceToolsMixin:
    """Home Assistant / smart-home tools (opt-in via env)."""

    @function_tool
    async def jinx_list_devices(
        self,
        context: RunContext,
    ) -> str:
        """
        List allowlisted smart-home devices from Home Assistant.

        Only works when JINX_HA_ENABLED is on with a valid URL and token.
        """

        logger.info("[Jinx Devices] list")
        return await get_device_service().list_devices()

    @function_tool
    async def jinx_get_device_state(
        self,
        context: RunContext,
        entity_id: str,
    ) -> str:
        """Get the current state of one smart-home entity (for example light.kitchen)."""

        logger.info("[Jinx Devices] get %s", entity_id)
        return await get_device_service().get_device(entity_id)

    @function_tool
    async def jinx_call_device_service(
        self,
        context: RunContext,
        domain: str,
        service: str,
        entity_id: str,
    ) -> str:
        """
        Call a smart-home service such as light.turn_on.

        Requires safety confirmation. Domain must be on JINX_HA_ALLOWED_DOMAINS.
        """

        gate = getattr(self, "_action_gate", None)
        arguments = {
            "domain": domain,
            "service": service,
            "entity_id": entity_id,
        }
        if gate is not None:
            block = gate.require_confirmation(
                "jinx_call_device_service",
                arguments,
            )
            if block is not None:
                return block

        logger.info(
            "[Jinx Devices] call %s.%s entity=%s",
            domain,
            service,
            entity_id,
        )
        result = await get_device_service().call_service(
            domain,
            service,
            entity_id,
        )
        if gate is not None and result.lower().startswith("ok"):
            gate._audit_log("executed", "jinx_call_device_service", arguments)
        return result
