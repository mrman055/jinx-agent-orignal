"""Phase 9 — hardened risk policy and Composio tool guarding."""

from __future__ import annotations

import pytest
from livekit.agents import function_tool

from src.safety.gate import ActionGate
from src.safety.guard import guard_tools
from src.safety.policy import (
    NATIVE_CONFIRM_TOOLS,
    NATIVE_SAFE_TOOLS,
    RiskLevel,
    classify_tool_name,
)
from src.tools.registry import (
    APPS_TOOL_NAMES,
    COMPANION_TOOL_NAMES,
    RESEARCH_TOOL_NAMES,
)


def _raw_tool(name: str):
    async def handler(raw_arguments: dict) -> str:
        return f"ran {name}"

    return function_tool(
        handler,
        raw_schema={
            "name": name,
            "description": f"Test tool {name}",
            "parameters": {"type": "object", "properties": {}},
        },
    )


@pytest.mark.parametrize(
    "tool_name",
    [
        "GMAIL_LIST_AND_DELETE_EMAILS",
        "NOTION_SEARCH_AND_UPDATE_PAGE",
        "SLACK_SEARCH_AND_ARCHIVE_CHANNEL",
        "GITHUB_LIST_ISSUES_AND_CLOSE",
        "DRIVE_GET_AND_REMOVE_FILE",
    ],
)
def test_destructive_verb_beats_readonly_verb(tool_name):
    """A read-only word must never mask a destructive one in the same name."""

    assert classify_tool_name(tool_name) == RiskLevel.CONFIRM


@pytest.mark.parametrize(
    "tool_name",
    [
        "GMAIL_FETCH_EMAILS",
        "GMAIL_GET_MESSAGE",
        "WHATSAPP_LIST_MESSAGES",
        "GITHUB_GET_LAST_UPDATED",
        "SPOTIFY_SEARCH_TRACKS",
    ],
)
def test_genuine_readonly_tools_stay_safe(tool_name):
    assert classify_tool_name(tool_name) == RiskLevel.SAFE


@pytest.mark.parametrize(
    "tool_name",
    [
        "SPOTIFY_PLAY_MUSIC",
        "SPOTIFY_START_PLAYBACK",
        "SPOTIFY_PAUSE",
        "SPOTIFY_SKIP_TO_NEXT",
        "SPOTIFY_ADD_ITEM_TO_PLAYBACK_QUEUE",
        "SPOTIFY_SEARCH_TRACKS",
        "SPOTIFY_GET_CURRENTLY_PLAYING_TRACK",
        "SPOTIFY_PAUSE_PLAYBACK",
    ],
)
def test_spotify_playback_does_not_need_confirmation(tool_name):
    """Play/pause/skip/queue are reversible media controls, not emails."""

    assert classify_tool_name(tool_name) == RiskLevel.SAFE


@pytest.mark.parametrize(
    "tool_name",
    [
        "SPOTIFY_CREATE_PLAYLIST",
        "SPOTIFY_FOLLOW_ARTIST",
        "SPOTIFY_UNFOLLOW_PLAYLIST",
        "SPOTIFY_DELETE_PLAYLIST",
    ],
)
def test_spotify_account_changes_still_need_confirmation(tool_name):
    assert classify_tool_name(tool_name) == RiskLevel.CONFIRM


@pytest.mark.parametrize(
    "tool_name",
    [
        "SOME_UNKNOWN_TOOL",
        "ACME_DO_THE_THING",
        "jinx_unregistered_future_tool",
    ],
)
def test_unknown_tools_default_to_confirm(tool_name):
    """Default deny: anything we do not recognize must be confirmed."""

    assert classify_tool_name(tool_name) == RiskLevel.CONFIRM


def test_native_bulk_delete_requires_confirmation():
    assert classify_tool_name("jinx_purge_expired_memories") == RiskLevel.CONFIRM
    assert classify_tool_name("jinx_forget") == RiskLevel.CONFIRM
    assert classify_tool_name("jinx_clear_home_location") == RiskLevel.CONFIRM


def test_core_companion_tools_remain_safe():
    """Gating these would break normal conversation, so they stay explicit."""

    for name in (
        "jinx_remember",
        "jinx_recall",
        "jinx_review_memory",
        "jinx_set_reminder",
        "jinx_confirm_pending_action",
        "jinx_cancel_pending_action",
        "end_call",
    ):
        assert classify_tool_name(name) == RiskLevel.SAFE, name


def test_every_registered_tool_is_explicitly_classified():
    """New native tools must be added to one of the policy sets, not defaulted."""

    registered = (
        set(COMPANION_TOOL_NAMES) | set(RESEARCH_TOOL_NAMES) | set(APPS_TOOL_NAMES)
    )
    unclassified = sorted(
        name
        for name in registered
        if name not in NATIVE_SAFE_TOOLS and name not in NATIVE_CONFIRM_TOOLS
    )
    assert unclassified == [], f"Unclassified native tools: {unclassified}"


def test_native_sets_do_not_overlap():
    assert NATIVE_SAFE_TOOLS.isdisjoint(NATIVE_CONFIRM_TOOLS)


# Minimal valid arguments for every native tool the policy gates. A tool added
# to NATIVE_CONFIRM_TOOLS without an entry here fails the coverage assertion.
CONFIRM_TOOL_ARGS: dict[str, dict] = {
    "jinx_forget": {"memory_id": 1},
    "jinx_purge_expired_memories": {},
    "jinx_clear_home_location": {},
    "jinx_open_local_path": {"path": "notes.txt"},
    "jinx_open_allowed_app": {"app_name": "notepad"},
    "jinx_copy_local_path": {"source": "a.txt", "destination": "b.txt"},
    "jinx_move_local_path": {"source": "a.txt", "destination": "b.txt"},
    "jinx_delete_local_path": {"path": "a.txt"},
    "jinx_rename_local_path": {"path": "old", "new_name": "new"},
    "jinx_call_device_service": {
        "domain": "light",
        "service": "turn_on",
        "entity_id": "light.desk",
    },
}


def test_confirm_tool_args_cover_the_policy_set():
    assert set(CONFIRM_TOOL_ARGS) == set(NATIVE_CONFIRM_TOOLS)


@pytest.mark.asyncio
@pytest.mark.parametrize("tool_name", sorted(CONFIRM_TOOL_ARGS))
async def test_gated_tools_actually_block_before_acting(
    tool_name, tmp_path, monkeypatch
):
    """Classification is worthless unless the tool consults the gate."""

    from unittest.mock import MagicMock

    from src import memory
    from src.agents import CompanionAgent

    monkeypatch.setattr(memory, "DB_PATH", tmp_path / "gate_check.db")

    agent = CompanionAgent(
        greet_on_enter=False,
        action_gate=ActionGate(mode="normal"),
    )
    tool = getattr(agent, tool_name)

    result = await tool(MagicMock(), **CONFIRM_TOOL_ARGS[tool_name])

    assert "CONFIRMATION_REQUIRED" in result, (
        f"{tool_name} is classified CONFIRM but ran without asking"
    )


def test_guard_tools_wraps_every_raw_tool():
    gate = ActionGate(mode="normal")
    tools = [_raw_tool("GMAIL_SEND_EMAIL"), _raw_tool("GMAIL_FETCH_EMAILS")]

    guarded = guard_tools(tools, gate=gate)

    assert len(guarded) == 2
    assert {tool.info.name for tool in guarded} == {
        "GMAIL_SEND_EMAIL",
        "GMAIL_FETCH_EMAILS",
    }


@pytest.mark.asyncio
async def test_guard_tools_blocks_consequential_call():
    gate = ActionGate(mode="normal")
    guarded = guard_tools([_raw_tool("GMAIL_SEND_EMAIL")], gate=gate)

    result = await guarded[0]({"to": "a@b.com"})
    assert "CONFIRMATION_REQUIRED" in result


def test_guard_tools_keeps_every_tool_when_unfiltered():
    gate = ActionGate(mode="normal")
    tools = [
        _raw_tool("GMAIL_TRASH_EMAIL"),
        _raw_tool("GMAIL_FETCH_EMAILS"),
        _raw_tool("WHATSAPP_UPLOAD_MEDIA"),
    ]

    guarded = guard_tools(tools, gate=gate, allowed_tools=None)

    assert {tool.info.name for tool in guarded} == {
        "GMAIL_TRASH_EMAIL",
        "GMAIL_FETCH_EMAILS",
        "WHATSAPP_UPLOAD_MEDIA",
    }


def test_guard_tools_enforces_allowlist():
    gate = ActionGate(mode="normal")
    tools = [
        _raw_tool("GMAIL_SEND_EMAIL"),
        _raw_tool("SPOTIFY_PLAY_MUSIC"),
        _raw_tool("NOTION_DELETE_PAGE"),
    ]

    guarded = guard_tools(
        tools,
        gate=gate,
        allowed_tools=["gmail_send_email", "SPOTIFY_PLAY_MUSIC"],
    )

    assert {tool.info.name for tool in guarded} == {
        "GMAIL_SEND_EMAIL",
        "SPOTIFY_PLAY_MUSIC",
    }


def test_guard_tools_drops_unwrappable_consequential_tool():
    """Fail closed: a tool we cannot wrap must not reach the model if risky."""

    gate = ActionGate(mode="normal")

    class OpaqueTool:
        def __init__(self, name: str) -> None:
            self.info = type("Info", (), {"name": name})()

    risky = OpaqueTool("GMAIL_DELETE_EMAIL")
    harmless = OpaqueTool("GMAIL_FETCH_EMAILS")

    guarded = guard_tools([risky, harmless], gate=gate)

    names = {tool.info.name for tool in guarded}
    assert "GMAIL_DELETE_EMAIL" not in names
    assert "GMAIL_FETCH_EMAILS" in names
