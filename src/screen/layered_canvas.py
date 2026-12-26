"""Desktop overlay surface that paints on a per-pixel layered window.

Tk on the Jinx worker thread can create a visible overlay window that never
shows its strokes. This surface draws the same marks with UpdateLayeredWindow.
"""

from __future__ import annotations

import ctypes
import math
from ctypes import wintypes
from typing import Any

from PIL import Image, ImageDraw, ImageFilter, ImageFont

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
kernel32 = ctypes.windll.kernel32

WS_POPUP = 0x80000000
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TOPMOST = 0x00000008
WS_EX_NOACTIVATE = 0x08000000
HWND_TOPMOST = -1
SW_HIDE = 0
SW_SHOWNOACTIVATE = 4
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
ULW_ALPHA = 0x00000002
AC_SRC_OVER = 0x00
AC_SRC_ALPHA = 0x01
BI_RGB = 0
DIB_RGB_COLORS = 0
PM_REMOVE = 0x0001
WM_DESTROY = 0x0002

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(
    LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
)
user32.DefWindowProcW.argtypes = [
    wintypes.HWND,
    wintypes.UINT,
    wintypes.WPARAM,
    wintypes.LPARAM,
]
user32.DefWindowProcW.restype = LRESULT


class WNDCLASSW(ctypes.Structure):
    _fields_ = (
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HANDLE),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HANDLE),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    )


class POINT(ctypes.Structure):
    _fields_ = (("x", wintypes.LONG), ("y", wintypes.LONG))


class SIZE(ctypes.Structure):
    _fields_ = (("cx", wintypes.LONG), ("cy", wintypes.LONG))


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = (
        ("BlendOp", ctypes.c_byte),
        ("BlendFlags", ctypes.c_byte),
        ("SourceConstantAlpha", ctypes.c_byte),
        ("AlphaFormat", ctypes.c_byte),
    )


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = (
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    )


class BITMAPINFO(ctypes.Structure):
    _fields_ = (("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3))


def _rgb(colour: str, alpha: float = 1.0) -> tuple[int, int, int, int]:
    text = str(colour or "#000000").lstrip("#")
    opacity = max(0.0, min(1.0, float(alpha)))
    if len(text) != 6:
        return (0, 0, 0, int(round(255 * opacity)))
    return (
        int(text[0:2], 16),
        int(text[2:4], 16),
        int(text[4:6], 16),
        int(round(255 * opacity)),
    )


def _densify(pts: list[tuple[float, float]], step: float) -> list[tuple[float, float]]:
    if len(pts) < 2:
        return list(pts)
    out = [pts[0]]
    for i in range(1, len(pts)):
        a = pts[i - 1]
        b = pts[i]
        dist = math.hypot(b[0] - a[0], b[1] - a[1])
        count = max(1, math.ceil(dist / step))
        for s in range(1, count + 1):
            t = s / count
            out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
    return out


def _even_outline(pts: list[tuple[float, float]], half: float) -> list[tuple[float, float]]:
    """Clicky evenOutline: constant half-width, round caps, one closed ribbon."""

    n = len(pts)
    if n < 2 or half <= 0:
        return []
    left: list[tuple[float, float]] = []
    right: list[tuple[float, float]] = []
    normal: list[tuple[float, float]] = []
    for i in range(n):
        a = pts[max(0, i - 1)]
        b = pts[min(n - 1, i + 1)]
        dx, dy = b[0] - a[0], b[1] - a[1]
        dist = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / dist, dx / dist
        normal.append((nx, ny))
        left.append((pts[i][0] + nx * half, pts[i][1] + ny * half))
        right.append((pts[i][0] - nx * half, pts[i][1] - ny * half))

    def cap(point: tuple[float, float], nrm: tuple[float, float], start: float) -> list[tuple[float, float]]:
        out = []
        a0 = math.atan2(nrm[1], nrm[0]) + start
        for k in range(1, 8):
            angle = a0 - math.pi * k / 8
            out.append((point[0] + math.cos(angle) * half, point[1] + math.sin(angle) * half))
        return out

    return [
        *left,
        *cap(pts[-1], normal[-1], 0.0),
        *reversed(right),
        *cap(pts[0], normal[0], math.pi),
    ]


def _font(size: int, bold: bool = False) -> ImageFont.ImageFont:
    name = "segoeuib.ttf" if bold else "segoeui.ttf"
    try:
        return ImageFont.truetype(name, size)
    except OSError:
        return ImageFont.load_default()


_wndproc_ref: Any = None
_class_atom = 0


def _ensure_class() -> None:
    global _wndproc_ref, _class_atom
    if _class_atom:
        return

    def _proc(hwnd, msg, wparam, lparam):
        if msg == WM_DESTROY:
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    _wndproc_ref = WNDPROC(_proc)
    cls = WNDCLASSW()
    cls.lpfnWndProc = _wndproc_ref
    cls.hInstance = kernel32.GetModuleHandleW(None)
    cls.lpszClassName = "JinxLayeredOverlay"
    _class_atom = user32.RegisterClassW(ctypes.byref(cls))
    if not _class_atom and kernel32.GetLastError() not in (0, 1410):
        raise OSError("Jinx overlay window class was not registered")


class LayeredCanvas:
    """A tiny canvas API used by the existing overlay painter."""

    def __init__(self, title: str, width: int, height: int, click_through: bool = True) -> None:
        _ensure_class()
        self.width = int(width)
        self.height = int(height)
        self.image = Image.new("RGBA", (self.width, self.height), (0, 0, 0, 0))
        self.draw = ImageDraw.Draw(self.image)
        self.click_through = bool(click_through)
        ex = (
            WS_EX_LAYERED
            | WS_EX_TOOLWINDOW
            | WS_EX_TOPMOST
            | WS_EX_NOACTIVATE
        )
        if self.click_through:
            ex |= WS_EX_TRANSPARENT
        self.hwnd = user32.CreateWindowExW(
            ex,
            "JinxLayeredOverlay",
            title,
            WS_POPUP,
            0,
            0,
            self.width,
            self.height,
            None,
            None,
            kernel32.GetModuleHandleW(None),
            None,
        )
        if not self.hwnd:
            raise OSError("Jinx overlay window was not created")
        self._visible = False
        self.opacity = 1.0

    def delete(self, _tag: str = "all") -> None:
        self.image = Image.new("RGBA", (self.width, self.height), (0, 0, 0, 0))
        self.draw = ImageDraw.Draw(self.image)

    def _stamp(self, painter, box: tuple[float, float, float, float] | None = None) -> None:
        if box is None:
            layer = Image.new("RGBA", (self.width, self.height), (0, 0, 0, 0))
            painter(ImageDraw.Draw(layer), 0, 0)
            self.image.alpha_composite(layer)
            self.draw = ImageDraw.Draw(self.image)
            return
        left = max(0, int(box[0]) - 2)
        top = max(0, int(box[1]) - 2)
        right = min(self.width, int(box[2]) + 3)
        bottom = min(self.height, int(box[3]) + 3)
        if right <= left or bottom <= top:
            return
        layer = Image.new("RGBA", (right - left, bottom - top), (0, 0, 0, 0))
        painter(ImageDraw.Draw(layer), left, top)
        self.image.alpha_composite(layer, (left, top))
        self.draw = ImageDraw.Draw(self.image)

    def create_line(self, *coords: Any, **kwargs: Any) -> None:
        flat = list(coords[0]) if len(coords) == 1 and isinstance(coords[0], (list, tuple)) else list(coords)
        points = [(float(flat[i]), float(flat[i + 1])) for i in range(0, len(flat) - 1, 2)]
        if len(points) < 2:
            return
        width = max(1.0, float(kwargs.get("width") or 1))
        alpha = float(kwargs.get("alpha") if kwargs.get("alpha") is not None else 1.0)
        colour = _rgb(str(kwargs.get("fill") or "#3380FF"), alpha)
        glow = kwargs.get("glow")
        if width <= 1.5 and not glow:
            self.draw.line(points, fill=colour, width=max(1, int(round(width))))
            return
        ink = self._raster_pen(points, width, colour)
        if ink is None:
            return
        if isinstance(glow, (list, tuple)) and len(glow) == 2:
            self._paint_glow(ink, colour, float(glow[0]), float(glow[1]))
        self.image.alpha_composite(ink[0], (ink[1], ink[2]))
        self.draw = ImageDraw.Draw(self.image)

    def create_oval(self, x1: float, y1: float, x2: float, y2: float, **kwargs: Any) -> None:
        fill = kwargs.get("fill")
        outline = kwargs.get("outline")
        width = max(1, int(round(float(kwargs.get("width") or 1))))
        alpha = float(kwargs.get("alpha") if kwargs.get("alpha") is not None else 1.0)
        box = (float(x1), float(y1), float(x2), float(y2))
        if alpha >= 0.999:
            self.draw.ellipse(
                box,
                fill=_rgb(str(fill)) if fill else None,
                outline=_rgb(str(outline)) if outline else None,
                width=width,
            )
            return

        def _paint(draw: ImageDraw.ImageDraw, ox: int, oy: int) -> None:
            draw.ellipse(
                (box[0] - ox, box[1] - oy, box[2] - ox, box[3] - oy),
                fill=_rgb(str(fill), alpha) if fill else None,
                outline=_rgb(str(outline), alpha) if outline else None,
                width=width,
            )

        self._stamp(_paint, box)

    def create_rectangle(self, x1: float, y1: float, x2: float, y2: float, **kwargs: Any) -> None:
        fill = kwargs.get("fill")
        outline = kwargs.get("outline")
        width = max(1, int(round(float(kwargs.get("width") or 1))))
        alpha = float(kwargs.get("alpha") if kwargs.get("alpha") is not None else 1.0)
        box = (float(x1), float(y1), float(x2), float(y2))
        if alpha >= 0.999:
            self.draw.rectangle(
                box,
                fill=_rgb(str(fill)) if fill else None,
                outline=_rgb(str(outline)) if outline else None,
                width=width,
            )
            return

        def _paint(draw: ImageDraw.ImageDraw, ox: int, oy: int) -> None:
            draw.rectangle(
                (box[0] - ox, box[1] - oy, box[2] - ox, box[3] - oy),
                fill=_rgb(str(fill), alpha) if fill else None,
                outline=_rgb(str(outline), alpha) if outline else None,
                width=width,
            )

        self._stamp(_paint, box)

    def create_round_rect(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        radius: float,
        **kwargs: Any,
    ) -> None:
        fill = kwargs.get("fill")
        outline = kwargs.get("outline")
        width = max(1, int(round(float(kwargs.get("width") or 1))))
        alpha = float(kwargs.get("alpha") if kwargs.get("alpha") is not None else 1.0)
        box = (float(x1), float(y1), float(x2), float(y2))
        corner = max(0.0, float(radius))

        def _paint(draw: ImageDraw.ImageDraw, ox: int, oy: int) -> None:
            draw.rounded_rectangle(
                (box[0] - ox, box[1] - oy, box[2] - ox, box[3] - oy),
                radius=corner,
                fill=_rgb(str(fill), alpha) if fill else None,
                outline=_rgb(str(outline), alpha) if outline else None,
                width=width,
            )

        if alpha >= 0.999:
            self.draw.rounded_rectangle(
                box,
                radius=corner,
                fill=_rgb(str(fill)) if fill else None,
                outline=_rgb(str(outline)) if outline else None,
                width=width,
            )
            return
        self._stamp(_paint, box)

    def create_header_bar(
        self,
        x: float,
        y: float,
        width: float,
        height: float,
        radius: float,
        **kwargs: Any,
    ) -> None:
        fill = str(kwargs.get("fill") or "#E3E2E4")
        alpha = float(kwargs.get("alpha") if kwargs.get("alpha") is not None else 1.0)
        self.create_round_rect(
            x,
            y,
            x + width,
            y + height,
            radius,
            fill=fill,
            alpha=alpha,
        )
        square_top = y + max(0.0, height - max(0.0, float(radius)))
        self.create_rectangle(
            x,
            square_top,
            x + width,
            y + height,
            fill=fill,
            alpha=alpha,
        )

    def create_polygon(self, coords: list[float], **kwargs: Any) -> None:
        points = [(float(coords[i]), float(coords[i + 1])) for i in range(0, len(coords) - 1, 2)]
        if len(points) < 3:
            return
        fill = kwargs.get("fill")
        outline = kwargs.get("outline")
        self.draw.polygon(
            points,
            fill=_rgb(str(fill)) if fill else None,
            outline=_rgb(str(outline)) if outline else None,
        )

    def create_text(self, x: float, y: float, **kwargs: Any) -> None:
        text = str(kwargs.get("text") or "")
        if not text:
            return
        font_spec = kwargs.get("font") or ("Segoe UI", 12)
        size = 12
        bold = False
        if isinstance(font_spec, tuple) and len(font_spec) >= 2:
            size = int(font_spec[1])
            bold = len(font_spec) >= 3 and str(font_spec[2]).lower() == "bold"
        font = _font(size, bold)
        alpha = float(kwargs.get("alpha") if kwargs.get("alpha") is not None else 1.0)
        fill = _rgb(str(kwargs.get("fill") or "#1C1E24"), alpha)
        anchor_name = str(kwargs.get("anchor") or "")
        if anchor_name == "w":
            anchor = "lm"
        elif anchor_name == "center":
            anchor = "mm"
        else:
            anchor = "mm"

        def _paint(draw: ImageDraw.ImageDraw, ox: int, oy: int) -> None:
            draw.text((float(x) - ox, float(y) - oy), text, font=font, fill=fill, anchor=anchor)

        if alpha >= 0.999:
            self.draw.text((float(x), float(y)), text, font=font, fill=fill, anchor=anchor)
            return
        span = max(280.0, float(font.getlength(text)) + 24.0)
        self._stamp(_paint, (x - 80, y - 24, x + span, y + 24))

    def text_width(self, text: str, font_spec: Any = None) -> float:
        spec = font_spec or ("Segoe UI", 12)
        size = 12
        bold = False
        if isinstance(spec, tuple) and len(spec) >= 2:
            size = int(spec[1])
            bold = len(spec) >= 3 and str(spec[2]).lower() == "bold"
        font = _font(size, bold)
        return float(font.getlength(str(text or "")))

    def _raster_pen(
        self,
        points: list[tuple[float, float]],
        width: float,
        colour: tuple[int, int, int, int],
    ) -> tuple[Image.Image, int, int] | None:
        """Paint Clicky's even pen: constant width, round caps, joins that stay closed on an overshoot."""

        if len(points) < 2:
            return None
        half = width / 2.0
        dense = _densify(points, 1.0)
        scale = 2
        xs = [p[0] for p in dense]
        ys = [p[1] for p in dense]
        pad = int(math.ceil(half)) + 3
        left = max(0, int(min(xs)) - pad)
        top = max(0, int(min(ys)) - pad)
        right = min(self.width, int(max(xs)) + pad + 1)
        bottom = min(self.height, int(max(ys)) + pad + 1)
        crop_w = max(1, right - left)
        crop_h = max(1, bottom - top)
        big = Image.new("RGBA", (crop_w * scale, crop_h * scale), (0, 0, 0, 0))
        draw = ImageDraw.Draw(big)
        radius = half * scale
        for x, y in dense:
            cx = (x - left) * scale
            cy = (y - top) * scale
            draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=colour)
        ink = big.resize((crop_w, crop_h), Image.Resampling.LANCZOS)
        return ink, left, top

    def _paint_glow(
        self,
        raster: tuple[Image.Image, int, int],
        colour: tuple[int, int, int, int],
        opacity: float,
        radius: float,
    ) -> None:
        """Clicky's screen glow: ink at 65%, blurred 12 pt, not a second outline."""

        if radius <= 0 or opacity <= 0:
            return
        ink, left, top = raster
        pad = int(radius * 2) + 2
        canvas = Image.new("L", (ink.width + pad * 2, ink.height + pad * 2), 0)
        canvas.paste(ink.getchannel("A"), (pad, pad))
        blur = canvas.filter(ImageFilter.GaussianBlur(radius=max(0.5, radius)))
        glow = Image.new("RGBA", blur.size, (colour[0], colour[1], colour[2], 0))
        glow.putalpha(blur.point(lambda value: int(value * opacity)))
        dest_x = max(0, left - pad)
        dest_y = max(0, top - pad)
        src_x = dest_x - (left - pad)
        src_y = dest_y - (top - pad)
        crop_w = min(glow.width - src_x, self.width - dest_x)
        crop_h = min(glow.height - src_y, self.height - dest_y)
        if crop_w <= 0 or crop_h <= 0:
            return
        self.image.alpha_composite(
            glow.crop((src_x, src_y, src_x + crop_w, src_y + crop_h)),
            (dest_x, dest_y),
        )

    def present(self) -> None:
        if not self._visible:
            return
        import numpy as np

        source = self.image
        opacity = max(0.0, min(1.0, float(getattr(self, "opacity", 1.0))))
        if opacity < 0.999:
            faded = source.copy()
            faded.putalpha(faded.getchannel("A").point(lambda value: int(value * opacity)))
            source = faded
        arr = np.asarray(source, dtype=np.uint16)
        alpha = arr[:, :, 3:4]
        premul = arr.copy()
        premul[:, :, :3] = (arr[:, :, :3] * alpha) // 255
        bgra = np.flipud(premul.astype(np.uint8))[:, :, [2, 1, 0, 3]].tobytes()
        screen = user32.GetDC(0)
        mem = gdi32.CreateCompatibleDC(screen)
        info = BITMAPINFO()
        info.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        info.bmiHeader.biWidth = self.width
        info.bmiHeader.biHeight = self.height
        info.bmiHeader.biPlanes = 1
        info.bmiHeader.biBitCount = 32
        info.bmiHeader.biCompression = BI_RGB
        bits = ctypes.c_void_p()
        bitmap = gdi32.CreateDIBSection(
            mem, ctypes.byref(info), DIB_RGB_COLORS, ctypes.byref(bits), None, 0
        )
        if not bitmap or not bits.value:
            gdi32.DeleteDC(mem)
            user32.ReleaseDC(0, screen)
            return
        ctypes.memmove(bits.value, bgra, len(bgra))
        old = gdi32.SelectObject(mem, bitmap)
        blend = BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
        size = SIZE(self.width, self.height)
        src = POINT(0, 0)
        dst = POINT(0, 0)
        ok = user32.UpdateLayeredWindow(
            self.hwnd,
            screen,
            ctypes.byref(dst),
            ctypes.byref(size),
            mem,
            ctypes.byref(src),
            0,
            ctypes.byref(blend),
            ULW_ALPHA,
        )
        if not ok:
            raise OSError(f"UpdateLayeredWindow failed: {kernel32.GetLastError()}")
        gdi32.SelectObject(mem, old)
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(mem)
        user32.ReleaseDC(0, screen)

    def show(self) -> None:
        self._visible = True
        user32.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE)
        user32.SetWindowPos(
            self.hwnd,
            HWND_TOPMOST,
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW,
        )
        self.present()

    def hide(self) -> None:
        self._visible = False
        self.delete("all")
        user32.ShowWindow(self.hwnd, SW_HIDE)

    def lift(self) -> None:
        user32.SetWindowPos(
            self.hwnd,
            HWND_TOPMOST,
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW,
        )

    def set_click_through(self, enabled: bool) -> None:
        if bool(enabled) == self.click_through:
            return
        style = user32.GetWindowLongW(self.hwnd, -20)
        if enabled:
            style |= WS_EX_TRANSPARENT
        else:
            style &= ~WS_EX_TRANSPARENT
        user32.SetWindowLongW(self.hwnd, -20, style)
        self.click_through = bool(enabled)

    def pump(self) -> None:
        msg = wintypes.MSG()
        while user32.PeekMessageW(ctypes.byref(msg), 0, 0, 0, PM_REMOVE):
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
