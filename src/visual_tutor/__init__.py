"""Shared stroke geometry used by the Jinx screen painter.

The standalone tutor window stays in this package and is not the live overlay.
"""

from src.visual_tutor.paths import ease_in_out, partial_stroke, tip_of

__all__ = ["ease_in_out", "partial_stroke", "tip_of"]
