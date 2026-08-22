"""Home Assistant REST adapter (opt-in, token required)."""

from __future__ import annotations

import logging
from typing import Any

import aiohttp

from src.devices import config as devices_config
from src.devices.base import DeviceState

logger = logging.getLogger("agent-Jinx_3932")


class HomeAssistantAdapter:
    """Talks to Home Assistant's REST API with a long-lived access token."""

    def __init__(
        self,
        *,
        base_url: str,
        token: str,
        allowed_domains: frozenset[str] | None = None,
        session: aiohttp.ClientSession | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.allowed_domains = allowed_domains or devices_config.HA_ALLOWED_DOMAINS
        self._session = session

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
        }

    def _owns_session(self) -> bool:
        return self._session is None

    async def _client(self) -> aiohttp.ClientSession:
        if self._session is not None:
            return self._session
        return aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=12),
            headers=self._headers(),
        )

    @staticmethod
    def _to_state(payload: dict[str, Any]) -> DeviceState:
        entity_id = str(payload.get("entity_id", ""))
        domain = entity_id.split(".", 1)[0] if "." in entity_id else ""
        attributes = payload.get("attributes") or {}
        friendly = str(attributes.get("friendly_name") or entity_id)
        return DeviceState(
            entity_id=entity_id,
            state=str(payload.get("state", "unknown")),
            domain=domain,
            friendly_name=friendly,
            attributes=dict(attributes) if isinstance(attributes, dict) else {},
        )

    async def list_states(self) -> list[DeviceState]:
        session = await self._client()
        close = self._owns_session()
        try:
            async with session.get(f"{self.base_url}/api/states") as response:
                if response.status == 401:
                    raise PermissionError("Home Assistant rejected the access token.")
                if response.status != 200:
                    text = await response.text()
                    raise RuntimeError(
                        f"Home Assistant list failed ({response.status}): {text}"
                    )
                payload = await response.json()
        finally:
            if close:
                await session.close()

        items = [self._to_state(row) for row in payload if isinstance(row, dict)]
        return [item for item in items if item.domain in self.allowed_domains]

    async def get_state(self, entity_id: str) -> DeviceState | None:
        entity_id = entity_id.strip()
        session = await self._client()
        close = self._owns_session()
        try:
            async with session.get(
                f"{self.base_url}/api/states/{entity_id}"
            ) as response:
                if response.status == 404:
                    return None
                if response.status == 401:
                    raise PermissionError("Home Assistant rejected the access token.")
                if response.status != 200:
                    text = await response.text()
                    raise RuntimeError(
                        f"Home Assistant get failed ({response.status}): {text}"
                    )
                payload = await response.json()
        finally:
            if close:
                await session.close()

        item = self._to_state(payload)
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

        body: dict[str, Any] = {"entity_id": entity_id}
        if data:
            body.update(data)

        session = await self._client()
        close = self._owns_session()
        try:
            async with session.post(
                f"{self.base_url}/api/services/{domain}/{service}",
                json=body,
                headers=self._headers(),
            ) as response:
                if response.status == 401:
                    raise PermissionError("Home Assistant rejected the access token.")
                if response.status not in {200, 201}:
                    text = await response.text()
                    raise RuntimeError(
                        f"Home Assistant service call failed "
                        f"({response.status}): {text}"
                    )
        finally:
            if close:
                await session.close()

        return f"OK: called {domain}.{service} on {entity_id}."
