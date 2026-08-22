"""Facade for smart-home device operations."""

from __future__ import annotations

import logging
from typing import Any

from src.devices import config as devices_config
from src.devices.base import DeviceAdapter, DeviceState
from src.devices.home_assistant import HomeAssistantAdapter

logger = logging.getLogger("agent-Jinx_3932")


class DeviceService:
    """Permissioned wrapper around an optional device adapter."""

    def __init__(
        self,
        *,
        adapter: DeviceAdapter | None,
        enabled: bool,
    ) -> None:
        self.adapter = adapter
        self.enabled = enabled

    def _disabled_message(self) -> str:
        return (
            "Smart-home device access is not enabled. Vander saves the Home "
            "Assistant URL and token in the Jinx dashboard "
            "(http://127.0.0.1:8788). Do not speak the token."
        )

    async def list_devices(self, *, limit: int = 40) -> str:
        if not self.enabled or self.adapter is None:
            return self._disabled_message()

        try:
            states = await self.adapter.list_states()
        except PermissionError as exc:
            return str(exc)
        except Exception as exc:
            logger.exception("Device list failed")
            return f"I couldn't list devices right now. Error: {exc}"

        if not states:
            return "No allowlisted devices were found."

        limit = max(1, min(int(limit), 100))
        lines = [
            f"- {item.friendly_name} ({item.entity_id}): {item.state}"
            for item in states[:limit]
        ]
        return "Smart-home devices:\n" + "\n".join(lines)

    async def get_device(self, entity_id: str) -> str:
        if not self.enabled or self.adapter is None:
            return self._disabled_message()

        entity_id = str(entity_id or "").strip()
        if not entity_id:
            return "I need a device entity id such as light.kitchen."

        try:
            item = await self.adapter.get_state(entity_id)
        except PermissionError as exc:
            return str(exc)
        except Exception as exc:
            logger.exception("Device get failed")
            return f"I couldn't read that device. Error: {exc}"

        if item is None:
            return (
                f"I couldn't find allowlisted device '{entity_id}', "
                "or it is outside the configured domain allowlist."
            )

        return _format_device(item)

    async def call_service(
        self,
        domain: str,
        service: str,
        entity_id: str,
        data: dict[str, Any] | None = None,
    ) -> str:
        if not self.enabled or self.adapter is None:
            return self._disabled_message()

        domain = str(domain or "").strip().lower()
        service = str(service or "").strip().lower()
        entity_id = str(entity_id or "").strip()

        if not domain or not service or not entity_id:
            return "I need domain, service, and entity_id for a device action."

        try:
            return await self.adapter.call_service(
                domain,
                service,
                entity_id,
                data=data,
            )
        except PermissionError as exc:
            return str(exc)
        except Exception as exc:
            logger.exception("Device service call failed")
            return f"I couldn't control that device. Error: {exc}"


def _format_device(item: DeviceState) -> str:
    return (
        f"{item.friendly_name} ({item.entity_id}) is {item.state} "
        f"[domain={item.domain}]."
    )


def build_default_device_service() -> DeviceService:
    """Build the process-default device service from environment."""

    if not devices_config.HA_ENABLED:
        return DeviceService(adapter=None, enabled=False)

    if not devices_config.HA_URL or not devices_config.HA_TOKEN:
        logger.warning(
            "JINX_HA_ENABLED is true but JINX_HA_URL or JINX_HA_TOKEN is missing."
        )
        return DeviceService(adapter=None, enabled=False)

    adapter = HomeAssistantAdapter(
        base_url=devices_config.HA_URL,
        token=devices_config.HA_TOKEN,
        allowed_domains=devices_config.HA_ALLOWED_DOMAINS,
    )
    return DeviceService(adapter=adapter, enabled=True)


_DEFAULT_SERVICE: DeviceService | None = None


def get_device_service() -> DeviceService:
    global _DEFAULT_SERVICE
    if _DEFAULT_SERVICE is None:
        _DEFAULT_SERVICE = build_default_device_service()
    return _DEFAULT_SERVICE


def reset_device_service_cache() -> None:
    """Test helper to rebuild the default service after env changes."""

    global _DEFAULT_SERVICE
    _DEFAULT_SERVICE = None
