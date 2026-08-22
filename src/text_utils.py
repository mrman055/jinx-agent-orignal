"""Small text helpers used by realtime tools."""

from __future__ import annotations

import html
import re


def clean_html_text(value: str) -> str:
    """Convert basic HTML into readable plain text."""

    value = re.sub(
        r"<script\b[^>]*>.*?</script>",
        " ",
        value,
        flags=re.IGNORECASE | re.DOTALL,
    )

    value = re.sub(
        r"<style\b[^>]*>.*?</style>",
        " ",
        value,
        flags=re.IGNORECASE | re.DOTALL,
    )

    value = re.sub(r"<[^>]+>", " ", value)
    value = html.unescape(value)
    value = re.sub(r"\s+", " ", value)

    return value.strip()


def truncate_text(text: str, max_chars: int = 12000) -> str:
    """Prevent very large tool responses from overwhelming model context."""

    if len(text) <= max_chars:
        return text

    return text[:max_chars] + "\n\n[Tool output truncated to protect context.]"
