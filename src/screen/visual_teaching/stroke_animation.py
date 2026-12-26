"""Elapsed-time stroke reveal on top of the existing pen timing."""

from __future__ import annotations

import os

from src.screen.sketch import Stroke, stroke_length
from src.visual_tutor.paths import ease_in_out, partial_stroke

LIFT_SECONDS = 0.02
REPOSITION_PX_PER_SEC = 4200.0
PEN_PX_PER_SEC = 2600.0
MIN_STROKE = 0.04
MAX_STROKE = 0.48
STROKE_GAP = 0.008


def draw_speed() -> float:
    try:
        speed = float(os.environ.get("JINX_DRAW_SPEED", "1") or 1)
    except ValueError:
        speed = 1.0
    return max(0.35, min(3.0, speed))


class StrokeAnimationEngine:
    """Reveal one vector stroke by distance, with a faster middle and soft ends."""

    def duration(self, stroke: Stroke) -> float:
        length = stroke_length([stroke]) if stroke else 0.0
        raw = max(MIN_STROKE, min(MAX_STROKE, length / PEN_PX_PER_SEC))
        return raw / draw_speed()

    def advance(self, duration: float) -> float:
        return max(0.0, float(duration)) + STROKE_GAP

    def progress(self, elapsed: float, duration: float) -> float:
        if duration <= 0:
            return 1.0
        return ease_in_out(max(0.0, min(1.0, elapsed / duration)))

    def prefix(self, stroke: Stroke, elapsed: float, duration: float) -> Stroke:
        return partial_stroke(stroke, self.progress(elapsed, duration))

    def lift_seconds(self, start: tuple[float, float], end: tuple[float, float]) -> float:
        dist = ((end[0] - start[0]) ** 2 + (end[1] - start[1]) ** 2) ** 0.5
        travel = dist / REPOSITION_PX_PER_SEC
        return max(LIFT_SECONDS, min(0.08, travel))

    def lift_point(
        self,
        start: tuple[float, float],
        end: tuple[float, float],
        elapsed: float,
        duration: float,
    ) -> tuple[float, float]:
        t = 1.0 if duration <= 0 else max(0.0, min(1.0, elapsed / duration))
        t = ease_in_out(t)
        return (start[0] + (end[0] - start[0]) * t, start[1] + (end[1] - start[1]) * t)
