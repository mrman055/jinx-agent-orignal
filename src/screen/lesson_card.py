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
    canvas.create_text(
        write_x,
        write_y + points_to_px(20),
        text=str(card.get("title") or ""),
        fill=HEADING,
        anchor="w",
        font=("Segoe UI", max(16, int(round(points_to_px(20)))), "bold"),
        alpha=alpha,
    )
    check = float(card["check_px"])
    row = float(card["row"])
    for index, line in enumerate(card.get("bullets") or []):
        row_y = write_y + points_to_px(48) + index * row
        canvas.create_rectangle(
            write_x,
            row_y,
            write_x + check,
            row_y + check,
            outline=INK,
            width=max(1, int(round(points_to_px(1.5)))),
            alpha=alpha,
        )
        canvas.create_text(
            write_x + check + points_to_px(10),
            row_y + check / 2,
            text=str(line),
            fill=BODY,
            anchor="w",
            font=("Segoe UI", max(13, int(round(points_to_px(15))))),
            alpha=alpha,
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
