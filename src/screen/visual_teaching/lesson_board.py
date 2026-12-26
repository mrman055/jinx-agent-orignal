"""Floating lesson board: drag, resize, and follow-up buttons."""

from __future__ import annotations

from typing import Any

from src.screen.lesson_card import layout_lesson_card, paint_lesson_card
from src.screen.units import points_to_px

BUTTONS = ("Again", "Clear")


class LessonBoardEngine:
    """Keep the lesson board separate from screen annotations."""

    def __init__(self) -> None:
        self.dx = 0.0
        self.dy = 0.0
        self.scale = 1.0
        self._drag: tuple[float, float, float, float] | None = None
        self._resize: tuple[float, float, float] | None = None

    def reset(self) -> None:
        self.dx = 0.0
        self.dy = 0.0
        self.scale = 1.0
        self._drag = None
        self._resize = None

    def layout(self, mark: dict[str, Any], origin: tuple[int, int] = (0, 0)) -> dict[str, Any]:
        card = layout_lesson_card(mark, origin[0], origin[1])
        card["x"] = float(card["x"]) + self.dx
        card["y"] = float(card["y"]) + self.dy
        card["width"] = float(card["width"]) * self.scale
        card["height"] = float(card["height"]) * self.scale
        card["header"] = float(card["header"]) * min(1.15, max(0.85, self.scale))
        card["write_x"] = float(card["write_x"]) + self.dx
        card["write_y"] = float(card["write_y"]) + self.dy
        card["origin_x"] = float(card["x"]) - self.dx
        card["origin_y"] = float(card["y"]) - self.dy
        card["buttons"] = list(BUTTONS)
        card["layer"] = "board"
        return card

    def paint(self, canvas: Any, card: dict[str, Any], reveal: float = 1.0) -> None:
        paint_lesson_card(canvas, card, reveal)
        self._paint_buttons(canvas, card)

    def hit(self, card: dict[str, Any], x: float, y: float) -> str:
        left = float(card["x"])
        top = float(card["y"])
        width = float(card["width"])
        height = float(card["height"])
        header = float(card["header"])
        if left + width - 16 <= x <= left + width + 4 and top + height - 16 <= y <= top + height + 4:
            return "resize"
        for index, name in enumerate(BUTTONS):
            bx, by, bw, bh = self._button_box(card, index)
            if bx <= x <= bx + bw and by <= y <= by + bh:
                return name
        if left <= x <= left + width and top <= y <= top + header:
            return "drag"
        if left <= x <= left + width and top <= y <= top + height:
            return "board"
        return ""

    def begin(self, card: dict[str, Any], x: float, y: float) -> str:
        action = self.hit(card, x, y)
        if action == "drag":
            self._drag = (x, y, self.dx, self.dy)
        elif action == "resize":
            self._resize = (x, y, self.scale)
        return action

    def move(self, x: float, y: float) -> None:
        if self._drag:
            self.dx = self._drag[2] + (x - self._drag[0])
            self.dy = self._drag[3] + (y - self._drag[1])
        elif self._resize:
            delta = ((x - self._resize[0]) + (y - self._resize[1])) / 280.0
            self.scale = max(0.7, min(1.8, self._resize[2] + delta))

    def end(self) -> None:
        self._drag = None
        self._resize = None

    def _button_box(self, card: dict[str, Any], index: int) -> tuple[float, float, float, float]:
        width = points_to_px(54)
        height = points_to_px(18)
        gap = points_to_px(8)
        right = float(card["x"]) + float(card["width"]) - points_to_px(12)
        top = float(card["y"]) + float(card["height"]) - height - points_to_px(10)
        left = right - (len(BUTTONS) - index) * (width + gap) + gap
        return left, top, width, height

    def _paint_buttons(self, canvas: Any, card: dict[str, Any]) -> None:
        for index, name in enumerate(BUTTONS):
            x, y, w, h = self._button_box(card, index)
            canvas.create_round_rect(x, y, x + w, y + h, 6, fill="#E7EEF8", alpha=1.0)
            canvas.create_text(
                x + w / 2,
                y + h / 2,
                text=name,
                fill="#1C1E24",
                anchor="center",
                font=("Segoe UI", 10, "bold"),
            )
