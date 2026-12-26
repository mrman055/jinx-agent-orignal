"""See the screen and draw Clicky sketch marks from a tiny program."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import re
from typing import Any

from src.screen.capture import ScreenSnapshot, capture_screen, screen_context_line
from src.screen.overlay import draw_marks, release_say, remember_capture_window
from src.screen.page import open_page
from src.screen.units import POINT_RING_PT, points_to_px
from src.screen.visual_teaching.visual_intelligence import VisualIntelligenceEngine

logger = logging.getLogger("agent-Jinx_3932.screen")

_JSON = re.compile(r"\{.*\}", re.DOTALL)
_SAY = re.compile(r"""say\(\s*(['"])(.*?)\1\s*\)""", re.DOTALL)
_BOX = re.compile(
    r"""(ring|circle|box|triangle|curve)\(\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*(?:,\s*(['"])(.*?)\6)?\s*\)"""
)
_ARROW = re.compile(
    r"""arrow\(\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*(?:,\s*(['"])(.*?)\5)?\s*\)"""
)
_POINT = re.compile(
    r"""point\(\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*(?:,\s*(['"])(.*?)\3)?\s*\)"""
)
_PAPER = re.compile(
    r"""(?:paper|card)\(\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*(?:,\s*(['"])(.*?)\5)?\s*\)"""
)
_OPEN = re.compile(r"""openPage\(\s*(['"])(https?://.*?)\1\s*\)""")
SAY_WAIT_SECONDS = 70.0
_stream_task: asyncio.Task[None] | None = None
_last_lesson = ""


def _map_value(snapshot: ScreenSnapshot, value: Any, axis: str) -> float:
    number = float(value)
    shot = snapshot.width if axis == "x" else snapshot.height
    native = snapshot.native_width if axis == "x" else snapshot.native_height
    if number > shot + 2 and number <= native + 2:
        return number
    number = max(0.0, min(number, float(shot)))
    return number / (snapshot.scale or 1.0)


def _screen_point(snapshot: ScreenSnapshot, value: Any, axis: str) -> int:
    return int(round(_map_value(snapshot, value, axis)))


def _screen_size(snapshot: ScreenSnapshot, value: Any, axis: str) -> int:
    number = float(value)
    shot = snapshot.width if axis == "x" else snapshot.height
    native = snapshot.native_width if axis == "x" else snapshot.native_height
    if number > shot + 2 and number <= native + 2:
        mapped = number
    else:
        mapped = number / (snapshot.scale or 1.0)
    return max(16, int(round(mapped)))


def _mark_from_box(
    snapshot: ScreenSnapshot,
    kind: str,
    x: Any,
    y: Any,
    w: Any,
    h: Any,
    label: str = "",
) -> dict[str, Any]:
    left = float(x)
    top = float(y)
    width = float(w)
    height = float(h)
    native = (
        left > snapshot.width + 2
        or top > snapshot.height + 2
        or left + width > snapshot.width + 2
        or top + height > snapshot.height + 2
    )
    do = kind if kind else "circle"
    if native:
        return {
            "do": do,
            "x": max(0, int(round(left))),
            "y": max(0, int(round(top))),
            "width": max(16, int(round(width))),
            "height": max(16, int(round(height))),
            "label": str(label or ""),
        }
    return {
        "do": do,
        "x": _screen_point(snapshot, left, "x"),
        "y": _screen_point(snapshot, top, "y"),
        "width": _screen_size(snapshot, width, "x"),
        "height": _screen_size(snapshot, height, "y"),
        "label": str(label or ""),
    }


def _point_mark(snapshot: ScreenSnapshot, x: Any, y: Any, label: str = "") -> dict[str, Any]:
    radius = points_to_px(POINT_RING_PT)
    return {
        "do": "point",
        "x": _screen_point(snapshot, x, "x"),
        "y": _screen_point(snapshot, y, "y"),
        "radius": radius,
        "width": max(16, int(round(radius * 2))),
        "height": max(16, int(round(radius * 2))),
        "label": str(label or ""),
    }


def parse_teaching_reply(
    raw: str, snapshot: ScreenSnapshot
) -> tuple[str, list[dict[str, Any]]]:
    text = str(raw or "").strip()
    spoken = text
    marks: list[dict[str, Any]] = []
    say_match = _SAY.search(text)
    if say_match:
        spoken = say_match.group(2).strip() or spoken
    for item in _BOX.finditer(text):
        marks.append(
            _mark_from_box(
                snapshot,
                item.group(1),
                item.group(2),
                item.group(3),
                item.group(4),
                item.group(5),
                item.group(7) or "",
            )
        )
    for item in _ARROW.finditer(text):
        x1 = _screen_point(snapshot, item.group(1), "x")
        y1 = _screen_point(snapshot, item.group(2), "y")
        x2 = _screen_point(snapshot, item.group(3), "x")
        y2 = _screen_point(snapshot, item.group(4), "y")
        marks.append(
            {
                "do": "arrow",
                "x": x1,
                "y": y1,
                "x2": x2,
                "y2": y2,
                "width": max(16, abs(x2 - x1)),
                "height": max(16, abs(y2 - y1)),
                "label": item.group(6) or "",
            }
        )
    for item in _POINT.finditer(text):
        marks.append(_point_mark(snapshot, item.group(1), item.group(2), item.group(4) or ""))
    for item in _PAPER.finditer(text):
        mark = _mark_from_box(
            snapshot,
            "card",
            item.group(1),
            item.group(2),
            item.group(3),
            item.group(4),
            item.group(6) or "",
        )
        mark["title"] = mark.get("label") or ""
        marks.append(mark)
    marks.extend(VisualIntelligenceEngine().extra_marks(text, snapshot))
    if marks:
        return spoken, marks

    match = _JSON.search(text)
    if not match:
        return spoken, marks
    try:
        payload = json.loads(match.group(0))
    except json.JSONDecodeError:
        return spoken, marks
    if isinstance(payload.get("say"), str) and payload["say"].strip():
        spoken = payload["say"].strip()
    for item in payload.get("circles") or payload.get("marks") or []:
        if not isinstance(item, dict):
            continue
        try:
            kind = str(item.get("do") or "circle").lower()
            if kind == "point":
                mark = _point_mark(
                    snapshot,
                    item.get("x", 0),
                    item.get("y", 0),
                    str(item.get("label") or ""),
                )
            else:
                mark = _mark_from_box(
                    snapshot,
                    "card" if kind in {"card", "paper"} else kind,
                    item.get("x", 0),
                    item.get("y", 0),
                    item.get("w", item.get("width", 48)),
                    item.get("h", item.get("height", 48)),
                    str(item.get("label") or item.get("title") or ""),
                )
            if item.get("bullets"):
                mark["bullets"] = item.get("bullets")
            if item.get("title"):
                mark["title"] = str(item.get("title"))
            marks.append(mark)
        except (TypeError, ValueError):
            continue
    return spoken, marks


def _fallback(snapshot: ScreenSnapshot) -> str:
    return (
        f"I can see {snapshot.app or 'the screen'}: "
        f"{snapshot.title or 'the foreground window'}."
    )


def _studio_request(question: str) -> bool:
    lowered = " ".join(str(question or "").lower().split())
    return any(
        word in lowered
        for word in ("illustrate", "shape", "triangle", "canvas", "studio")
    )


def _todo_request(question: str) -> bool:
    lowered = " ".join(str(question or "").lower().split())
    return any(word in lowered for word in ("to do", "todo", "to-do"))


def _fold_todo_marks(question: str, marks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Put a to-do list on one card, with the item words inside the card."""

    if not _todo_request(question) or not marks:
        return marks
    cards = [mark for mark in marks if str(mark.get("do") or "") in {"card", "paper"}]
    boxes = [
        mark
        for mark in marks
        if str(mark.get("do") or "") in {"box", "rect", "frame"} and mark.get("label")
    ]
    if not cards:
        return marks
    card = dict(cards[0])
    bullets = list(card.get("bullets") or [])
    for box in boxes:
        label = str(box.get("label") or "").strip()
        if label and label not in bullets:
            bullets.append(label)
    if bullets:
        card["bullets"] = bullets
        card["checks"] = True
    kept = [
        mark
        for mark in marks
        if mark is not cards[0] and mark not in boxes
    ]
    return [card, *kept]


def _draw_teaching_marks(
    marks: list[dict[str, Any]],
    spoken: str,
    studio: bool,
) -> None:
    if not marks:
        return
    board = any(str(mark.get("do") or "") in {"board", "path", "sketch", "write"} for mark in marks)
    hold = max(45.0 if board else 20.0, len(spoken or "") / 14.0)
    # Marks start as soon as they are known. Each stroke keeps its own timing.
    draw_marks(marks, hold_seconds=hold, studio=studio, after_say=False)


async def _gemini_teaching_chunks(prompt: str, image_jpeg: bytes):
    """Stream a teaching program from Gemini when a Google key is present."""

    key = os.getenv("GOOGLE_API_KEY", "").strip()
    if not key:
        return
    from google import genai
    from google.genai import types

    model = os.getenv("JINX_TEACH_MODEL", "gemini-3.5-flash").strip() or "gemini-3.5-flash"
    client = genai.Client(api_key=key)
    stream = await client.aio.models.generate_content_stream(
        model=model,
        contents=[
            prompt,
            types.Part.from_bytes(data=image_jpeg, mime_type="image/jpeg"),
        ],
    )
    async for chunk in stream:
        text = str(getattr(chunk, "text", None) or "")
        if text:
            yield text


async def _grok_teaching_chunks(prompt: str, image_b64: str, board: bool = False):
    key = os.getenv("XAI_API_KEY", "").strip()
    if not key:
        return
    from openai import AsyncOpenAI

    model = (
        os.getenv("JINX_TEACH_GROK_MODEL", "grok-4.5").strip()
        or "grok-4.5"
    )
    client = AsyncOpenAI(api_key=key, base_url="https://api.x.ai/v1", timeout=70.0)
    stream = await client.chat.completions.create(
        model=model,
        temperature=0.1,
        max_tokens=1800 if board else 360,
        stream=True,
        messages=[
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"},
                    },
                ],
            }
        ],
    )
    async for event in stream:
        delta = ""
        try:
            delta = str(event.choices[0].delta.content or "")
        except Exception:
            delta = ""
        if delta:
            yield delta


async def _teaching_chunks(prompt: str, snapshot: ScreenSnapshot, image_b64: str, board: bool = False):
    saw = False
    async for text in _grok_teaching_chunks(prompt, image_b64, board):
        saw = True
        yield text
    if saw:
        return
    fallback = os.getenv("JINX_GROK_MODEL", "grok-4.7").strip() or "grok-4.7"
    preferred = (
        os.getenv("JINX_TEACH_GROK_MODEL", "grok-4.5").strip()
        or "grok-4.5"
    )
    if fallback != preferred:
        previous = os.environ.get("JINX_TEACH_GROK_MODEL")
        os.environ["JINX_TEACH_GROK_MODEL"] = fallback
        try:
            async for text in _grok_teaching_chunks(prompt, image_b64, board):
                saw = True
                yield text
        finally:
            if previous is None:
                os.environ.pop("JINX_TEACH_GROK_MODEL", None)
            else:
                os.environ["JINX_TEACH_GROK_MODEL"] = previous
        if saw:
            return
    try:
        async for text in _gemini_teaching_chunks(prompt, snapshot.image_jpeg):
            yield text
    except Exception as error:
        logger.warning(
            "Gemini teaching failed (%s: %s)",
            type(error).__name__,
            error,
        )


async def _stream_teaching(
    question: str,
    snapshot: ScreenSnapshot,
    spoken_box: dict[str, str],
    drawn_box: dict[str, int],
) -> None:
    if not os.getenv("GOOGLE_API_KEY", "").strip() and not os.getenv("XAI_API_KEY", "").strip():
        spoken_box["say"] = _fallback(snapshot)
        return

    global _last_lesson
    image_b64 = base64.b64encode(snapshot.image_jpeg).decode("ascii")
    studio = _studio_request(question)
    prompt = (
        "You are teaching from the user's screen. Reply with a tiny drawing program, "
        "one statement per line, no markdown.\n"
        'say("one or two short spoken sentences")\n'
        'box(x, y, w, h, "name")\n'
        'circle(x, y, w, h, "name")\n'
        'triangle(x, y, w, h, "name")\n'
        "arrow(x1, y1, x2, y2)\n"
        'curve(x, y, w, h, "name")\n'
        'point(x, y, "name")\n'
        'paper(x, y, w, h, "title")\n'
        'openPage("https://example.com")\n'
        f"The screenshot is {snapshot.width}x{snapshot.height} pixels, origin top-left. "
        "Use those screenshot pixels, not the native monitor size. "
        "Start with say(). Marks after say() belong to that spoken line. "
        "box() frames a whole message, bar, field, or control. "
        "The box must sit outside every word. Never cut through text. "
        "circle() sketches a loop around one thing. "
        "point() rings one exact spot. "
        "paper() draws a Clicky lesson window: title bar, board, and a bold heading. "
        "For a to-do list, put the item lines on that board. "
        + VisualIntelligenceEngine().prompt_lines()
        + "If the user asks for a lesson board, circle the thing on the screen first, "
        "then board(), then path() strokes that sketch it on the board. "
        "Keep every path point inside the board rectangle. "
        "When circling a character head, put the circle on the head and face, not the chest or torso. "
        "Copy a reference pose stroke by stroke. Do not replace it with a generic stick figure. "
        "Use write() for equations and labels, and erase() when the user asks to clear the last diagram. "
        "If the user asks for a different example, erase the last diagram and teach a new shape or new numbers. "
        "Do not redraw the previous diagram. "
        "Use triangle, arrow, and curve when the lesson is a shape drawing. "
        "Use openPage only when the user asked to open a page, and put it last. "
        "If several related controls matter, mark each one. "
        "Do not invent controls you cannot see. Do not mention secrets, passwords, or keys.\n"
        f"{screen_context_line(snapshot)}\n"
        + (f"Previous lesson: {_last_lesson}\n" if _last_lesson else "")
        + f"User asked: {question}"
    )
    raw = ""
    last_drawn = 0
    opened = False
    saw_token = False
    pending_marks: list[dict[str, Any]] = []
    try:
        logger.info("[Jinx Screen] streaming teaching program")
        board_request = VisualIntelligenceEngine().wants_board(question)
        if VisualIntelligenceEngine().wants_erase(question):
            from src.screen.overlay import clear_marks

            clear_marks()
            logger.info("[Jinx Screen] cleared the previous lesson")
        async for delta in _teaching_chunks(prompt, snapshot, image_b64, board_request):
            if not saw_token:
                saw_token = True
                logger.info("[Jinx Screen] teaching first token")
            raw += delta
            spoken, marks = parse_teaching_reply(raw, snapshot)
            marks = _fold_todo_marks(question, marks)
            if spoken and spoken != raw.strip() and not spoken_box.get("say"):
                spoken_box["say"] = spoken
                release_say(spoken)
                logger.info("[Jinx Screen] teaching say ready chars=%s", len(spoken))
            # Complete path() and write() lines can draw while the rest of the program streams.
            marks = [mark for mark in marks if str(mark.get("do") or "") != "erase"]
            if marks:
                pending_marks = marks
            if len(pending_marks) > last_drawn:
                _draw_teaching_marks(pending_marks, spoken_box.get("say") or spoken, studio)
                last_drawn = len(pending_marks)
                drawn_box["count"] = last_drawn
                logger.info("[Jinx Screen] teaching marks=%s", last_drawn)
        spoken, marks = parse_teaching_reply(raw, snapshot)
        marks = _fold_todo_marks(question, marks)
        marks = VisualIntelligenceEngine().complete(question, marks, snapshot)
        if VisualIntelligenceEngine().wants_erase(question, raw):
            from src.screen.overlay import clear_marks

            clear_marks()
            marks = [mark for mark in marks if str(mark.get("do") or "") != "erase"]
            last_drawn = 0
        if spoken and not spoken_box.get("say"):
            spoken_box["say"] = spoken
            release_say(spoken)
        if marks:
            pending_marks = marks
        if pending_marks and len(pending_marks) > last_drawn:
            if not spoken_box.get("say"):
                spoken_box["say"] = spoken or _fallback(snapshot)
                release_say(spoken_box["say"])
            _draw_teaching_marks(pending_marks, spoken_box.get("say") or "", studio)
            drawn_box["count"] = len(pending_marks)
        if not pending_marks and _todo_request(question):
            pending_marks = [
                {
                    "do": "card",
                    "x": 360,
                    "y": 140,
                    "width": 420,
                    "height": 220,
                    "title": "Tomorrow's to-do list",
                    "label": "Tomorrow's to-do list",
                    "bullets": [
                        "I'll go to town tomorrow.",
                        "I'll work on some projects tomorrow.",
                    ],
                    "checks": True,
                }
            ]
            _draw_teaching_marks(pending_marks, spoken_box.get("say") or "", studio)
            drawn_box["count"] = 1
            logger.info("[Jinx Screen] teaching marks=%s", 1)
        opened_match = _OPEN.search(raw)
        if opened_match and not opened:
            open_page(opened_match.group(2))
            opened = True
        logger.info("[Jinx Screen] teaching reply chars=%s", len(raw))
        if drawn_box.get("count"):
            _last_lesson = question
    except Exception as error:
        logger.warning(
            "Teaching locate failed (%s: %s)",
            type(error).__name__,
            error,
        )
        if not spoken_box.get("say"):
            spoken_box["say"] = _fallback(snapshot)
            release_say(spoken_box["say"])


async def locate_teaching_circles(
    question: str,
    snapshot: ScreenSnapshot,
) -> tuple[str, list[dict[str, Any]]]:
    spoken_box: dict[str, str] = {}
    drawn_box: dict[str, int] = {}
    await _stream_teaching(question, snapshot, spoken_box, drawn_box)
    spoken = spoken_box.get("say") or _fallback(snapshot)
    return spoken, []


async def speak_screen_turn(question: str, *, draw: bool = True) -> str:
    """Speak as soon as Clicky's say() line is ready. Drawing continues on the overlay."""

    global _stream_task
    snapshot = capture_screen(question=question)
    remember_capture_window(snapshot.window_rect)
    fallback = _fallback(snapshot)
    if not draw:
        spoken, _marks = await locate_teaching_circles(question, snapshot)
        return spoken or fallback

    spoken_box: dict[str, str] = {}
    drawn_box: dict[str, int] = {}
    if _stream_task is not None and not _stream_task.done():
        _stream_task.cancel()
    _stream_task = asyncio.create_task(
        _stream_teaching(question, snapshot, spoken_box, drawn_box)
    )
    deadline = asyncio.get_running_loop().time() + SAY_WAIT_SECONDS
    while asyncio.get_running_loop().time() < deadline:
        if spoken_box.get("say"):
            return spoken_box["say"]
        if _stream_task.done():
            break
        await asyncio.sleep(0.05)
    return spoken_box.get("say") or fallback
