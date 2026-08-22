"""In-memory fake device adapter for tests."""

from __future__ import annotations

from typing import Any

from src.devices.base import DeviceState


class FakeDeviceAdapter:
    """Deterministic smart-home backend used by unit tests."""

    def __init__(
        self,
        *,
        states: list[DeviceState] | None = None,
        allowed_domains: frozenset[str] | None = None,
    ) -> None:
        self.states = {item.entity_id: item for item in (states or [])}
        self.allowed_domains = allowed_domains or frozenset(
            {"light", "switch", "scene", "climate", "fan", "cover"}
        )
        self.calls: list[tuple[str, str, str]] = []

    async def list_states(self) -> list[DeviceState]:
        return [
            item for item in self.states.values() if item.domain in self.allowed_domains
        ]

    async def get_state(self, entity_id: str) -> DeviceState | None:
        item = self.states.get(entity_id)
        if item is None:
            return None
        if item.domain not in self.allowed_domains:
            return None
        return item

    async def call_service(
        self,
        domain: str,
        service: str,
        entity_id: str,
        data: dict[str, Any] | None = None,
    ) -> str:
        domain = domain.strip().lower()
        service = service.strip().lower()
        entity_id = entity_id.strip()

        if domain not in self.allowed_domains:
            return f"Domain '{domain}' is not on the device allowlist."

        item = self.states.get(entity_id)
        if item is None:
            return f"Unknown entity '{entity_id}'."
        if item.domain != domain:
            return (
                f"Entity '{entity_id}' belongs to domain '{item.domain}', "
                f"not '{domain}'."
            )

        self.calls.append((domain, service, entity_id))

        if service in {"turn_on", "open_cover"}:
            item.state = "on" if domain != "cover" else "open"
            return f"OK: {entity_id} turned on."
        if service in {"turn_off", "close_cover"}:
            item.state = "off" if domain != "cover" else "closed"
            return f"OK: {entity_id} turned off."
        if service == "toggle":
            item.state = "off" if item.state == "on" else "on"
            return f"OK: {entity_id} toggled to {item.state}."

        return f"OK: called {domain}.{service} on {entity_id}."
