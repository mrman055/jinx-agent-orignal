"""Gmail and MCP tool payloads must stay small enough for a voice prompt.

Full MIME dumps and `include_payload` bodies were pushing Apps-mode turns
past 30k tokens. Keep sender, subject, date, and a short body preview.
"""

from __future__ import annotations

import json
from typing import Any

from src.text_utils import clean_html_text

MAX_BODY_WORDS = 200
MAX_GENERIC_CHARS = 2500

_GMAIL_MARKERS = ("gmail", "email", "message")
_DROP_KEYS = frozenset(
    {
        "payload",
        "raw",
        "raw_html",
        "html",
        "htmlbody",
        "html_body",
        "mimedata",
        "mime_type",
        "mimetype",
        "headers",
        "bodydata",
        "body_data",
        "attachments",
        "parts",
        "content_bytes",
        "data",
    }
)
_SENDER_KEYS = ("sender", "from", "from_email", "fromemail")
_SUBJECT_KEYS = ("subject", "title")
_DATE_KEYS = ("date", "timestamp", "messagetimestamp", "internaldate", "sent_at")
_BODY_KEYS = (
    "snippet",
    "preview",
    "messagetext",
    "message_text",
    "text",
    "body",
    "content",
)


def preview_words(text: str, max_words: int = MAX_BODY_WORDS) -> str:
    cleaned = clean_html_text(str(text or ""))
    words = cleaned.split()
    if len(words) <= max_words:
        return " ".join(words)
    return " ".join(words[:max_words]) + " …"


def _looks_gmail(tool_name: str) -> bool:
    name = (tool_name or "").lower()
    return any(marker in name for marker in _GMAIL_MARKERS)


def _as_mapping(value: Any) -> dict[str, Any] | None:
    if isinstance(value, dict):
        return value
    return None


def _first_str(record: dict[str, Any], keys: tuple[str, ...]) -> str:
    lowered = {str(key).lower(): value for key, value in record.items()}
    for key in keys:
        value = lowered.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, dict):
            nested = value.get("text") or value.get("value") or value.get("email")
            if isinstance(nested, str) and nested.strip():
                return nested.strip()
    return ""


def _walk_messages(value: Any) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []

    def visit(node: Any) -> None:
        if isinstance(node, list):
            for item in node:
                visit(item)
            return
        record = _as_mapping(node)
        if record is None:
            return
        if any(
            _first_str(record, keys)
            for keys in (_SENDER_KEYS, _SUBJECT_KEYS, _BODY_KEYS)
        ):
            found.append(record)
            return
        for child in record.values():
            visit(child)

    visit(value)
    return found


def _format_email(record: dict[str, Any]) -> str:
    sender = _first_str(record, _SENDER_KEYS) or "(unknown sender)"
    subject = _first_str(record, _SUBJECT_KEYS) or "(no subject)"
    date = _first_str(record, _DATE_KEYS) or "(no date)"
    body = ""
    for key, value in record.items():
        if str(key).lower() in _DROP_KEYS:
            continue
        if str(key).lower() in _BODY_KEYS and isinstance(value, str):
            body = value
            break
    snippet = preview_words(body) if body else ""
    lines = [f"From: {sender}", f"Subject: {subject}", f"Date: {date}"]
    if snippet:
        lines.append(f"Preview: {snippet}")
    return "\n".join(lines)


def _parse_payload(raw: Any) -> Any:
    if isinstance(raw, (dict, list)):
        return raw
    text = str(raw or "").strip()
    if not text:
        return ""
    if text[0] in "{[":
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text
    return text


def compact_gmail_payload(raw: Any) -> str:
    parsed = _parse_payload(raw)
    messages = _walk_messages(parsed)
    if messages:
        return "\n\n".join(_format_email(item) for item in messages[:5])
    if isinstance(parsed, str):
        return preview_words(parsed)
    return preview_words(json.dumps(parsed, ensure_ascii=False) if parsed else "")


def compact_tool_payload(tool_name: str, raw: Any) -> str:
    """Shrink a tool result before it is added to the LLM context."""

    if raw is None:
        return ""
    if _looks_gmail(tool_name):
        return compact_gmail_payload(raw)
    if isinstance(raw, (dict, list)):
        text = json.dumps(raw, ensure_ascii=False)
    else:
        text = str(raw)
    if len(text) <= MAX_GENERIC_CHARS:
        return text
    return text[:MAX_GENERIC_CHARS] + "\n\n[Tool output truncated to protect context.]"


def compact_mcp_tool_result(ctx: Any) -> str:
    """LiveKit MCP `tool_result_resolver` — docs: agents/logic/tools/mcp."""

    result = getattr(ctx, "result", None)
    content = list(getattr(result, "content", None) or [])
    if not content:
        return compact_tool_payload(getattr(ctx, "tool_name", ""), "")
    if len(content) == 1:
        item = content[0]
        raw = getattr(item, "text", None)
        if not raw:
            dump = getattr(item, "model_dump_json", None)
            raw = dump() if callable(dump) else item
    else:
        raw = json.dumps(
            [
                item.model_dump() if hasattr(item, "model_dump") else str(item)
                for item in content
            ]
        )
    return compact_tool_payload(getattr(ctx, "tool_name", ""), raw)
