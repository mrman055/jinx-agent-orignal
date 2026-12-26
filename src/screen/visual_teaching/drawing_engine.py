"""Structured vector paths for the existing overlay painter."""

from __future__ import annotations

from typing import Any

from src.screen.sketch import Stroke, mark_strokes
from src.screen.visual_teaching.handwriting import HandwritingEngine
from src.visual_tutor.paths import densify, quadratic_bezier


class DrawingEngine:
    """Build the strokes the overlay already knows how to paint."""

    def __init__(self) -> None:
        self.hand = HandwritingEngine()

    def strokes(self, mark: dict[str, Any], index: int = 0) -> list[Stroke]:
        kind = str(mark.get("do") or "").lower()
        if kind in {"write", "hand"}:
            return self.hand.strokes(
                str(mark.get("text") or mark.get("label") or ""),
                float(mark.get("x") or 0),
                float(mark.get("y") or 0),
                float(mark.get("size") or 28),
            )
        if kind in {"path", "sketch"}:
            points = mark.get("points") or []
            stroke = [(float(p[0]), float(p[1])) for p in points if isinstance(p, (list, tuple)) and len(p) >= 2]
            if len(stroke) >= 3:
                smooth: Stroke = [stroke[0]]
                for index in range(1, len(stroke) - 1):
                    mid = (
                        (stroke[index][0] + stroke[index + 1][0]) / 2.0,
                        (stroke[index][1] + stroke[index + 1][1]) / 2.0,
                    )
                    piece = quadratic_bezier(smooth[-1], stroke[index], mid)
                    smooth.extend(piece[1:])
                smooth.extend(densify([smooth[-1], stroke[-1]], 3.0)[1:])
                return [densify(smooth, 3.0)]
            return [densify(stroke, 3.0)] if len(stroke) >= 2 else []
        return mark_strokes(mark, index)
