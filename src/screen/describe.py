"""Ask the speaking model what is on the captured screen."""

from __future__ import annotations

import asyncio
import base64
import logging
import os

from src.screen.capture import ScreenSnapshot, screen_context_line

logger = logging.getLogger("agent-Jinx_3932.screen")


def looks_like_screen_request(text: str) -> bool:
    lowered = " ".join(str(text or "").lower().split())
    if not lowered:
        return False
    markers = (
        "see my screen",
        "see the screen",
        "look at my screen",
        "look at the screen",
        "what's on my screen",
        "whats on my screen",
        "what is on my screen",
        "what is this",
        "what's this",
        "whats this",
        "can you see",
        "do you see",
        "see my screen",
    )
    return any(marker in lowered for marker in markers)


def looks_like_draw_request(text: str) -> bool:
    lowered = " ".join(str(text or "").lower().split())
    markers = (
        "draw on",
        "draw a",
        "draw the",
        "drawing",
        "illustrate",
        "sketch",
        "to do",
        "todo",
        "to-do",
        "circle the",
        "wallpaper",
        "lesson board",
        "ring the",
        "box the",
        "point at",
        "point to",
        "highlight",
        "teach me",
        "show me where",
        "where is",
        "triangle",
        "arrow",
        "teach",
        "diagram",
        "theorem",
        "pythagor",
        "cube",
        "erase",
        "figure",
        "line of action",
        "different example",
        "explain it again",
    )
    return any(marker in lowered for marker in markers)


async def describe_screen(question: str, snapshot: ScreenSnapshot) -> str:
    """Return one short spoken answer about the current screen."""

    context = screen_context_line(snapshot)
    key = os.getenv("XAI_API_KEY", "").strip()
    model = os.getenv("JINX_GROK_MODEL", "grok-4.7").strip() or "grok-4.7"
    fallback = (
        f"I can see {snapshot.app or 'the screen'}: "
        f"{snapshot.title or 'the foreground window'}."
    )
    if not key:
        return fallback

    from openai import AsyncOpenAI

    client = AsyncOpenAI(api_key=key, base_url="https://api.x.ai/v1", timeout=50.0)
    image_b64 = base64.b64encode(snapshot.image_jpeg).decode("ascii")
    prompt = (
        "You are looking at the user's screen. Answer in one or two short spoken "
        "sentences. Name the foreground app and what is visibly on screen. "
        "Do not invent text you cannot see. Do not read secrets, passwords, or keys.\n"
        f"{context}\n"
        f"User asked: {question}"
    )
    try:
        response = await asyncio.wait_for(
            client.chat.completions.create(
                model=model,
                temperature=0.2,
                max_tokens=120,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {
                                "type": "image_url",
                                "image_url": {
                                    "url": f"data:image/jpeg;base64,{image_b64}"
                                },
                            },
                        ],
                    }
                ],
            ),
            timeout=50.0,
        )
    except Exception as error:
        logger.warning(
            "Screen describe failed (%s: %s)",
            type(error).__name__,
            error,
        )
        return fallback
    text = ""
    try:
        text = str(response.choices[0].message.content or "").strip()
    except Exception:
        text = ""
    return text or fallback
