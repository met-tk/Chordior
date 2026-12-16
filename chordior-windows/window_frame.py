"""Frameless Qt surface with Windows moving, sizing, snap and rounded corners."""
import ctypes
from ctypes import wintypes
import sys

from PyQt5.QtCore import QEvent, QPoint, Qt, QTimer
from PyQt5.QtWidgets import QApplication, QLabel

from styles import sync_native_theme


# Non-client hits are resolved in window-local logical pixels, including on
# a secondary screen at negative physical coordinates or a different scale.
HTCLIENT, HTCAPTION, HTMAXBUTTON = 1, 2, 9
HTLEFT, HTRIGHT, HTTOP, HTTOPLEFT, HTTOPRIGHT = 10, 11, 12, 13, 14
HTBOTTOM, HTBOTTOMLEFT, HTBOTTOMRIGHT = 15, 16, 17
WM_NCCALCSIZE, WM_NCHITTEST = 0x83, 0x84
WM_NCMOUSEMOVE, WM_NCLBUTTONDOWN, WM_NCLBUTTONUP = 0xA0, 0xA1, 0xA2
WM_MOUSEMOVE, WM_NCMOUSELEAVE = 0x200, 0x2A2
WM_DPICHANGED = 0x2E0
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWCP_DONOTROUND, DWMWCP_ROUND = 1, 2
CORNER_RADIUS = 8  # logical pixels, matching the standard Windows 11 window radius


def _prefer_system_corners(handle, rounded):
    """Let the compositor antialias the outline and handle Windows 11 snap layouts."""
    preference = ctypes.c_int(DWMWCP_ROUND if rounded else DWMWCP_DONOTROUND)
    try:
        return ctypes.windll.dwmapi.DwmSetWindowAttribute(
            handle, DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(preference),
            ctypes.sizeof(preference)) == 0
    except (AttributeError, OSError):
        return False


def _set_corner_region(handle, shape):
    """Windows 10 fallback. SetWindowRgn takes ownership only on success."""
    api = ctypes.windll.user32
    if shape is None:
        return bool(api.SetWindowRgn(handle, None, True))
    width, height, radius = shape
    gdi = ctypes.windll.gdi32
    gdi.CreateRoundRectRgn.restype = wintypes.HRGN
    # GDI excludes the lower and right limits of its rounded rectangle.
    region = gdi.CreateRoundRectRgn(0, 0, width + 1, height + 1, 2 * radius, 2 * radius)
    if not region:
        return False
    if api.SetWindowRgn(handle, wintypes.HRGN(region), True):
        return True
    gdi.DeleteObject(wintypes.HRGN(region))
    return False


def frame_edge(point, width, height, margin, horizontal=True, vertical=True):
    left, right = horizontal and point.x() < margin, horizontal and point.x() >= width - margin
    # Round corners remove the outer few pixels. Keep the diagonal handles
    # reachable along both edges without enlarging the straight resize strips.
    if horizontal and vertical and (left or right or point.y() < margin or point.y() >= height - margin):
        reach = max(margin, CORNER_RADIUS + 2)
        top, bottom = point.y() < reach, point.y() >= height - reach
        if point.x() < reach and (top or bottom):
            return HTTOPLEFT if top else HTBOTTOMLEFT
        if point.x() >= width - reach and (top or bottom):
            return HTTOPRIGHT if top else HTBOTTOMRIGHT
    if vertical and point.y() < margin:
        return HTTOP
    if vertical and point.y() >= height - margin:
        return HTBOTTOM
    return HTLEFT if left else HTRIGHT if right else HTCLIENT


class WindowFrame:
    """Mixin for the main and studio windows and single-caption dialogs."""

    def init_frame(self, bar=None, caption_height=0):
        self._caption_bar = bar
        self._caption_height = caption_height
        self._frame_ready = False
        self._corner_region = None
        self._use_corner_region = False
        self._max_hover = False
        self._native_frame = sys.platform == "win32" and QApplication.platformName() == "windows"
        self.setWindowFlag(Qt.FramelessWindowHint, True)
        if caption_height:
            self.setContentsMargins(0, caption_height, 0, 0)

    def _prepare_frame(self):
        if not getattr(self, "_native_frame", False):
            return
        surface = self.windowHandle()
        if surface is None:
            return
        handle = ctypes.c_void_p(int(surface.winId()))
        api = ctypes.windll.user32
        # Retain the shell's resize, Alt+Space and snapping behaviours. Qt draws
        # the entire client area, so the stock title bar is never drawn over it.
        style = api.GetWindowLongW(handle, -16)
        flags = 0x00C00000 | 0x00080000  # WS_CAPTION | WS_SYSMENU
        if self.minimumSize() != self.maximumSize():
            flags |= 0x00040000  # WS_THICKFRAME
        if getattr(self, "caption_buttons", None):
            flags |= 0x00010000 | 0x00020000  # WS_MAXIMIZEBOX | WS_MINIMIZEBOX
        self._frame_ready = True
        if style & flags != flags:
            api.SetWindowLongW(handle, -16, style | flags)
            api.SetWindowPos(handle, None, 0, 0, 0, 0, 0x0037)  # FRAMECHANGED, no move, size, focus or z-order
        sync_native_theme(self)
        self._sync_window_corners()

    def _sync_window_corners(self):
        if not getattr(self, "_frame_ready", False) or self.isMinimized():
            return
        surface = self.windowHandle()
        if surface is None:
            return
        handle = ctypes.c_void_p(int(surface.winId()))
        rounded = not (self.isMaximized() or self.isFullScreen())
        self._use_corner_region = not _prefer_system_corners(handle, rounded)
        if self._use_corner_region or self._corner_region:
            self._update_corner_region()

    def _update_corner_region(self):
        surface = self.windowHandle()
        if surface is None or self.isMinimized():
            return
        handle = ctypes.c_void_p(int(surface.winId()))
        shape = None
        if self._use_corner_region and not (self.isMaximized() or self.isFullScreen()):
            rect = wintypes.RECT()
            if not ctypes.windll.user32.GetWindowRect(handle, ctypes.byref(rect)):
                return
            shape = (rect.right - rect.left, rect.bottom - rect.top,
                     round(CORNER_RADIUS * self.devicePixelRatioF()))
        key = (handle.value, shape) if shape else None
        if key != self._corner_region:
            # Setting the region itself can send a synchronous size notification.
            previous, self._corner_region = self._corner_region, key
            if not _set_corner_region(handle, shape):
                self._corner_region = previous

    def showEvent(self, event):
        super().showEvent(event)
        self._prepare_frame()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if getattr(self, "_use_corner_region", False):
            self._update_corner_region()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.WindowStateChange:
            self._sync_window_corners()
            controls = getattr(self, "caption_buttons", None)
            if controls:
                controls.sync_state()

    def frame_hit(self, point):
        if self.isFullScreen():
            return HTCLIENT
        if not self.isMaximized():
            hit = frame_edge(point, self.width(), self.height(), 5,
                             self.minimumWidth() != self.maximumWidth(),
                             self.minimumHeight() != self.maximumHeight())
            if hit != HTCLIENT:
                return hit
        controls = getattr(self, "caption_buttons", None)
        if controls and controls.isVisible() and controls.maximize.rect().contains(
                controls.maximize.mapFrom(self, point)):
            return HTMAXBUTTON
        if self._caption_height and point.y() < self._caption_height:
            return HTCAPTION
        bar = self._caption_bar
        if bar and bar.isVisible():
            local = bar.mapFrom(self, point)
            if bar.rect().contains(local):
                child = bar.childAt(local)
                if child is None or isinstance(child, QLabel) or child.objectName() == "Rule":
                    return HTCAPTION
        return HTCLIENT

    def nativeEvent(self, event_type, message):
        if not getattr(self, "_frame_ready", False) or not message:
            return super().nativeEvent(event_type, message)
        msg = wintypes.MSG.from_address(int(message))
        kind = msg.message
        if kind == WM_DPICHANGED and self._use_corner_region:
            # Qt updates the pixel ratio after the native message has returned.
            QTimer.singleShot(0, self._update_corner_region)
        if kind == WM_NCCALCSIZE:
            if msg.lParam and not self.isFullScreen() and ctypes.windll.user32.IsZoomed(ctypes.c_void_p(msg.hWnd)):
                # A maximized overlapped frame includes the offscreen sizing border.
                # Clamp the proposed client rectangle to this monitor's work area.
                rect = wintypes.RECT.from_address(msg.lParam)
                screen = self.screen()
                if screen:
                    bounds = screen.availableGeometry()
                    origin = screen.geometry().topLeft()
                    ratio = screen.devicePixelRatio()
                    x = origin.x() + round((bounds.left() - origin.x()) * ratio)
                    y = origin.y() + round((bounds.top() - origin.y()) * ratio)
                    if rect.left <= x < rect.right and rect.top <= y < rect.bottom:
                        rect.left, rect.top = x, y
                        rect.right = x + round(bounds.width() * ratio)
                        rect.bottom = y + round(bounds.height() * ratio)
            return True, 0
        if kind == WM_NCHITTEST:
            coord = wintypes.POINT(ctypes.c_short(msg.lParam & 0xffff).value,
                                   ctypes.c_short((msg.lParam >> 16) & 0xffff).value)
            ctypes.windll.user32.ScreenToClient(ctypes.c_void_p(msg.hWnd), ctypes.byref(coord))
            ratio = self.devicePixelRatioF()
            return True, self.frame_hit(QPoint(int(coord.x / ratio), int(coord.y / ratio)))
        buttons = getattr(self, "caption_buttons", None)
        if buttons:
            if kind in (WM_NCMOUSEMOVE, WM_MOUSEMOVE, WM_NCMOUSELEAVE):
                hover = kind == WM_NCMOUSEMOVE and msg.wParam == HTMAXBUTTON
                if hover != self._max_hover:
                    self._max_hover = hover
                    QApplication.sendEvent(buttons.maximize, QEvent(QEvent.Enter if hover else QEvent.Leave))
                if not hover and buttons.maximize.isDown():
                    buttons.maximize.setDown(False)
            if kind == WM_NCLBUTTONDOWN and msg.wParam == HTMAXBUTTON:
                buttons.maximize.setDown(True)
                return True, 0
            if kind == WM_NCLBUTTONUP and buttons.maximize.isDown():
                buttons.maximize.setDown(False)
                if msg.wParam == HTMAXBUTTON:
                    buttons.maximize.click()
                return True, 0
        return super().nativeEvent(event_type, message)
