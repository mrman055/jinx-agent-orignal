"""Plain async web helpers shared by tools and background workers."""

from __future__ import annotations

import logging
import re
from urllib.parse import quote_plus

import aiohttp

from src.text_utils import clean_html_text, truncate_text

logger = logging.getLogger("agent-Jinx_3932")

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 "
    "(KHTML, like Gecko) "
    "Chrome/142.0 Safari/537.36"
)


async def search_web(query: str) -> str:
    """Search the live public web and return readable results."""

    search_url = "https://html.duckduckgo.com/html/?q=" + quote_plus(query)
    headers = {"User-Agent": _USER_AGENT}

    try:
        timeout = aiohttp.ClientTimeout(total=15)

        async with (
            aiohttp.ClientSession(headers=headers) as session,
            session.get(search_url, timeout=timeout) as response,
        ):
            if response.status != 200:
                return f"Live web search failed with HTTP status {response.status}."

            page = await response.text(errors="ignore")

        results = []
        pattern = re.compile(
            r'class="result__a"[^>]*href="([^"]+)"'
            r"[^>]*>(.*?)</a>",
            re.IGNORECASE | re.DOTALL,
        )

        for url, title_html in pattern.findall(page)[:10]:
            title = clean_html_text(title_html)
            if title and url:
                results.append(f"Title: {title}\nURL: {url}")

        if not results:
            return f"The live search returned no readable results for '{query}'."

        return truncate_text(
            f"Live web search results for: {query}\n\n" + "\n\n".join(results),
            10000,
        )

    except Exception as exc:
        logger.exception("Web search failed")
        return f"Live web search failed for '{query}'. Error: {exc}"


async def read_webpage(url: str) -> str:
    """Retrieve readable text from a public webpage."""

    if not url.startswith(("http://", "https://")):
        return "The URL must begin with http:// or https://."

    headers = {"User-Agent": _USER_AGENT}

    try:
        timeout = aiohttp.ClientTimeout(total=20)

        async with (
            aiohttp.ClientSession(headers=headers) as session,
            session.get(url, timeout=timeout, allow_redirects=True) as response,
        ):
            if response.status != 200:
                return f"Unable to read webpage. HTTP status: {response.status}"

            content_type = response.headers.get("Content-Type", "").lower()

            if "text/html" not in content_type and "text/plain" not in content_type:
                return f"The URL returned unsupported content type: {content_type}"

            page = await response.text(errors="ignore")

        text = clean_html_text(page)

        if not text:
            return "The webpage was reached, but no readable text was extracted."

        text = truncate_text(text, 12000)
        return f"Webpage successfully retrieved.\nSource: {url}\n\n{text}"

    except Exception as exc:
        logger.exception("Webpage reading failed")
        return f"Unable to read webpage '{url}'. Error: {exc}"
