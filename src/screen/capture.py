"""See the screen the way HeyClicky does: cursor display first, own windows hidden."""

from __future__ import annotations

import io
import logging
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

from src.screen.page_text import read_foreground_text

logger = logging.getLogger("agent-Jinx_3932.screen")

WDA_MONITOR = 1
WDA_EXCLUDEFROMCAPTURE = 17
VOICE_MAX_DIMENSION = 1280
VOICE_JPEG_QUALITY = 80

_JINX_PAGE_MARKERS = (
    "jinx",
    "127.0.0.1:5173",
    "localhost:5173",
)
_OTHER_APP_MARKERS = (
    "youtube",
    "browser",
    "edge",
    "chrome",
    "firefox",
    "address bar",
)


@dataclass(frozen=True)
class ScreenSnapshot:
    app: str
    title: str
    width: int
    height: int
    image_jpeg: bytes
    path: str
    page_text: str
    window_rect: tuple[int, int, int, int] | None
    scale: float
    native_width: int
    native_height: int


def target_size(width: int, height: int, max_dimension: int = VOICE_MAX_DIMENSION) -> tuple[int, int, float]:
    """Clamp the long side to max_dimension and keep the aspect ratio."""

    native_w = max(1, int(width))
    native_h = max(1, int(height))
    long_side = max(native_w, native_h)
    limit = max(1, int(max_dimension))
    if long_side <= limit:
        return native_w, native_h, 1.0
    scale = limit / float(long_side)
    return max(1, round(native_w * scale)), max(1, round(native_h * scale)), scale


def looks_like_jinx_page(app: str, title: str) -> bool:
    blob = f"{app} {title}".lower()
    return any(marker in blob for marker in _JINX_PAGE_MARKERS)


def looks_like_other_app_ask(question: str) -> bool:
    lowered = " ".join(str(question or "").lower().split())
    return any(marker in lowered for marker in _OTHER_APP_MARKERS)


def foreground_window() -> tuple[str, str, tuple[int, int, int, int] | None]:
    """Return the foreground process name, window title, and screen rect."""

    try:
        import win32gui
        import win32process
    except Exception:
        return "", "", None

    hwnd = win32gui.GetForegroundWindow()
    if not hwnd:
        return "", "", None
    title = str(win32gui.GetWindowText(hwnd) or "").strip()
    rect = None
    try:
        left, top, right, bottom = win32gui.GetWindowRect(hwnd)
        rect = (int(left), int(top), int(right), int(bottom))
    except Exception:
        rect = None
    app = ""
    try:
        _thread, pid = win32process.GetWindowThreadProcessId(hwnd)
        import ctypes

        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if handle:
            try:
                buf = ctypes.create_unicode_buffer(260)
                size = ctypes.c_uint(260)
                ok = ctypes.windll.kernel32.QueryFullProcessImageNameW(
                    handle, 0, buf, ctypes.byref(size)
                )
                if ok:
                    app = Path(buf.value).stem
            finally:
                ctypes.windll.kernel32.CloseHandle(handle)
    except Exception:
        app = ""
    return app, title, rect


def find_window(title_part: str) -> tuple[int, str, tuple[int, int, int, int] | None]:
    """Find a visible window whose title contains the given text."""

    needle = str(title_part or "").strip().lower()
    if not needle:
        return 0, "", None
    try:
        import win32gui
    except Exception:
        return 0, "", None

    found: list[tuple[int, str, tuple[int, int, int, int]]] = []

    def _visit(hwnd: int, _extra: object) -> bool:
        if not win32gui.IsWindowVisible(hwnd):
            return True
        title = str(win32gui.GetWindowText(hwnd) or "").strip()
        if needle not in title.lower():
            return True
        try:
            left, top, right, bottom = win32gui.GetWindowRect(hwnd)
        except Exception:
            return True
        if right - left < 8 or bottom - top < 8:
            return True
        found.append((int(hwnd), title, (int(left), int(top), int(right), int(bottom))))
        return True

    try:
        win32gui.EnumWindows(_visit, None)
    except Exception:
        return 0, "", None
    if not found:
        return 0, "", None
    hwnd, title, rect = found[0]
    return hwnd, title, rect


def cursor_display_rect() -> tuple[int, int, int, int] | None:
    """Return the display that currently holds the cursor."""

    try:
        import ctypes
        from ctypes import wintypes

        class MONITORINFO(ctypes.Structure):
            _fields_ = (
                ("cbSize", wintypes.DWORD),
                ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD),
            )

        point = wintypes.POINT()
        ctypes.windll.user32.GetCursorPos(ctypes.byref(point))
        monitor = ctypes.windll.user32.MonitorFromPoint(point, 2)
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        if not ctypes.windll.user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            return None
        rect = info.rcMonitor
        return int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)
    except Exception:
        return None


def hide_own_windows() -> None:
    """Keep Jinx windows out of the teaching screenshot."""

    if os.environ.get("JINX_CAPTURABLE", "").strip() == "1":
        return
    try:
        import ctypes
        import win32gui
        import win32process
    except Exception:
        return

    own_pid = os.getpid()
    user32 = ctypes.windll.user32

    def _visit(hwnd: int, _extra: object) -> bool:
        try:
            _thread, pid = win32process.GetWindowThreadProcessId(hwnd)
        except Exception:
            return True
        if int(pid) != own_pid:
            return True
        if not user32.SetWindowDisplayAffinity(int(hwnd), WDA_EXCLUDEFROMCAPTURE):
            user32.SetWindowDisplayAffinity(int(hwnd), WDA_MONITOR)
        return True

    try:
        win32gui.EnumWindows(_visit, None)
    except Exception:
        logger.debug("Own-window capture exclusion was not applied", exc_info=True)


def _asked_window(window_title: str, question: str) -> tuple[str, tuple[int, int, int, int] | None]:
    if window_title:
        _hwnd, matched, rect = find_window(window_title)
        return matched, rect
    app, title, _rect = foreground_window()
    if looks_like_jinx_page(app, title) and looks_like_other_app_ask(question):
        lowered = question.lower()
        needles = []
        if "youtube" in lowered:
            needles.append("YouTube")
        if "chrome" in lowered:
            needles.append("Chrome")
        if "firefox" in lowered:
            needles.append("Firefox")
        if "edge" in lowered or "browser" in lowered or "youtube" in lowered:
            needles.append("Edge")
        for needle in needles:
            _hwnd, matched, rect = find_window(needle)
            if rect is not None and not looks_like_jinx_page("", matched):
                return matched, rect
    return "", None


def capture_screen(window_title: str = "", question: str = "") -> ScreenSnapshot:
    """Capture the asked window, or the cursor display, about 1280 on the long side."""

    from PIL import ImageGrab

    hide_own_windows()
    matched_title, asked_rect = _asked_window(window_title, question)
    bbox = asked_rect or cursor_display_rect()
    image = ImageGrab.grab(bbox=bbox, all_screens=True) if bbox else ImageGrab.grab()
    rgb = image.convert("RGB")
    native_width = rgb.width
    native_height = rgb.height
    shot_w, shot_h, scale = target_size(native_width, native_height, VOICE_MAX_DIMENSION)
    if (shot_w, shot_h) != (native_width, native_height):
        rgb = rgb.resize((shot_w, shot_h))
    buffer = io.BytesIO()
    rgb.save(buffer, format="JPEG", quality=VOICE_JPEG_QUALITY)
    payload = buffer.getvalue()
    folder = Path(tempfile.gettempdir()) / "jinx-screen"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "latest.jpg"
    path.write_bytes(payload)
    app, title, rect = foreground_window()
    asked = " ".join(str(question or "").lower().split())
    if matched_title:
        title = matched_title
        rect = asked_rect
    elif any(word in asked for word in ("wallpaper", "desktop", "background")):
        app, title, rect = "desktop", "wallpaper", bbox
    elif bbox:
        rect = bbox
    page_text = read_foreground_text()
    logger.info(
        "[Jinx Screen] captured %sx%s native=%s app=%s title=%s page_chars=%s",
        rgb.width,
        rgb.height,
        native_width,
        app or "unknown",
        title or "untitled",
        len(page_text),
    )
    return ScreenSnapshot(
        app=app,
        title=title,
        width=rgb.width,
        height=rgb.height,
        image_jpeg=payload,
        path=str(path),
        page_text=page_text,
        window_rect=rect,
        scale=scale,
        native_width=native_width,
        native_height=native_height,
    )


def screen_context_line(snapshot: ScreenSnapshot) -> str:
    app = snapshot.app or "an unknown app"
    title = snapshot.title or "an untitled window"
    line = (
        f"Foreground app: {app}. Window: {title}. "
        f"Screenshot: {snapshot.width}x{snapshot.height}."
    )
    if snapshot.page_text:
        line += f" Page text: {snapshot.page_text}"
    return line
