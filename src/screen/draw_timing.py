"""Clicky screen-pen timing for teaching marks.

HeyClicky's screen canvas uses SCREEN_PEN:
per 1400, base 0.25, min 0.3, max 1.4. A ring's stroke lasts
pen(pi * (rx + ry) * 1.06). Sequential mode draws one ink stroke at a time,
so the next stroke starts after the current duration plus 0.03s.
"""

from __future__ import annotations

import math

PEN_PER = 1400.0
PEN_BASE = 0.25
PEN_MIN = 0.3
PEN_MAX = 1.4
ADVANCE = 0.7
SEQUENTIAL_GAP = 0.03


def pen_duration(length: float) -> float:
    return max(PEN_MIN, min(PEN_MAX, PEN_BASE + max(0.0, length) / PEN_PER))


def ring_duration(width: float, height: float) -> float:
    rx = max(1.0, float(width) / 2.0)
    ry = max(1.0, float(height) / 2.0)
    return pen_duration(math.pi * (rx + ry) * 1.06)


def ring_advance(width: float, height: float) -> float:
    return ring_duration(width, height) * ADVANCE


def sequential_advance(duration: float) -> float:
    return max(0.0, float(duration)) + SEQUENTIAL_GAP
