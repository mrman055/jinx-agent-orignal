"""Structured vector paths for the existing overlay painter."""

from __future__ import annotations

from typing import Any

from src.screen.sketch import Stroke, mark_strokes
from src.screen.visual_teaching.handwriting import HandwritingEngine
from src.visual_tutor.paths import cubic_bezier, densify, quadratic_bezier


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
            if len(stroke) >= 4:
                smooth: Stroke = []
                for index in range(len(stroke) - 1):
                    p0 = stroke[index - 1] if index else stroke[index]
                    p1 = stroke[index]
                    p2 = stroke[index + 1]
                    p3 = stroke[index + 2] if index + 2 < len(stroke) else p2
                    c1 = (p1[0] + (p2[0] - p0[0]) / 6.0, p1[1] + (p2[1] - p0[1]) / 6.0)
                    c2 = (p2[0] - (p3[0] - p1[0]) / 6.0, p2[1] - (p3[1] - p1[1]) / 6.0)
                    piece = cubic_bezier(p1, c1, c2, p2, steps=8)
                    smooth.extend(piece if not smooth else piece[1:])
                return [densify(smooth, 2.0)]
            if len(stroke) >= 3:
                mid = (
                    (stroke[1][0] + stroke[2][0]) / 2.0,
                    (stroke[1][1] + stroke[2][1]) / 2.0,
                )
                return [densify(quadratic_bezier(stroke[0], stroke[1], mid) + [stroke[2]], 3.0)]
            return [densify(stroke, 3.0)] if len(stroke) >= 2 else []
        return mark_strokes(mark, index)
