"""Clicky lesson window used for to-do cards.

The live HeyClicky lesson card is a small Mac-style window: rounded corners, a
1 pt dark frame, a soft shadow, a grey title bar washed with the cursor colour,
two window buttons, and a board in the muted paper tone. The writing sits on
that board. This module copies that window. It does not use a freehand outline.
"""

from __future__ import annotations

from typing import Any

from src.screen.units import points_to_px

INK = "#3380FF"
BOARD = "#EFF2F6"
HEADER = "#E3E2E4"
HEADER_WASH = "#0F7FFF"
HEADER_WASH_ALPHA = 0.08
FRAME = "#2A2A2C"
FRAME_ALPHA = 0.5
SHADOW = "#1C1E24"
SHADOW_ALPHA = 0.10
TITLE = "#6B6E76"
HEADING = "#1C1E24"
BODY = "#1C1E24"
GRID = "#D9DEE6"
CLOSE = "#FF736A"
ZOOM = "#19C332"
HEADER_PT = 28.0
PAD_PT = 24.0
RADIUS_PT = 10.0
CHECK_PT = 16.0
ROW_PT = 30.0
HEADING_PT = 26.0
CARD_DRAW_SECONDS = 0.32
HOLD_SECONDS = 3.5
FADE_SECONDS = 0.40
CHECK_SECONDS = 0.35
WRITE_BASE_SECONDS = 0.40
WRITE_PER_CHAR = 0.015


def _mix(base: str, wash: str, amount: float) -> str:
    def parts(value: str) -> tuple[int, int, int]:
        text = value.lstrip("#")
        return int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)

    a = parts(base)
    b = parts(wash)
    mixed = tuple(int(round(a[i] + (b[i] - a[i]) * amount)) for i in range(3))
    return "#{:02X}{:02X}{:02X}".format(*mixed)


HEADER_FILL = _mix(HEADER, HEADER_WASH, HEADER_WASH_ALPHA)


def layout_lesson_card(mark: dict[str, Any], dx: int = 0, dy: int = 0) -> dict[str, Any]:
    """Place a Clicky window around the requested writing area."""

    title = str(mark.get("title") or mark.get("label") or "To-do list").strip() or "To-do list"
    bullets = [
        str(item.get("text") if isinstance(item, dict) else item)
        for item in (mark.get("bullets") or [])
        if str(item.get("text") if isinstance(item, dict) else item).strip()
    ]
    header = points_to_px(HEADER_PT)
    pad = points_to_px(PAD_PT)
    radius = max(8.0, points_to_px(RADIUS_PT))
    check = points_to_px(CHECK_PT)
    row = points_to_px(ROW_PT)
    heading_h = points_to_px(HEADING_PT + 10)
    longest = max([len(title)] + [len(line) for line in bullets] + [22])
    inner_w = max(float(mark.get("width") or 0), points_to_px(18 + longest * 7.2))
    inner_h = max(
        float(mark.get("height") or 0),
        heading_h + max(1, len(bullets)) * row + pad,
    )
    write_x = max(2.0, float(mark.get("x") or 0) + dx)
    write_y = max(2.0, float(mark.get("y") or 0) + dy)
    left = max(2.0, write_x - pad)
    top = max(2.0, write_y - pad - header)
    width = (write_x + inner_w + pad) - left
    height = (write_y + inner_h + pad) - top
    return {
        "title": title,
        "window_title": title.lower()[:60],
        "bullets": bullets,
        "checks": True,
        "rounded": True,
        "lesson": True,
        "board": "grid",
        "x": left,
        "y": top,
        "width": width,
        "height": height,
        "write_x": write_x,
        "write_y": write_y,
        "inner_w": inner_w,
        "inner_h": inner_h,
        "header": header,
        "pad": pad,
        "radius": radius,
        "check_px": check,
        "row": row,
        "border": FRAME,
        "paper": BOARD,
        "header_fill": HEADER_FILL,
    }


def write_seconds(text: str) -> float:
    """Clicky writes a line for 0.4 s plus 0.015 s per character."""

    return WRITE_BASE_SECONDS + max(0, len(str(text or ""))) * WRITE_PER_CHAR


def card_motion_seconds(card: dict[str, Any]) -> float:
    """Window fade, then the heading, then each checkbox and its line."""

    total = CARD_DRAW_SECONDS + write_seconds(str(card.get("title") or ""))
    for line in card.get("bullets") or []:
        total += CHECK_SECONDS + write_seconds(str(line))
    return total


def card_motion(card: dict[str, Any], elapsed: float) -> dict[str, Any]:
    """Reveal the lesson window, then write each line while the pen follows."""

    title = str(card.get("title") or "")
    bullets = [str(line) for line in (card.get("bullets") or [])]
    motion: dict[str, Any] = {
        "window": 0.0,
        "title": 0.0,
        "items": [{"check": 0.0, "text": 0.0} for _ in bullets],
        "pen": None,
        "done": False,
    }
    if elapsed <= 0:
        return motion
    window = max(0.0, min(1.0, elapsed / max(0.05, CARD_DRAW_SECONDS)))
    motion["window"] = window
    if elapsed < CARD_DRAW_SECONDS:
        motion["pen"] = _window_pen(card, window)
        return motion

    clock = elapsed - CARD_DRAW_SECONDS
    title_dur = write_seconds(title)
    if clock < title_dur:
        motion["title"] = clock / title_dur
        motion["pen"] = _text_pen(card, title, motion["title"], heading=True)
        return motion
    motion["title"] = 1.0
    clock -= title_dur

    for index, line in enumerate(bullets):
        item = motion["items"][index]
        if clock < CHECK_SECONDS:
            item["check"] = clock / CHECK_SECONDS
            motion["pen"] = _check_pen(card, index, item["check"])
            return motion
        item["check"] = 1.0
        clock -= CHECK_SECONDS
        line_dur = write_seconds(line)
        if clock < line_dur:
            item["text"] = clock / line_dur
            motion["pen"] = _text_pen(card, line, item["text"], heading=False, index=index)
            return motion
        item["text"] = 1.0
        clock -= line_dur

    motion["done"] = True
    if bullets:
        motion["pen"] = _text_pen(card, bullets[-1], 1.0, heading=False, index=len(bullets) - 1)
    else:
        motion["pen"] = _text_pen(card, title, 1.0, heading=True)
    return motion


def _window_pen(card: dict[str, Any], window: float) -> list[float]:
    left = float(card["x"])
    top = float(card["y"])
    width = float(card["width"])
    return [left + width * max(0.15, window), top + float(card["header"]) * 0.45]


def _text_width(text: str, size: int, bold: bool = False) -> float:
    return max(0.0, len(text) * size * (0.56 if bold else 0.50))


def _text_pen(
    card: dict[str, Any],
    text: str,
    reveal: float,
    heading: bool,
    index: int = 0,
) -> list[float]:
    write_x = float(card["write_x"])
    write_y = float(card["write_y"])
    size = points_to_px(20 if heading else 15)
    shown = max(0.0, min(1.0, reveal)) * len(text)
    prefix = text[: int(shown)]
    width = _text_width(prefix, int(round(size)), bold=heading)
    if heading:
        return [write_x + width + 2.0, write_y + points_to_px(20)]
    check = float(card["check_px"])
    row = float(card["row"])
    row_y = write_y + points_to_px(48) + index * row
    return [write_x + check + points_to_px(10) + width + 2.0, row_y + check / 2]


def _check_pen(card: dict[str, Any], index: int, progress: float) -> list[float]:
    write_x = float(card["write_x"])
    write_y = float(card["write_y"])
    check = float(card["check_px"])
    row = float(card["row"])
    row_y = write_y + points_to_px(48) + index * row
    points = [
        (write_x, row_y),
        (write_x + check, row_y),
        (write_x + check, row_y + check),
        (write_x, row_y + check),
        (write_x, row_y),
    ]
    travel = max(0.0, min(1.0, progress)) * 4.0
    side = min(3, int(travel))
    frac = travel - side
    x1, y1 = points[side]
    x2, y2 = points[side + 1]
    return [x1 + (x2 - x1) * frac, y1 + (y2 - y1) * frac]


def _measure(canvas: Any, text: str, font: tuple[Any, ...]) -> float:
    measure = getattr(canvas, "text_width", None)
    if callable(measure):
        return float(measure(text, font))
    size = int(font[1]) if len(font) > 1 else 12
    bold = len(font) > 2 and str(font[2]).lower() == "bold"
    return _text_width(text, size, bold)


def _write_line(
    canvas: Any,
    x: float,
    y: float,
    text: str,
    reveal: float,
    fill: str,
    font: tuple[Any, ...],
) -> float:
    """Write left to right. The newest letter fades in, as Clicky's glyphs do."""

    if reveal <= 0 or not text:
        return x
    shown = max(0.0, min(1.0, reveal)) * len(text)
    count = min(len(text), int(shown))
    frac = shown - count
    prefix = text[:count]
    if prefix:
        canvas.create_text(x, y, text=prefix, fill=fill, anchor="w", font=font, alpha=1.0)
    end = x + _measure(canvas, prefix, font)
    if count < len(text) and frac > 0.02:
        canvas.create_text(
            end,
            y,
            text=text[count],
            fill=fill,
            anchor="w",
            font=font,
            alpha=max(0.15, frac),
        )
        end += _measure(canvas, text[count], font) * frac
    return end


def _paint_check(canvas: Any, card: dict[str, Any], index: int, progress: float) -> None:
    if progress <= 0:
        return
    write_x = float(card["write_x"])
    write_y = float(card["write_y"])
    check = float(card["check_px"])
    row = float(card["row"])
    row_y = write_y + points_to_px(48) + index * row
    corners = [
        (write_x, row_y),
        (write_x + check, row_y),
        (write_x + check, row_y + check),
        (write_x, row_y + check),
        (write_x, row_y),
    ]
    travel = max(0.0, min(1.0, progress)) * 4.0
    drawn: list[float] = [corners[0][0], corners[0][1]]
    for side in range(4):
        if travel <= side:
            break
        frac = min(1.0, travel - side)
        x1, y1 = corners[side]
        x2, y2 = corners[side + 1]
        drawn.extend([x1 + (x2 - x1) * frac, y1 + (y2 - y1) * frac])
        if frac < 1:
            break
    if len(drawn) >= 4:
        canvas.create_line(
            drawn,
            fill=INK,
            width=max(1, int(round(points_to_px(1.5)))),
        )


def paint_lesson_card(canvas: Any, card: dict[str, Any], reveal: float = 1.0) -> None:
    """Paint the lesson window. Reveal is applied as overlay opacity, not per shape."""

    del reveal
    alpha = 1.0
    left = float(card["x"])
    top = float(card["y"])
    width = float(card["width"])
    height = float(card["height"])
    radius = float(card["radius"])
    header = float(card["header"])
    canvas.create_round_rect(
        left,
        top + points_to_px(8),
        left + width,
        top + height + points_to_px(8),
        radius,
        fill=SHADOW,
        alpha=SHADOW_ALPHA * alpha,
    )
    canvas.create_round_rect(
        left - 1,
        top - 1,
        left + width + 1,
        top + height + 1,
        radius + 1,
        fill=FRAME,
        alpha=FRAME_ALPHA * alpha,
    )
    canvas.create_round_rect(
        left,
        top,
        left + width,
        top + height,
        radius,
        fill=BOARD,
        alpha=alpha,
    )
    canvas.create_header_bar(
        left,
        top,
        width,
        header,
        radius,
        fill=HEADER_FILL,
        alpha=alpha,
    )
    canvas.create_rectangle(
        left,
        top + header - 1,
        left + width,
        top + header,
        fill="#000000",
        alpha=0.10 * alpha,
    )
    _paint_grid(canvas, card, alpha)
    button_r = points_to_px(6)
    button_y = top + header / 2
    canvas.create_oval(
        left + points_to_px(16) - button_r,
        button_y - button_r,
        left + points_to_px(16) + button_r,
        button_y + button_r,
        fill=CLOSE,
        outline=CLOSE,
        alpha=alpha,
    )
    canvas.create_oval(
        left + points_to_px(36) - button_r,
        button_y - button_r,
        left + points_to_px(36) + button_r,
        button_y + button_r,
        fill=ZOOM,
        outline=ZOOM,
        alpha=alpha,
    )
    canvas.create_text(
        left + width / 2,
        top + header / 2,
        text=str(card.get("window_title") or ""),
        fill=TITLE,
        anchor="center",
        font=("Segoe UI", max(11, int(round(points_to_px(13)))), "bold"),
        alpha=alpha,
    )
    write_x = float(card["write_x"])
    write_y = float(card["write_y"])
    motion = card.get("motion") if isinstance(card.get("motion"), dict) else None
    title_reveal = 1.0 if motion is None else float(motion.get("title") or 0.0)
    heading_font = ("Segoe UI", max(16, int(round(points_to_px(20)))), "bold")
    _write_line(
        canvas,
        write_x,
        write_y + points_to_px(20),
        str(card.get("title") or ""),
        title_reveal,
        HEADING,
        heading_font,
    )
    check = float(card["check_px"])
    row = float(card["row"])
    body_font = ("Segoe UI", max(13, int(round(points_to_px(15)))))
    items = list(motion.get("items") or []) if motion is not None else []
    for index, line in enumerate(card.get("bullets") or []):
        row_y = write_y + points_to_px(48) + index * row
        item = items[index] if index < len(items) else {"check": 1.0, "text": 1.0}
        check_reveal = 1.0 if motion is None else float(item.get("check") or 0.0)
        text_reveal = 1.0 if motion is None else float(item.get("text") or 0.0)
        if motion is None or check_reveal >= 0.999:
            canvas.create_rectangle(
                write_x,
                row_y,
                write_x + check,
                row_y + check,
                outline=INK,
                width=max(1, int(round(points_to_px(1.5)))),
                alpha=alpha,
            )
        else:
            _paint_check(canvas, card, index, check_reveal)
        _write_line(
            canvas,
            write_x + check + points_to_px(10),
            row_y + check / 2,
            str(line),
            text_reveal,
            BODY,
            body_font,
        )


def _paint_grid(canvas: Any, card: dict[str, Any], alpha: float) -> None:
    left = float(card["x"])
    top = float(card["y"]) + float(card["header"])
    right = left + float(card["width"])
    bottom = float(card["y"]) + float(card["height"])
    step = max(12.0, points_to_px(16))
    x = left + step
    while x < right - 2:
        canvas.create_line(
            [x, top + 1, x, bottom - 2],
            fill=GRID,
            width=1,
            alpha=0.9 * alpha,
        )
        x += step
    y = top + step
    while y < bottom - 2:
        canvas.create_line(
            [left + 2, y, right - 2, y],
            fill=GRID,
            width=1,
            alpha=0.9 * alpha,
        )
        y += step
