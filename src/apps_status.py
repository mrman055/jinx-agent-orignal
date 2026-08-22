"""Configured Composio apps for this session — no live API ping."""

from __future__ import annotations

from src.config import COMPOSIO_MCP_URL
from src.tools.composio import resolve_composio_allowed_tools

_APP_MARKERS: tuple[tuple[str, str], ...] = (
    ("spotify", "Spotify"),
    ("gmail", "Gmail"),
    ("whatsapp", "WhatsApp"),
    ("github", "GitHub"),
    ("google_calendar", "Google Calendar"),
    ("calendar", "Calendar"),
)


def allowed_tool_names(raw: str | None = None) -> list[str]:
    resolved = resolve_composio_allowed_tools(raw)
    return list(resolved or [])


def configured_app_labels(names: list[str] | None = None) -> list[str]:
    """Map tool names to spoken app labels. Presence means the tools are loaded."""

    blob = " ".join(names if names is not None else allowed_tool_names()).lower()
    labels: list[str] = []
    seen: set[str] = set()
    for marker, label in _APP_MARKERS:
        if marker == "calendar" and "google_calendar" in blob:
            continue
        if marker in blob and label not in seen:
            labels.append(label)
            seen.add(label)
    return labels


def connected_apps_context(names: list[str] | None = None) -> str:
    """
    Session note so Jinx does not default to 'not connected'.

    This reads the configured allowlist. It does not ping Spotify/Gmail, because
    that would delay the greeting. Tool names on the Apps agent are the check.
    When the allowlist is unset, every tool from the Composio MCP is loaded.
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
        listed = ", ".join(labels)
        return (
            f"\n\nCONFIGURED APP CONNECTIONS THIS SESSION:\n"
            f"{listed} tools are loaded. If Vander asks whether they are "
            f"available, transfer to Apps and use the tools. Do not say these "
            f"apps are disconnected. Chat mode does not know connection status.\n"
        )
    if COMPOSIO_MCP_URL:
        return (
            "\n\nComposio is configured. Transfer to Apps for Gmail, Spotify, "
            "and other connected apps. Do not answer 'not connected' from chat. "
            "Only say that after a tool result says unauthorized or not connected.\n"
        )
    return ""
