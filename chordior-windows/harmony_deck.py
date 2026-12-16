"""Pinned working scale and independently editable, scrollable reference scales."""
from PyQt5.QtCore import QEvent, QPoint, QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QPainter, QPen
from PyQt5.QtWidgets import QFrame, QPushButton, QScrollArea, QToolTip, QVBoxLayout, QWidget

from controls import draw_icon
from harmonic_matrix import HarmonicMatrixWidget
from notation import tonic_name
from scale_ui import MAJOR, mode_ink, mode_names, read_scale
from styles import alpha, font, theme
from theory_engine import MODES, NOTE_NAMES, note_name_to_pitch_class


class CompareTarget(QPushButton):
    """Small pointer target at rest, the entire harmony deck accepts a drop."""
    def __init__(self):
        super().__init__()
        self.candidate = None
        self.over = False
        self.setAccessibleName("添加顺阶和弦对照")
        self.setToolTip("拖入调式或五度圈扇区，或点击复制当前调式")
        self.setAccessibleDescription(self.toolTip())
        self.setFixedHeight(25)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setAutoDefault(False)

    def enterEvent(self, event):
        self.update()

    def leaveEvent(self, event):
        self.update()

    def focusInEvent(self, event):
        super().focusInEvent(event)
        if event.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason):
            QToolTip.showText(self.mapToGlobal(QPoint(self.width() // 2, -30)), self.toolTip(), self)

    def focusOutEvent(self, event):
        QToolTip.hideText()
        super().focusOutEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Enter, Qt.Key_Return):
            self.click()
            event.accept()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event):
        c = theme(self)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        box = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        x, y = box.center().x(), box.center().y()
        active = self.hasFocus() or self.underMouse() or self.candidate
        ink = c.tint if active else c.muted
        name = ""
        if self.candidate:
            root, mode = self.candidate
            ink = mode_ink(mode, c.dark)
            name = tonic_name(root, mode) + "   " + mode_names(mode)[0]
        if active:
            p.setBrush(alpha(ink, 48 if self.over else 22))
            p.setPen(QPen(QColor(c.gold), 1.3) if self.hasFocus() else Qt.NoPen)
            p.drawRoundedRect(box, 6, 6)
        p.setFont(font(13, QFont.DemiBold))
        half = (p.fontMetrics().horizontalAdvance(name) + 25) / 2 if name else 8
        p.setPen(QPen(alpha(ink, 125 if active else 57), 1, Qt.DashLine))
        p.drawLine(QPointF(9, y), QPointF(x - half - 12, y))
        p.drawLine(QPointF(x + half + 12, y), QPointF(self.width() - 9, y))
        draw_icon(p, "plus", ink, x - half + 8, y, 16)
        if name:
            p.setPen(QColor(ink))
            p.drawText(box, Qt.AlignCenter, "      " + name)


class HarmonyDeck(QWidget):
    comparison_chord = pyqtSignal(object, list)
    rows_changed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setAccessibleName("顺阶和弦与对照")
        self.rows = []
        self.main = HarmonicMatrixWidget()
        self.main.pitches_changed.connect(self._compare)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFocusPolicy(Qt.NoFocus)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.scroll.setAccessibleName("对照调式")
        self.scroll.viewport().installEventFilter(self)
        self.scroll.setWidget(QWidget())
        self.scroll.widget().setAutoFillBackground(False)
        self.stack = QVBoxLayout(self.scroll.widget())
        self.stack.setContentsMargins(0, 0, 0, 0)
        self.stack.setSpacing(0)
        self.scroll.hide()
        self.scroll.verticalScrollBar().valueChanged.connect(self.close_advice)
        self.target = CompareTarget()
        self.target.clicked.connect(self.duplicate)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.main)
        layout.addWidget(self.scroll)
        layout.addWidget(self.target)
        self._height = 900
        self._limit = 435
        self._notes = []
        self._source = None
        self.fit(900)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Resize and obj is self.scroll.viewport():
            gutter = max(0, self.scroll.width() - obj.width())
            self.main.setContentsMargins(0, 0, gutter, 0)
        return super().eventFilter(obj, event)

    def fit(self, window_height, limit=None):
        self._height = window_height
        if limit is not None:
            self._limit = limit
        n = len(self.rows)
        short = window_height < 680
        compact = window_height < 810
        row = (101 if short else 110 if compact else 117) if n else (
            105 if short else 113 if compact else 134)
        self.target.setFixedHeight(22 if compact else 25)
        budget = self._limit - self.target.height()
        visible = min(n, max(1, min((window_height - 550) // row, budget // 101 - 1)))
        row = max(101, min(row, budget // (visible + 1)))
        spacing = min(7, row - 98)
        self.main.setFixedHeight(row)
        self.main.layout().setSpacing(spacing)
        if n <= visible:
            self.main.setContentsMargins(0, 0, 0, 0)
        for matrix in self.rows:
            matrix.setFixedHeight(row)
            matrix.layout().setSpacing(spacing)
        self.scroll.widget().setMinimumHeight(n * row)
        self.scroll.setFixedHeight(row * visible)
        self.scroll.setVisible(n > 0)
        self.scroll.verticalScrollBar().setSingleStep(max(20, row // 3))
        self.setFixedHeight(row * (1 + visible) + self.target.height())

    def duplicate(self):
        self.add(self.main.root_combo.currentData() or "C", self.main.mode_combo.currentData() or MAJOR)

    def _compare(self):
        for row in self.rows:
            row.scale_notes.compare(self.main.scale_notes.pitches)

    def add(self, root, mode, depth=None, reveal=True):
        pc = note_name_to_pitch_class(root)
        if pc is None or not isinstance(mode, str) or mode not in MODES:
            return None
        if depth is None:
            depth = self.main.depth_combo.currentData()
        if depth not in ("Triad", "7th", "9th"):
            return None
        matrix = HarmonicMatrixWidget(comparison=True)
        matrix.depth_combo.setCurrentIndex(matrix.depth_combo.findData(depth))
        matrix.set_mode(NOTE_NAMES[pc], mode)
        matrix.set_number(len(self.rows) + 1)
        matrix.scale_notes.compare(self.main.scale_notes.pitches)
        matrix.mark_notes(self._notes)
        matrix.remove_requested.connect(self._remove_sender)
        matrix.chord_triggered.connect(self._play_sender)
        matrix.scale_changed.connect(self._remark_sender)
        self.rows.append(matrix)
        self.stack.addWidget(matrix)
        if reveal:
            self.fit(self._height)
            self.rows_changed.emit()
            QTimer.singleShot(0, self._show_last)
        return matrix

    def _show_last(self):
        if self.rows:
            self.scroll.ensureWidgetVisible(self.rows[-1], 0, 0)
            self.rows[-1].reveal_comparison()

    def _play_sender(self, notes, *_):
        self.comparison_chord.emit(self.sender(), notes)

    def _remark_sender(self, *_):
        self.sender().mark_notes(self._notes)

    def _remove_sender(self):
        self.remove(self.sender())

    def remove(self, matrix):
        if matrix not in self.rows:
            return
        matrix.close_advice_popup()
        focus = matrix.reset_button.hasFocus()
        self.rows.remove(matrix)
        self.stack.removeWidget(matrix)
        matrix.hide()
        matrix.deleteLater()
        for i, row in enumerate(self.rows, 1):
            row.set_number(i)
        self.fit(self._height)
        self.rows_changed.emit()
        if focus:
            self.target.setFocus(Qt.OtherFocusReason)

    def mark_notes(self, notes):
        self._notes = notes
        for row in [self.main] + self.rows:
            row.mark_notes(notes)

    def close_advice(self, *_):
        closed = False
        for row in [self.main] + self.rows:
            if row.active_advice_popup:
                row.close_advice_popup()
                closed = True
        return closed

    def snapshot(self):
        return [dict(root=row.root_combo.currentData(), mode=row.mode_combo.currentData(),
                     depth=row.depth_combo.currentData()) for row in self.rows]

    def restore(self, records):
        if isinstance(records, list):
            for record in records:
                if isinstance(record, dict):
                    self.add(record.get("root"), record.get("mode"),
                             record.get("depth", "Triad"), reveal=False)
            self.fit(self._height)

    def show_source(self, source):
        self._source = source
        self.target.candidate = source
        self.target.over = False
        self.target.update()

    def dragEnterEvent(self, event):
        pair = read_scale(event.mimeData())
        if pair:
            self.target.candidate = pair
            self.target.over = True
            self.target.update()
            event.setDropAction(Qt.CopyAction)
            event.accept()
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        self.show_source(self._source)
        event.accept()

    def dragMoveEvent(self, event):
        # A move receives its own acceptance flag. Windows won't issue a drop
        # if the last move over a child widget returned an ignored action.
        if self.target.over and read_scale(event.mimeData()):
            event.setDropAction(Qt.CopyAction)
            event.accept()
        else:
            event.ignore()

    def dropEvent(self, event):
        pair = read_scale(event.mimeData())
        self.show_source(None)
        if pair:
            self.add(*pair)
            event.setDropAction(Qt.CopyAction)
            event.accept()
        else:
            event.ignore()
