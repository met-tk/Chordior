"""A keyboard-operable HSV colour field, paired previews and exact RGB input."""
import re

from PyQt5.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QIntValidator, QLinearGradient, QPainter, QPainterPath, QPen
from PyQt5.QtWidgets import (QGridLayout, QHBoxLayout, QLineEdit, QSlider,
                             QVBoxLayout, QWidget)

from controls import Action, GlassDialog, Glyph, label
from styles import theme


ELEGANT_SWATCHES = [
    "#ffffff", "#cbd5e1", "#38bdf8", "#0ea5e9", "#0284c7", "#0369a1", "#6ee7b7", "#10b981",
    "#a3e635", "#84cc16", "#fef08a", "#facc15", "#f59e0b", "#f97316", "#fb7185", "#f43f5e",
    "#ef4444", "#dc2626", "#ec4899", "#d946ef", "#8b5cf6", "#6366f1", "#475569", "#1e293b"
]


class Swatch(Action):
    def __init__(self, value, description, size=34):
        super().__init__("palette", description, size=size)
        self.set_color(value)

    def set_color(self, value):
        self.color = QColor(value)
        self.setToolTip(self.accessibleName() + "   " + self.color.name().upper())
        self.update()

    def paintEvent(self, event):
        c = theme(self)
        rect = QRectF(self.rect()).adjusted(4, 4, -4, -4)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(c.veil(62), 1))
        p.setBrush(self.color)
        p.drawRoundedRect(rect, 6, 6)
        if self.hasFocus() or self.underMouse():
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(c.tint if self.hasFocus() else c.sub), 1.6))
            p.drawRoundedRect(rect.adjusted(-2.4, -2.4, 2.4, 2.4), 8, 8)


class ColorField(QWidget):
    changed = pyqtSignal(int, int)

    def __init__(self):
        super().__init__()
        self.setAccessibleName("饱和度与明度")
        self.setAccessibleDescription("左右调饱和度，上下调明度。按住 Shift 可加快。")
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.CrossCursor)
        self.setMinimumHeight(124)
        self.hue, self.sat, self.val = 0, 0, 255

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(3, 3, -3, -3)
        path = QPainterPath()
        path.addRoundedRect(rect, 9, 9)
        hue = QLinearGradient(rect.topLeft(), rect.topRight())
        hue.setColorAt(0, QColor("#FFFFFF"))
        hue.setColorAt(1, QColor.fromHsv(self.hue, 255, 255))
        value = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        value.setColorAt(0, QColor(0, 0, 0, 0))
        value.setColorAt(1, QColor("#000000"))
        p.fillPath(path, hue)
        p.fillPath(path, value)
        if self.hasFocus():
            p.setPen(QPen(QColor(theme(self).tint), 1.6))
            p.drawRoundedRect(rect.adjusted(-2, -2, 2, 2), 10, 10)
        point = QPointF(rect.left() + self.sat / 255 * rect.width(),
                        rect.top() + (1. - self.val / 255) * rect.height())
        p.setBrush(Qt.NoBrush)
        for width, color in ((4, "#243136"), (2, "#FFFFFF")):
            p.setPen(QPen(QColor(color), width))
            p.drawEllipse(point, 6., 6.)

    def _select(self, pos):
        sat = round(255 * (pos.x() - 3) / max(1, self.width()-6))
        val = round(255 * (1 - (pos.y()-3) / max(1, self.height()-6)))
        self.changed.emit(max(0, min(255, sat)), max(0, min(255, val)))

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._select(event.pos())

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton:
            self._select(event.pos())

    def keyPressEvent(self, event):
        amount = 8 if event.modifiers() & Qt.ShiftModifier else 1
        steps = {Qt.Key_Left: (-amount, 0), Qt.Key_Right: (amount, 0),
                 Qt.Key_Up: (0, amount), Qt.Key_Down: (0, -amount)}
        if event.key() in steps:
            dx, dy = steps[event.key()]
            self.changed.emit(max(0, min(255, self.sat+dx)), max(0, min(255, self.val+dy)))
            event.accept()
        else:
            super().keyPressEvent(event)


class StudioColorPickerDialog(GlassDialog):
    color_selected = pyqtSignal(QColor)

    def __init__(self, initial_color=QColor("#ffffff"), parent=None, title="选择高亮颜色", is_dark=False):
        super().__init__(title, parent, is_dark)
        self.resize(432, 550)
        self.current_color = QColor(initial_color)
        self.initial_color = QColor(initial_color)
        self._updating = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 17, 22, 15)
        layout.setSpacing(10)
        header = QHBoxLayout()
        header.addWidget(label("原色", "secondary"))
        self.orig_block = Swatch(self.initial_color, "恢复原色", 38)
        self.orig_block.clicked.connect(lambda: self._apply_preset_color(self.initial_color))
        header.addWidget(self.orig_block)
        header.addWidget(Glyph("arrow-right"))
        self.new_block = Swatch(self.current_color, "当前颜色", 38)
        self.new_block.clicked.connect(lambda: self.hex_edit.setFocus())
        header.addWidget(self.new_block)
        header.addStretch()
        header.addWidget(label("HEX"))
        self.hex_edit = QLineEdit()
        self.hex_edit.setMaxLength(7)
        self.hex_edit.setAccessibleName("十六进制颜色")
        self.hex_edit.setAccessibleDescription("六位十六进制颜色，格式为 #RRGGBB")
        self.hex_edit.setToolTip("#RRGGBB")
        self.hex_edit.setFixedWidth(106)
        self.hex_edit.textEdited.connect(self._on_hex_text_edited)
        self.hex_edit.editingFinished.connect(self._finish_editing)
        header.addWidget(self.hex_edit)
        layout.addLayout(header)
        self.field = ColorField()
        self.field.changed.connect(self._field_changed)
        layout.addWidget(self.field, 1)
        self.hue_slider = self._slider(layout, "色相", 359)
        self.hue_slider.setStyleSheet("""
            QSlider::groove:horizontal {height: 7px; border-radius: 3px;
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #FF0000,
                stop:0.167 #FFFF00, stop:0.333 #00FF00, stop:0.5 #00FFFF,
                stop:0.667 #0000FF, stop:0.833 #FF00FF, stop:1 #FF0000);}
            QSlider::sub-page:horizontal {background: transparent;}
        """)
        self.val_slider = self._slider(layout, "明度", 255)
        self.hue_slider.valueChanged.connect(self._on_hue_slider_changed)
        self.val_slider.valueChanged.connect(self._on_val_slider_changed)
        inputs = QHBoxLayout()
        self.r_edit, self.g_edit, self.b_edit = QLineEdit(), QLineEdit(), QLineEdit()
        for key, name, edit in zip("RGB", ("红", "绿", "蓝"), (self.r_edit, self.g_edit, self.b_edit)):
            edit.setAccessibleName(name + "色通道")
            edit.setAccessibleDescription("请输入 0 至 255 的整数")
            edit.setToolTip("0 – 255")
            edit.setValidator(QIntValidator(0, 255, edit))
            edit.textEdited.connect(self._on_rgb_edited)
            edit.editingFinished.connect(self._finish_editing)
            inputs.addWidget(label(key))
            inputs.addWidget(edit)
        layout.addLayout(inputs)
        grid = QGridLayout()
        grid.setSpacing(3)
        for i, hex_code in enumerate(ELEGANT_SWATCHES):
            swatch = Swatch(hex_code, "选择 " + hex_code, 33)
            swatch.clicked.connect(lambda checked=False, value=hex_code: self._apply_preset_color(value))
            grid.addWidget(swatch, i//8, i%8, Qt.AlignCenter)
        layout.addLayout(grid)
        footer = QHBoxLayout()
        self.validation = label("", "warning")
        footer.addWidget(self.validation)
        footer.addLayout(self.actions(confirm="应用颜色"))
        layout.addLayout(footer)
        self._sync_all_from_color()

    @staticmethod
    def _slider(layout, name, limit):
        line = QHBoxLayout()
        line.addWidget(label(name))
        slider = QSlider(Qt.Horizontal)
        slider.setAccessibleName(name)
        slider.setRange(0, limit)
        slider.setMinimumHeight(24)
        line.addWidget(slider)
        layout.addLayout(line)
        return slider

    def _sync_all_from_color(self, keep=None):
        self._updating = True
        for edit, value in zip((self.r_edit, self.g_edit, self.b_edit), self.current_color.getRgb()):
            if keep != edit:
                edit.setText(str(value))
        h, s, v, _ = self.current_color.getHsv()
        if h >= 0:
            self.hue_slider.setValue(h)
        self.val_slider.setValue(v)
        self.field.hue, self.field.sat, self.field.val = self.hue_slider.value(), s, v
        self.field.update()
        if keep != self.hex_edit:
            self.hex_edit.setText(self.current_color.name().upper())
        self.new_block.set_color(self.current_color)
        self._set_invalid(())
        self._updating = False

    def _set_invalid(self, fields):
        for edit in (self.hex_edit, self.r_edit, self.g_edit, self.b_edit):
            invalid = edit in fields
            if bool(edit.property("invalid")) != invalid:
                edit.setProperty("invalid", invalid)
                edit.style().unpolish(edit)
                edit.style().polish(edit)
                edit.update()
        hint = "格式应为 #RRGGBB" if self.hex_edit in fields else "RGB 范围为 0 – 255"
        self.validation.setText(hint if fields else "")
        self.confirm_button.setEnabled(not fields)

    def _finish_editing(self):
        if self.confirm_button.isEnabled():
            self._sync_all_from_color()

    def _apply_preset_color(self, value):
        self.current_color = QColor(value)
        self._sync_all_from_color()

    def _field_changed(self, saturation, value):
        self._apply_preset_color(QColor.fromHsv(self.hue_slider.value(), saturation, value))

    def _on_hue_slider_changed(self):
        if not self._updating:
            self._field_changed(self.current_color.saturation() or 200, self.current_color.value() or 220)

    def _on_val_slider_changed(self):
        if not self._updating:
            self._field_changed(self.current_color.saturation(), self.val_slider.value())

    def _on_rgb_edited(self):
        edits = (self.r_edit, self.g_edit, self.b_edit)
        if all(edit.hasAcceptableInput() for edit in edits):
            self.current_color = QColor(*(int(edit.text()) for edit in edits))
            self._sync_all_from_color(self.sender())
        else:
            self._set_invalid([edit for edit in edits if not edit.hasAcceptableInput()])

    def _on_hex_text_edited(self, text):
        if re.fullmatch(r"#?[0-9a-fA-F]{6}", text):
            self.current_color = QColor("#" + text.lstrip("#"))
            self._sync_all_from_color(self.hex_edit)
        else:
            self._set_invalid([self.hex_edit])

    def get_color(self):
        return QColor(self.current_color)

    def accept(self):
        if not self.confirm_button.isEnabled():
            return
        self.color_selected.emit(self.get_color())
        super().accept()

    @staticmethod
    def getColor(initial_color=QColor("#ffffff"), parent=None, title="选择高亮颜色", is_dark=False):
        dialog = StudioColorPickerDialog(initial_color, parent, title, is_dark)
        result = dialog.get_color() if dialog.exec_() else QColor()
        dialog.deleteLater()
        return result
