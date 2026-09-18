"""Composio toolkit catalog and connected-account sync for the JONX Integrations UI."""

from __future__ import annotations

import logging
import os
import time
from typing import Any

logger = logging.getLogger("agent-Jinx_3932")

COMPOSIO_BASE_URL = "https://backend.composio.dev"

# Mirrors the built-in list from JONX Express so the UI renders logos/names offline.
BUILTIN_TOOLKITS: list[dict[str, Any]] = [
    {
        "id": "github",
        "name": "GitHub",
        "description": "Manage repositories, pull requests, issues, commits, and code reviews.",
        "category": "developer",
        "categories": ["developer", "devops"],
        "auth_scheme": "OAUTH2",
        "auth_schemes": ["OAUTH2"],
        "tools_count": 38,
        "logo": "https://logos.composio.dev/api/github",
    },
    {
        "id": "slack",
        "name": "Slack",
        "description": "Send channel messages, direct messages, and automate notifications.",
        "category": "communication",
        "categories": ["communication"],
        "auth_scheme": "OAUTH2",
        "auth_schemes": ["OAUTH2"],
        "tools_count": 24,
        "logo": "https://logos.composio.dev/api/slack",
    },
    {
        "id": "gmail",
        "name": "Gmail",
        "description": "Draft, send, search, and organize email threads.",
        "category": "communication",
        "categories": ["communication", "productivity"],
        "auth_scheme": "OAUTH2",
        "auth_schemes": ["OAUTH2"],
        "tools_count": 20,
        "logo": "https://logos.composio.dev/api/gmail",
    },
    {
        "id": "googlecalendar",
        "name": "Google Calendar",
        "description": "Schedule meetings, read events, and manage calendars.",
        "category": "productivity",
        "categories": ["productivity"],
        "auth_scheme": "OAUTH2",
        "auth_schemes": ["OAUTH2"],
        "tools_count": 18,
        "logo": "https://logos.composio.dev/api/googlecalendar",
    },
    {
        "id": "notion",
        "name": "Notion",
        "description": "Read and write pages, databases, and workspaces.",
        "category": "productivity",
        "categories": ["productivity", "knowledge"],
        "auth_scheme": "OAUTH2",
        "auth_schemes": ["OAUTH2"],
        "tools_count": 32,
        "logo": "https://logos.composio.dev/api/notion",
    },
    {
        "id": "linear",
        "name": "Linear",
        "description": "Track issues, cycles, and engineering roadmaps.",
        "category": "developer",
        "categories": ["developer", "project_management"],
        "auth_scheme": "OAUTH2",
        "auth_schemes": ["OAUTH2"],
        "tools_count": 15,
        "logo": "https://logos.composio.dev/api/linear",
    },
    {
        "id": "spotify",
        "name": "Spotify",
        "description": "Control playback and manage playlists.",
        "category": "media",
        "categories": ["media", "entertainment"],
        "auth_scheme": "OAUTH2",
        "auth_schemes": ["OAUTH2"],
        "tools_count": 16,
        "logo": "https://logos.composio.dev/api/spotify",
    },
    {
        "id": "googledrive",
        "name": "Google Drive",
        "description": "Upload, download, search, and manage files.",
        "category": "productivity",
        "categories": ["productivity", "storage"],
        "auth_scheme": "OAUTH2",
        "auth_schemes": ["OAUTH2"],
        "tools_count": 22,
        "logo": "https://logos.composio.dev/api/googledrive",
    },
    {
        "id": "figma",
        "name": "Figma",
        "description": "Inspect design files and export assets.",
        "category": "design",
        "categories": ["design", "developer"],
        "auth_scheme": "OAUTH2",
        "auth_schemes": ["OAUTH2"],
        "tools_count": 11,
        "logo": "https://logos.composio.dev/api/figma",
    },
    {
        "id": "stripe",
        "name": "Stripe",
        "description": "Inspect subscriptions, charges, and invoices.",
        "category": "finance",
        "categories": ["finance", "e-commerce"],
        "auth_scheme": "API_KEY",
        "auth_schemes": ["API_KEY"],
        "tools_count": 23,
        "logo": "https://logos.composio.dev/api/stripe",
    },
]

_toolkits_cache: list[dict[str, Any]] | None = None
_toolkits_fetched_at = 0.0


def composio_api_key() -> str:
    return (os.getenv("COMPOSIO_API_KEY") or "").strip()


def composio_user_id() -> str:
    # Must match COMPOSIO_MCP_URL's user_id so UI OAuth and voice MCP share accounts.
    return (os.getenv("COMPOSIO_USER_ID") or "derri-main").strip() or "derri-main"


def _normalize_toolkit(raw: dict[str, Any]) -> dict[str, Any]:
    slug = str(raw.get("slug") or raw.get("id") or "").lower().strip()
    auth_schemes = raw.get("auth_schemes") or [raw.get("auth_scheme") or "OAUTH2"]
    if not isinstance(auth_schemes, list):
        auth_schemes = [str(auth_schemes)]
    categories = raw.get("categories") or [raw.get("category") or "tools"]
    if not isinstance(categories, list):
        categories = [str(categories)]
    return {
        "id": slug,
        "name": raw.get("name") or slug.replace("_", " ").title(),
        "description": raw.get("description")
        or f"Connect and automate {raw.get('name') or slug} via Composio.",
        "logo": raw.get("logo") or f"https://logos.composio.dev/api/{slug}",
        "category": categories[0] if categories else "tools",
        "categories": categories,
        "auth_scheme": str(auth_schemes[0] or "OAUTH2").upper(),
        "auth_schemes": [str(item).upper() for item in auth_schemes],
        "tools_count": raw.get("actions_count") or raw.get("tools_count") or 12,
    }


async def fetch_toolkits() -> list[dict[str, Any]]:
    """Return Composio toolkit catalog for the Integrations browse grid."""

    global _toolkits_cache, _toolkits_fetched_at

    now = time.time()
    if _toolkits_cache and now - _toolkits_fetched_at < 600:
        return list(_toolkits_cache)

    api_key = composio_api_key()
    combined = list(BUILTIN_TOOLKITS)
    if api_key:
        try:
            from aiohttp import ClientSession

            headers = {"x-api-key": api_key, "Content-Type": "application/json"}
            async with ClientSession() as session:
                async with session.get(
                    f"{COMPOSIO_BASE_URL}/api/v3/toolkits",
                    headers=headers,
                    timeout=15,
                ) as response:
                    if response.status == 200:
                        data = await response.json()
                        raw_list = (
                            data
                            if isinstance(data, list)
                            else data.get("items") or data.get("data") or []
                        )
                        if isinstance(raw_list, list) and raw_list:
                            mapped = [_normalize_toolkit(item) for item in raw_list if item]
                            slug_set = {item["id"] for item in mapped}
                            combined = mapped + [
                                item for item in BUILTIN_TOOLKITS if item["id"] not in slug_set
                            ]
        except Exception:
            logger.warning("[Composio] toolkit catalog fetch failed", exc_info=True)

    _toolkits_cache = combined
    _toolkits_fetched_at = now
    return list(combined)


async def _fetch_connected_accounts(api_key: str, user_id: str) -> list[dict[str, Any]]:
    from aiohttp import ClientSession

    headers = {"x-api-key": api_key, "Content-Type": "application/json"}
    urls = [
        f"{COMPOSIO_BASE_URL}/api/v3/connected_accounts?user_ids={user_id}",
        f"{COMPOSIO_BASE_URL}/api/v3/connected_accounts",
    ]
    async with ClientSession() as session:
        for url in urls:
            try:
                async with session.get(url, headers=headers, timeout=15) as response:
                    if response.status != 200:
                        continue
                    data = await response.json()
                    raw_list = (
                        data if isinstance(data, list) else data.get("items") or data.get("data") or []
                    )
                    if isinstance(raw_list, list) and raw_list:
                        return raw_list
            except Exception:
                logger.debug("[Composio] connected_accounts fetch failed for %s", url)
    return []


async def fetch_connected_integrations() -> list[dict[str, Any]]:
    """Shape Composio connected accounts the Integrations view expects (raw JSON array)."""

    api_key = composio_api_key()
    if not api_key:
        return []

    user_id = composio_user_id()
    catalog = await fetch_toolkits()
    raw_accounts = await _fetch_connected_accounts(api_key, user_id)

    def _active(item: dict[str, Any]) -> bool:
        status = str(item.get("status") or "").lower()
        return status in {"active", "connected", "initialized"}

    def _sort_key(item: dict[str, Any]) -> tuple[int, float]:
        active_rank = 0 if _active(item) else 1
        raw_ts = item.get("createdAt") or item.get("created_at") or item.get("connected_at")
        if isinstance(raw_ts, (int, float)):
            ts = float(raw_ts)
        elif isinstance(raw_ts, str) and raw_ts:
            try:
                from datetime import datetime

                ts = datetime.fromisoformat(raw_ts.replace("Z", "+00:00")).timestamp()
            except ValueError:
                ts = 0.0
        else:
            ts = 0.0
        return (active_rank, -ts)

    sorted_accounts = sorted(raw_accounts, key=_sort_key)

    seen: set[str] = set()
    connected: list[dict[str, Any]] = []
    for account in sorted_accounts:
        toolkit_slug = str(
            account.get("toolkit", {}).get("slug")
            if isinstance(account.get("toolkit"), dict)
            else account.get("toolkit_slug")
            or account.get("appName")
            or account.get("app_name")
            or account.get("provider")
            or ""
        ).lower().strip()
        if not toolkit_slug or toolkit_slug in seen or not _active(account):
            continue
        seen.add(toolkit_slug)
        toolkit_config = next((item for item in catalog if item["id"] == toolkit_slug), None)
        display_name = (toolkit_config or {}).get("name") or toolkit_slug.replace("_", " ").title()
        connected.append(
            {
                "id": account.get("id") or f"conn_{toolkit_slug}",
                "composio_toolkit": toolkit_slug,
                "provider": toolkit_slug,
                "status": "connected",
                "auth_type": str(
                    account.get("authScheme")
                    or account.get("auth_scheme")
                    or (toolkit_config or {}).get("auth_scheme")
                    or "oauth"
                ).lower(),
                "connected_at": account.get("createdAt")
                or account.get("created_at")
                or account.get("connected_at"),
                "account_name": account.get("accountIdentifier")
                or account.get("userName")
                or account.get("email")
                or display_name,
                "raw_account_id": account.get("id"),
                "is_active": True,
            }
        )
    return connected
