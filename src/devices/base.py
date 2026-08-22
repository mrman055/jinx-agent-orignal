"""Shared device models for smart-home adapters."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class DeviceState:
    entity_id: str
    state: str
    domain: str
    friendly_name: str = ""
    attributes: dict[str, Any] = field(default_factory=dict)


class DeviceAdapter(Protocol):
    """Minimal async adapter contract for smart-home backends."""

    async def list_states(self) -> list[DeviceState]: ...

    async def get_state(self, entity_id: str) -> DeviceState | None: ...

    async def call_service(
        self,
        domain: str,
        service: str,
        entity_id: str,
        data: dict[str, Any] | None = None,
    ) -> str: ...
