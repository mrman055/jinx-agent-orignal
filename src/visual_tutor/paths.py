"""Bezier sampling, easing, and partial stroke reveal."""

from __future__ import annotations

import math

Point = tuple[float, float]
Stroke = list[Point]


def dist(a: Point, b: Point) -> float:
    return math.hypot(b[0] - a[0], b[1] - a[1])


def stroke_length(points: Stroke) -> float:
    if len(points) < 2:
        return 0.0
    return sum(dist(points[i - 1], points[i]) for i in range(1, len(points)))


def ease_in_out(t: float) -> float:
    """Smoothstep easing. Fast through the middle, gentle at the ends."""

    u = 0.0 if t < 0 else 1.0 if t > 1 else float(t)
    return u * u * (3.0 - 2.0 * u)


def quadratic_bezier(p0: Point, p1: Point, p2: Point, steps: int | None = None) -> Stroke:
    span = dist(p0, p1) + dist(p1, p2)
    count = steps if steps is not None else max(12, int(math.ceil(span / 4.0)))
    points: Stroke = []
    for i in range(count + 1):
        t = i / count
        u = 1.0 - t
        x = u * u * p0[0] + 2 * u * t * p1[0] + t * t * p2[0]
        y = u * u * p0[1] + 2 * u * t * p1[1] + t * t * p2[1]
        points.append((x, y))
    return points


def cubic_bezier(p0: Point, p1: Point, p2: Point, p3: Point, steps: int | None = None) -> Stroke:
    span = dist(p0, p1) + dist(p1, p2) + dist(p2, p3)
    count = steps if steps is not None else max(16, int(math.ceil(span / 4.0)))
    points: Stroke = []
    for i in range(count + 1):
        t = i / count
        u = 1.0 - t
        x = (
            u * u * u * p0[0]
            + 3 * u * u * t * p1[0]
            + 3 * u * t * t * p2[0]
            + t * t * t * p3[0]
        )
        y = (
            u * u * u * p0[1]
            + 3 * u * u * t * p1[1]
            + 3 * u * t * t * p2[1]
            + t * t * t * p3[1]
        )
        points.append((x, y))
    return points


def densify(points: Stroke, spacing: float = 4.0) -> Stroke:
    if len(points) < 2:
        return list(points)
    out: Stroke = [points[0]]
    for a, b in zip(points, points[1:]):
        length = dist(a, b)
        steps = max(1, int(math.ceil(length / max(1.0, spacing))))
        for step in range(1, steps + 1):
            t = step / steps
            out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
    return out


def partial_stroke(points: Stroke, progress: float) -> Stroke:
    """Return the prefix of a polyline at eased progress 0..1."""

    if not points:
        return []
    if progress <= 0:
        return [points[0]]
    if progress >= 1 or len(points) == 1:
        return list(points)
    lengths = [dist(points[i - 1], points[i]) for i in range(1, len(points))]
    total = sum(lengths)
    if total <= 0:
        return [points[0]]
    target = total * progress
    drawn: Stroke = [points[0]]
    walked = 0.0
    for i, length in enumerate(lengths, start=1):
        if walked + length >= target:
            remain = 0.0 if length <= 0 else (target - walked) / length
            a = points[i - 1]
            b = points[i]
            drawn.append((a[0] + (b[0] - a[0]) * remain, a[1] + (b[1] - a[1]) * remain))
            return drawn
        drawn.append(points[i])
        walked += length
    return drawn


def tip_of(points: Stroke) -> Point | None:
    return points[-1] if points else None
