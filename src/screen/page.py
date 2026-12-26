"""Open an http or https page when the user asked, as Clicky's openPage does."""

from __future__ import annotations

import logging
import webbrowser
from urllib.parse import urlparse

logger = logging.getLogger("agent-Jinx_3932.screen")


def open_page(url: str) -> str:
    raw = str(url or "").strip()
    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return "I can only open an http or https page."
    webbrowser.open(raw, new=2)
    logger.info("[Jinx Screen] opened page %s", raw)
    return f"Opened {raw}."
