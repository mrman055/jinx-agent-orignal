"""Live stock and index quotes (no API key)."""

from __future__ import annotations

import logging
from urllib.parse import quote

import aiohttp

logger = logging.getLogger("agent-Jinx_3932")

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/142.0 Safari/537.36"
)

# Common spoken names → Yahoo Finance symbols.
_INDEX_ALIASES: tuple[tuple[tuple[str, ...], str, str], ...] = (
    (("nasdaq composite", "nasdaq", "ixic", "^ixic"), "^IXIC", "Nasdaq Composite"),
    (("s&p 500", "s&p500", "sp500", "s and p 500", "s&p", "spx", "^gspc"), "^GSPC", "S&P 500"),
    (("dow jones", "dow", "djia", "^dji"), "^DJI", "Dow Jones Industrial Average"),
)


def resolve_market_symbol(raw: str) -> tuple[str, str]:
    """Map a spoken name or ticker to (yahoo_symbol, display_name)."""

    text = " ".join(str(raw or "").lower().split())
    if not text:
        return "^IXIC", "Nasdaq Composite"
    for aliases, symbol, label in _INDEX_ALIASES:
        if any(alias in text for alias in aliases):
            return symbol, label
    ticker = str(raw or "").strip().upper().lstrip("$")
    if ticker.startswith("^"):
        return ticker, ticker
    return ticker, ticker


async def fetch_market_quote(symbol_or_name: str) -> str:
    """Fetch a live quote from Yahoo Finance's public chart endpoint."""

    symbol, label = resolve_market_symbol(symbol_or_name)
    url = (
        "https://query1.finance.yahoo.com/v8/finance/chart/"
        + quote(symbol, safe="^")
        + "?interval=1d&range=1d"
    )
    headers = {"User-Agent": _USER_AGENT}

    try:
        timeout = aiohttp.ClientTimeout(total=12)
        async with (
            aiohttp.ClientSession(headers=headers) as session,
            session.get(url, timeout=timeout) as response,
        ):
            if response.status != 200:
                return (
                    f"Live market quote failed for {label} ({symbol}) "
                    f"with HTTP status {response.status}."
                )
            payload = await response.json(content_type=None)
    except Exception as exc:
        logger.exception("Market quote failed")
        return f"Unable to retrieve live market data for '{symbol_or_name}'. Error: {exc}"

    try:
        result = (payload.get("chart") or {}).get("result") or []
        if not result:
            error = ((payload.get("chart") or {}).get("error") or {}).get("description")
            return error or f"No live quote data for {label} ({symbol})."
        meta = result[0].get("meta") or {}
        price = meta.get("regularMarketPrice")
        prev = meta.get("chartPreviousClose") or meta.get("previousClose")
        currency = meta.get("currency") or "USD"
        name = meta.get("longName") or meta.get("shortName") or label
        if price is None:
            return f"No live price in the quote for {name} ({symbol})."
        change_text = "n/a"
        if prev not in (None, 0):
            change = ((float(price) - float(prev)) / float(prev)) * 100
            change_text = f"{change:+.2f}%"
        return (
            f"Live {name} quote: {float(price):,.2f} {currency}\n"
            f"Symbol: {symbol}\n"
            f"Change vs prior close: {change_text}"
        )
    except Exception as exc:
        logger.exception("Market quote parse failed")
        return f"Unable to parse live market data for '{symbol_or_name}'. Error: {exc}"
