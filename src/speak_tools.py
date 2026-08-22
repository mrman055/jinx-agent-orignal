"""Turn tool payloads into one spoken sentence so Gemini is not needed again."""

from __future__ import annotations

import re

from src.voice import spoken_for_tts

_TIME_AT = re.compile(
    r"at\s+(\d{1,2}:\d{2})(?::\d{2})?\s*(AM|PM)",
    re.IGNORECASE,
)
_TIME_ZONE = re.compile(r"Current time in ([^:]+):", re.IGNORECASE)
_WEATHER_PLACE = re.compile(r"Live weather for ([^\n:]+)", re.IGNORECASE)
_WEATHER_TEMP = re.compile(r"Temperature:\s*([-\d.]+)", re.IGNORECASE)
_WEATHER_FEELS = re.compile(r"Feels like:\s*([-\d.]+)", re.IGNORECASE)

_PLACE_ALIASES = {
    "accra": "Ghana",
}


def _round_degrees(value: str) -> str:
    try:
        return str(round(float(value)))
    except (TypeError, ValueError):
        return value.strip()


def spoken_time_line(output: str) -> str | None:
    text = str(output or "").strip()
    if (
        not text
        or "unable to retrieve" in text.lower()
        or "don't recognize" in text.lower()
    ):
        return None
    match = _TIME_AT.search(text)
    if not match:
        return None
    hour, minute = match.group(1).split(":")
    clock = f"{int(hour)}:{minute} {match.group(2).upper()}"
    zone = _TIME_ZONE.search(text)
    place = ""
    if zone:
        token = zone.group(1).strip().split("/")[-1].replace("_", " ")
        place = _PLACE_ALIASES.get(token.lower(), token)
    if place:
        return spoken_for_tts(f"It's {clock} in {place}.")
    return spoken_for_tts(f"It's {clock}.")


def spoken_weather_line(output: str) -> str | None:
    text = str(output or "").strip()
    lowered = text.lower()
    if not text:
        return None
    if (
        "failed" in lowered
        or "couldn't find" in lowered
        or "need a location" in lowered
    ):
        return spoken_for_tts("I couldn't get the weather.")
    temp = _WEATHER_TEMP.search(text)
    if not temp:
        return None
    degrees = _round_degrees(temp.group(1))
    place = _WEATHER_PLACE.search(text)
    city = ""
    if place:
        city = place.group(1).split(",")[0].strip()
    line = f"It's about {degrees} degrees"
    if city:
        line += f" in {city}"
    feels = _WEATHER_FEELS.search(text)
    if feels:
        felt = _round_degrees(feels.group(1))
        if felt != degrees:
            line += f", feels like {felt}"
    return spoken_for_tts(line + ".")
