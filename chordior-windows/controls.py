"""Accessible icon actions and native editors for the instrument workspace."""
import json
from functools import lru_cache
from pathlib import Path

from PyQt5.QtCore import QEvent, QPoint, QRectF, Qt
from PyQt5.QtGui import QColor, QFont, QPainter, QPalette, QPen, QPixmap
from PyQt5.QtSvg import QSvgRenderer
from PyQt5.QtWidgets import (QComboBox, QDialog, QFrame, QHBoxLayout, QLabel,
                             QLineEdit, QPushButton, QSizePolicy,
                             QTextEdit, QToolTip, QVBoxLayout)

from scale_ui import mode_ink
from styles import (alpha, animate, apply_window_theme, font,
                    mix, paint_material, theme, transition)
from window_frame import WindowFrame


# Selected outlines from lucide-static 0.468.0. See assets/LUCIDE-LICENSE.txt.
with (Path(__file__).resolve().parent / "assets" / "lucide.json").open(encoding="utf-8") as f:
    ICONS = json.load(f)

ICONS["brand"] = ('<path d="M2.5 13v-2M7.2 18V6M12 22V2M16.8 18V6M21.5 13v-2" '
                  'stroke-width="3.1"/>')
ICONS["keys"] = ('<rect x="2" y="4" width="20" height="16" rx="2"/>'
                 '<path d="M7 4v16m5-16v16m5-16v16M6 5v8m5-8v8m7-8v8"/>')
ICONS["fretboard"] = ('<rect x="2" y="5" width="20" height="14" rx="2"/>'
                      '<path d="M7 5v14m9-14v14M2 10h20M2 14h20"/>')
ICONS["midi"] = ('<circle cx="12" cy="12" r="9"/>'
                 '<path stroke-width="2.6" d="M6.5 12h.1m1.5-4h.1M12 6.4h.1m3.8 1.6h.1m1.4 4h.1"/>'
                 '<path d="M10 20v-3h4v3"/>')
ICONS["window-maximize"] = '<rect x="5" y="5" width="14" height="14" rx="1.7"/>'
ICONS["window-restore"] = ('<rect x="4" y="8" width="12" height="12" rx="1.7"/>'
                           '<path d="M8 6V5a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1h-1"/>')


@lru_cache(maxsize=320)
def icon_pixmap(name, color, size):
    fill = color if name in ("play", "square") else "none"
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
           'stroke="{}" fill="{}" stroke-width="1.8" stroke-linecap="round" '
           'stroke-linejoin="round">{}</svg>').format(color, fill, ICONS[name])
    renderer = QSvgRenderer(svg.encode("utf-8"))
    pixmap = QPixmap(size * 2, size * 2)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(2)
    return pixmap


def draw_icon(painter, name, color, x, y, size=18):
    icon = icon_pixmap(name, QColor(color).name(), size)
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    painter.drawPixmap(round(x - size / 2), round(y - size / 2), icon)


def label(text, role="secondary", parent=None):
    widget = QLabel(text, parent)
    widget.setTextFormat(Qt.PlainText)
    widget.setProperty("role", role)
    return widget


def rule(vertical=False, length=0):
    widget = QFrame()
    widget.setObjectName("Rule")
    if vertical:
        widget.setFixedWidth(1)
        if length:
            widget.setFixedHeight(length)
    else:
        widget.setFixedHeight(1)
    return widget


class Glyph(QFrame):
    def __init__(self, name, size=18, tone="sub", parent=None):
        super().__init__(parent)
        self.name, self.tone = name, tone
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def paintEvent(self, event):
        draw_icon(QPainter(self), self.name, getattr(theme(self), self.tone),
                  self.width() / 2, self.height() / 2, self.width())


class Action(QPushButton):
    """An icon-only QPushButton. Keep native checkable, focus and access semantics."""

    def __init__(self, name, description, callback=None, parent=None, *, size=34,
                 glyph=18, kind="plain", checkable=False, shortcut=""):
        super().__init__(parent)
        self.kind, self.glyph = kind, glyph
        self.shortcut_hint = shortcut
        self.setAutoDefault(False)
        self.setCheckable(checkable)
        self.setFixedSize(size, size)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.set_action(name, description)
        self._hover = 0.0
        self.hover_animation = transition(self, self._set_hover)
        if callback:
            self.clicked.connect(callback)

    def set_action(self, name, description=None):
        self.icon_name = name
        if description:
            self.setAccessibleName(description)
            self.setToolTip(description + ("    " + self.shortcut_hint if self.shortcut_hint else ""))
        self.update()

    def _set_hover(self, value):
        self._hover = value
        self.update()

    def enterEvent(self, event):
        animate(self, self.hover_animation, self._hover, 1., 105, self._set_hover)
        super().enterEvent(event)

    def leaveEvent(self, event):
        animate(self, self.hover_animation, self._hover, 0., 145, self._set_hover)
        super().leaveEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.click()
            event.accept()
        else:
            super().keyPressEvent(event)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        if event.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason, Qt.ShortcutFocusReason):
            QToolTip.showText(self.mapToGlobal(QPoint(0, self.height() + 3)), self.toolTip(), self)

    def focusOutEvent(self, event):
        QToolTip.hideText()
        super().focusOutEvent(event)

    def paintEvent(self, event):
        c = theme(self)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        active = self.isChecked()
        hover = self._hover if self.isEnabled() else 0
        radius = (self.height() - 3) / 2 if self.kind == "play" else min(10, self.height() / 3)
        rect = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        ink, bg = c.sub, c.veil(round(24 * hover))
        if self.kind in ("primary", "play"):
            bg = mix(c.tint, "#FFFFFF" if c.dark else "#004A41", hover * .20)
            ink = c.on_tint
        elif self.kind == "destructive":
            bg, ink = QColor(c.danger), "#281311" if c.dark else "#FFFFFF"
        elif self.kind == "danger":
            bg, ink = alpha(c.danger, hover * 38), c.danger
        elif self.kind == "window-close":
            bg, ink = alpha("#CF3447", 245 * hover), "#FFFFFF" if hover > .5 else c.sub
        elif self.kind == "segment" and active:
            ink = c.tint
        elif active:
            bg, ink = alpha(c.tint, 40 if c.dark else 31), c.tint
        elif self.kind == "tonal":
            bg, ink = alpha(c.tint, 23 + hover * 22), c.tint
        elif hover:
            ink = c.ink
        if not self.isEnabled():
            painter.setOpacity(.38)
        if self.isDown():
            rect.adjust(1, 1, -1, -1)
            bg = mix(bg, c.ink, .12)
        painter.setBrush(bg)
        painter.setPen(Qt.NoPen)
        painter.drawRoundedRect(rect, radius, radius)
        if self.hasFocus() and self.window().isActiveWindow():
            painter.setPen(QPen(QColor(c.gold), 1.65))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(rect.adjusted(-.5, -.5, .5, .5), radius, radius)
        draw_icon(painter, self.icon_name, ink, self.width()/2 + (1 if self.icon_name == "play" else 0),
                  self.height()/2 + int(self.isDown()), self.glyph - int(self.isDown()))


class CaptionButtons(QFrame):
    def __init__(self, window):
        super().__init__(window)
        self.host = window
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(1)
        self.minimize = Action("minus", "最小化", window.showMinimized, size=34, glyph=17)
        self.maximize = Action("window-maximize", "最大化", self.toggle_maximum, size=34, glyph=16)
        self.dismiss = Action("x", "关闭窗口", window.close, size=34, glyph=18,
                              kind="window-close", shortcut="Alt+F4")
        for button in (self.minimize, self.maximize, self.dismiss):
            button.setFixedWidth(38)
            row.addWidget(button)
        self.setFixedSize(self.sizeHint())

    def toggle_maximum(self):
        if self.host.isMaximized():
            self.host.showNormal()
        else:
            self.host.showMaximized()

    def sync_state(self):
        self.setVisible(not self.host.isFullScreen())
        maximized = self.host.isMaximized()
        self.maximize.set_action("window-restore" if maximized else "window-maximize",
                                 "还原窗口" if maximized else "最大化")


class Combo(QComboBox):
    """Native combo semantics with a shared, anchored glass choice list."""

    def __init__(self, title, parent=None, *, width=None, icon=None, small=False, quiet=False, kind=""):
        super().__init__(parent)
        self.setAccessibleName(title)
        self.setToolTip(title)
        self.icon_name, self.small, self.quiet = icon, small, quiet
        self.kind = kind
        self.menu = None
        self._open = False
        self._arrow = 0.
        self._turn = transition(self, self._rotate)
        self.setMaxVisibleItems(10 if kind == "chord" else 12)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(1)
        self.setMinimumWidth(50)
        self.setFixedHeight(30 if small else 35)
        if width:
            self.setFixedWidth(width)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.currentTextChanged.connect(self._update_tip)

    def _update_tip(self, value):
        self.setToolTip(self.accessibleName() + ("    " + value if value else ""))

    def _rotate(self, value):
        self._arrow = value
        self.update()

    def showPopup(self, keyboard=False):
        if self._open or not self.isEnabled() or self.count() == 0:
            return
        if self.menu is None:
            from option_menu import OptionMenu
            self.menu = OptionMenu(self)
        QToolTip.hideText()
        self._open = True
        animate(self, self._turn, self._arrow, 180., 125, self._rotate)
        self.menu.reveal(keyboard)

    def hidePopup(self):
        if self.menu is not None and self.menu.isVisible():
            self.menu.hide()
        else:
            self.popup_closed()

    def popup_closed(self):
        if self._open:
            self._open = False
            animate(self, self._turn, self._arrow, 0., 110, self._rotate)
            super().hidePopup()
            self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.setFocus(Qt.MouseFocusReason)
            self.showPopup()
            event.accept()
        else:
            super().mousePressEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter, Qt.Key_F4) or (
                event.key() == Qt.Key_Down and event.modifiers() & Qt.AltModifier):
            self.showPopup(True)
            event.accept()
        else:
            super().keyPressEvent(event)

    def wheelEvent(self, event):
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()

    def paintEvent(self, event):
        c = theme(self)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            p.setOpacity(.5)
        focus = self.hasFocus() or self._open
        p.setBrush(alpha(c.tint, 22) if self._open else c.veil(25 if self.underMouse() else (0 if self.quiet else 13)))
        p.setPen(QPen(QColor(c.tint) if focus else c.veil(0 if self.quiet else 25), 1.3 if focus else 1))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 8, 8)
        left, arrow = (8 if self.small else 11), (14 if self.small else 16)
        if self.icon_name:
            draw_icon(p, self.icon_name, c.sub, left + 8, self.height()/2, 17)
            left += 25
        ink = mode_ink(self.currentData(), c.dark) if self.kind == "mode" and self.currentData() else c.ink
        p.setPen(QColor(ink))
        p.setFont(font(12 if self.small else 14, QFont.Medium, "Microsoft YaHei UI"))
        rect = self.rect().adjusted(left, 0, -arrow - 10, 0)
        text = self.currentText()
        if "  ·  " in text and p.fontMetrics().horizontalAdvance(text) > rect.width():
            text = text.split("  ·  ")[0]
        p.drawText(rect, Qt.AlignVCenter | Qt.AlignLeft,
                   p.fontMetrics().elidedText(text, Qt.ElideRight, rect.width()))
        p.translate(self.width() - arrow/2 - 6, self.height()/2)
        p.rotate(self._arrow)
        draw_icon(p, "chevron-down", c.tint if self._open else c.sub, 0, 0, arrow)


class ElideLabel(QLabel):
    def __init__(self, text="", *, px=14, weight=QFont.Normal, tone="ink", minimum=11,
                 family="Segoe UI", parent=None):
        super().__init__(text, parent)
        self.setTextFormat(Qt.PlainText)
        self.px, self.weight, self.tone, self.minimum, self.family = px, weight, tone, minimum, family
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setFixedHeight(round(px * 1.36))
        self.setAlignment(Qt.AlignVCenter | Qt.AlignLeft)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setPen(QColor(getattr(theme(self), self.tone)))
        size = self.px
        p.setFont(font(size, self.weight, self.family))
        while p.fontMetrics().horizontalAdvance(self.text()) > self.width() and size > self.minimum:
            size -= 1
            p.setFont(font(size, self.weight, self.family))
        text = p.fontMetrics().elidedText(self.text(), Qt.ElideRight, self.width())
        p.drawText(self.rect(), int(self.alignment()), text)


class _PlaceholderPalette:
    """Qt's stylesheet palette otherwise applies half-opacity to the text colour."""
    def event(self, event):
        handled = super().event(event)
        if event.type() in (QEvent.Show, QEvent.StyleChange, QEvent.Polish):
            palette = self.palette()
            color = QColor(theme(self).sub)
            if palette.color(QPalette.PlaceholderText) != color:
                palette.setColor(QPalette.PlaceholderText, color)
                self.setPalette(palette)
        return handled


class SearchField(_PlaceholderPalette, QLineEdit):
    pass


class NoteEditor(_PlaceholderPalette, QTextEdit):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptRichText(False)
        self.setTabChangesFocus(True)


class GlassDialog(WindowFrame, QDialog):
    def __init__(self, title, parent=None, dark=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.init_frame(caption_height=37)
        if dark is None:
            dark = theme(parent).dark if parent else True
        apply_window_theme(self, dark)

    def paintEvent(self, event):
        p = QPainter(self)
        paint_material(self, p, QRectF(self.rect()))
        c = theme(self)
        p.fillRect(0, 0, self.width(), self._caption_height, alpha(c.base, 74))
        draw_icon(p, "brand", c.tint, 25, 19, 18)
        p.setFont(font(14, QFont.DemiBold, "Microsoft YaHei UI"))
        p.setPen(QColor(c.ink))
        p.drawText(QRectF(43, 0, self.width() - 58, self._caption_height),
                   Qt.AlignVCenter | Qt.AlignLeft, self.windowTitle())

    def actions(self, callback=None, confirm="确定", destructive=False):
        row = QHBoxLayout()
        row.addStretch()
        self.cancel_button = Action("x", "取消", self.reject, shortcut="Esc", size=38)
        self.confirm_button = Action("trash-2" if destructive else "check", confirm,
                                     callback or self.accept, size=38,
                                     kind="destructive" if destructive else "primary")
        self.confirm_button.setDefault(not destructive)
        row.addWidget(self.cancel_button)
        row.addWidget(self.confirm_button)
        return row


def ask_text(parent, title, value, multiline=False):
    dialog = GlassDialog(title, parent)
    dialog.resize(440, 240 if multiline else 140)
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(20, 20, 20, 16)
    layout.setSpacing(14)
    editor = NoteEditor() if multiline else QLineEdit()
    editor.setAccessibleName(title)
    if multiline:
        editor.setPlainText(value)
    else:
        editor.setText(value)
    editor.selectAll()
    layout.addWidget(editor)
    layout.addLayout(dialog.actions(confirm="保存"))
    ok = dialog.exec_()
    return (editor.toPlainText() if multiline else editor.text()), bool(ok)


def confirm_delete(parent, message):
    dialog = GlassDialog("确认删除", parent)
    dialog.setFixedWidth(410)
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(22, 22, 22, 16)
    text = label(message, "section")
    text.setWordWrap(True)
    layout.addWidget(text)
    layout.addSpacing(16)
    layout.addLayout(dialog.actions(confirm="删除预设", destructive=True))
    dialog.cancel_button.setFocus()
    return bool(dialog.exec_())
