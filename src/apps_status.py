"""Configured and live Composio app status for the voice session."""

from __future__ import annotations

import logging
from typing import Any

from src.config import COMPOSIO_MCP_URL
from src.tools.composio import resolve_composio_allowed_tools

logger = logging.getLogger("agent-Jinx_3932")

# Tool-name / toolkit-slug markers → spoken labels.
# Composio uses GOOGLECALENDAR_* tools and the googlecalendar toolkit slug.
_APP_MARKERS: tuple[tuple[str, str], ...] = (
    ("spotify", "Spotify"),
    ("gmail", "Gmail"),
    ("whatsapp", "WhatsApp"),
    ("github", "GitHub"),
    ("googlecalendar", "Google Calendar"),
    ("google_calendar", "Google Calendar"),
    ("calendar", "Calendar"),
)

_TOOLKIT_LABELS: dict[str, str] = {
    "spotify": "Spotify",
    "gmail": "Gmail",
    "whatsapp": "WhatsApp",
    "github": "GitHub",
    "googlecalendar": "Google Calendar",
    "google_calendar": "Google Calendar",
    "slack": "Slack",
    "notion": "Notion",
    "linear": "Linear",
    "googledrive": "Google Drive",
    "figma": "Figma",
}


def allowed_tool_names(raw: str | None = None) -> list[str]:
    resolved = resolve_composio_allowed_tools(raw)
    return list(resolved or [])


def configured_app_labels(names: list[str] | None = None) -> list[str]:
    """Map tool names to spoken app labels. Presence means the tools are loaded."""

    blob = " ".join(names if names is not None else allowed_tool_names()).lower()
    labels: list[str] = []
    seen: set[str] = set()
    for marker, label in _APP_MARKERS:
        if marker == "calendar" and (
            "google_calendar" in blob or "googlecalendar" in blob
        ):
            continue
        if marker in blob and label not in seen:
            labels.append(label)
            seen.add(label)
    return labels


def labels_from_connected_integrations(
    connected: list[dict[str, Any]] | None,
) -> list[str]:
    """Map Composio connected-account payloads to spoken app labels."""

    labels: list[str] = []
    seen: set[str] = set()
    for item in connected or []:
        slug = str(
            item.get("composio_toolkit")
            or item.get("provider")
            or item.get("toolkit_slug")
            or ""
        ).lower().strip()
        if not slug:
            continue
        label = _TOOLKIT_LABELS.get(slug) or slug.replace("_", " ").title()
        if label not in seen:
            labels.append(label)
            seen.add(label)
    return labels


def connected_apps_note_from_labels(labels: list[str]) -> str:
    """Build the session note once spoken labels are known."""

    listed = ", ".join(labels)
    return (
        f"\n\nCONFIGURED APP CONNECTIONS THIS SESSION:\n"
        f"Vander has these Composio apps connected right now: {listed}. "
        f"If he asks whether they are available, or asks to use them, "
        f"transfer to Apps and use the tools. Do not say these apps are "
        f"not connected. Chat mode cannot call app tools directly.\n"
    )


def connected_apps_context(names: list[str] | None = None) -> str:
    """
    Session note so Jinx does not default to 'not connected'.

    Prefer ``connected_apps_context_live`` at session start so the note
    names apps actually OAuth-connected in Composio (e.g. Google Calendar).
    This sync helper remains for tests and allowlist-only fallbacks.
    """

    if names is None and resolve_composio_allowed_tools() is None and COMPOSIO_MCP_URL:
        return (
            "\n\nCONFIGURED APP CONNECTIONS THIS SESSION:\n"
            "Every tool from Vander's Composio account is loaded. If Vander asks "
            "whether an app is available, transfer to Apps and use the tools. Do "
            "not say these apps are disconnected. Chat mode does not know "
            "connection status.\n"
        )

    labels = configured_app_labels(names)
    if labels:
        return connected_apps_note_from_labels(labels)
    if COMPOSIO_MCP_URL:
        return (
            "\n\nComposio is configured. Transfer to Apps for Gmail, Spotify, "
            "Google Calendar, and other connected apps. Do not answer "
            "'not connected' from chat. Only say that after a tool result says "
            "unauthorized or not connected.\n"
        )
    return ""


async def connected_apps_context_live() -> str:
    """
    Session note from live Composio connected accounts (same user as the UI).

    Falls back to the allowlist/MCP note if the Composio ping fails so the
    greeting is never blocked.
    """

    if not COMPOSIO_MCP_URL:
        return connected_apps_context()

    try:
        from src.composio_catalog import fetch_connected_integrations

        connected = await fetch_connected_integrations()
        labels = labels_from_connected_integrations(connected)
        if labels:
            return connected_apps_note_from_labels(labels)
    except Exception:
        logger.warning(
            "[Composio] live connected-apps context failed; using MCP fallback",
            exc_info=True,
        )

    return connected_apps_context()
