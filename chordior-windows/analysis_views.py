"""Readouts for the live selection, its notation, and matching modes."""
from functools import lru_cache

from PyQt5.QtCore import QEvent, QPointF, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QPainter, QPen, QRawFont
from PyQt5.QtWidgets import (QAbstractItemView, QApplication, QButtonGroup, QHBoxLayout, QListWidget,
                             QListWidgetItem, QSizePolicy, QStyle, QStyledItemDelegate, QWidget)

from controls import Action
from notation import SHARPS, pitch_name, staff_step, tonic_name
from scale_ui import drag_scale, mode_ink, mode_names
from styles import alpha, animate, font, theme, transition
from theory_engine import MODES, MODE_COLORS, note_name_to_pitch_class


class Segments(QWidget):
    """A small icon selector with one tab stop per choice and native arrow navigation."""
    currentChanged = pyqtSignal(int)

    def __init__(self, choices, parent=None, size=34):
        super().__init__(parent)
        self.group = QButtonGroup(self)
        row = QHBoxLayout(self)
        row.setContentsMargins(3, 3, 3, 3)
        row.setSpacing(2)
        self.buttons = []
        for i, (icon, name) in enumerate(choices):
            button = Action(icon, name, size=size, glyph=17, kind="segment", checkable=True)
            self.group.addButton(button, i)
            self.buttons.append(button)
            row.addWidget(button)
        self.buttons[0].setChecked(True)
        self._offset = 0.
        self._slide = transition(self, self._move_indicator)
        self.group.buttonToggled[int, bool].connect(self._changed)
        self.setFixedSize(self.sizeHint())

    def _changed(self, index, checked):
        if checked:
            animate(self, self._slide, self._offset, float(index), 155, self._move_indicator)
            self.currentChanged.emit(index)

    def _move_indicator(self, value):
        self._offset = value
        self.update()

    def setCurrentIndex(self, index):
        if 0 <= index < len(self.buttons):
            self.buttons[index].setChecked(True)

    def currentIndex(self):
        return self.group.checkedId()

    def count(self):
        return len(self.buttons)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = theme(self)
        p.setPen(QPen(c.veil(22), 1))
        p.setBrush(alpha(c.base, 96))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 11, 11)
        size = self.buttons[0].width()
        offset = self._offset * (size + self.layout().spacing())
        p.setPen(QPen(alpha(c.tint, 37), 1))
        p.setBrush(alpha(c.tint, 41 if c.dark else 30))
        p.drawRoundedRect(QRectF(4.5+offset, 4.5, size-3, size-3), 8, 8)


class ModeDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index):
        owner = self.parent()
        return QSize(80, owner.row_height())

    def paint(self, painter, option, index):
        owner = self.parent()
        c = theme(owner)
        data = index.data(Qt.UserRole)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(option.rect).adjusted(1, 1, -3, -1)
        if not data:
            painter.setPen(QColor(c.sub))
            painter.setFont(font(13, family="Microsoft YaHei UI"))
            painter.drawText(rect, Qt.AlignCenter, index.data())
            painter.restore()
            return
        selected = (data["root"], data["mode"]) == owner.committed
        hover = bool(option.state & QStyle.State_MouseOver)
        focus = bool(option.state & QStyle.State_HasFocus)
        ink = mode_ink(data["mode"], c.dark)
        hue = MODE_COLORS[data["mode"]]
        painter.setBrush(alpha(hue, 33 if c.dark else 24) if selected else c.veil(16) if hover else Qt.NoBrush)
        painter.setPen(QPen(QColor(c.gold), 1.3) if focus else Qt.NoPen)
        painter.drawRoundedRect(rect, 7, 7)
        size = owner.font_size + 3
        name, local = mode_names(data["mode"])
        note = tonic_name(data["root"], data["mode"])
        degree = data["degree"]
        width = rect.width()
        root_w = max(37, round(size * 2.25))
        degree_w = round(size*2.1) if degree else 0
        left = rect.left() + 10
        if owner.sort_mode:
            root_x = rect.right() - root_w - degree_w - 4
            name_x = left
        else:
            root_x = left
            name_x = left + root_w
        if data.get("break") and not selected and not hover:
            painter.setPen(QPen(c.veil(30), 1))
            painter.drawLine(QPointF(left, rect.top()), QPointF(rect.right() - 8, rect.top()))
        painter.setPen(QColor(ink if selected else c.ink))
        painter.setFont(font(size + 1, QFont.DemiBold))
        painter.drawText(QRectF(root_x, rect.y(), root_w, rect.height()), Qt.AlignVCenter, note)
        painter.setPen(QColor(ink))
        painter.setFont(font(size, QFont.DemiBold if selected else QFont.Medium))
        available = int(width - 20 - root_w - degree_w)
        text = painter.fontMetrics().elidedText(name, Qt.ElideRight, available)
        painter.drawText(QRectF(name_x, rect.y(), available, rect.height()), Qt.AlignVCenter, text)
        name_w = painter.fontMetrics().horizontalAdvance(name)
        painter.setFont(font(max(11, size-2), family="Microsoft YaHei UI"))
        painter.setPen(QColor(c.sub if selected else c.muted))
        if name_w + painter.fontMetrics().horizontalAdvance(local) + 13 <= available:
            painter.drawText(QRectF(name_x+name_w+10, rect.y(), available-name_w-10, rect.height()),
                             Qt.AlignVCenter, local)
        if degree:
            painter.setFont(font(size-1, QFont.DemiBold))
            painter.setPen(QColor(ink if selected else c.sub))
            painter.drawText(rect.adjusted(0, 0, -10, 0), Qt.AlignRight | Qt.AlignVCenter, degree)
        painter.restore()


class ZoomableScalesListWidget(QListWidget):
    preview_changed = pyqtSignal(object)
    comparison_requested = pyqtSignal(str, str)
    dragging_scale = pyqtSignal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Modes")
        self.setAccessibleName("匹配调式与和弦根音级数")
        self.setAccessibleDescription("回车选调，Shift+Enter 或拖至顺阶和弦下方添加对照。")
        self._press = None
        self._dragged = False
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setUniformItemSizes(True)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        self.setMinimumHeight(70)
        self.sort_mode = 0
        self.committed = ("", "")
        self.setItemDelegate(ModeDelegate(self))
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.timeout.connect(self._show_preview)
        self._candidate = None
        self.itemEntered.connect(self._schedule_preview)
        self.viewportEntered.connect(self.clear_preview)
        self.apply_density("compact")

    def _schedule_preview(self, item):
        self._candidate = item.data(Qt.UserRole)
        self._preview_timer.start(75)

    def _show_preview(self):
        self.preview_changed.emit(self._candidate)

    def clear_preview(self):
        self._preview_timer.stop()
        if self._candidate is not None:
            self._candidate = None
            self.preview_changed.emit(None)

    def viewportEvent(self, event):
        if event.type() in (QEvent.Leave, QEvent.Hide) and hasattr(self, "_preview_timer"):
            self.clear_preview()
        return super().viewportEvent(event)

    def focusOutEvent(self, event):
        self.clear_preview()
        item = self.currentItem()
        data = item.data(Qt.UserRole) if item else None
        if data and (data["root"], data["mode"]) != self.committed:
            self.mark_current(*self.committed)
        super().focusOutEvent(event)

    def scrollContentsBy(self, dx, dy):
        if hasattr(self, "_preview_timer"):
            self.clear_preview()
        super().scrollContentsBy(dx, dy)

    def row_height(self):
        return self.font_size + {"ultra": 15, "compact": 23, "comfortable": 30}[self.density_mode]

    def apply_density(self, density):
        self.density_mode = density if density in ("ultra", "compact", "comfortable") else "compact"
        self.font_size = {"ultra": 10, "compact": 11, "comfortable": 12}[self.density_mode]
        self.apply_font()

    def apply_font(self):
        self.font_size = max(8, min(20, self.font_size))
        self.setFont(font(self.font_size + 3))
        self.doItemsLayout()
        self.viewport().update()

    def wheelEvent(self, event):
        if event.modifiers() & Qt.ControlModifier:
            self.font_size += 1 if event.angleDelta().y() > 0 else -1
            self.apply_font()
            event.accept()
        else:
            super().wheelEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and self.currentItem():
            self.clear_preview()
            data = self.currentItem().data(Qt.UserRole)
            if data and event.modifiers() & Qt.ShiftModifier:
                self.comparison_requested.emit(data["root"], data["mode"])
            else:
                self.itemClicked.emit(self.currentItem())
            event.accept()
        else:
            super().keyPressEvent(event)
            if event.key() in (Qt.Key_Up, Qt.Key_Down, Qt.Key_PageUp, Qt.Key_PageDown,
                               Qt.Key_Home, Qt.Key_End) and self.currentItem():
                self._schedule_preview(self.currentItem())

    def mousePressEvent(self, event):
        self._dragged = False
        item = self.itemAt(event.pos())
        data = item.data(Qt.UserRole) if item else None
        self._press = (event.pos(), data) if data and event.button() == Qt.LeftButton else None
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._press and event.buttons() & Qt.LeftButton:
            pos, data = self._press
            if (event.pos() - pos).manhattanLength() >= QApplication.startDragDistance():
                self._dragged = True
                self._press = None
                self.setState(QAbstractItemView.NoState)
                self.clear_preview()
                drag_scale(self, data["root"], data["mode"])
                self.clear_preview()
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._press = None
        if self._dragged and event.button() == Qt.LeftButton:
            self._dragged = False
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def show_matches(self, scales, selected, chord_root, sort_mode, chosen, query=""):
        """Match pitch classes, including enharmonic spellings and inversions."""
        wanted = {idx % 12 for idx in selected}
        reference = note_name_to_pitch_class(chord_root)
        if reference is None and selected:
            reference = selected[0] % 12
        self.clear_preview()
        query = query.strip().casefold().replace("♭", "b").replace("♯", "#")
        tokens = query.split()
        self.sort_mode = sort_mode
        result = []
        for root, mode, pitches in scales:
            if not wanted.issubset(pitches):
                continue
            if tokens:
                aliases = root.casefold().split("/")
                # A leading pitch token is a tonic filter, so "D" won't also find Dorian in C.
                first = tokens[0]
                if note_name_to_pitch_class(first) is not None:
                    if first not in aliases and first != root.casefold():
                        continue
                    terms = tokens[1:]
                else:
                    terms = tokens
                if any(word not in (root+" "+mode).casefold() for word in terms):
                    continue
            degree = ("I", "II", "III", "IV", "V", "VI", "VII")[pitches.index(reference)] if reference in pitches else ""
            result.append((root, mode, degree))
        if sort_mode:
            order = {name: i for i, name in enumerate(MODES)}
            result.sort(key=lambda row: order[row[1]])
        self.setUpdatesEnabled(False)
        try:
            self.clear()
            last = None
            for root, mode, degree in result:
                group = mode if sort_mode else root
                item = QListWidgetItem(root + " " + mode + " " + degree)
                item.setData(Qt.UserRole, {"root": root, "mode": mode, "degree": degree,
                                           "break": last is not None and last != group})
                item.setToolTip(root + "  " + mode + ("  ·  " + degree if degree else "") +
                                "\n拖到顺阶和弦下方添加对照    Shift+Enter")
                self.addItem(item)
                last = group
            if not result:
                item = QListWidgetItem("没有符合条件的调式" if query else "没有包含全部选音的调式")
                item.setFlags(Qt.NoItemFlags)
                self.addItem(item)
            self.mark_current(*chosen)
        finally:
            self.setUpdatesEnabled(True)
        return len(result)

    def mark_current(self, root, mode):
        self.committed = (root, mode)
        self.setCurrentRow(-1)
        if not root:
            return
        for i in range(self.count()):
            data = self.item(i).data(Qt.UserRole)
            if data and (data["root"], data["mode"]) == (root, mode):
                self.setCurrentRow(i)
                self.scrollToItem(self.item(i), QAbstractItemView.EnsureVisible)
                return


@lru_cache(maxsize=2)
def _clef(bass):
    # A font outline avoids scaling the UI typeface or rasterizing the clef.
    face = QRawFont.fromFont(font(60, family="Segoe UI Symbol"))
    if not face.isValid():
        return None
    glyphs = face.glyphIndexesForString(chr(0x1D122 if bass else 0x1D11E))
    if not glyphs or not glyphs[0]:
        return None
    path = face.pathForGlyph(glyphs[0])
    return path if path.boundingRect().height() > 0 else None


class LiveStaff(QWidget):
    """Voicing shown at sounding keyboard positions from C2 up to the last guitar fret."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.indices = []
        self.note_names = SHARPS
        self.scale_only = False
        self.setAccessibleName("当前音高谱")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumSize(124, 68)
        self.setMaximumWidth(340)
        self._phase = 1.
        self._anim = transition(self, self._set_phase)
        self.sounding = ()
        self.pressure = 0.

    def set_notes(self, indices, scale_only=False, names=SHARPS):
        if self.indices == indices and scale_only == self.scale_only and self.note_names == names:
            return
        self.note_names = names
        self.indices = list(indices)
        self.scale_only = scale_only
        text = "  ".join(pitch_name(i, names) for i in indices)
        self.setAccessibleDescription(text)
        self.setToolTip(text)
        self._phase = 0.
        animate(self, self._anim, 0., 1., 155, self._set_phase)
        self.update()

    def _set_phase(self, value):
        self._phase = value
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = theme(self)
        indices = self.indices
        h, w = self.height(), self.width()
        # Middle C is step 14 from C2. A staff spans eight diatonic steps.
        steps = [staff_step(i, self.note_names) for i in indices]
        bass = bool(steps) and (sum(steps) / len(steps) < 13)
        base = 8 if bass else 20  # Middle lines D3 and B4.
        top = max([base + 7] + steps)
        bottom = min([base - 7] + steps)
        half = min(5.8, (h - 14.) / (top - bottom))
        cy = h/2 + ((top + bottom)*.5 - base) * half
        p.setPen(QPen(alpha(c.sub, 115), .9))
        for i in range(-4, 5, 2):
            p.drawLine(QPointF(2, cy+i*half), QPointF(w-2, cy+i*half))
        clef = _clef(bass)
        if clef is not None:
            bounds = clef.boundingRect()
            scale = (7.2 if bass else 14.) * half / bounds.height()
            p.save()
            p.translate(5, cy - (4.1 if bass else 7.8) * half)
            p.scale(scale, scale)
            p.translate(-bounds.left(), -bounds.top())
            p.fillPath(clef, QColor(c.sub))
            p.restore()
        else:
            p.setPen(QColor(c.sub))
            p.setFont(font(half * 4, QFont.DemiBold))
            p.drawText(QRectF(2, cy - 3*half, 6*half, 6*half), Qt.AlignCenter, "F" if bass else "G")
        if not indices:
            return
        left = 12 + (7.1 if bass else 6.) * half
        gap = (w - left - 5) / max(1, len(indices))
        gap = max(1., gap)
        note_size = min(half, max(1.55, gap * .215))
        for i, (key, step) in enumerate(zip(indices, steps)):
            accidental = self.note_names[key % 12][1:]
            x = left + gap * (i + .5) + (note_size*.55 if accidental else 0.)
            y = cy - (step - base) * half
            p.setPen(QPen(alpha(c.sub, 165), .9))
            for ledger in range(6, abs(step - base) + 1, 2):
                ly = cy - (1 if step > base else -1) * ledger * half
                p.drawLine(QPointF(x-1.8*note_size, ly), QPointF(x+1.8*note_size, ly))
            sound = self.pressure if key in self.sounding else 0.
            ink = QColor(c.gold if sound > .12 else c.sub if self.scale_only else c.tint)
            if accidental and gap >= 11:
                p.setFont(font(max(8, note_size*3.2), family="Segoe UI Symbol"))
                p.setPen(ink)
                p.drawText(QRectF(x-note_size*3.3, y-note_size*2.1, 2.1*note_size, 4.2*note_size),
                           Qt.AlignCenter, "♭" if accidental == "b" else "♯")
            p.save()
            p.translate(x, y)
            p.rotate(-19)
            p.setBrush(ink if not self.scale_only else Qt.NoBrush)
            p.setPen(QPen(ink, 1.35))
            size = note_size * (.78 + .22 * self._phase + .23 * sound)
            p.drawEllipse(QPointF(0, 0), size*1.19, size*.79)
            p.restore()
