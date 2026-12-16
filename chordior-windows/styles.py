"""Visual tokens, window materials and motion shared by the Windows views."""
import ctypes
import sys
from functools import lru_cache

import numpy as np
from PyQt5.QtCore import (QEasingCurve, QPoint, QRectF, Qt,
                          QVariantAnimation)
from PyQt5.QtGui import (QBrush, QColor, QFont, QImage, QLinearGradient,
                         QPainter, QPainterPath, QPen, QPixmap)
from PyQt5.QtWidgets import QApplication, QFrame, QWidget


class Theme:
    def __init__(self, dark):
        self.dark = dark
        if dark:
            self.base, self.surface, self.hover = "#101B22", "#213239", "#32464B"
            self.ink, self.sub, self.muted = "#F1F6F4", "#C2D2D2", "#9EB5B8"
            self.tint, self.wash, self.gold = "#8CE8CD", "#254D4A", "#F7C887"
            self.line, self.danger, self.on_tint = "#405458", "#FF9991", "#0A332D"
        else:
            self.base, self.surface, self.hover = "#E4EEEC", "#F3F8F7", "#DCECEA"
            self.ink, self.sub, self.muted = "#152D33", "#365359", "#4D676C"
            self.tint, self.wash, self.gold = "#006D5D", "#C8EAE1", "#915017"
            self.line, self.danger, self.on_tint = "#B8CCCA", "#AD362D", "#FFFFFF"

    def veil(self, opacity):
        return QColor(230, 255, 255, opacity) if self.dark else QColor(15, 56, 64, opacity)


DARK, LIGHT = Theme(True), Theme(False)


def theme(widget):
    window = widget.window()
    return DARK if getattr(window, "is_dark", getattr(window, "is_dark_theme", True)) else LIGHT


def alpha(color, amount):
    c = QColor(color)
    c.setAlpha(max(0, min(255, int(amount))))
    return c


def mix(a, b, factor):
    a, b = QColor(a), QColor(b)
    return QColor(*(round(x + (y - x) * factor) for x, y in zip(a.getRgb(), b.getRgb())))


def contrast(color):
    """Pick the higher-contrast ink for user-configurable highlights."""
    rgb = QColor(color).getRgbF()[:3]
    values = [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in rgb]
    lum = sum(c * w for c, w in zip(values, (.2126, .7152, .0722)))
    return QColor("#0B1C21" if lum > .205 else "#FFFFFF")


def font(px, weight=QFont.Normal, family="Segoe UI"):
    face = QFont(family)
    face.setPixelSize(int(px))
    face.setWeight(weight)
    return face


def stylesheet(dark):
    c = DARK if dark else LIGHT
    field = "rgba(8, 23, 30, 92)" if dark else "rgba(255, 255, 255, 158)"
    return f"""
    QWidget {{ color: {c.ink}; font-family: 'Segoe UI', 'Microsoft YaHei UI'; font-size: 14px;
        selection-color: {c.on_tint}; selection-background-color: {c.tint}; }}
    QMainWindow, QDialog, QWidget#Window, QFrame#Popup {{ background: {c.base}; }}
    QFrame#Popup {{ border: 1px solid {c.line}; }}
    QLabel {{ background: transparent; border: none; }}
    QLabel[role="section"] {{ font-size: 15px; font-weight: 600; color: {c.ink}; }}
    QLabel[role="secondary"] {{ font-size: 13px; color: {c.sub}; }}
    QLabel[role="muted"] {{ font-size: 12px; color: {c.muted}; }}
    QLabel[role="metric"] {{ font-size: 15px; font-weight: 600; color: {c.tint}; }}
    QLabel[role="headline"] {{ font-size: 23px; font-weight: 600; }}
    QLabel[role="brand"] {{ font-size: 22px; font-weight: 600; letter-spacing: -0.6px; }}
    QLabel[role="warning"] {{ font-size: 13px; color: {c.danger}; }}
    QFrame#Rule {{ background-color: {c.veil(35).name(QColor.HexArgb)}; border: none; }}
    QLineEdit, QTextEdit {{
        background-color: {field}; border: 1px solid {c.line}; border-radius: 7px;
        padding: 6px 9px; color: {c.ink};
    }}
    QLineEdit:focus, QTextEdit:focus {{ border: 1px solid {c.tint}; }}
    QLineEdit[invalid="true"], QLineEdit[invalid="true"]:focus {{
        border: 1px solid {c.danger}; color: {c.danger};
    }}
    QComboBox {{ border: none; background: transparent; padding: 0; }}
    QSplitter::handle {{ background: transparent; }}
    QSplitter::handle:hover {{ background: rgba(111, 179, 165, 48); border-radius: 4px; }}
    QListWidget, QScrollArea, QScrollArea > QWidget > QWidget {{
        border: none; background: transparent; outline: 0;
    }}
    QListWidget::item {{ padding: 8px 10px; border: 1px solid transparent; border-radius: 6px; }}
    QListWidget::item:hover {{ background: {c.hover}; }}
    QListWidget::item:selected {{ background: {c.wash}; color: {c.tint}; }}
    QListWidget::item:focus {{ outline: 0; }}
    QTableWidget {{ background: transparent; border: none; outline: 0; }}
    QListWidget#PresetList, QTableWidget#PresetSequence {{
        border: 1px solid transparent; border-radius: 7px;
    }}
    QListWidget#PresetList:focus, QTableWidget#PresetSequence:focus {{
        border-color: {c.gold};
    }}
    QTableWidget::item {{ border: 0; color: {c.ink}; border-bottom: 1px solid {c.veil(27).name(QColor.HexArgb)}; }}
    QTableWidget::item:selected {{ color: {c.tint}; background: {c.wash}; }}
    QHeaderView, QHeaderView::section {{ border: none; background: {field}; color: {c.sub};
        padding: 6px 0; font-size: 13px; }}
    QSlider::groove:horizontal {{ background: {c.line}; height: 4px; border-radius: 2px; }}
    QSlider::sub-page:horizontal {{ background: {c.tint}; border-radius: 2px; }}
    QSlider::handle:horizontal {{ background: {c.ink}; border: 2px solid {c.surface};
        width: 11px; margin: -6px 0; border-radius: 7px; }}
    QSlider::handle:horizontal:hover, QSlider::handle:horizontal:focus {{ background: {c.tint}; border-color: {c.tint}; }}
    QScrollBar {{ background: transparent; border: 0; margin: 0; }}
    QScrollBar:vertical {{ width: 8px; }}
    QScrollBar:horizontal {{ height: 8px; }}
    QScrollBar::handle {{ background: {c.line}; border-radius: 4px; min-height: 25px; min-width: 25px; }}
    QScrollBar::handle:hover {{ background: {c.muted}; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ width: 0px; height: 0px; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
    QToolTip {{ background: {c.surface}; color: {c.ink}; padding: 5px 8px;
        border: 1px solid {c.line}; font-size: 13px; }}
    """


DARK_THEME_QSS = stylesheet(True)
LIGHT_THEME_QSS = stylesheet(False)


def apply_window_theme(window, dark):
    window.is_dark = dark
    # Child windows inherit the workspace sheet. Applying it twice causes Qt to
    # re-polish every editor and timeline block again on each theme change.
    parent = window.parentWidget()
    inherits = parent is not None and parent.window().styleSheet() and theme(parent).dark == dark
    sheet = "" if inherits else DARK_THEME_QSS if dark else LIGHT_THEME_QSS
    if window.styleSheet() != sheet:
        window.setStyleSheet(sheet)
    if window.isVisible():
        sync_native_theme(window)
    window.update()


def sync_native_theme(window):
    # QWidget.winId() on an unshown owned window forces native handles on its
    # siblings. Those child HWNDs then swallow the main frame's WM_NCHITTEST.
    if sys.platform != "win32" or QApplication.platformName() != "windows" or not window.isWindow():
        return
    surface = window.windowHandle()
    if surface is None or not window.testAttribute(Qt.WA_WState_Created):
        return
    try:
        use_dark = ctypes.c_int(int(theme(window).dark))
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(int(surface.winId())), 20,
            ctypes.byref(use_dark), ctypes.sizeof(use_dark))
    except (AttributeError, OSError):
        pass


@lru_cache(maxsize=1)
def motion_enabled():
    if sys.platform == "win32":
        enabled = ctypes.c_int()
        if ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(enabled), 0):
            return bool(enabled.value)
    return True


def animate(owner, animation, start, end, duration, callback):
    """Retarget an existing transition so fast input never queues animations."""
    animation.stop()
    if not owner.isVisible() or not motion_enabled() or start == end:
        callback(end)
        return
    animation.setDuration(duration)
    animation.setStartValue(float(start))
    animation.setEndValue(float(end))
    animation.start()


def transition(owner, callback, curve=QEasingCurve.OutCubic):
    animation = QVariantAnimation(owner)
    animation.setEasingCurve(curve)
    animation.valueChanged.connect(callback)
    return animation


class Dissolve(QWidget):
    """A short, interruptible transition between actual layouts, never the input target."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.hide()
        self.opacity = 0.0
        self.frame = None
        self.animation = transition(self, self._step)
        self.animation.finished.connect(self.reset)

    def capture(self):
        self.reset()
        if self.parent().isVisible() and motion_enabled():
            self.frame = self.parent().grab()

    def reveal(self):
        if self.frame is not None:
            self.setGeometry(self.parent().rect())
            self.raise_()
            self.show()
            self._step(1.0)
            animate(self, self.animation, 1, 0, 175, self._step)

    def reset(self):
        self.animation.stop()
        self.hide()
        self.frame = None

    def _step(self, value):
        self.opacity = value
        self.update()

    def paintEvent(self, event):
        if self.frame is not None:
            painter = QPainter(self)
            painter.setOpacity(self.opacity)
            painter.drawPixmap(0, 0, self.frame)


@lru_cache(maxsize=4)
def _material(dark, frosted):
    """A continuous light field. Blur the backing only, never text or controls."""
    w, h = 360, 225
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    x /= w
    y /= h
    field = np.empty((h, w, 3), dtype=np.float32)
    field[:] = (13, 24, 34) if dark else (201, 220, 223)
    lights = [
        (.08, -.10, .37, .56, (22, 93, 83), (145, 221, 202)),
        (.28, .86, .47, .34, (17, 47, 62), (162, 195, 216)),
        (.88, .18, .23, .40, (43, 93, 111), (166, 213, 222)),
        (.98, 1.12, .30, .49, (108, 79, 58), (253, 217, 172)),
    ]
    for cx, cy, rx, ry, night, day in lights:
        strength = np.exp(-((x - cx) / rx) ** 2 - ((y - cy) / ry) ** 2)[:, :, None]
        field += (np.array(night if dark else day) - field) * strength
    # Curved bands of reflected light continue beneath the inset panes.
    for a, b, c, power in [(.20, .39, .14, .53), (.30, .48, .07, .23), (.69, .28, .16, .31)]:
        distance = y - (a + b * np.cos(3.6 * x + .36) + c * x)
        ridge = np.exp(-np.abs(distance) * np.where(distance < 0, 9, 70))
        field += ridge[:, :, None] * np.array((49, 111, 108) if dark else (64, 55, 44)) * power
    if frosted:
        # Three compact box passes approximate a Gaussian. This runs once per theme.
        for _ in range(3):
            for axis in (0, 1):
                pad = [(0, 0)] * 3
                pad[axis] = (7, 6)
                sums = np.pad(field, pad, mode="edge").cumsum(axis=axis)
                field = (np.take(sums, range(13, sums.shape[axis]), axis) -
                         np.take(sums, range(sums.shape[axis] - 13), axis)) / 13
        field = field * (.53 if dark else .41) + np.array((12, 18, 21) if dark else (149, 151, 151))
    pixels = np.clip(field, 0, 255).astype(np.uint8)
    return QImage(pixels.data, w, h, pixels.strides[0], QImage.Format_RGB888).copy()


@lru_cache(maxsize=2)
def _grain(dark):
    noise = np.random.RandomState(35).normal(0, 1, (160, 160))
    tile = np.zeros((160, 160, 4), np.uint8)
    tile[:, :, :3] = np.where(noise > 0, 255, 0)[:, :, None]
    tile[:, :, 3] = np.clip(abs(noise) * (3.1 if dark else 4.1), 0, 13).astype(np.uint8)
    return QPixmap.fromImage(QImage(tile.data, 160, 160, 640, QImage.Format_RGBA8888).copy())


def paint_material(widget, painter, rect, frosted=True, radius=0):
    window = widget.window()
    c = theme(widget)
    image = _material(c.dark, frosted)
    offset = widget.mapTo(window, QPoint(0, 0)) if widget is not window else QPoint()
    source = QRectF(-offset.x(), -offset.y(), window.width(), window.height())
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    painter.setClipPath(path)
    painter.drawImage(source, image)
    if frosted:
        shine = QLinearGradient(rect.topLeft(), rect.bottomRight())
        shine.setColorAt(0, QColor(255, 255, 255, 15 if c.dark else 78))
        shine.setColorAt(.48, QColor(255, 255, 255, 2 if c.dark else 22))
        shine.setColorAt(1, QColor(219, 250, 251, 6 if c.dark else 57))
        painter.fillPath(path, shine)
    painter.drawTiledPixmap(rect.toRect(), _grain(c.dark), offset)
    painter.restore()
    if radius:
        edge = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        edge.setColorAt(0, QColor(250, 255, 255, 68 if c.dark else 238))
        edge.setColorAt(1, QColor(192, 232, 235, 25) if c.dark else QColor(85, 124, 127, 54))
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QBrush(edge), 1))
        painter.drawPath(path)


def paint_backing(widget, frosted, radius=0):
    """Reuse each static surface while linked notes, sliders or dials are moving."""
    window = widget.window()
    offset = widget.mapTo(window, QPoint()) if widget is not window else QPoint()
    ratio = widget.devicePixelRatioF()
    key = (theme(widget).dark, widget.size(), offset, window.size(), ratio, radius)
    if getattr(widget, "_backing_key", None) != key:
        surface = QPixmap(round(widget.width() * ratio), round(widget.height() * ratio))
        surface.setDevicePixelRatio(ratio)
        surface.fill(Qt.transparent)
        area = QRectF(widget.rect())
        if radius:
            area.adjust(.5, .5, -.5, -.5)
        painter = QPainter(surface)
        paint_material(widget, painter, area, frosted, radius)
        painter.end()
        widget._backing_key, widget._backing = key, surface
    QPainter(widget).drawPixmap(0, 0, widget._backing)


class Backdrop(QWidget):
    def paintEvent(self, event):
        paint_backing(self, True)


class GlassBand(QFrame):
    """Seamless bands over a single light field, with one internal divider."""
    def __init__(self, side=False, parent=None):
        super().__init__(parent)
        self.side = side

    def paintEvent(self, event):
        painter = QPainter(self)
        c = theme(self)
        if self.side:
            gradient = QLinearGradient(0, 0, 0, self.height())
            gradient.setColorAt(0, alpha(c.base, 63))
            gradient.setColorAt(.6, alpha(c.base, 126 if c.dark else 87))
            gradient.setColorAt(1, alpha(c.base, 158 if c.dark else 103))
            painter.fillRect(self.rect(), gradient)
            painter.fillRect(0, 0, 1, self.height(), c.veil(26))
        else:
            painter.fillRect(self.rect(), alpha(c.base, 87))
            painter.fillRect(0, self.height()-1, self.width(), 1, c.veil(31))


class GlassPane(QFrame):
    def __init__(self, parent=None, radius=18):
        super().__init__(parent)
        self.radius = radius

    def paintEvent(self, event):
        paint_backing(self, True, self.radius)
