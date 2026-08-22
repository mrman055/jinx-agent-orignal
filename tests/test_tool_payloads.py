"""Gmail dumps must not land in the LLM context."""

from __future__ import annotations

import json
from types import SimpleNamespace

from src.tool_payloads import (
    compact_gmail_payload,
    compact_mcp_tool_result,
    compact_tool_payload,
    preview_words,
)


def test_preview_words_caps_at_200():
    blob = " ".join(f"word{i}" for i in range(400))
    preview = preview_words(blob)
    assert len(preview.split()) <= 201
    assert preview.endswith("…")


def test_gmail_keeps_metadata_and_drops_mime_payload():
    raw = {
        "data": {
            "messages": [
                {
                    "sender": "Deepgram <hello@deepgram.com>",
                    "subject": "From STT to a full Voice Agent.",
                    "messageTimestamp": "2026-08-21T12:00:00Z",
                    "messageText": " ".join(["pipeline"] * 300),
                    "payload": {
                        "mimeType": "multipart/alternative",
                        "headers": [{"name": "Received", "value": "x" * 5000}],
                        "body": {"data": "QmFzZTY0TUlNRQ=="},
                        "parts": [{"body": {"data": "more-base64"}}],
                    },
                }
            ]
        }
    }

    compact = compact_gmail_payload(raw)
    assert "Deepgram" in compact
    assert "From STT to a full Voice Agent." in compact
    assert "2026-08-21" in compact
    assert "pipeline" in compact
    assert "multipart/alternative" not in compact
    assert "QmFzZTY0TUlNRQ==" not in compact
    assert "Received" not in compact
    assert len(compact.split()) < 250


def test_gmail_tool_name_routes_through_compact_tool_payload():
    dumped = compact_tool_payload(
        "GMAIL_FETCH_EMAILS",
        {
            "sender": "Ada <ada@example.com>",
            "subject": "Hello",
            "date": "Friday",
            "messageText": "Short body.",
            "payload": {"body": {"data": "AAAA"}},
        },
    )
    assert "Ada" in dumped
    assert "Hello" in dumped
    assert "AAAA" not in dumped


def test_non_gmail_tools_are_only_length_capped():
    huge = "x" * 8000
    compact = compact_tool_payload("SPOTIFY_GET_ALBUM_TRACKS", huge)
    assert compact.startswith("x")
    assert "truncated" in compact.lower()
    assert len(compact) < 4000


def test_mcp_resolver_compacts_text_content():
    payload = {
        "sender": "News <n@example.com>",
        "subject": "Daily",
        "date": "today",
        "messageText": "Hi there.",
        "payload": {"headers": [{"name": "DKIM", "value": "sig"}]},
    }
    item = SimpleNamespace(
        model_dump_json=lambda: json.dumps(payload),
        text=None,
    )
    ctx = SimpleNamespace(
        tool_name="GMAIL_FETCH_EMAILS",
        result=SimpleNamespace(content=[item]),
    )
    compact = compact_mcp_tool_result(ctx)
    assert "News" in compact
    assert "DKIM" not in compact
