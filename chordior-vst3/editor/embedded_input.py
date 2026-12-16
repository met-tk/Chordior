"""Receive input on the DAW's HWND, then dispatch it inside the Qt workspace."""
import ctypes as ct
from ctypes import wintypes as wt

from PyQt5 import sip
from PyQt5.QtCore import QEvent, QPoint, QPointF, Qt, QTimer
from PyQt5.QtGui import QKeyEvent, QMouseEvent, QWheelEvent
from PyQt5.QtWidgets import QAbstractItemView, QApplication, QLabel, QLineEdit

from harmonic_matrix import DraggableHarmonicBlock
from styles import theme

_user = ct.WinDLL("user32", use_last_error=True)
_user.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]

_CURSOR, _REQUEST_KEYS = 0x9500, 0x9501
_FOCUS, _BLUR, _CANCEL = 0x07, 0x08, 0x1F
_KEYDOWN, _KEYUP, _CHAR, _UNICHAR = 0x100, 0x101, 0x102, 0x109
_MOVE, _WHEEL, _HWHEEL, _LEAVE = 0x200, 0x20A, 0x20E, 0x2A3
_KEYS = {
    8: Qt.Key_Backspace, 9: Qt.Key_Tab, 13: Qt.Key_Return, 27: Qt.Key_Escape,
    32: Qt.Key_Space, 33: Qt.Key_PageUp, 34: Qt.Key_PageDown, 35: Qt.Key_End,
    36: Qt.Key_Home, 37: Qt.Key_Left, 38: Qt.Key_Up, 39: Qt.Key_Right,
    40: Qt.Key_Down, 45: Qt.Key_Insert, 46: Qt.Key_Delete, 93: Qt.Key_Menu,
    112: Qt.Key_F1, 115: Qt.Key_F4, 121: Qt.Key_F10, 188: Qt.Key_Comma,
}


def _mods(flags):
    value = Qt.NoModifier
    if flags & 4:
        value |= Qt.ShiftModifier
    if flags & 8:
        value |= Qt.ControlModifier
    if flags & 0x80:
        value |= Qt.AltModifier
    return value


def _valid(widget):
    return widget is not None and not sip.isdeleted(widget) and widget.isVisible()


class EmbeddedInput:
    """Replay the DAW's local input queue into offscreen Qt widgets."""
    def __init__(self, window, parent, epoch=0):
        self.window = window
        self.parent, self.epoch = parent, epoch
        self.pressed = self.hover = self.cursor = None
        self.drag = None
        self.tip = QTimer(window)
        self.tip.setSingleShot(True)
        self.tip.timeout.connect(self._tooltip)
        self.hint = QLabel(window)
        self.hint.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.hint.setTextFormat(Qt.PlainText)
        self.hint.hide()
        self.expiry = QTimer(window)
        self.expiry.setSingleShot(True)
        self.expiry.timeout.connect(self.hint.hide)
        self.position = QPoint()
        self.count = 0
        self._surrogate = None

    def dispatch(self, kind, keys, position, scale):
        if kind not in (_FOCUS, _BLUR, _CANCEL, _LEAVE, _KEYDOWN, _KEYUP, _CHAR, _UNICHAR,
                        _WHEEL, _HWHEEL) and not _MOVE <= kind <= 0x209:
            return
        if self.window._closing:
            return
        if kind == _FOCUS:
            QApplication.setActiveWindow(self.window)
        elif kind in (_BLUR, _CANCEL, _LEAVE):
            if kind != _LEAVE:
                self._cancel()
            self._set_hover(None)
            if kind == _BLUR:
                self.window.overlays.close_menu()
                self.window.harmony_panel.close_advice()
        elif kind in (_KEYDOWN, _KEYUP, _CHAR, _UNICHAR):
            self.hint.hide()
            self.key(kind, keys, position)
            if kind == _KEYDOWN and keys == 9:
                focus = self.window.focusWidget()
                if _valid(focus) and focus.toolTip():
                    self._show_hint(focus.toolTip(), focus.mapTo(self.window, focus.rect().bottomLeft()))
        else:
            x, y = ct.c_short(position).value, ct.c_short(position >> 16).value
            prior = self.window.focusWidget()
            self.mouse(kind, keys, QPoint(round(x / scale), round(y / scale)))
            focus = self.window.focusWidget()
            if (kind in (0x201, 0x202, 0x203) and
                    (self.window.overlays.menu or self.window.overlays.panels or
                     (isinstance(focus, QLineEdit) and (focus is not prior or focus is self.pressed)))):
                _user.PostMessageW(self.parent, _REQUEST_KEYS, self.epoch, 0)

    def _set_hover(self, widget):
        if widget is self.hover:
            return
        self.tip.stop()
        self.hint.hide()
        if _valid(self.hover):
            QApplication.sendEvent(self.hover, QEvent(QEvent.Leave))
        self.hover = widget
        if widget:
            QApplication.sendEvent(widget, QEvent(QEvent.Enter))
            self.tip.start(480)
        else:
            self.cursor = None

    def _tooltip(self):
        target = self.hover
        if self.pressed or not _valid(target):
            return
        while target and target is not self.window:
            if target.toolTip():
                self._show_hint(target.toolTip(), self.position)
                return
            target = target.parentWidget()

    def _show_hint(self, text, point):
        c = theme(self.window)
        self.hint.setStyleSheet("QLabel { background: %s; color: %s; border: 1px solid %s;"
                                " border-radius: 7px; padding: 6px 9px; font-size: 12px; }"
                                % (c.base, c.ink, c.line))
        self.hint.setText(text)
        self.hint.adjustSize()
        x = min(point.x() + 8, self.window.width() - self.hint.width() - 5)
        y = point.y() + 18
        if y + self.hint.height() > self.window.height() - 5:
            y = point.y() - self.hint.height() - 8
        self.hint.move(max(5, x), max(5, y))
        self.hint.show()
        self.hint.raise_()
        self.expiry.start(4500)

    def _cancel(self):
        if self.drag:
            self._finish_drag(None)
        if _valid(self.pressed):
            # Release outside to reset pressed buttons without invoking them.
            self._send_mouse(self.pressed, QEvent.MouseButtonRelease, QPoint(-100, -100),
                             Qt.LeftButton, Qt.NoButton, Qt.NoModifier)
        self.pressed = None

    def _send_mouse(self, target, kind, pos, button, buttons, mods):
        local = target.mapFrom(self.window, pos) if target is not self.window else pos
        event = QMouseEvent(kind, QPointF(local), QPointF(pos), QPointF(self.window.mapToGlobal(pos)),
                            button, buttons, mods)
        QApplication.sendEvent(target, event)

    def _move_drag(self, pos):
        # The two scale sources and the comparison deck all live on this
        # surface. Keep the gesture here, without opening an OLE drag window.
        panel = self.window.harmony_panel
        if not self.drag:
            wheel, scale_list = self.window.circle_widget, self.window.scales_list
            if self.pressed is wheel and wheel._press:
                start, sector, inner = wheel._press
                if (wheel.mapFrom(self.window, pos) - start).manhattanLength() < QApplication.startDragDistance():
                    return False
                wheel._press = None
                wheel.hover_sector = -1
                wheel.update()
                self.drag = wheel._scale_at(sector, inner)
            elif self.pressed is scale_list.viewport() and scale_list._press:
                start, item = scale_list._press
                if (self.pressed.mapFrom(self.window, pos) - start).manhattanLength() < QApplication.startDragDistance():
                    return False
                scale_list._press = None
                scale_list._dragged = True
                scale_list.setState(QAbstractItemView.NoState)
                scale_list.clear_preview()
                self.drag = (item["root"], item["mode"])
            else:
                return False
            panel.show_source(self.drag)
        panel.target.over = panel.rect().contains(panel.mapFrom(self.window, pos))
        panel.target.update()
        return True

    def _finish_drag(self, pos):
        panel = self.window.harmony_panel
        pair, self.drag = self.drag, None
        panel.show_source(None)
        if pos is not None and panel.rect().contains(panel.mapFrom(self.window, pos)):
            panel.add(*pair)

    def mouse(self, message, flags, pos):
        self.position = pos
        widget = self.window.childAt(pos) or self.window
        mods = _mods(flags)
        buttons = Qt.MouseButtons((flags & 3) | (4 if flags & 16 else 0))
        if message in (_WHEEL, _HWHEEL):
            delta = ct.c_short(flags >> 16).value
            angle = QPoint(0, delta) if message == _WHEEL else QPoint(-delta, 0)
            pos_global = self.window.mapToGlobal(pos)
            target = widget
            while target:
                event = QWheelEvent(QPointF(target.mapFromGlobal(pos_global)), QPointF(pos_global),
                                    QPoint(), angle, buttons, mods, Qt.NoScrollPhase, False)
                event.ignore()
                QApplication.sendEvent(target, event)
                if event.isAccepted() or target is self.window:
                    break
                target = target.parentWidget()
            return
        if message == _MOVE:
            if buttons & Qt.LeftButton and self._move_drag(pos):
                return
            if buttons and isinstance(self.pressed, DraggableHarmonicBlock):
                return  # No progression workshop drag destination in the plug-in.
            kind, button = QEvent.MouseMove, Qt.NoButton
        else:
            group, action = divmod(message - _MOVE - 1, 3)
            button = (Qt.LeftButton, Qt.RightButton, Qt.MiddleButton)[group]
            kind = (QEvent.MouseButtonPress, QEvent.MouseButtonRelease, QEvent.MouseButtonDblClick)[action]
            self.tip.stop()
            self.hint.hide()
            if kind != QEvent.MouseButtonRelease:
                if self.window.overlays.outside_press(widget):
                    self.pressed = None
                    return
                widget = self.window.childAt(pos) or self.window
                self.pressed = widget
                if widget.isEnabled() and widget.focusPolicy() & Qt.ClickFocus:
                    widget.setFocus(Qt.MouseFocusReason)
            elif self.drag:
                self._finish_drag(pos)
        if not _valid(self.pressed):
            self.pressed = None
        target = self.pressed or widget
        if not self.pressed or kind != QEvent.MouseMove:
            self._set_hover(widget)
        if kind == QEvent.MouseButtonRelease and not buttons:
            self.pressed = None
        if _valid(target) and target.isEnabled():
            self._send_mouse(target, kind, pos, button, buttons, mods)
        if _valid(widget):
            shape = int(widget.cursor().shape())
            if shape != self.cursor:
                self.cursor = shape
                _user.PostMessageW(self.parent, _CURSOR, shape, self.epoch)
        if kind == QEvent.MouseButtonRelease:
            self.count += 1

    def key(self, kind, value, flags):
        mods = _mods(flags)
        target = self.window.focusWidget() or self.window
        text = ""
        if kind in (_CHAR, _UNICHAR):
            if value < 32 or value > 0x10ffff or value == 127:
                return
            if 0xd800 <= value <= 0xdbff:
                self._surrogate = value
                return
            if 0xdc00 <= value <= 0xdfff:
                if not self._surrogate:
                    return
                value = 0x10000 + ((self._surrogate - 0xd800) << 10) + value - 0xdc00
            self._surrogate = None
            text = chr(value)
            key = ord(text.upper()) if text.isascii() else 0
        else:
            key = _KEYS.get(value, value if 48 <= value <= 90 else 0)
            if not key:
                return
            if 32 <= key < 127 and not mods & (Qt.ControlModifier | Qt.AltModifier):
                if kind == _KEYDOWN:
                    return  # WM_CHAR carries the correct keyboard layout.
            if key == Qt.Key_Tab and mods & Qt.ShiftModifier:
                key = Qt.Key_Backtab
        event_type = QEvent.KeyRelease if kind == _KEYUP else QEvent.KeyPress
        if event_type == QEvent.KeyPress and self.window.overlays.key(key, mods):
            return
        if event_type == QEvent.KeyPress and key == Qt.Key_Escape and self.drag:
            self._cancel()
            return
        if event_type == QEvent.KeyPress and (not isinstance(target, QLineEdit) or key == Qt.Key_Escape):
            if self.window.editor_shortcut(key, mods):
                return
        QApplication.sendEvent(target, QKeyEvent(event_type, key, mods, text))
