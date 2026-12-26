"""Draw Clicky screen marks: 3.5 pt blue ink, one stroke at a time, lesson cards that fade.

The overlay buddy rides each stroke. Pointing is a ring plus a dot. The real
Windows cursor is not moved. Overlay state is published for the talking UI.
"""

from __future__ import annotations

import json
import logging
import math
import os
import queue
import threading
import time
from pathlib import Path
from typing import Any

from src.screen.capture import hide_own_windows
from src.screen.lesson_card import (
    CARD_DRAW_SECONDS,
    FADE_SECONDS,
    card_motion,
    card_motion_seconds,
    layout_lesson_card,
    paint_lesson_card,
)
from src.screen.sketch import Point, Stroke, stroke_length
from src.screen.visual_teaching.drawing_engine import DrawingEngine
from src.screen.visual_teaching.lesson_board import LessonBoardEngine
from src.screen.visual_teaching.stroke_animation import StrokeAnimationEngine
from src.screen.units import (
    GLOW_PT,
    PEN_PT,
    POINT_DOT_PT,
    POINT_RING_PT,
    points_to_px,
)

logger = logging.getLogger("agent-Jinx_3932.screen")

INK = "#3380FF"
PEN_TIP = "#E23B32"
STUDIO_INK = "#1C1E24"
CARD_PAPER = "#FFFFFF"
CARD_HEADER = "#FFFFFF"
CARD_INK = "#1C1E24"
CARD_TITLE = "#1C1E24"
CARD_BORDER = "#2A2A2C"
OVERLAY_KEY = "#FF00FE"
CARD_RADIUS_PT = 10
CHECK_PT = 16
SHARED_STATE = Path(os.environ.get("TEMP", ".")) / "jinx-screen" / "overlay.json"
_published_at = 0.0
OVERLAY_TITLE = "Jinx Overlay"
POINTING_KINDS = {
    "point",
    "target",
    "hover",
    "ring",
    "circle",
    "ellipse",
    "box",
    "rect",
    "frame",
    "arrow",
    "triangle",
    "tri",
    "curve",
    "line",
    "underline",
    "label",
}
CARD_KINDS = {"card", "paper"}
BOARD_KINDS = {"board"}
PATH_KINDS = {"path", "sketch", "write", "hand"}
_DRAW = DrawingEngine()
_ANIM = StrokeAnimationEngine()
_BOARD = LessonBoardEngine()

_commands: queue.Queue[tuple[str, Any]] = queue.Queue()
_overlay_thread: threading.Thread | None = None
_ready = threading.Event()
_capture_rect: tuple[int, int, int, int] | None = None
_state_lock = threading.Lock()
_public: dict[str, Any] = {
    "visible": False,
    "marks": [],
    "cursor": None,
    "strokes": [],
    "drawn": [],
    "card": None,
    "studio": False,
    "ink": INK,
    "pen_pt": PEN_PT,
    "glow_pt": GLOW_PT,
    "pen_px": 0.0,
    "say_ready": False,
    "say": "",
    "opacity": 1.0,
    "draw_seconds": 0.0,
}


def _snapshot_locked() -> dict[str, Any]:
    return {
        "visible": bool(_public["visible"]),
        "marks": list(_public["marks"]),
        "cursor": _public["cursor"],
        "strokes": list(_public["strokes"]),
        "drawn": list(_public["drawn"]),
        "card": _public["card"],
        "studio": bool(_public["studio"]),
        "ink": INK,
        "pen_pt": PEN_PT,
        "glow_pt": GLOW_PT,
        "pen_px": float(_public["pen_px"] or points_to_px(PEN_PT)),
        "glow_px": float(points_to_px(GLOW_PT)),
        "glow_opacity": 0.65,
        "say_ready": bool(_public["say_ready"]),
        "say": str(_public["say"] or ""),
        "updated": _published_at,
        "pen": "even",
        "opacity": float(_public.get("opacity") if _public.get("opacity") is not None else 1.0),
        "fade_seconds": FADE_SECONDS,
        "card_draw_seconds": CARD_DRAW_SECONDS,
        "draw_seconds": float(_public.get("draw_seconds") or 0.0),
    }


def _read_shared() -> dict[str, Any] | None:
    try:
        payload = json.loads(SHARED_STATE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def overlay_state() -> dict[str, Any]:
    with _state_lock:
        local = _snapshot_locked()
    shared = _read_shared()
    if shared and float(shared.get("updated") or 0) > float(local.get("updated") or 0):
        return shared
    return local


def _publish(**fields: Any) -> None:
    global _published_at
    with _state_lock:
        _public.update(fields)
        _published_at = time.time()
        payload = _snapshot_locked()
    try:
        SHARED_STATE.parent.mkdir(parents=True, exist_ok=True)
        SHARED_STATE.write_text(json.dumps(payload), encoding="utf-8")
    except OSError:
        logger.debug("Overlay state file was not written", exc_info=True)


def clear_marks() -> None:
    _ensure_overlay()
    _commands.put(("clear", None))
    _publish(
        visible=False,
        marks=[],
        cursor=None,
        strokes=[],
        drawn=[],
        card=None,
        studio=False,
        say_ready=False,
        say="",
        opacity=0.0,
    )


def release_say(text: str = "") -> None:
    """A say() line is ready, so strokes after it may start."""

    _ensure_overlay()
    _commands.put(("say", str(text or "")))
    _publish(say_ready=True, say=str(text or ""))


def _foreground_rect() -> tuple[int, int, int, int] | None:
    try:
        import win32gui

        hwnd = win32gui.GetForegroundWindow()
        if not hwnd:
            return None
        left, top, right, bottom = win32gui.GetWindowRect(hwnd)
        return (int(left), int(top), int(right), int(bottom))
    except Exception:
        return None


def remember_capture_window(rect: tuple[int, int, int, int] | None) -> None:
    global _capture_rect
    _capture_rect = rect


def _click_through(root: Any) -> None:
    try:
        import ctypes

        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        style = ctypes.windll.user32.GetWindowLongW(hwnd, -20)
        ctypes.windll.user32.SetWindowLongW(hwnd, -20, style | 0x80000 | 0x20 | 0x80)
    except Exception:
        logger.debug("Screen overlay click-through was not applied", exc_info=True)


def _normalize_marks(circles: list[dict[str, Any]]) -> list[dict[str, Any]]:
    marks = []
    for item in circles:
        try:
            kind = str(item.get("do") or "ring").lower()
            if kind == "erase":
                continue
            mark = {
                "do": kind,
                "x": int(item.get("x", 0)),
                "y": int(item.get("y", 0)),
                "width": max(12, int(item.get("width", item.get("w", 48)))),
                "height": max(12, int(item.get("height", item.get("h", 48)))),
                "label": str(item.get("label") or item.get("title") or ""),
                "title": str(item.get("title") or item.get("label") or ""),
                "ink": str(item.get("ink") or ""),
                "bullets": list(item.get("bullets") or []),
                "checks": bool(item.get("checks", kind in CARD_KINDS)),
            }
            if kind in {"box", "rect", "frame"}:
                pad = max(8, int(round(points_to_px(8))))
                mark["x"] = mark["x"] - pad
                mark["y"] = mark["y"] - pad
                mark["width"] = mark["width"] + pad * 2
                mark["height"] = mark["height"] + pad * 2
            if kind == "point":
                radius = float(item.get("radius") or points_to_px(POINT_RING_PT))
                mark["radius"] = radius
                mark["width"] = max(12, int(round(radius * 2)))
                mark["height"] = max(12, int(round(radius * 2)))
            if "x2" in item:
                mark["x2"] = int(item.get("x2"))
            if "y2" in item:
                mark["y2"] = int(item.get("y2"))
            if item.get("points"):
                mark["points"] = [
                    [float(point[0]), float(point[1])]
                    for point in item.get("points") or []
                    if isinstance(point, (list, tuple)) and len(point) >= 2
                ]
            if item.get("text"):
                mark["text"] = str(item.get("text"))
            if item.get("size"):
                mark["size"] = float(item.get("size"))
            if item.get("layer"):
                mark["layer"] = str(item.get("layer"))
            marks.append(mark)
        except (TypeError, ValueError):
            continue
    return marks


def _round_rect_points(x: float, y: float, w: float, h: float, r: float) -> list[tuple[float, float]]:
    """Clicky's rounded card outline: four quarter-arcs, seven points each."""

    r = max(0.0, min(r, w / 2, h / 2))
    pts: list[tuple[float, float]] = []

    def arc(cx: float, cy: float, a0: float) -> None:
        for k in range(7):
            angle = a0 + k * math.pi / 12
            pts.append((cx + math.cos(angle) * r, cy + math.sin(angle) * r))

    arc(x + w - r, y + r, -math.pi / 2)
    arc(x + w - r, y + h - r, 0)
    arc(x + r, y + h - r, math.pi / 2)
    arc(x + r, y + r, math.pi)
    return pts


def _prefix(stroke: Stroke, progress: float) -> Stroke:
    if not stroke:
        return []
    if progress >= 1:
        return list(stroke)
    count = max(2, int(round(1 + (len(stroke) - 1) * max(0.0, progress))))
    return stroke[:count]


def _ensure_overlay() -> None:
    global _overlay_thread
    if _overlay_thread is not None and _overlay_thread.is_alive():
        _ready.wait(timeout=2.0)
        return
    _ready.clear()
    _overlay_thread = threading.Thread(
        target=_overlay_main, name="jinx-screen-marks", daemon=True
    )
    _overlay_thread.start()
    _ready.wait(timeout=2.0)


def _overlay_main() -> None:
    try:
        _overlay_loop()
    except Exception:
        logger.exception("Screen overlay stopped")
        _ready.set()


def _overlay_loop() -> None:
    import ctypes

    import win32api

    from src.screen.layered_canvas import LayeredCanvas

    screen_w = int(ctypes.windll.user32.GetSystemMetrics(0))
    screen_h = int(ctypes.windll.user32.GetSystemMetrics(1))
    canvas = LayeredCanvas(OVERLAY_TITLE, screen_w, screen_h)
    board_canvas = LayeredCanvas("Jinx Lesson Board", screen_w, screen_h)
    hide_own_windows()
    canvas.hide()
    board_canvas.hide()
    _ready.set()

    pen_px = max(1.0, points_to_px(PEN_PT))
    glow_px = max(1.0, points_to_px(GLOW_PT))
    glow_opacity = 0.65
    ring_r = points_to_px(POINT_RING_PT)
    dot_r = max(2.0, points_to_px(POINT_DOT_PT))
    _publish(pen_px=float(pen_px))

    state: dict[str, Any] = {
        "marks": [],
        "started": None,
        "hold": 10.0,
        "wait_for_click": False,
        "origin": None,
        "visible": False,
        "finished_at": None,
        "studio": False,
        "after_say": False,
        "say_ready": False,
        "say": "",
        "cards_only": False,
        "buddy": None,
        "fade_started": None,
        "opacity": 1.0,
        "draw_seconds": 0.0,
    }

    def _offset() -> tuple[int, int]:
        origin = state["origin"]
        if origin:
            return int(origin[0]), int(origin[1])
        return 0, 0

    def _real_cursor() -> Point:
        try:
            cx, cy = win32api.GetCursorPos()
            return float(cx), float(cy)
        except Exception:
            return 0.0, 0.0

    def _pointer(x: float, y: float) -> None:
        canvas.create_oval(x - 5, y - 5, x + 5, y + 5, fill=PEN_TIP, outline=PEN_TIP)
        board_canvas.create_oval(x - 5, y - 5, x + 5, y + 5, fill=PEN_TIP, outline=PEN_TIP)

    def _line(points: Stroke, colour: str, glow: bool, target: Any = None) -> None:
        if len(points) < 2:
            return
        surface = target or canvas
        flat = [coord for point in points for coord in point]
        surface.create_line(
            flat,
            fill=colour,
            width=pen_px,
            glow=(glow_opacity, glow_px) if glow else None,
        )

    def _pill(x: float, y: float, text: str, colour: str) -> None:
        if not text:
            return
        pad_x, pad_y = 8, 4
        width = max(28, 7 * len(text) + pad_x * 2)
        canvas.create_rectangle(
            x,
            y - 18,
            x + width,
            y + 4,
            fill=colour,
            outline=colour,
        )
        canvas.create_text(
            x + pad_x,
            y - 7,
            text=text,
            fill="#FEFEFE",
            anchor="w",
            font=("Segoe UI", 10, "bold"),
        )

    def _card_reveal(elapsed: float) -> float:
        if elapsed <= 0:
            return 0.0
        return max(0.0, min(1.0, elapsed / max(0.05, CARD_DRAW_SECONDS)))

    def _paint_card(
        mark: dict[str, Any],
        dx: int,
        dy: int,
        reveal: float,
        elapsed: float,
        writing: bool,
    ) -> dict[str, Any]:
        card = layout_lesson_card(mark, dx, dy)
        card["reveal"] = reveal
        if writing:
            card["motion"] = card_motion(card, elapsed)
        paint_lesson_card(canvas, card, reveal)
        return card

    def _map_board_point(point: Point, card: dict[str, Any] | None) -> Point:
        if not card:
            return point
        origin_x = float(card.get("origin_x") or card["x"])
        origin_y = float(card.get("origin_y") or card["y"])
        scale = float(_BOARD.scale or 1.0)
        return (
            float(card["x"]) + (point[0] - origin_x) * scale,
            float(card["y"]) + (point[1] - origin_y) * scale,
        )

    def _mark_strokes(mark: dict[str, Any], index: int, dx: int, dy: int, card: dict[str, Any] | None) -> list[Stroke]:
        kind = str(mark.get("do") or "")
        local_mark = dict(mark)
        if kind == "point":
            local_mark["radius"] = float(mark.get("radius") or ring_r)
        strokes = _DRAW.strokes(local_mark, index)
        placed: list[Stroke] = []
        for stroke in strokes:
            if kind in PATH_KINDS or str(mark.get("layer") or "") == "board":
                placed.append([_map_board_point(point, card) for point in stroke])
            else:
                placed.append([(p[0] + dx, p[1] + dy) for p in stroke])
        return placed

    def _reveal_strokes(
        strokes: list[Stroke],
        kind: str,
        colour: str,
        glow: bool,
        elapsed: float,
        clock: float,
        drawn: list[dict[str, Any]],
        target: Any,
        prev_end: Point | None,
    ) -> tuple[float, Point | None, Point | None, bool]:
        cursor_at: Point | None = None
        for stroke in strokes:
            if not stroke:
                continue
            if prev_end is not None:
                lift = _ANIM.lift_seconds(prev_end, stroke[0])
                local = elapsed - clock
                if local < lift:
                    if local > 0:
                        cursor_at = _ANIM.lift_point(prev_end, stroke[0], local, lift)
                    return clock + lift, cursor_at, prev_end, False
                clock += lift
            duration = _ANIM.duration(stroke)
            local = elapsed - clock
            if local <= 0:
                return clock + _ANIM.advance(duration), None, prev_end, False
            progress = _ANIM.progress(local, duration)
            piece = _ANIM.prefix(stroke, local, duration)
            _line(piece, colour, glow, target)
            if piece:
                drawn.append({"do": kind, "points": [[p[0], p[1]] for p in piece]})
                cursor_at = piece[-1]
            clock += _ANIM.advance(duration)
            prev_end = stroke[-1]
            if progress < 1:
                return clock, cursor_at, prev_end, False
        return clock, cursor_at, prev_end, True

    def _paint() -> None:
        canvas.delete("all")
        board_canvas.delete("all")
        marks = list(state["marks"])
        if not marks and not state["visible"]:
            return
        dx, dy = _offset()
        drawing = bool(state["say_ready"] or not state["after_say"]) and state["started"] is not None
        elapsed = 0.0
        if drawing:
            elapsed = time.monotonic() - float(state["started"])
        cursor_at: Point | None = None
        clock = 0.0
        published_strokes: list[dict[str, Any]] = []
        drawn: list[dict[str, Any]] = []
        card_state = None
        board_state = None
        reveal = 1.0
        card_draw = any(str(mark.get("do") or "") in CARD_KINDS for mark in marks)
        if card_draw and drawing and state["finished_at"] is None:
            reveal = _card_reveal(elapsed)
        canvas.opacity = float(state.get("opacity") or 1.0) * reveal
        board_canvas.opacity = float(state.get("opacity") or 1.0)
        prev_end: Point | None = None
        unfinished = False

        board_mark = next((mark for mark in marks if str(mark.get("do") or "") in BOARD_KINDS), None)
        if board_mark is not None:
            board_state = _BOARD.layout(board_mark, (dx, dy))
            title = str(board_state.get("title") or "")
            board_state["title"] = ""
            board_state["window_title"] = title.lower()[:60]
            _BOARD.paint(board_canvas, board_state, 1.0)
            board_state["title"] = title

        for index, mark in enumerate(marks):
            if unfinished:
                break
            kind = str(mark.get("do") or "")
            colour = mark.get("ink") or (STUDIO_INK if state["studio"] else INK)
            glow = colour != STUDIO_INK
            if kind in CARD_KINDS:
                if drawing or state["cards_only"] or state.get("fade_started") is not None:
                    writing = bool(drawing and state["finished_at"] is None)
                    card_state = _paint_card(mark, dx, dy, 1.0, elapsed, writing)
                    card_state["reveal"] = reveal
                    pen = (card_state.get("motion") or {}).get("pen")
                    if writing and isinstance(pen, list) and len(pen) >= 2:
                        cursor_at = (float(pen[0]), float(pen[1]))
                published_strokes.append({"do": kind, "order": ["card"], "points": 0})
                continue
            if kind in BOARD_KINDS:
                published_strokes.append({"do": kind, "order": ["board"], "points": 0})
                if drawing and board_state is not None:
                    board_reveal = 0.12
                    if elapsed < clock + board_reveal:
                        unfinished = True
                        break
                    clock += board_reveal
                    title_strokes = _DRAW.hand.strokes(
                        str(board_state.get("title") or ""),
                        float(board_state["write_x"]),
                        float(board_state["write_y"]),
                        26.0,
                    )
                    clock, tip, prev_end, done = _reveal_strokes(
                        title_strokes,
                        "write",
                        STUDIO_INK,
                        False,
                        elapsed,
                        clock,
                        drawn,
                        board_canvas,
                        prev_end,
                    )
                    if tip:
                        cursor_at = tip
                    if not done:
                        unfinished = True
                continue
            strokes = _mark_strokes(mark, index, dx, dy, board_state)
            published_strokes.append(
                {
                    "do": kind,
                    "order": _stroke_order(kind),
                    "points": len(strokes[0]) if strokes else 0,
                }
            )
            if not drawing:
                continue
            target = board_canvas if kind in PATH_KINDS or str(mark.get("layer") or "") == "board" else canvas
            ink = STUDIO_INK if target is board_canvas else colour
            clock, tip, prev_end, done = _reveal_strokes(
                strokes,
                kind,
                ink,
                target is canvas and glow,
                elapsed,
                clock,
                drawn,
                target,
                prev_end,
            )
            if tip:
                cursor_at = tip
            if not done:
                unfinished = True
                break
            if kind == "point":
                px = mark["x"] + dx
                py = mark["y"] + dy
                canvas.create_oval(
                    px - dot_r, py - dot_r, px + dot_r, py + dot_r, fill=INK, outline=INK
                )
                drawn.append({"do": "dot", "x": px, "y": py, "radius": dot_r})
                if mark.get("label"):
                    _pill(px + ring_r + 6, py, mark["label"], colour)
                cursor_at = (px, py)
            elif mark.get("label") and kind not in CARD_KINDS | BOARD_KINDS | PATH_KINDS:
                canvas.create_text(
                    mark["x"] + dx,
                    max(12, mark["y"] + dy - 14),
                    text=mark["label"],
                    fill=colour,
                    anchor="w",
                    font=("Segoe UI", 11, "bold"),
                )

        if board_state is not None and state["finished_at"] is not None:
            for mark_index, mark in enumerate(marks):
                kind = str(mark.get("do") or "")
                if kind not in PATH_KINDS and str(mark.get("layer") or "") != "board":
                    continue
                for stroke in _mark_strokes(mark, mark_index, dx, dy, board_state):
                    _line(stroke, STUDIO_INK, False, board_canvas)
                    drawn.append({"do": kind, "points": [[p[0], p[1]] for p in stroke]})

        card_only = bool(marks) and all(
            str(mark.get("do") or "") in CARD_KINDS | BOARD_KINDS for mark in marks
        )
        if cursor_at is not None and state["finished_at"] is None:
            tip_canvas = board_canvas if board_state is not None and cursor_at[0] >= float(board_state["x"]) else canvas
            tip_canvas.create_oval(
                cursor_at[0] - 5,
                cursor_at[1] - 5,
                cursor_at[0] + 5,
                cursor_at[1] + 5,
                fill=PEN_TIP,
                outline=PEN_TIP,
            )
            state["buddy"] = cursor_at
        elif state["visible"] and not card_only and board_state is None:
            buddy = _real_cursor()
            canvas.create_oval(buddy[0] - 5, buddy[1] - 5, buddy[0] + 5, buddy[1] + 5, fill=PEN_TIP, outline=PEN_TIP)
            cursor_at = buddy
            state["buddy"] = buddy

        published_card = board_state or card_state
        _publish(
            visible=True,
            marks=list(marks),
            cursor={"x": cursor_at[0], "y": cursor_at[1]} if cursor_at else None,
            strokes=published_strokes,
            drawn=drawn,
            card=published_card,
            studio=bool(state["studio"]),
            say_ready=bool(state["say_ready"] or not state["after_say"]),
            say=str(state["say"] or ""),
            pen_px=float(pen_px),
            opacity=float(canvas.opacity),
            draw_seconds=float(state.get("draw_seconds") or 0.0),
        )
        try:
            canvas.present()
            if board_state is not None:
                board_canvas.show()
                board_canvas.present()
            else:
                board_canvas.hide()
        except Exception:
            logger.exception("Screen overlay present failed")

    def _hide() -> None:
        state["marks"] = []
        state["visible"] = False
        state["finished_at"] = None
        state["started"] = None
        state["cards_only"] = False
        state["fade_started"] = None
        state["opacity"] = 1.0
        canvas.opacity = 1.0
        canvas.delete("all")
        canvas.hide()
        board_canvas.hide()
        board_canvas.set_click_through(True)
        _BOARD.reset()
        _publish(
            visible=False,
            marks=[],
            cursor=None,
            strokes=[],
            drawn=[],
            card=None,
            studio=False,
            say_ready=False,
            say="",
            opacity=0.0,
        )

    def _ease(t: float) -> float:
        u = 0.0 if t < 0 else 1.0 if t > 1 else float(t)
        return u * u * (3.0 - 2.0 * u)

    def _total_draw_time() -> float:
        total = 0.0
        for index, mark in enumerate(state["marks"]):
            kind = str(mark.get("do") or "")
            if kind in CARD_KINDS:
                total += card_motion_seconds(layout_lesson_card(mark))
                continue
            if kind in BOARD_KINDS:
                total += 0.12
                card = _BOARD.layout(mark)
                title_strokes = _DRAW.hand.strokes(
                    str(card.get("title") or ""),
                    float(card["write_x"]),
                    float(card["write_y"]),
                    26.0,
                )
                prev = None
                for stroke in title_strokes:
                    if prev is not None:
                        total += _ANIM.lift_seconds(prev, stroke[0])
                    total += _ANIM.advance(_ANIM.duration(stroke))
                    prev = stroke[-1] if stroke else prev
                continue
            local_mark = dict(mark)
            if kind == "point":
                local_mark["radius"] = float(mark.get("radius") or ring_r)
            strokes = _DRAW.strokes(local_mark, index)
            prev = None
            for stroke in strokes:
                if prev is not None and stroke:
                    total += _ANIM.lift_seconds(prev, stroke[0])
                total += _ANIM.advance(_ANIM.duration(stroke))
                prev = stroke[-1] if stroke else prev
            if kind == "point":
                total += 0.05
        return total

    def _tick() -> None:
        try:
            while True:
                kind, payload = _commands.get_nowait()
                if kind == "clear":
                    _hide()
                elif kind == "say":
                    state["say_ready"] = True
                    state["say"] = str(payload or "")
                    if state["visible"] and state["started"] is None:
                        state["started"] = time.monotonic()
                        logger.info("[Jinx Screen] drawing started after say")
                elif kind == "draw":
                    prev_marks = list(state["marks"])
                    already = (
                        bool(state["visible"])
                        and state["started"] is not None
                        and bool(state["say_ready"] or not state["after_say"])
                        and not state["cards_only"]
                    )
                    prev_started = state["started"]
                    new_marks = list(payload.get("marks") or [])
                    continuation = bool(
                        already
                        and prev_marks
                        and len(new_marks) >= len(prev_marks)
                        and [m.get("do") for m in new_marks[: len(prev_marks)]]
                        == [m.get("do") for m in prev_marks]
                    )
                    state.update(payload)
                    state["visible"] = True
                    state["cards_only"] = False
                    state["finished_at"] = None
                    state["fade_started"] = None
                    state["opacity"] = 1.0
                    state["draw_seconds"] = 0.0
                    canvas.opacity = 1.0
                    if continuation:
                        state["started"] = prev_started
                        state["say_ready"] = True
                    else:
                        _BOARD.reset()
                    if continuation:
                        pass
                    elif not state["after_say"]:
                        state["say_ready"] = True
                        state["started"] = time.monotonic()
                    elif state["say_ready"]:
                        state["started"] = time.monotonic()
                    else:
                        state["started"] = None
                    canvas.show()
                    canvas.lift()
                    hide_own_windows()
        except queue.Empty:
            pass

        if state["visible"]:
            ready = bool(state["say_ready"] or not state["after_say"]) and state["started"] is not None
            if (
                ready
                and state["finished_at"] is None
                and time.monotonic() - float(state["started"]) >= _total_draw_time()
            ):
                state["finished_at"] = time.monotonic()
                state["draw_seconds"] = time.monotonic() - float(state["started"])
                logger.info(
                    "[Jinx Screen] sketch finished in %.3fs",
                    float(state["draw_seconds"]),
                )
            if (
                state["finished_at"] is not None
                and state.get("fade_started") is None
                and time.monotonic() - float(state["finished_at"])
                >= max(0.4, float(state["hold"]))
            ):
                state["fade_started"] = time.monotonic()
                logger.info("[Jinx Screen] fading marks after hold")
            if state.get("fade_started") is not None:
                fade_t = (time.monotonic() - float(state["fade_started"])) / max(0.05, FADE_SECONDS)
                state["opacity"] = max(0.0, 1.0 - _ease(fade_t))
                if state["opacity"] <= 0.0:
                    _hide()
            if state["visible"]:
                _paint()
            if state["wait_for_click"] and state["marks"]:
                left = win32api.GetAsyncKeyState(0x01) < 0
                cx, cy = win32api.GetCursorPos()
                dx, dy = _offset()
                mark = state["marks"][0]
                box = (
                    mark["x"] + dx,
                    mark["y"] + dy,
                    mark["x"] + dx + mark["width"],
                    mark["y"] + dy + mark["height"],
                )
                if left and box[0] <= cx <= box[2] and box[1] <= cy <= box[3]:
                    _hide()
            board_mark = next(
                (mark for mark in state["marks"] if str(mark.get("do") or "") in BOARD_KINDS),
                None,
            )
            if board_mark is not None and state["visible"]:
                card = _BOARD.layout(board_mark, _offset())
                left = win32api.GetAsyncKeyState(0x01) < 0
                cx, cy = win32api.GetCursorPos()
                over = _BOARD.hit(card, float(cx), float(cy)) != ""
                board_canvas.set_click_through(not (over or _BOARD._drag or _BOARD._resize))
                pressed = bool(state.get("board_down"))
                if left and not pressed:
                    action = _BOARD.begin(card, float(cx), float(cy))
                    if action == "Clear":
                        _hide()
                    elif action == "Again":
                        state["started"] = time.monotonic()
                        state["finished_at"] = None
                        state["fade_started"] = None
                        state["opacity"] = 1.0
                elif left and pressed:
                    _BOARD.move(float(cx), float(cy))
                elif pressed and not left:
                    _BOARD.end()
                state["board_down"] = left
            else:
                board_canvas.set_click_through(True)
                state["board_down"] = False
        canvas.pump()
        board_canvas.pump()
        time.sleep(0.016)

    while True:
        _tick()


def _stroke_order(kind: str) -> list[str]:
    kind = (kind or "").lower()
    if kind in {"box", "rect", "frame"}:
        return ["box"]
    if kind == "arrow":
        return ["shaft", "top-fin", "bottom-fin"]
    if kind in {"triangle", "tri"}:
        return ["left", "right", "base"]
    if kind in {"curve", "line"}:
        return ["curve"]
    if kind == "point":
        return ["ring", "dot"]
    if kind in CARD_KINDS:
        return ["card"]
    if kind in BOARD_KINDS:
        return ["board"]
    if kind in PATH_KINDS:
        return ["path"]
    if kind == "erase":
        return []
    return ["circle"]


def draw_marks(
    marks: list[dict[str, Any]],
    hold_seconds: float = 10.0,
    wait_for_click: bool = False,
    studio: bool = False,
    pace_seconds: float = 0.0,
    after_say: bool = False,
) -> str:
    """Draw sketch marks with the blue overlay buddy."""

    del pace_seconds
    normalized = _normalize_marks(marks)
    if not normalized:
        return "No mark was drawn."
    _ensure_overlay()
    kinds = [mark["do"] for mark in normalized]
    logger.info("[Jinx Screen] sketch marks=%s kinds=%s", len(normalized), ",".join(kinds))
    for mark in normalized:
        if mark["do"] in {"box", "rect", "frame"}:
            logger.info("[Jinx Screen] sketch box")
        elif mark["do"] in {"ring", "circle", "ellipse"}:
            logger.info("[Jinx Screen] sketch circle")
        elif mark["do"] == "point":
            logger.info("[Jinx Screen] sketch point")
        elif mark["do"] in CARD_KINDS:
            logger.info("[Jinx Screen] sketch card")
    origin = _capture_rect
    _commands.put(
        (
            "draw",
            {
                "marks": normalized,
                "started": None,
                "hold": hold_seconds,
                "wait_for_click": wait_for_click,
                "origin": origin,
                "visible": True,
                "finished_at": None,
                "studio": studio,
                "after_say": after_say,
                "say_ready": not after_say,
                "say": "",
            },
        )
    )
    _publish(visible=True, marks=normalized, studio=studio, say_ready=not after_say)
    if wait_for_click:
        return "Outlined the target. Waiting for your click."
    return f"Drew {len(normalized)} sketch marks."


def draw_circles(
    circles: list[dict[str, Any]],
    hold_seconds: float = 10.0,
    wait_for_click: bool = False,
) -> str:
    return draw_marks(circles, hold_seconds=hold_seconds, wait_for_click=wait_for_click)


def draw_mark(
    kind: str,
    x: int,
    y: int,
    width: int = 80,
    height: int = 40,
    label: str = "",
    hold_seconds: float = 8.0,
    wait_for_click: bool = False,
) -> str:
    kind = (kind or "ring").strip().lower()
    mark: dict[str, Any] = {
        "do": kind,
        "x": x,
        "y": y,
        "width": width,
        "height": height,
        "label": label,
    }
    if kind == "point":
        mark["radius"] = points_to_px(POINT_RING_PT)
    return draw_marks(
        [mark],
        hold_seconds=hold_seconds,
        wait_for_click=wait_for_click or kind in {"target", "hover"},
    )
