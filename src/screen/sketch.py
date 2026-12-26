"""Clicky screen strokes: even 3.5 pt pen on Clicky's hand-drawn centreline.

A sharp box is one handSegments pass that closes and runs a little past the
start. A circle is ellipsePts with wobble and a 1.06 turn. A point ring uses
wobble 0.4. An arrow draws the shaft, then the top fin, then the bottom fin.
"""

from __future__ import annotations

import math
from typing import Callable

HAND = 1.0
Point = tuple[float, float]
Stroke = list[Point]


def rng(seed: str) -> Callable[[], float]:
    state = 0
    for char in str(seed):
        state = (state * 31 + ord(char)) & 0xFFFFFFFF

    def _next() -> float:
        nonlocal state
        state = (state * 1664525 + 1013904223) & 0xFFFFFFFF
        return state / 4294967296

    return _next


def _dist(a: Point, b: Point) -> float:
    return math.hypot(b[0] - a[0], b[1] - a[1])


def hand_segments(
    pts: list[Point],
    closed: bool,
    rand: Callable[[], float],
    amt: float = 1.0,
    bow_style: str | None = None,
    jitter: float = 0.0,
) -> Stroke:
    """Clicky handSegments. Default bow is the small paper bend; 'pen' is the walkthrough bend."""

    if len(pts) < 2:
        return list(pts)
    from src.screen.units import points_to_px, system_dpi

    unit = system_dpi() / 72.0
    if jitter:
        pts = [
            (
                p[0] + (rand() * 2 - 1) * points_to_px(jitter),
                p[1] + (rand() * 2 - 1) * points_to_px(jitter),
            )
            for p in pts
        ]
    src = [*pts, pts[0]] if closed else list(pts)
    out: Stroke = [src[0]]
    for i in range(1, len(src)):
        a = src[i - 1]
        b = src[i]
        length = _dist(a, b)
        steps = max(2, math.ceil(length / 5))
        length_pt = length / unit
        pen_bow = length_pt * 0.03 if length_pt < 24 else min(max(length_pt * 0.03, 2), 7)
        if bow_style == "pen":
            bow = (-1 if rand() < 0.5 else 1) * pen_bow * (0.6 + 0.4 * rand()) / unit * amt
        else:
            bow = (rand() - 0.5) * min(3.2, length_pt * 0.03) * amt * HAND * unit
        nx = -(b[1] - a[1]) / (length or 1)
        ny = (b[0] - a[0]) / (length or 1)
        for step in range(1, steps + 1):
            t = step / steps
            k = math.sin(math.pi * t) * bow
            out.append(
                (
                    a[0] + (b[0] - a[0]) * t + nx * k,
                    a[1] + (b[1] - a[1]) * t + ny * k,
                )
            )
    return out


def straight_segment(a: Point, b: Point) -> Stroke:
    """Even points along one straight edge, for a smooth pen reveal."""

    length = _dist(a, b)
    steps = max(2, math.ceil(length / 5))
    return [
        (
            a[0] + (b[0] - a[0]) * step / steps,
            a[1] + (b[1] - a[1]) * step / steps,
        )
        for step in range(steps + 1)
    ]


def box_strokes(x: float, y: float, w: float, h: float, seed: str) -> list[Stroke]:
    """Clicky sharp rect: handSegments around the box, then a little past the start."""

    pts = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
    overshoot = min(6.0, abs(w) * 0.06)
    path = [*pts, (x, y), (x + overshoot, y + 1)]
    return [hand_segments(path, False, rng(seed), 1.0)]


def circle_stroke(
    cx: float,
    cy: float,
    rx: float,
    ry: float,
    seed: str,
    wobble: float = 1.0,
    overshoot: bool = True,
) -> Stroke:
    """Clicky ellipsePts: random start, slight wobble, 1.06 turn when the outline is on."""

    rx = max(4.0, rx)
    ry = max(4.0, ry)
    rand = rng(seed)
    count = max(28, round((rx + ry) / 2.2))
    start = rand() * math.pi * 2
    span = math.pi * 2 * (1.06 if overshoot else 1)
    phase_a = rand() * 6
    phase_b = rand() * 6
    points: Stroke = []
    for i in range(count + 1):
        angle = start + span * i / count
        swell = 1 + wobble * HAND * (
            0.018 * math.sin(angle * 2 + phase_a) + 0.012 * math.sin(angle * 3 + phase_b)
        )
        if overshoot:
            swell += 0.02 * wobble * i / count
        points.append((cx + math.cos(angle) * rx * swell, cy + math.sin(angle) * ry * swell))
    return points


def point_ring_stroke(cx: float, cy: float, radius: float, seed: str) -> Stroke:
    """Clicky point(): circle with wobble 0.4."""

    return circle_stroke(cx, cy, radius, radius, seed, wobble=0.4, overshoot=True)


def triangle_strokes(
    x: float,
    y: float,
    w: float,
    h: float,
    seed: str,
) -> list[Stroke]:
    """Upright triangle: left base to apex, apex to right base, base back."""

    del seed
    apex = (x + w / 2, y)
    left = (x, y + h)
    right = (x + w, y + h)
    return [
        straight_segment(left, apex),
        straight_segment(apex, right),
        straight_segment(right, left),
    ]


def curve_stroke(
    x: float,
    y: float,
    w: float,
    h: float,
    seed: str,
) -> Stroke:
    """A smooth curve across the box, left to right."""

    del seed
    pts = [
        (x, y + h * 0.7),
        (x + w * 0.33, y + h * 0.2),
        (x + w * 0.66, y + h * 0.85),
        (x + w, y + h * 0.35),
    ]
    stroke: Stroke = []
    for i in range(1, len(pts)):
        piece = straight_segment(pts[i - 1], pts[i])
        stroke.extend(piece if i == 1 else piece[1:])
    return stroke


def arrow_strokes(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    seed: str,
    head: float = 16.0,
) -> list[Stroke]:
    """Shaft first, then the top fin, then the bottom fin. Lines stay wavy."""

    del seed
    shaft = straight_segment((x1, y1), (x2, y2))
    tip = shaft[-1]
    prev = shaft[max(0, len(shaft) - 6)]
    angle = math.atan2(tip[1] - prev[1], tip[0] - prev[0])
    head_angle = math.pi / 7
    top = (
        tip[0] - head * math.cos(angle - head_angle),
        tip[1] - head * math.sin(angle - head_angle),
    )
    bottom = (
        tip[0] - head * math.cos(angle + head_angle),
        tip[1] - head * math.sin(angle + head_angle),
    )
    # A rightward shaft: the fin with the smaller y is the top fin.
    if top[1] > bottom[1]:
        top, bottom = bottom, top
    return [shaft, straight_segment(top, tip), straight_segment(bottom, tip)]


def mark_strokes(mark: dict, index: int = 0) -> list[Stroke]:
    kind = str(mark.get("do") or "ring").lower()
    x = float(mark.get("x", 0))
    y = float(mark.get("y", 0))
    w = float(mark.get("width", mark.get("w", 48)))
    h = float(mark.get("height", mark.get("h", 48)))
    seed = f"{kind}:{int(x)}:{int(y)}:{int(w)}:{int(h)}:{index}"
    if kind in {"box", "rect", "frame"}:
        return box_strokes(x, y, w, h, seed)
    if kind in {"triangle", "tri"}:
        return triangle_strokes(x, y, w, h, seed)
    if kind == "arrow":
        x2 = float(mark.get("x2", x + w))
        y2 = float(mark.get("y2", y + h))
        return arrow_strokes(x, y, x2, y2, seed)
    if kind in {"curve", "line"}:
        return [curve_stroke(x, y, w, h, seed)]
    if kind == "point":
        radius = max(4.0, float(mark.get("radius", 12)))
        return [point_ring_stroke(x, y, radius, seed)]
    if kind in {"card", "paper", "board"}:
        return []
    return [circle_stroke(x + w / 2, y + h / 2, w / 2, h / 2, seed)]


def stroke_length(strokes: list[Stroke]) -> float:
    total = 0.0
    for stroke in strokes:
        for i in range(1, len(stroke)):
            total += _dist(stroke[i - 1], stroke[i])
    return total
