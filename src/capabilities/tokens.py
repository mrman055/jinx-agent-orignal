"""Mint LiveKit participant tokens that dispatch this Python Jinx agent."""

from __future__ import annotations

import logging
import os
from typing import Any

logger = logging.getLogger("agent-Jinx_3932")

AGENT_NAME = "Jinx_3932"
DEFAULT_ROOM = "jinx_voice_room"
DEFAULT_IDENTITY = "vander"


def mint_participant_token(
    *,
    identity: str = DEFAULT_IDENTITY,
    name: str = "Vander",
    room: str = DEFAULT_ROOM,
    agent_name: str = AGENT_NAME,
) -> dict[str, Any]:
    """
    Create a room-join JWT that also dispatches Jinx_3932.

    The UI never sees LIVEKIT_API_SECRET. Only this local dashboard mints tokens.
    """

    url = (os.getenv("LIVEKIT_URL") or "").strip()
    key = (os.getenv("LIVEKIT_API_KEY") or "").strip()
    secret = (os.getenv("LIVEKIT_API_SECRET") or "").strip()
    if not url or not key or not secret:
        return {
            "ok": False,
            "error": (
                "LIVEKIT_URL, LIVEKIT_API_KEY, and LIVEKIT_API_SECRET must be "
                "set in .env.local before the frontend can join a room."
            ),
        }

    identity = str(identity or DEFAULT_IDENTITY).strip() or DEFAULT_IDENTITY
    name = str(name or "Vander").strip() or "Vander"
    room = str(room or DEFAULT_ROOM).strip() or DEFAULT_ROOM
    dispatched = str(agent_name or AGENT_NAME).strip() or AGENT_NAME

    try:
        from livekit import api
    except ImportError:
        logger.exception("[Jinx Frontend] livekit api package missing")
        return {"ok": False, "error": "LiveKit server SDK is not installed."}

    token = (
        api.AccessToken(key, secret)
        .with_identity(identity)
        .with_name(name)
        .with_grants(
            api.VideoGrants(
                room_join=True,
                room=room,
                can_publish=True,
                can_subscribe=True,
                can_publish_data=True,
            )
        )
        .with_room_config(
            api.RoomConfiguration(agents=[api.RoomAgentDispatch(agent_name=dispatched)])
        )
        .to_jwt()
    )
    return {
        "ok": True,
        "token": token,
        "url": url,
        "room": room,
        "agent_name": dispatched,
        "identity": identity,
    }


def token_from_request(body: dict[str, Any] | None = None) -> dict[str, Any]:
    """Mint a participant token from a JSON body the frontend posts."""

    data = dict(body or {})
    raw_identity = data.get("identity") or data.get("helper_id") or DEFAULT_IDENTITY
    identity = str(raw_identity).strip().lower()
    if identity in {"zoey", "hlp_jinx_main", "jinx", ""}:
        identity = DEFAULT_IDENTITY
    name = data.get("name") or data.get("helper_name") or "Vander"
    room = str(data.get("room") or DEFAULT_ROOM).strip() or DEFAULT_ROOM
    return mint_participant_token(
        identity=str(identity),
        name=str(name),
        room=room,
        agent_name=str(data.get("agent_name") or AGENT_NAME),
    )
