"""Composio MCP: default is every tool from the account, not a Jinx subset."""

from __future__ import annotations

from src.apps_status import configured_app_labels, connected_apps_context
from src.tools.composio import resolve_composio_allowed_tools


def test_empty_config_loads_every_composio_tool():
    assert resolve_composio_allowed_tools("") is None
    assert resolve_composio_allowed_tools("   ") is None


def test_unset_env_loads_every_composio_tool(monkeypatch):
    monkeypatch.delenv("COMPOSIO_ALLOWED_TOOLS", raising=False)
    assert resolve_composio_allowed_tools() is None


def test_all_sentinel_still_disables_the_filter():
    assert resolve_composio_allowed_tools("all") is None
    assert resolve_composio_allowed_tools("*") is None
    assert resolve_composio_allowed_tools("ALL") is None


def test_explicit_list_is_the_only_local_restrict():
    assert resolve_composio_allowed_tools(
        "GMAIL_FETCH_EMAILS, SPOTIFY_PAUSE_PLAYBACK"
    ) == [
        "GMAIL_FETCH_EMAILS",
        "SPOTIFY_PAUSE_PLAYBACK",
    ]


def test_explicit_list_still_names_those_apps():
    labels = configured_app_labels(
        resolve_composio_allowed_tools(
            "GMAIL_FETCH_EMAILS,SPOTIFY_PAUSE_PLAYBACK,WHATSAPP_SEND_MESSAGE"
        )
    )
    assert labels == ["Spotify", "Gmail", "WhatsApp"]


def test_googlecalendar_composio_slug_maps_to_calendar_label():
    labels = configured_app_labels(
        ["GOOGLECALENDAR_FIND_EVENT", "GOOGLECALENDAR_CREATE_EVENT"]
    )
    assert labels == ["Google Calendar"]


def test_connected_integration_slugs_become_spoken_labels():
    from src.apps_status import labels_from_connected_integrations

    labels = labels_from_connected_integrations(
        [
            {"composio_toolkit": "googlecalendar", "status": "connected"},
            {"composio_toolkit": "gmail", "status": "connected"},
            {"composio_toolkit": "spotify", "status": "connected"},
        ]
    )
    assert labels == ["Google Calendar", "Gmail", "Spotify"]


def test_live_connected_note_names_calendar_and_forbids_chat_denial():
    from src.apps_status import connected_apps_note_from_labels

    note = connected_apps_note_from_labels(["Google Calendar", "Gmail"])
    assert "Google Calendar" in note
    assert "Gmail" in note
    assert "transfer to Apps" in note
    assert "not connected" in note.lower()


def test_unfiltered_session_tells_jinx_every_composio_tool_is_loaded(monkeypatch):
    monkeypatch.setattr("src.apps_status.COMPOSIO_MCP_URL", "https://mcp.example/mcp")
    monkeypatch.delenv("COMPOSIO_ALLOWED_TOOLS", raising=False)
    note = connected_apps_context()
    assert "every tool" in note.lower()
    assert "composio" in note.lower()
    assert "disconnected" in note.lower()
