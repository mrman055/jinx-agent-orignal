"""Realtime intelligence tools for Jinx (mixin for DefaultAgent)."""

from __future__ import annotations

import logging
from datetime import datetime
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import aiohttp
from livekit.agents import RunContext, function_tool

from src.task_assurance import slow_work
from src.tools.web_ops import read_webpage, search_web

logger = logging.getLogger("agent-Jinx_3932")


class TimeToolsMixin:
    """Current-time tool for companion and research agents."""

    @function_tool
    async def jinx_get_current_time(
        self,
        context: RunContext,
        timezone_name: str = "UTC",
    ) -> str:
        """
        Return the current date and time for a requested IANA timezone.

        Examples:
        Africa/Accra
        America/New_York
        Europe/London
        Asia/Tokyo
        """

        try:
            try:
                zone = ZoneInfo(timezone_name)
            except ZoneInfoNotFoundError:
                return (
                    f"I don't recognize the timezone "
                    f"'{timezone_name}'. Use an IANA timezone such as "
                    f"'Africa/Accra' or 'America/New_York'."
                )

            now = datetime.now(zone)

            return (
                f"Current time in {timezone_name}: "
                f"{now.strftime('%A, %B %d, %Y at %I:%M:%S %p')}."
            )

        except Exception as exc:
            logger.exception("Time lookup failed")
            return f"Unable to retrieve the current time. Error: {exc}"


class WeatherToolsMixin:
    """One-shot weather lookup for companion and research agents."""

    @function_tool
    async def jinx_get_weather(
        self,
        context: RunContext,
        location: str = "",
    ) -> str:
        """
        Get current live weather for a location.

        If location is empty, uses the user's opt-in home location when set.
        """

        from src.location import resolve_place
        from src.storage.db import run_db

        location = await run_db(resolve_place, location)
        if not location:
            return (
                "I need a location for weather, or the user can save a home "
                "location first so I can use that by default."
            )

        logger.info("[Jinx Weather] %s", location)

        try:
            timeout = aiohttp.ClientTimeout(total=12)

            async with slow_work(context, "jinx_get_weather"):
                async with aiohttp.ClientSession() as session:
                    geo_url = (
                        "https://geocoding-api.open-meteo.com/v1/search"
                        f"?name={quote_plus(location)}"
                        "&count=1"
                        "&language=en"
                        "&format=json"
                    )

                    async with session.get(geo_url, timeout=timeout) as response:
                        if response.status != 200:
                            return "Weather location lookup failed."

                        geo_data = await response.json()

                    results = geo_data.get("results", [])

                    if not results:
                        return f"I couldn't find a location matching '{location}'."

                    place = results[0]
                    latitude = place["latitude"]
                    longitude = place["longitude"]
                    place_name = place.get("name", location)
                    country = place.get("country", "")

                    weather_url = (
                        "https://api.open-meteo.com/v1/forecast"
                        f"?latitude={latitude}"
                        f"&longitude={longitude}"
                        "&current="
                        "temperature_2m,"
                        "relative_humidity_2m,"
                        "apparent_temperature,"
                        "precipitation,"
                        "weather_code,"
                        "wind_speed_10m"
                    )

                    async with session.get(weather_url, timeout=timeout) as response:
                        if response.status != 200:
                            return "Live weather retrieval failed."

                        weather_data = await response.json()

                current = weather_data.get("current", {})

                return (
                    f"Live weather for {place_name}, {country}:\n"
                    f"Temperature: {current.get('temperature_2m')} °C\n"
                    f"Feels like: {current.get('apparent_temperature')} °C\n"
                    f"Humidity: {current.get('relative_humidity_2m')}%\n"
                    f"Precipitation: {current.get('precipitation')} mm\n"
                    f"Wind speed: {current.get('wind_speed_10m')} km/h\n"
                    f"Weather code: {current.get('weather_code')}"
                )

        except Exception as exc:
            logger.exception("Weather lookup failed")
            return f"Unable to retrieve live weather for '{location}'. Error: {exc}"


class CryptoToolsMixin:
    """One-shot live crypto price for companion and research."""

    @function_tool
    async def jinx_get_live_crypto_price(
        self,
        context: RunContext,
        cryptocurrency: str,
    ) -> str:
        """
        Retrieve a live cryptocurrency price.

        Supports common coins through CoinGecko's public API.
        """

        logger.info("[Jinx Crypto] %s", cryptocurrency)

        aliases = {
            "btc": "bitcoin",
            "bitcoin": "bitcoin",
            "eth": "ethereum",
            "ethereum": "ethereum",
            "sol": "solana",
            "solana": "solana",
            "xrp": "ripple",
            "ripple": "ripple",
            "doge": "dogecoin",
            "dogecoin": "dogecoin",
            "ada": "cardano",
            "cardano": "cardano",
            "bnb": "binancecoin",
            "binance": "binancecoin",
            "binance coin": "binancecoin",
            "dot": "polkadot",
            "polkadot": "polkadot",
            "avax": "avalanche-2",
            "avalanche": "avalanche-2",
            "link": "chainlink",
            "chainlink": "chainlink",
            "matic": "matic-network",
            "polygon": "matic-network",
            "ltc": "litecoin",
            "litecoin": "litecoin",
            "uni": "uniswap",
            "uniswap": "uniswap",
        }

        normalized = cryptocurrency.lower().strip()
        coin_id = aliases.get(normalized)

        if not coin_id:
            return (
                f"I don't currently have a mapped CoinGecko identifier "
                f"for '{cryptocurrency}'."
            )

        try:
            url = (
                "https://api.coingecko.com/api/v3/simple/price"
                f"?ids={quote_plus(coin_id)}"
                "&vs_currencies=usd"
                "&include_24hr_change=true"
                "&include_market_cap=true"
            )

            timeout = aiohttp.ClientTimeout(total=12)

            async with (
                slow_work(context, "jinx_get_live_crypto_price"),
                aiohttp.ClientSession() as session,
                session.get(url, timeout=timeout) as response,
            ):
                if response.status != 200:
                    return (
                        f"Live crypto lookup failed with HTTP status {response.status}."
                    )

                data = await response.json()

            coin = data.get(coin_id)

            if not coin:
                return f"No live price was returned for {cryptocurrency}."

            price = coin.get("usd")
            change = coin.get("usd_24h_change")
            market_cap = coin.get("usd_market_cap")

            change_text = (
                f"{change:+.2f}%" if isinstance(change, (int, float)) else "unavailable"
            )
            market_cap_text = (
                f"${market_cap:,.0f}"
                if isinstance(market_cap, (int, float))
                else "unavailable"
            )

            return (
                f"Live {cryptocurrency.upper()} price: "
                f"${price:,.6f} USD\n"
                f"24-hour change: {change_text}\n"
                f"Market cap: {market_cap_text}"
            )

        except Exception as exc:
            logger.exception("Crypto lookup failed")
            return (
                f"Unable to retrieve live crypto data for "
                f"'{cryptocurrency}'. Error: {exc}"
            )


class MarketToolsMixin:
    """Live stock and index quotes."""

    @function_tool
    async def jinx_get_live_market_quote(
        self,
        context: RunContext,
        symbol_or_name: str,
    ) -> str:
        """
        Get a live stock or market-index quote (Nasdaq, S&P 500, Dow, tickers).

        Use for current index levels and stock prices. Do not invent quotes.
        """

        from src.tools.market_ops import fetch_market_quote

        logger.info("[Jinx Market] %s", symbol_or_name)
        async with slow_work(context, "jinx_get_live_market_quote"):
            return await fetch_market_quote(symbol_or_name)


class RealtimeToolsMixin(
    TimeToolsMixin, WeatherToolsMixin, CryptoToolsMixin, MarketToolsMixin
):
    """Live time/web/weather/crypto/market @function_tool methods."""

    @function_tool
    async def jinx_search_web(
        self,
        context: RunContext,
        query: str,
    ) -> str:
        """
        Search the live public web.

        Use this for current information, research, news, companies,
        products, technology, events, recent developments, and topics where
        live information is important.
        """

        logger.info("[Jinx Web Search] %s", query)
        async with slow_work(context, "jinx_search_web"):
            return await search_web(query)

    @function_tool
    async def jinx_read_webpage(
        self,
        context: RunContext,
        url: str,
    ) -> str:
        """Retrieve readable text from a public webpage."""

        logger.info("[Jinx Web Reader] %s", url)
        async with slow_work(context, "jinx_read_webpage"):
            return await read_webpage(url)
