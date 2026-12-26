"""Screen sizes in points, matching Clicky's __pt sizing."""

from __future__ import annotations


def system_dpi() -> float:
    try:
        import ctypes

        dpi = float(ctypes.windll.user32.GetDpiForSystem() or 96)
    except Exception:
        dpi = 96.0
    return dpi if dpi > 0 else 96.0


def points_to_px(value: float) -> float:
    return float(value) * system_dpi() / 72.0


PEN_PT = 3.5
GLOW_PT = 12.0
POINT_RING_PT = 12.0
POINT_DOT_PT = 3.0
