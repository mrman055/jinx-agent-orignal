"""Turn a teaching request into screen marks and a lesson-board sketch."""

from __future__ import annotations

import re
from typing import Any

_BOARD = re.compile(r"lesson board|draw and explain|sketch", re.I)
_PATH = re.compile(
    r"""(?:path|sketch)\(\s*((?:-?\d+(?:\.\d+)?\s*,\s*)+-?\d+(?:\.\d+)?)\s*\)"""
)
_BOARD_CALL = re.compile(
    r"""board\(\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*(?:,\s*(['"])(.*?)\5)?\s*\)"""
)


class VisualIntelligenceEngine:
    """Read the teaching program and keep screen circles off the lesson board."""

    def wants_board(self, question: str) -> bool:
        return bool(_BOARD.search(question or ""))

    def _map(self, snapshot: Any, value: float, axis: str) -> float:
        shot = float(snapshot.width if axis == "x" else snapshot.height)
        native = float(snapshot.native_width if axis == "x" else snapshot.native_height)
        if value > shot + 2 and value <= native + 2:
            return value
        return value / float(getattr(snapshot, "scale", 1.0) or 1.0)

    def extra_marks(self, raw: str, snapshot: Any) -> list[dict[str, Any]]:
        marks: list[dict[str, Any]] = []
        for item in _BOARD_CALL.finditer(raw or ""):
            x = self._map(snapshot, float(item.group(1)), "x")
            y = self._map(snapshot, float(item.group(2)), "y")
            w = self._map(snapshot, float(item.group(3)), "x")
            h = self._map(snapshot, float(item.group(4)), "y")
            title = item.group(6) or "Lesson"
            marks.append(
                {
                    "do": "board",
                    "x": int(round(x)),
                    "y": int(round(y)),
                    "width": max(180, int(round(w))),
                    "height": max(140, int(round(h))),
                    "title": title,
                    "label": title,
                    "layer": "board",
                }
            )
        for item in _PATH.finditer(raw or ""):
            nums = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", item.group(1))]
            points = [
                [self._map(snapshot, nums[i], "x"), self._map(snapshot, nums[i + 1], "y")]
                for i in range(0, len(nums) - 1, 2)
            ]
            if len(points) >= 2:
                marks.append({"do": "path", "points": points, "layer": "board", "x": 0, "y": 0, "width": 12, "height": 12})
        return marks

    def complete(
        self,
        question: str,
        marks: list[dict[str, Any]],
        snapshot: Any,
    ) -> list[dict[str, Any]]:
        if not self.wants_board(question):
            return marks
        kept = [
            mark
            for mark in marks
            if str(mark.get("do") or "") in {"circle", "ring", "ellipse", "board", "card", "paper", "path", "sketch", "write"}
        ]
        marks = kept or marks
        if any(str(mark.get("do") or "") in {"board", "card", "paper"} for mark in marks):
            return marks
        width = int(getattr(snapshot, "native_width", 1280) or 1280)
        height = int(getattr(snapshot, "native_height", 720) or 720)
        board = {
            "do": "board",
            "x": int(width * 0.56),
            "y": int(height * 0.12),
            "width": max(280, int(width * 0.38)),
            "height": max(240, int(height * 0.68)),
            "title": "Midair pose",
            "label": "Midair pose",
            "layer": "board",
        }
        return [*marks, board]

    def prompt_lines(self) -> str:
        return (
            'board(x, y, w, h, "title") opens a lesson board.\n'
            "path(x1, y1, x2, y2, ...) sketches one stroke on that board, in screenshot pixels.\n"
            "Put the screen circle first, then the board, then the sketch strokes.\n"
        )
