"""Risk classification for Jinx tools and external actions.

Two rules drive this module:

1. A destructive verb anywhere in a tool name wins, even when a read-only verb
   is also present (``GMAIL_LIST_AND_DELETE_EMAILS`` is not a list operation).
2. Anything unrecognized is confirmed rather than allowed. Native Jinx tools
   are classified by explicit membership, never by prefix.
"""

from __future__ import annotations

import re
from enum import Enum


class RiskLevel(str, Enum):
    SAFE = "safe"
    CONFIRM = "confirm"
    BLOCKED = "blocked"


# Native tools that may run without confirmation. Membership is deliberate:
# adding a tool here is a security decision, not a naming coincidence.
NATIVE_SAFE_TOOLS = frozenset(
    {
        # Memory reads, plus the writes that ARE the companion experience.
        "jinx_recall",
        "jinx_browse_memories",
        "jinx_review_memory",
        "jinx_remember",
        "jinx_set_memory_expiry",
        # Realtime lookups.
        "jinx_get_current_time",
        "jinx_search_web",
        "jinx_read_webpage",
        "jinx_get_weather",
        "jinx_get_live_crypto_price",
        # Location preferences (user-initiated and reversible).
        "jinx_set_home_location",
        "jinx_get_home_location",
        # Read-only computer access, already behind path allowlists.
        "jinx_list_allowed_computer_roots",
        "jinx_list_directory",
        "jinx_read_local_file",
        # Device reads.
        "jinx_list_devices",
        "jinx_get_device_state",
        # Reminders are in-session and cancellable.
        "jinx_set_reminder",
        "jinx_list_reminders",
        "jinx_cancel_reminder",
        # Safety controls must never be gated or confirmation would deadlock.
        "jinx_confirm_pending_action",
        "jinx_cancel_pending_action",
        "jinx_list_pending_actions",
        # Background work.
        "jinx_start_background_research",
        "jinx_list_background_tasks",
        "jinx_get_background_task_status",
        "jinx_cancel_background_task",
        "jinx_capability_status",
        # Conversation flow.
        "transfer_to_companion",
        "transfer_to_research",
        "transfer_to_apps",
        "end_call",
    }
)

# Native tools that always require confirmation.
NATIVE_CONFIRM_TOOLS = frozenset(
    {
        "jinx_forget",
        "jinx_purge_expired_memories",
        "jinx_clear_home_location",
        "jinx_open_local_path",
        "jinx_open_allowed_app",
        "jinx_copy_local_path",
        "jinx_move_local_path",
        "jinx_delete_local_path",
        "jinx_rename_local_path",
        "jinx_call_device_service",
    }
)

# Verbs implying a side effect. Matched as whole tokens so that "updated" in
# GITHUB_GET_LAST_UPDATED does not trigger on "update".
CONSEQUENTIAL_VERBS = frozenset(
    {
        "add",
        "append",
        "archive",
        "assign",
        "block",
        "book",
        "buy",
        "cancel",
        "clear",
        "close",
        "create",
        "delete",
        "deploy",
        "disable",
        "discard",
        "dismiss",
        "drop",
        "edit",
        "empty",
        "enable",
        "erase",
        "execute",
        "forget",
        "grant",
        "insert",
        "invite",
        "kick",
        "kill",
        "leave",
        "lock",
        "merge",
        "modify",
        "move",
        "mute",
        "order",
        "pause",
        "pay",
        "play",
        "post",
        "publish",
        "purchase",
        "purge",
        "push",
        "put",
        "reboot",
        "remove",
        "rename",
        "reply",
        "reset",
        "resume",
        "revoke",
        "run",
        "schedule",
        "send",
        "set",
        "share",
        "skip",
        "start",
        "stop",
        "submit",
        "subscribe",
        "terminate",
        "toggle",
        "transfer",
        "trash",
        "truncate",
        "unlock",
        "unmute",
        "unsubscribe",
        "update",
        "upload",
        "upsert",
        "wipe",
        "write",
    }
)

# Verbs implying a pure lookup.
READONLY_VERBS = frozenset(
    {
        "browse",
        "check",
        "count",
        "describe",
        "detail",
        "details",
        "download",
        "fetch",
        "find",
        "get",
        "info",
        "inspect",
        "list",
        "lookup",
        "preview",
        "read",
        "retrieve",
        "search",
        "show",
        "state",
        "stats",
        "status",
        "view",
    }
)

# Hard deny — never runnable, even with confirmation.
_BLOCKED_MARKERS = (
    "exfiltrat",
    "dump_secret",
    "dump_password",
    "export_credentials",
)

# Spotify play/pause/skip/queue is something the user can undo with another
# voice command. Playlist edits and follows are not.
_SPOTIFY_PLAYBACK_VERBS = frozenset(
    {
        "play",
        "pause",
        "resume",
        "skip",
        "next",
        "previous",
        "prev",
        "queue",
        "search",
        "start",
        "stop",
        "seek",
        "shuffle",
        "repeat",
        "volume",
        "playback",
        "add",
        "set",
        "select",
        "music",
        "currently",
        "playing",
        "current",
        "track",
        "player",
        "now",
    }
)
_SPOTIFY_ACCOUNT_VERBS = frozenset(
    {
        "delete",
        "remove",
        "unfollow",
        "follow",
        "create",
        "rename",
        "share",
        "purchase",
        "buy",
        "unsubscribe",
        "subscribe",
    }
)


def _normalize(tool_name: str) -> str:
    return re.sub(r"[^a-z0-9_]+", "_", tool_name.strip().lower())


def _tokens(normalized_name: str) -> set[str]:
    return {token for token in normalized_name.split("_") if token}


def _is_reversible_spotify_playback(tokens: set[str]) -> bool:
    if "spotify" not in tokens:
        return False
    if tokens & _SPOTIFY_ACCOUNT_VERBS:
        return False
    if "playlist" in tokens and tokens & {"add", "remove", "delete", "create", "clear"}:
        return False
    return bool(tokens & _SPOTIFY_PLAYBACK_VERBS)


def classify_tool_name(tool_name: str) -> RiskLevel:
    """
    Classify a tool by name.

    Order matters: blocked markers, then explicit native membership, then
    reversible Spotify playback, then destructive verbs, then read-only
    verbs, then default deny.
    """

    name = _normalize(tool_name)

    if any(marker in name for marker in _BLOCKED_MARKERS):
        return RiskLevel.BLOCKED

    if name in NATIVE_CONFIRM_TOOLS:
        return RiskLevel.CONFIRM

    if name in NATIVE_SAFE_TOOLS:
        return RiskLevel.SAFE

    tokens = _tokens(name)

    if _is_reversible_spotify_playback(tokens):
        return RiskLevel.SAFE

    # A destructive verb outranks any read-only verb in the same name.
    if tokens & CONSEQUENTIAL_VERBS:
        return RiskLevel.CONFIRM

    if tokens & READONLY_VERBS:
        return RiskLevel.SAFE

    return RiskLevel.CONFIRM
