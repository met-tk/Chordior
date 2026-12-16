"""Diatonic harmony strip, drag sources and in-context harmonic guidance."""
import html
import json

from PyQt5.QtCore import QEvent, QMimeData, QPoint, QRect, QRectF, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QDrag, QFont, QPainter, QPen
from PyQt5.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QScrollArea,
                             QSizePolicy, QVBoxLayout, QWidget)

from scale_ui import mode_ink, mode_intervals, mode_names
from controls import Action, Combo, Glyph, label, rule
from harmonic_advice import get_chord_advice_data
from notation import SHARPS, scale_spellings
from styles import GlassPane, alpha, animate, apply_window_theme, font, theme, transition
from theory_engine import MODES, NOTE_NAMES, get_mode_harmonics, note_name_to_pitch_class


class ChordAdvicePopup(GlassPane):
    closed = pyqtSignal()

    def __init__(self, advice_data, chord_name, roman, mode_name, target_block, is_dark=True, parent=None):
        super().__init__(parent, radius=14)
        self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.target_block = target_block
        self._filter_installed = False
        self.setWindowTitle("和声建议")
        apply_window_theme(self, is_dark)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 14, 14, 16)
        layout.setSpacing(8)
        head = QHBoxLayout()
        head.addWidget(label(roman + "   " + chord_name, "headline"))
        head.addStretch()
        head.addWidget(Action("x", "关闭和声建议", self.close, shortcut="Esc"))
        layout.addLayout(head)
        context = label(mode_names(mode_name)[0] + "   ·   " + advice_data.get("func", ""))
        context.setWordWrap(True)
        layout.addWidget(context)
        layout.addWidget(rule())
        self.scroll_area = QScrollArea()
        self.scroll_area.setFrameShape(QFrame.NoFrame)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.content_lbl = QLabel()
        self.content_lbl.setWordWrap(True)
        self.content_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.content_lbl.setAlignment(Qt.AlignTop)
        self.content_lbl.setContentsMargins(0, 0, 6, 0)
        c = theme(self)
        sections = []
        for heading, key in (("顺阶原型", "prototype"), ("常用选型", "common_form"),
                             ("声部连接", "theory"), ("进行示例", "progressions")):
            body = html.escape(advice_data.get(key, "")).replace("\n", "<br>")
            if body:
                sections.append(f'<p style="line-height:135%"><b style="color:{c.tint}">{heading}</b><br>{body}</p>')
        self.content_lbl.setText("".join(sections))
        self.scroll_area.setWidget(self.content_lbl)
        layout.addWidget(self.scroll_area, 1)

    def show_near_block(self, block):
        anchor = QRect(block.mapToGlobal(QPoint()), block.size())
        screen = QApplication.screenAt(anchor.center()) or QApplication.primaryScreen()
        bounds = screen.availableGeometry().adjusted(10, 10, -10, -10)
        w = min(430, bounds.width())
        h = min(510, bounds.height(), max(230, self.content_lbl.heightForWidth(w - 54) + 116))
        self.resize(w, h)
        x = max(bounds.left(), min(anchor.center().x() - w//2, bounds.right() - w))
        y = anchor.top() - h - 8 if anchor.top() - bounds.top() > h else anchor.bottom() + 8
        self.move(x, min(bounds.bottom() - h, max(bounds.top(), y)))
        self.show()
        QApplication.instance().installEventFilter(self)
        self._filter_installed = True

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick):
            point = event.globalPos()
            block = self.target_block
            if not self.geometry().contains(point) and not block.rect().contains(block.mapFromGlobal(point)):
                self.close()
        elif event.type() == QEvent.KeyPress and event.key() == Qt.Key_Escape:
            self.close()
            return True
        elif event.type() == QEvent.ApplicationDeactivate:
            self.close()
        return False

    def closeEvent(self, event):
        if self._filter_installed:
            QApplication.instance().removeEventFilter(self)
            self._filter_installed = False
        self.closed.emit()
        super().closeEvent(event)


class DraggableHarmonicBlock(QFrame):
    clicked = pyqtSignal(object)
    right_clicked = pyqtSignal(object)

    def __init__(self, roman, chord_name, notes, function_tag, degree_idx=0, mode_name="", parent=None,
                 names=SHARPS):
        super().__init__(parent)
        self.roman, self.chord_name, self.notes = roman, chord_name, notes
        self.function_tag, self.degree_idx, self.mode_name = function_tag, degree_idx, mode_name
        self.is_highlighted = False
        self.drag_start_pos = None
        self._amount = 0.
        self._anim = transition(self, self._frame)
        self._keyboard = False
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(56, 68)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        self.setAccessibleName(roman + "  " + chord_name)
        self.note_names = "  ".join(names[note_name_to_pitch_class(n)] for n in notes)
        self.setAccessibleDescription(self.note_names + "  " + function_tag)
        hint = "\n右键查看和声建议" if get_chord_advice_data(mode_name, degree_idx) else ""
        self.setToolTip(chord_name + "   " + self.note_names + ("\n" + function_tag if function_tag else "") + hint)

    def _frame(self, value):
        self._amount = value
        self.update()

    def apply_theme(self, is_dark):
        self.update()

    def set_highlighted(self, highlighted):
        if self.is_highlighted == highlighted:
            return
        self.is_highlighted = highlighted
        self._retarget()

    def _retarget(self):
        value = 1. if self.is_highlighted else (.44 if self.underMouse() else 0.)
        animate(self, self._anim, self._amount, value, 130, self._frame)

    def enterEvent(self, event):
        self._retarget()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._retarget()
        super().leaveEvent(event)

    def focusInEvent(self, event):
        self._keyboard = event.reason() != Qt.MouseFocusReason
        self.update()
        super().focusInEvent(event)

    def focusOutEvent(self, event):
        self.update()
        super().focusOutEvent(event)

    def paintEvent(self, event):
        c = theme(self)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        w, h = rect.width(), rect.height()
        p.setPen(Qt.NoPen)
        p.setBrush(c.veil(11))
        p.drawRoundedRect(rect, 9, 9)
        if self._amount:
            p.setBrush(alpha(c.tint, self._amount * 38))
            p.drawRoundedRect(rect, 9, 9)
        if self.hasFocus() and self._keyboard or self.is_highlighted:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(c.gold if self.hasFocus() and self._keyboard else c.tint), 1.3))
            p.drawRoundedRect(rect, 9, 9)
        tone = c.tint if self.is_highlighted else c.ink
        p.setPen(QColor(c.tint if self.is_highlighted else c.sub))
        p.setFont(font(12, QFont.DemiBold))
        top = max(1, int((h - 67) * .39))
        p.drawText(rect.adjusted(9, top, -8, 0), Qt.AlignTop | Qt.AlignLeft, self.roman)
        tag = self.function_tag.split(" (")[0].replace("和弦", "")
        if tag:
            p.setFont(font(10, family="Microsoft YaHei UI"))
            if p.fontMetrics().horizontalAdvance(tag) < w - 38:
                p.setPen(QColor(c.muted))
                p.drawText(rect.adjusted(0, top+1, -9, 0), Qt.AlignTop | Qt.AlignRight, tag)
        for text, center, maximum, color in ((self.chord_name, h*.51, 19, tone),
                                               (self.note_names, h*.80, 12, c.sub)):
            size = maximum
            p.setFont(font(size, QFont.DemiBold if maximum == 19 else QFont.Normal))
            while size > 10 and p.fontMetrics().horizontalAdvance(text) > w - 8:
                size -= 1
                p.setFont(font(size, QFont.DemiBold if maximum == 19 else QFont.Normal))
            p.setPen(QColor(color))
            p.drawText(QRectF(4, center-12, w-6, 25), Qt.AlignCenter,
                       p.fontMetrics().elidedText(text, Qt.ElideRight, int(w-8)))

    def mousePressEvent(self, event):
        if event.button() == Qt.RightButton:
            self.right_clicked.emit(self)
        elif event.button() == Qt.LeftButton:
            self._keyboard = False
            self.drag_start_pos = event.pos()
            self.clicked.emit(self)
        event.accept()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.clicked.emit(self)
        elif event.key() in (Qt.Key_Menu, Qt.Key_F1) or (event.key() == Qt.Key_F10 and event.modifiers() & Qt.ShiftModifier):
            self.right_clicked.emit(self)
        elif event.key() in (Qt.Key_Left, Qt.Key_Right):
            self.focusNextPrevChild(event.key() == Qt.Key_Right)
        else:
            return super().keyPressEvent(event)
        event.accept()

    def mouseMoveEvent(self, event):
        if not event.buttons() & Qt.LeftButton or self.drag_start_pos is None:
            return
        if (event.pos() - self.drag_start_pos).manhattanLength() < QApplication.startDragDistance():
            return
        data = dict(notes=self.note_names.split(), label=self.chord_name, roman=self.roman, beats=2)
        drag = QDrag(self)
        mime = QMimeData()
        mime.setData("application/x-chord-item", json.dumps(data).encode("utf-8"))
        drag.setMimeData(mime)
        drag.setPixmap(self.grab())
        drag.setHotSpot(event.pos())
        self.drag_start_pos = None
        try:
            drag.exec_(Qt.CopyAction)
        finally:
            drag.deleteLater()


class ScaleNotes(QWidget):
    """Compare pitches against the working scale without reordering the reference."""
    def __init__(self):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setFixedHeight(28)
        self.pitches = ()
        self.names = ()
        self.different = set()
        self.mode = ""
        self.reference = set()
        self.setAccessibleName("调式音列")

    def set_scale(self, root, mode):
        self.mode = mode
        pc = note_name_to_pitch_class(root)
        self.pitches = tuple((pc + d) % 12 for d in mode_intervals(mode)) if pc is not None else ()
        names = scale_spellings(root, mode)
        self.names = tuple(names[i] for i in self.pitches)
        self.compare(self.reference)

    def compare(self, reference):
        self.reference = set(reference)
        self.different = set(self.pitches) - self.reference if self.reference else set()
        text = "  ".join(self.names)
        if self.different:
            extra = [n for n, pc in zip(self.names, self.pitches) if pc in self.different]
            text += "\n主调式以外的音    " + "  ".join(extra)
        self.setToolTip(text)
        self.setAccessibleDescription(text)
        self.update()

    def paintEvent(self, event):
        if not self.names or self.width() < len(self.names)*21 + 10:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = theme(self)
        ink = mode_ink(self.mode, c.dark)
        step = min(30, (self.width() - 10) / len(self.names))
        for i, (name, pc) in enumerate(zip(self.names, self.pitches)):
            changed = pc in self.different
            p.setFont(font(13, QFont.DemiBold if changed or not i else QFont.Normal))
            p.setPen(QColor(ink if changed else c.ink if not i else c.sub))
            box = QRectF(6 + i*step, 0, step, self.height())
            p.drawText(box, Qt.AlignCenter, name)
            if changed:
                p.setPen(QPen(QColor(ink), 1.6, Qt.SolidLine, Qt.RoundCap))
                x = box.center().x()
                p.drawLine(int(x - 4), self.height() - 3, int(x + 4), self.height() - 3)


class HarmonicMatrixWidget(QWidget):
    chord_triggered = pyqtSignal(list, str, str, str)
    scale_changed = pyqtSignal(str, str)
    remove_requested = pyqtSignal()
    pitches_changed = pyqtSignal()

    def __init__(self, parent=None, comparison=False):
        super().__init__(parent)
        self.comparison = comparison
        self._arrival = 0.
        self._arrival_motion = transition(self, self._set_arrival)
        self.blocks = []
        self.active_advice_popup = None
        self._is_internal_updating = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(9)
        controls = QHBoxLayout()
        controls.setSpacing(7)
        controls.addWidget(Glyph("layers-2" if comparison else "rows-3", 17))
        self.caption = label("对照" if comparison else "顺阶和弦", "section")
        self.caption.setMinimumWidth(65)
        controls.addWidget(self.caption)
        self.scale_notes = ScaleNotes()
        controls.addWidget(self.scale_notes, 2)
        self.root_combo = Combo("调式主音", width=86, small=True, kind="pitch")
        self.root_combo.addItem("主音", "")
        for n in NOTE_NAMES:
            self.root_combo.addItem(n, n)
        self.mode_combo = Combo("调式", small=True, kind="mode")
        self.mode_combo.setMaximumWidth(248)
        self.mode_combo.setMinimumWidth(140)
        self.mode_combo.addItem("调式", "")
        for combo in (self.root_combo, self.mode_combo):
            combo.model().item(0).setEnabled(False)
        for mode in MODES:
            en, zh = mode_names(mode)
            self.mode_combo.addItem(en + "  ·  " + zh, mode)
        self.depth_combo = Combo("和弦深度", width=100, small=True)
        for text, key in [("三和弦", "Triad"), ("七和弦", "7th"), ("九和弦", "9th")]:
            self.depth_combo.addItem(text, key)
        for combo in (self.root_combo, self.mode_combo, self.depth_combo):
            combo.currentIndexChanged.connect(self._on_user_selection_changed)
            controls.addWidget(combo, 1 if combo is self.mode_combo else 0)
        self.reset_button = Action("x", "移除对照" if comparison else "取消当前调式",
                                   self._reset, size=30, glyph=16)
        controls.addWidget(self.reset_button)
        layout.addLayout(controls)
        self.blocks_layout = QHBoxLayout()
        self.blocks_layout.setSpacing(4)
        layout.addLayout(self.blocks_layout, 1)
        self.set_blank()

    def set_number(self, number):
        self.caption.setText(f"对照 {number}")
        self.setAccessibleName(f"顺阶和弦对照 {number}")
        self.reset_button.set_action("x", f"移除对照 {number}")

    def reveal_comparison(self):
        # The list may scroll as the row appears. Briefly identify the new scale
        # without shifting any of the chord targets under the pointer.
        animate(self, self._arrival_motion, 1., 0., 410, self._set_arrival)

    def _set_arrival(self, value):
        self._arrival = value
        self.update()

    def paintEvent(self, event):
        if self._arrival:
            ink = mode_ink(self.mode_combo.currentData(), theme(self).dark)
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing)
            p.setBrush(alpha(ink, 37 * self._arrival))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 2, -1, -1), 9, 9)

    def _reset(self):
        if self.comparison:
            self.remove_requested.emit()
        else:
            self.scale_changed.emit("", "")

    def apply_theme(self, is_dark):
        self.close_advice_popup()
        for block in self.blocks:
            block.update()

    def _on_user_selection_changed(self):
        if self._is_internal_updating:
            return
        root, mode = self.root_combo.currentData(), self.mode_combo.currentData()
        if self.sender() in (self.mode_combo, self.root_combo) and not self.sender().currentData():
            if not self.comparison:
                self._reset()
            return
        if not root and not mode:
            return
        root, mode = root or "C", mode or next(iter(MODES))
        self.set_mode(root, mode)
        self.scale_changed.emit(root, mode)

    def close_advice_popup(self):
        if self.active_advice_popup:
            popup, self.active_advice_popup = self.active_advice_popup, None
            popup.close()

    def _clear(self):
        self.close_advice_popup()
        while self.blocks_layout.count():
            item = self.blocks_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.hide()
                widget.deleteLater()
        self.blocks = []

    def set_blank(self):
        self._is_internal_updating = True
        self.root_combo.setCurrentIndex(0)
        self.mode_combo.setCurrentIndex(0)
        self._is_internal_updating = False
        self.reset_button.setEnabled(self.comparison)
        self._clear()
        self.scale_notes.set_scale("", "")
        self.pitches_changed.emit()
        placeholder = label("选择五度圈或匹配调式", "secondary")
        placeholder.setAlignment(Qt.AlignCenter)
        placeholder.setMinimumHeight(68)
        self.blocks_layout.addWidget(placeholder)

    def set_mode(self, root_name, mode_name, highlight_roman=None):
        pc = note_name_to_pitch_class(root_name.split("/")[0]) if root_name else None
        mode = self.mode_combo.findData(mode_name)
        if pc is None or mode <= 0:
            self.set_blank()
            return
        self._is_internal_updating = True
        self.root_combo.setCurrentIndex(pc+1)
        self.mode_combo.setCurrentIndex(mode)
        self._is_internal_updating = False
        self.reset_button.setEnabled(True)
        self.refresh_harmonics(highlight_roman)

    def refresh_harmonics(self, highlight_roman=None):
        root, mode = self.root_combo.currentData(), self.mode_combo.currentData()
        if not root or not mode:
            self.set_blank()
            return
        self._clear()
        names = scale_spellings(root, mode)
        self.scale_notes.set_scale(root, mode)
        self.pitches_changed.emit()
        for i, data in enumerate(get_mode_harmonics(root, mode, self.depth_combo.currentData())):
            note, _, suffix = data["name"].partition(" ")
            name = names[note_name_to_pitch_class(note)] + " " + suffix
            block = DraggableHarmonicBlock(data["roman"], name, data["notes"],
                                           data["function"], i, mode, self, names=names)
            block.set_highlighted(data["roman"] == highlight_roman)
            block.clicked.connect(self._on_block_clicked)
            block.right_clicked.connect(self._on_block_right_clicked)
            self.blocks.append(block)
            self.blocks_layout.addWidget(block, 1)

    def mark_notes(self, notes):
        pcs = {note_name_to_pitch_class(n) for n in notes}
        for block in self.blocks:
            block.set_highlighted(pcs == {note_name_to_pitch_class(n) for n in block.notes})

    def _on_block_clicked(self, block):
        self.close_advice_popup()
        for b in self.blocks:
            b.set_highlighted(b is block)
        root, _, chord_type = block.chord_name.partition(" ")
        self.chord_triggered.emit(block.notes, block.chord_name, root, chord_type or "Maj")

    def _on_block_right_clicked(self, block):
        if self.active_advice_popup:
            same = self.active_advice_popup.target_block is block
            self.close_advice_popup()
            if same:
                return
        data = get_chord_advice_data(block.mode_name, block.degree_idx)
        if not data:
            return
        popup = ChordAdvicePopup(data, block.chord_name, block.roman, block.mode_name,
                                 block, theme(self).dark, self)
        popup.closed.connect(self._on_popup_closed)
        self.active_advice_popup = popup
        popup.show_near_block(block)

    def _on_popup_closed(self):
        if self.active_advice_popup is self.sender():
            self.active_advice_popup = None
