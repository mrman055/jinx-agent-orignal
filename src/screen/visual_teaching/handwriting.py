"""Handwritten letter strokes for the lesson board.

Each letter is a short list of pen paths in a 0..1 box. The overlay draws
those paths with the existing even pen. No font tracer and no wobble library
is used.
"""

from __future__ import annotations

from src.screen.sketch import Point, Stroke
from src.visual_tutor.paths import densify, quadratic_bezier

# Stroke paths in a unit box, origin top-left. Several strokes mean a pen lift.
_GLYPHS: dict[str, list[list[tuple[float, float]]]] = {
    "A": [[(0.1, 1), (0.5, 0), (0.9, 1)], [(0.28, 0.62), (0.72, 0.62)]],
    "B": [[(0.15, 0), (0.15, 1)], [(0.15, 0), (0.7, 0.08), (0.78, 0.28), (0.15, 0.48)], [(0.15, 0.48), (0.78, 0.58), (0.8, 0.86), (0.15, 1)]],
    "C": [[(0.82, 0.18), (0.5, 0.02), (0.18, 0.22), (0.12, 0.5), (0.2, 0.8), (0.52, 0.98), (0.84, 0.8)]],
    "D": [[(0.16, 0), (0.16, 1)], [(0.16, 0), (0.62, 0.06), (0.86, 0.5), (0.62, 0.94), (0.16, 1)]],
    "E": [[(0.78, 0.04), (0.18, 0.04), (0.18, 1), (0.8, 1)], [(0.18, 0.5), (0.64, 0.5)]],
    "F": [[(0.78, 0.04), (0.18, 0.04), (0.18, 1)], [(0.18, 0.48), (0.62, 0.48)]],
    "G": [[(0.82, 0.2), (0.5, 0.02), (0.16, 0.24), (0.12, 0.55), (0.28, 0.92), (0.7, 0.96), (0.86, 0.7), (0.86, 0.52), (0.55, 0.52)]],
    "H": [[(0.16, 0), (0.16, 1)], [(0.84, 0), (0.84, 1)], [(0.16, 0.5), (0.84, 0.5)]],
    "I": [[(0.5, 0), (0.5, 1)], [(0.28, 0), (0.72, 0)], [(0.28, 1), (0.72, 1)]],
    "J": [[(0.7, 0), (0.7, 0.78), (0.52, 0.98), (0.28, 0.86)]],
    "K": [[(0.18, 0), (0.18, 1)], [(0.8, 0.04), (0.18, 0.5), (0.82, 1)]],
    "L": [[(0.2, 0), (0.2, 1), (0.82, 1)]],
    "M": [[(0.1, 1), (0.1, 0), (0.5, 0.62), (0.9, 0), (0.9, 1)]],
    "N": [[(0.14, 1), (0.14, 0), (0.86, 1), (0.86, 0)]],
    "O": [[(0.5, 0.04), (0.18, 0.22), (0.12, 0.52), (0.22, 0.84), (0.5, 0.98), (0.8, 0.84), (0.88, 0.5), (0.78, 0.2), (0.5, 0.04)]],
    "P": [[(0.16, 1), (0.16, 0), (0.7, 0.06), (0.82, 0.28), (0.68, 0.5), (0.16, 0.52)]],
    "Q": [[(0.5, 0.04), (0.18, 0.22), (0.12, 0.52), (0.22, 0.84), (0.5, 0.98), (0.8, 0.84), (0.88, 0.5), (0.78, 0.2), (0.5, 0.04)], [(0.62, 0.72), (0.9, 1)]],
    "R": [[(0.16, 1), (0.16, 0), (0.7, 0.06), (0.82, 0.28), (0.66, 0.5), (0.16, 0.52)], [(0.42, 0.52), (0.84, 1)]],
    "S": [[(0.8, 0.16), (0.5, 0.02), (0.2, 0.16), (0.28, 0.42), (0.72, 0.58), (0.8, 0.84), (0.48, 0.98), (0.18, 0.84)]],
    "T": [[(0.12, 0.04), (0.88, 0.04)], [(0.5, 0.04), (0.5, 1)]],
    "U": [[(0.16, 0), (0.16, 0.72), (0.32, 0.96), (0.68, 0.96), (0.84, 0.72), (0.84, 0)]],
    "V": [[(0.1, 0), (0.5, 1), (0.9, 0)]],
    "W": [[(0.06, 0), (0.28, 1), (0.5, 0.38), (0.72, 1), (0.94, 0)]],
    "X": [[(0.14, 0), (0.86, 1)], [(0.86, 0), (0.14, 1)]],
    "Y": [[(0.12, 0), (0.5, 0.48), (0.88, 0)], [(0.5, 0.48), (0.5, 1)]],
    "Z": [[(0.14, 0.06), (0.86, 0.06), (0.14, 0.94), (0.86, 0.94)]],
    "0": [[(0.5, 0.06), (0.2, 0.28), (0.18, 0.7), (0.5, 0.96), (0.82, 0.7), (0.8, 0.28), (0.5, 0.06)]],
    "1": [[(0.32, 0.2), (0.52, 0.04), (0.52, 1)], [(0.3, 1), (0.74, 1)]],
    "2": [[(0.2, 0.24), (0.4, 0.04), (0.74, 0.12), (0.78, 0.36), (0.2, 1), (0.84, 1)]],
    "3": [[(0.22, 0.12), (0.7, 0.06), (0.78, 0.3), (0.4, 0.48), (0.8, 0.62), (0.7, 0.94), (0.22, 0.88)]],
    "4": [[(0.7, 1), (0.7, 0.04), (0.16, 0.66), (0.86, 0.66)]],
    "5": [[(0.78, 0.06), (0.24, 0.06), (0.2, 0.46), (0.62, 0.4), (0.8, 0.64), (0.62, 0.96), (0.2, 0.86)]],
    "6": [[(0.74, 0.1), (0.3, 0.2), (0.16, 0.55), (0.28, 0.9), (0.66, 0.96), (0.82, 0.7), (0.6, 0.5), (0.22, 0.58)]],
    "7": [[(0.16, 0.08), (0.84, 0.08), (0.36, 1)]],
    "8": [[(0.5, 0.48), (0.22, 0.3), (0.3, 0.06), (0.7, 0.06), (0.78, 0.3), (0.5, 0.48), (0.2, 0.68), (0.32, 0.96), (0.7, 0.96), (0.8, 0.68), (0.5, 0.48)]],
    "9": [[(0.78, 0.42), (0.4, 0.5), (0.2, 0.28), (0.36, 0.06), (0.72, 0.1), (0.84, 0.4), (0.7, 0.96)]],
    "-": [[(0.2, 0.55), (0.8, 0.55)]],
    "'": [[(0.5, 0.04), (0.42, 0.28)]],
    "+": [[(0.5, 0.22), (0.5, 0.78)], [(0.22, 0.5), (0.78, 0.5)]],
    "=": [[(0.18, 0.4), (0.82, 0.4)], [(0.18, 0.62), (0.82, 0.62)]],
    "(": [[(0.62, 0.08), (0.34, 0.28), (0.28, 0.5), (0.34, 0.72), (0.62, 0.92)]],
    ")": [[(0.38, 0.08), (0.66, 0.28), (0.72, 0.5), (0.66, 0.72), (0.38, 0.92)]],
    ".": [[(0.42, 0.88), (0.5, 0.96), (0.58, 0.88)]],
    ",": [[(0.5, 0.82), (0.42, 1.0)]],
    "^": [[(0.28, 0.28), (0.5, 0.08), (0.72, 0.28)]],
}


def _lower(strokes: list[list[tuple[float, float]]]) -> list[list[tuple[float, float]]]:
    return [[(x, 0.28 + y * 0.72) for x, y in stroke] for stroke in strokes]


def _smooth(path: list[tuple[float, float]]) -> Stroke:
    """Turn corner points into a continuous pen stroke."""

    if len(path) < 2:
        return list(path)
    if len(path) == 2:
        return densify(path, 2.0)
    smooth: Stroke = [path[0]]
    for index in range(1, len(path) - 1):
        mid = (
            (path[index][0] + path[index + 1][0]) / 2.0,
            (path[index][1] + path[index + 1][1]) / 2.0,
        )
        piece = quadratic_bezier(smooth[-1], path[index], mid, steps=8)
        smooth.extend(piece[1:])
    smooth.append(path[-1])
    return densify(smooth, 2.0)


class HandwritingEngine:
    """Turn a short label into pen strokes the existing overlay can draw."""

    def strokes(self, text: str, x: float, y: float, size: float) -> list[Stroke]:
        out: list[Stroke] = []
        cursor = float(x)
        width = size * 0.72
        gap = size * 0.16
        raised = False
        for char in str(text or ""):
            if char == " ":
                cursor += width * 0.55
                raised = False
                continue
            if char == "^":
                raised = True
                continue
            glyph = _GLYPHS.get(char) or _GLYPHS.get(char.upper())
            if glyph is None:
                cursor += width
                raised = False
                continue
            paths = glyph if char.isupper() or char.isdigit() or char in "-'+ =().,^" else _lower(glyph)
            scale = size * (0.55 if raised else 1.0)
            origin_y = y - size * 0.38 if raised else y
            glyph_width = width * (0.55 if raised else 1.0)
            for path in paths:
                stroke = _smooth([(cursor + px * glyph_width, origin_y + py * scale) for px, py in path])
                if len(stroke) >= 2:
                    out.append(stroke)
            cursor += glyph_width + (gap * 0.5 if raised else gap)
            raised = False
        return out

    def width(self, text: str, size: float) -> float:
        width = size * 0.72
        gap = size * 0.16
        total = 0.0
        for char in str(text or ""):
            total += width * 0.55 if char == " " else width + gap
        return total
