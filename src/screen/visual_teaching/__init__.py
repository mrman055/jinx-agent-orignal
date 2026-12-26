"""Visual Teaching Engine built on Jinx's existing screen painter.

The live overlay stays the one drawing surface. These modules organise the
parts that were already there and add only the missing lesson-board pieces.
"""

from src.screen.visual_teaching.drawing_engine import DrawingEngine
from src.screen.visual_teaching.handwriting import HandwritingEngine
from src.screen.visual_teaching.lesson_board import LessonBoardEngine
from src.screen.visual_teaching.stroke_animation import StrokeAnimationEngine
from src.screen.visual_teaching.visual_intelligence import VisualIntelligenceEngine

__all__ = [
    "DrawingEngine",
    "HandwritingEngine",
    "LessonBoardEngine",
    "StrokeAnimationEngine",
    "VisualIntelligenceEngine",
]
