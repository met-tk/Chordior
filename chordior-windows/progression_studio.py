"""Progression window with draggable voicings, beat ruler, audition and export."""
import json
import os
import re

from PyQt5.QtCore import (QEasingCurve, QEvent, QMimeData, QParallelAnimationGroup,
                          QPoint, QPointF, QPropertyAnimation, QRect, QRectF,
                          QSize, Qt, QTimer, pyqtSignal)
from PyQt5.QtGui import QColor, QDrag, QFont, QIntValidator, QPainter, QPen
from PyQt5.QtWidgets import (QApplication, QFileDialog, QFrame, QGraphicsOpacityEffect,
                             QHBoxLayout, QLineEdit, QRubberBand, QScrollArea, QSizePolicy, QSlider,
                             QVBoxLayout, QWidget)

from controls import Action, CaptionButtons, Combo, ElideLabel, Glyph, ask_text, draw_icon, label, rule
from midi_utils import build_progression_midi, export_progression_as_text
from preferences import settings_for
from presets_dialog import PresetsDialog, SavePresetDialog
from styles import (GlassBand, GlassPane, alpha, apply_window_theme, font, motion_enabled,
                    paint_material, theme, transition)
from window_frame import WindowFrame
from theory_engine import NOTE_NAMES, note_name_to_pitch_class


class ModernChordBlock(QFrame):
    clicked = pyqtSignal(list, str)
    delete_requested = pyqtSignal(object)
    data_changed = pyqtSignal()
    WIDTH, HEIGHT = 144, 111

    def __init__(self, notes, label="Chord", beats=2, scale_factor=1.0, parent=None):
        super().__init__(parent)
        self.notes = list(notes)
        self.beats = max(1, min(4, int(beats)))
        self.selected = self.active_playing = False
        self.drag_start_pos = None
        self._defer_single = False
        self._pulse = 0.
        self._play_anim = transition(self, self._set_pulse, QEasingCurve.Linear)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self.show_context_menu)
        self.beats_combo = Combo("和弦拍数", self, small=True, kind="beats")
        self.beats_combo.addItems([f"{v} 拍" for v in (1, 2, 3, 4)])
        self.beats_combo.setCurrentIndex(self.beats-1)
        self.beats_combo.currentIndexChanged.connect(self.on_beats_changed)
        self.del_btn = Action("x", "删除此和弦", lambda: self.delete_requested.emit(self), self,
                              size=26, glyph=15, kind="danger")
        self.label_edit = ElideLabel(label, px=20, weight=QFont.DemiBold, parent=self)
        self.note_label = ElideLabel(px=13, tone="sub", parent=self)
        for child in (self.label_edit, self.note_label):
            child.setAlignment(Qt.AlignCenter)
            child.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._sync_text()
        self.apply_zoom(scale_factor)

    def _sync_text(self):
        text = "  ".join(n.split("/")[0] for n in self.notes)
        self.note_label.setText(text)
        self.setAccessibleName(self.label_edit.text())
        self.setAccessibleDescription(f"{self.beats} 拍，{text}")
        self.setToolTip(f"{self.label_edit.text()}    ·    {self.beats} 拍\n{text}\n右键编辑")

    def on_beats_changed(self, index):
        self.beats = index + 1
        self._sync_text()
        self.data_changed.emit()

    def get_data(self):
        return dict(notes=list(self.notes), label=self.label_edit.text().strip(), beats=self.beats)

    def set_selected(self, selected):
        self.selected = bool(selected)
        self.update()

    def _set_pulse(self, value):
        self._pulse = value
        self.update()

    def set_active_playing(self, active, duration=0):
        self.active_playing = active
        self._play_anim.stop()
        self._pulse = 1. if active else 0.
        if active and duration and motion_enabled():
            self._play_anim.setDuration(duration)
            self._play_anim.setStartValue(0.)
            self._play_anim.setEndValue(1.)
            self._play_anim.start()
        self.update()

    @classmethod
    def dimensions(cls, scale):
        return max(104, round(cls.WIDTH * scale)), max(87, round(cls.HEIGHT * scale))

    def apply_zoom(self, scale):
        self.scale_factor = scale
        w, h = self.dimensions(scale)
        self.setFixedSize(w, h)
        self.beats_combo.setFixedSize(63, 26)
        self.beats_combo.move(6, 6)
        self.del_btn.move(w-31, 6)
        self.label_edit.px = max(14, int(19 * scale))
        self.note_label.px = max(11, int(13 * scale))
        for widget, factor in ((self.label_edit, .49), (self.note_label, .715)):
            height = round(widget.px * 1.4)
            widget.setFixedHeight(height)
            widget.setGeometry(5, round(h*factor - height/2 + 3), w-10, height)

    def paintEvent(self, event):
        c = theme(self)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(QPen(QColor(c.gold if self.active_playing else c.tint), 1.5)
                 if self.active_playing or self.selected else QPen(c.veil(34), 1))
        p.setBrush(alpha(c.gold, 21) if self.active_playing else
                   alpha(c.tint, 31) if self.selected else c.veil(26 if self.underMouse() else 13))
        p.drawRoundedRect(r, 11, 11)
        if self.hasFocus():
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(c.ink if self.active_playing else c.gold), 1.6))
            p.drawRoundedRect(r.adjusted(3, 3, -3, -3), 8, 8)
        p.setPen(Qt.NoPen)
        length = (self.width() - 24) / self.beats
        for i in range(self.beats):
            beat = QRectF(12+i*length, self.height()-11, length-3, 3)
            p.setBrush(c.veil(47))
            p.drawRoundedRect(beat, 1.5, 1.5)
            fraction = max(0., min(1., self._pulse*self.beats-i))
            if fraction:
                p.setBrush(QColor(c.gold))
                beat.setWidth(beat.width()*fraction)
                p.drawRoundedRect(beat, 1.5, 1.5)

    def _transpose(self, semitones):
        def shift(name):
            pc = note_name_to_pitch_class(name)
            return NOTE_NAMES[(pc + semitones) % 12] if pc is not None else name

        self.notes = [shift(n) for n in self.notes]
        # Preserve the suffix and rename both current and legacy inversion labels.
        name = self.label_edit.text()
        name = re.sub(r"^([A-G](?:#/[A-G]b|#|b)?)(?=\s|$)", lambda m: shift(m[1]), name)
        name = re.sub(r"\(([A-G](?:#/[A-G]b|#|b)?)\)$", lambda m: "(" + shift(m[1]) + ")", name)
        name = re.sub(r" / ([A-G](?:#/[A-G]b|#|b)?)$", lambda m: " / " + shift(m[1]), name)
        self.label_edit.setText(name)
        self._sync_text()
        self.data_changed.emit()

    def _rename(self):
        text, ok = ask_text(self, "重命名和弦", self.label_edit.text())
        if ok and text.strip():
            self.label_edit.setText(text.strip())
            self._sync_text()
            self.data_changed.emit()

    def _copy(self):
        if not self.selected:
            self.parent().handle_block_clicked(self)
        self.parent().copy_selection()

    def show_context_menu(self, pos):
        bar = GlassPane(self, radius=12)
        bar.setWindowFlags(Qt.Popup | Qt.FramelessWindowHint)
        bar.setAttribute(Qt.WA_TranslucentBackground)
        bar.setAttribute(Qt.WA_DeleteOnClose)
        bar.setAccessibleName("和弦编辑")
        apply_window_theme(bar, theme(self).dark)
        actions = QHBoxLayout(bar)
        actions.setContentsMargins(6, 6, 6, 6)
        actions.setSpacing(2)
        commands = [("copy", "复制", self._copy), ("pencil-line", "重命名", self._rename),
                    ("arrow-up", "升半音", lambda: self._transpose(1)),
                    ("arrow-down", "降半音", lambda: self._transpose(-1)),
                    ("trash-2", "删除和弦", lambda: self.delete_requested.emit(self))]
        for icon, name, action in commands:
            button = Action(icon, name, kind="danger" if icon == "trash-2" else "plain")
            button.clicked.connect(bar.close)
            button.clicked.connect(action)
            actions.addWidget(button)
        bar.adjustSize()
        position = self.mapToGlobal(pos)
        bounds = (QApplication.screenAt(position) or QApplication.primaryScreen()).availableGeometry()
        bar.move(max(bounds.left(), min(position.x(), bounds.right() - bar.width())),
                 max(bounds.top(), min(position.y(), bounds.bottom() - bar.height())))
        bar.show()
        actions.itemAt(0).widget().setFocus()
        self.context_bar = bar

    def keyPressEvent(self, event):
        key = event.key()
        if key in (Qt.Key_Return, Qt.Key_Enter):
            self.parent().handle_block_clicked(self)
            self.clicked.emit(self.notes, self.label_edit.text())
        elif key == Qt.Key_Menu or (key == Qt.Key_F10 and event.modifiers() & Qt.ShiftModifier):
            self.show_context_menu(self.rect().center())
        elif key == Qt.Key_F2:
            self._rename()
        elif key in (Qt.Key_Left, Qt.Key_Right):
            self.parent().move_focus(self, key == Qt.Key_Right, bool(event.modifiers() & Qt.AltModifier))
        else:
            return super().keyPressEvent(event)
        event.accept()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.drag_start_pos = event.pos()
            ctrl = bool(event.modifiers() & Qt.ControlModifier)
            self._defer_single = self.selected and not ctrl and len(self.parent().get_selected_blocks()) > 1
            if ctrl:
                self.set_selected(not self.selected)
            elif not self._defer_single:
                self.parent().handle_block_clicked(self)
            self.clicked.emit(self.notes, self.label_edit.text())
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if self._defer_single and self.drag_start_pos is not None:
            self.parent().handle_block_clicked(self)
        self.drag_start_pos = None
        self._defer_single = False
        super().mouseReleaseEvent(event)

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton and self.drag_start_pos is not None:
            if (event.pos() - self.drag_start_pos).manhattanLength() >= QApplication.startDragDistance():
                self.drag_start_pos = None
                self.parent().start_reorder_drag(self)


class FlowLayoutWidget(QWidget):
    order_changed = pyqtSignal()
    size_changed = pyqtSignal(int, int)
    preview = pyqtSignal(list, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.ClickFocus)
        self.setAccessibleName("和弦进行时间线")
        self.setAccessibleDescription("拖放排序，Ctrl 多选，Alt 加左右键调整顺序。")
        self.blocks = []
        self.zoom_level = 1.
        self.margin = 11
        self.target_index = -1
        self.dragging_blocks = []
        self.anim_group = QParallelAnimationGroup(self)
        self.selection_rect = QRubberBand(QRubberBand.Rectangle, self)
        self.rubberband_origin = QPoint()

    def paintEvent(self, event):
        c = theme(self)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if not self.blocks:
            x, y = self.width()/2, self.height()/2
            draw_icon(p, "list-plus", c.muted, x, y-20, 30)
            p.setPen(QColor(c.sub))
            p.setFont(font(14, family="Microsoft YaHei UI"))
            p.drawText(QRectF(0, y+5, self.width(), 24), Qt.AlignCenter, "拖入顺阶和弦或载入预设")
        if self.target_index >= 0:
            bw, bh, cols = self._grid()
            x = self.margin/2 + self.target_index % cols * bw
            y = self.margin + self.target_index // cols * bh
            p.setPen(QPen(QColor(c.tint), 3, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(x, y+6), QPointF(x, y+bh-self.margin-6))

    def resizeEvent(self, event):
        if event.oldSize().width() != self.width():
            self.update_layout()
        super().resizeEvent(event)

    def handle_block_clicked(self, clicked_block):
        for block in self.blocks:
            block.set_selected(block is clicked_block)

    def move_focus(self, source, forward, reorder=False):
        idx = self.blocks.index(source)
        target = max(0, min(len(self.blocks)-1, idx+(1 if forward else -1)))
        if reorder:
            self.blocks[idx], self.blocks[target] = self.blocks[target], self.blocks[idx]
            self.update_layout(animated=True)
            self.order_changed.emit()
        block = self.blocks[target]
        block.setFocus()
        self.handle_block_clicked(block)

    def mousePressEvent(self, event):
        self.setFocus()
        if event.button() == Qt.LeftButton and not self.childAt(event.pos()):
            self.handle_block_clicked(None)
            self.rubberband_origin = event.pos()
            self.selection_rect.setGeometry(QRect(self.rubberband_origin, QSize()))
            self.selection_rect.show()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.selection_rect.isVisible():
            rect = QRect(self.rubberband_origin, event.pos()).normalized()
            self.selection_rect.setGeometry(rect)
            for block in self.blocks:
                block.set_selected(rect.intersects(block.geometry()))
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self.selection_rect.hide()
        super().mouseReleaseEvent(event)

    def add_block(self, block, index=None):
        self.add_blocks_batch([block], index=index)

    def add_blocks_batch(self, blocks, index=None, animated=True):
        index = len(self.blocks) if index is None else max(0, min(index, len(self.blocks)))
        for offset, block in enumerate(blocks):
            block.setParent(self)
            block.clicked.connect(self.preview)
            block.delete_requested.connect(self.remove_block)
            block.data_changed.connect(self.order_changed)
            self.blocks.insert(index+offset, block)
            block.show()
        self.update_layout(animated=animated)
        self.order_changed.emit()

    def remove_block(self, block):
        self._remove_batch([block])

    def _remove_batch(self, items):
        if not items:
            return
        self.anim_group.stop()
        for block in items:
            self.blocks.remove(block)
            block.hide()
            block.deleteLater()
        self.update_layout(animated=True)
        self.order_changed.emit()

    def _grid(self):
        width, height = ModernChordBlock.dimensions(self.zoom_level)
        bw, bh = width + self.margin, height + self.margin
        cols = max(1, (self.width()-self.margin) // bw)
        return bw, bh, cols

    def update_layout(self, animated=False):
        bw, bh, cols = self._grid()
        self.anim_group.stop()
        self.anim_group.clear()
        ordered = [b for b in self.blocks if b not in self.dragging_blocks]
        if self.dragging_blocks and self.target_index >= 0:
            ordered[self.target_index:self.target_index] = self.dragging_blocks
        elif self.dragging_blocks:
            ordered = self.blocks
        for i, block in enumerate(ordered):
            target = QPoint(self.margin + i % cols * bw, self.margin + i // cols * bh)
            if animated and motion_enabled() and self.isVisible() and block.pos() != target:
                motion = QPropertyAnimation(block, b"pos")
                motion.setDuration(162)
                motion.setEndValue(target)
                motion.setEasingCurve(QEasingCurve.OutCubic)
                self.anim_group.addAnimation(motion)
            else:
                block.move(target)
        if self.anim_group.animationCount():
            self.anim_group.start()
        rows = (len(ordered) + cols - 1) // cols
        height = self.margin + max(1, rows) * bh
        self.setMinimumHeight(height)
        self.size_changed.emit(self.width(), height)
        self.update()

    def _calculate_target_index(self, pos):
        bw, bh, cols = self._grid()
        row = max(0, (pos.y() - self.margin) // bh)
        col = max(0, min(cols, (pos.x()-self.margin + bw//2) // bw))
        return min(len(self.blocks) - len(self.dragging_blocks), row * cols + col)

    def start_reorder_drag(self, source):
        if not source.selected:
            self.handle_block_clicked(source)
        self.dragging_blocks = self.get_selected_blocks()
        drag = QDrag(self)
        drag.setPixmap(source.grab())
        drag.setHotSpot(QPoint(20, 20))
        mime = QMimeData()
        mime.setData("application/x-reorder-blocks", b"reorder")
        drag.setMimeData(mime)
        for block in self.dragging_blocks:
            effect = QGraphicsOpacityEffect(block)
            effect.setOpacity(.35)
            block.setGraphicsEffect(effect)
        try:
            drag.exec_(Qt.MoveAction)
        finally:
            for block in self.dragging_blocks:
                block.setGraphicsEffect(None)
            self.dragging_blocks = []
            self.target_index = -1
            self.update_layout(animated=True)

    def dragEnterEvent(self, event):
        mime = event.mimeData()
        if (mime.hasFormat("application/x-chord-item") or mime.hasFormat("application/x-chord-data")
                or (event.source() is self and mime.hasFormat("application/x-reorder-blocks"))):
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        idx = self._calculate_target_index(event.pos())
        if idx != self.target_index:
            self.target_index = idx
            self.update_layout(animated=True)
        event.acceptProposedAction()

    def dragLeaveEvent(self, event):
        self.target_index = -1
        self.update_layout(animated=True)

    def _block_from_data(self, item):
        if not isinstance(item, dict) or not isinstance(item.get("notes"), list):
            raise ValueError("Invalid chord")
        notes = item["notes"]
        if not notes or len(notes) > 50 or any(not isinstance(n, str) or note_name_to_pitch_class(n) is None for n in notes):
            raise ValueError("Invalid notes")
        return ModernChordBlock(notes, str(item.get("label", "Chord")), int(item.get("beats", 2)), self.zoom_level)

    def dropEvent(self, event):
        mime, index = event.mimeData(), self._calculate_target_index(event.pos())
        self.target_index = -1
        if mime.hasFormat("application/x-reorder-blocks") and event.source() is self:
            rest = [b for b in self.blocks if b not in self.dragging_blocks]
            rest[index:index] = self.dragging_blocks
            self.blocks = rest
            self.order_changed.emit()
        else:
            key = next((key for key in ("application/x-chord-item", "application/x-chord-data")
                        if mime.hasFormat(key)), None)
            if not key:
                event.ignore()
                return
            try:
                data = json.loads(bytes(mime.data(key)).decode("utf-8"))
                self.add_block(self._block_from_data(data), index)
            except (ValueError, TypeError, OverflowError, UnicodeError):
                event.ignore()
                self.update()
                return
        event.acceptProposedAction()
        self.update()

    def set_zoom(self, level):
        self.zoom_level = max(.6, min(2.5, level))
        for block in self.blocks:
            block.apply_zoom(self.zoom_level)
        self.update_layout()

    def get_selected_blocks(self):
        return [b for b in self.blocks if b.selected]

    def copy_selection(self):
        selected = self.get_selected_blocks()
        if not selected:
            return
        data = [b.get_data() for b in selected]
        mime = QMimeData()
        mime.setData("application/x-copied-chords", json.dumps(data).encode("utf-8"))
        QApplication.clipboard().setMimeData(mime)

    def paste_selection(self):
        mime = QApplication.clipboard().mimeData()
        fmt = "application/x-copied-chords"
        if not mime or not mime.hasFormat(fmt):
            return
        try:
            data = json.loads(bytes(mime.data(fmt)).decode("utf-8"))
            if not isinstance(data, list) or not data:
                return
            blocks = [self._block_from_data(item) for item in data]
        except (ValueError, TypeError, UnicodeError, OverflowError):
            return
        self.add_blocks_batch(blocks)

    def delete_selection(self):
        self._remove_batch(self.get_selected_blocks())



class BpmSpinControl(QWidget):
    valueChanged = pyqtSignal(int)

    def __init__(self, value=120, min_val=20, max_val=300, parent=None):
        super().__init__(parent)
        self.min_val, self.max_val, self._val = min_val, max_val, int(value)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(2)
        self.dec_btn = Action("minus", "减速 1 BPM", self.step_down, size=29, glyph=15)
        self.inc_btn = Action("plus", "加速 1 BPM", self.step_up, size=29, glyph=15)
        self.edit = QLineEdit(str(self._val))
        self.edit.setAlignment(Qt.AlignCenter)
        self.edit.setAccessibleName("每分钟拍数")
        self.edit.setToolTip("每分钟拍数    20 – 300")
        self.edit.setFixedSize(55, 33)
        self.edit.setValidator(QIntValidator(0, 999, self.edit))
        self.edit.editingFinished.connect(self._on_editing_finished)
        self.edit.installEventFilter(self)
        self.unit_lbl = label("BPM", "muted")
        for btn in (self.dec_btn, self.inc_btn):
            btn.setAutoRepeat(True)
        for widget in (self.dec_btn, self.edit, self.inc_btn, self.unit_lbl):
            row.addWidget(widget)

    def step_down(self):
        self.setValue(self._val - 1)

    def step_up(self):
        self.setValue(self._val + 1)

    def value(self):
        return self._val

    def setValue(self, value):
        value = max(self.min_val, min(self.max_val, int(value)))
        changed = value != self._val
        self._val = value
        self.edit.setText(str(value))
        self.dec_btn.setEnabled(value > self.min_val)
        self.inc_btn.setEnabled(value < self.max_val)
        if changed:
            self.valueChanged.emit(value)

    def setRange(self, min_val, max_val):
        self.min_val, self.max_val = min_val, max_val
        self.setValue(self._val)

    def setSuffix(self, suffix):
        self.unit_lbl.setText(suffix.strip())

    def _on_editing_finished(self):
        self.setValue(self.edit.text() or self._val)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.FocusOut and not self.edit.text():
            self.setValue(self._val)
        if event.type() == QEvent.KeyPress:
            if event.key() in (Qt.Key_Up, Qt.Key_Down):
                self.setValue(self._val + (1 if event.key() == Qt.Key_Up else -1))
                self.edit.selectAll()
                return True
        return super().eventFilter(obj, event)

    def wheelEvent(self, event):
        self.setValue(self.value() + (1 if event.angleDelta().y() > 0 else -1))
        event.accept()


class ProgressionStudioWidget(WindowFrame, QWidget):
    preview_chord_requested = pyqtSignal(list, str)

    def __init__(self, synth_engine=None, parent=None):
        super().__init__(parent, Qt.Window)
        self.synth = synth_engine
        self.setWindowTitle("Chordior   /   和弦进行工坊")
        self.resize(998, 460)
        self.setMinimumSize(755, 315)
        self.settings = {"bpm": 120, "loop": True, "open_voicing": False}
        self.is_playing = False
        self.play_idx = -1
        self.undo_stack, self.redo_stack = [], []
        self.max_history = 60
        self.play_timer = QTimer(self)
        self.play_timer.setTimerType(Qt.PreciseTimer)
        self.play_timer.setSingleShot(True)
        self.play_timer.timeout.connect(self.play_step)
        self.feedback_timer = QTimer(self)
        self.feedback_timer.setSingleShot(True)
        store = settings_for("ChordStudioPro")
        self.is_pinned = store.value("prog_studio_pinned", False, type=bool)
        if self.is_pinned:
            self.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        self.init_ui()
        self.apply_theme(getattr(parent, "is_dark_theme", store.value("is_dark_theme", True, type=bool)))
        self.flow_widget.order_changed.connect(self.save_state)
        self.flow_widget.preview.connect(self.preview_chord_requested)
        self.save_state()
        self.flow_widget.setFocus(Qt.OtherFocusReason)

    @property
    def play_settings(self):
        return getattr(self.parent(), "play_settings", {})

    def init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 7)
        layout.setSpacing(8)
        self.toolbar = GlassBand()
        self.toolbar.setFixedHeight(41)
        caption = QHBoxLayout(self.toolbar)
        caption.setContentsMargins(17, 0, 7, 0)
        caption.addWidget(Glyph("list-music", 19, "tint"))
        caption.addWidget(label("和弦进行工坊", "section"))
        caption.addStretch()
        self.caption_buttons = CaptionButtons(self)
        caption.addWidget(self.caption_buttons)
        layout.addWidget(self.toolbar)
        self.init_frame(self.toolbar)
        top = QHBoxLayout()
        top.setContentsMargins(16, 0, 16, 0)
        top.setSpacing(5)
        self.play_btn = Action("play", "播放进行", self.toggle_play, kind="play", size=44, shortcut="Space")
        self.loop_check = Action("repeat-2", "循环播放", checkable=True)
        self.loop_check.setChecked(True)
        self.loop_check.toggled.connect(lambda checked: self.settings.update(loop=checked))
        self.bpm_spin = BpmSpinControl(parent=self)
        self.bpm_spin.valueChanged.connect(lambda value: self.settings.update(bpm=value))
        self.add_curr_btn = Action("list-plus", "添加主窗口当前和弦", kind="tonal", size=38)
        self.undo_btn = Action("undo-2", "撤销编排", self.undo, shortcut="Ctrl+Z")
        self.redo_btn = Action("redo-2", "重做编排", self.redo, shortcut="Ctrl+Y")
        self.presets_btn = Action("library", "浏览预设库", self.open_presets_dialog)
        self.save_preset_btn = Action("save", "存为预设", self.save_as_preset)
        self.export_midi_btn = Action("midi", "导出 MIDI", self.export_to_midi, kind="tonal")
        self.export_text_btn = Action("file-text", "复制文本谱", self.export_to_text)
        self.clear_btn = Action("trash-2", "清空进行", self.clear_all, kind="danger")
        self.pin_btn = Action("pin", "窗口置顶", self.toggle_pin, checkable=True)
        self.pin_btn.setChecked(self.is_pinned)
        self._pin_icon()
        for item in (self.play_btn, self.loop_check, self.bpm_spin, rule(True, 24),
                     self.add_curr_btn, self.undo_btn, self.redo_btn):
            top.addWidget(item)
        top.addStretch()
        for item in (self.presets_btn, self.save_preset_btn, rule(True, 24), self.export_text_btn,
                     self.export_midi_btn, rule(True, 24), self.pin_btn, self.clear_btn):
            top.addWidget(item)
        layout.addLayout(top)
        pane = GlassPane(radius=0)
        body = QVBoxLayout(pane)
        body.setContentsMargins(12, 4, 12, 4)
        self.scroll_area = QScrollArea()
        self.scroll_area.setFocusPolicy(Qt.NoFocus)
        self.scroll_area.setFrameShape(QFrame.NoFrame)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.viewport().installEventFilter(self)
        self.flow_widget = FlowLayoutWidget()
        self.scroll_area.setWidget(self.flow_widget)
        self.flow_widget.setAutoFillBackground(False)
        body.addWidget(self.scroll_area)
        layout.addWidget(pane, 1)
        bottom = QHBoxLayout()
        bottom.setContentsMargins(16, 0, 16, 0)
        bottom.setSpacing(9)
        bottom.addWidget(Glyph("audio-waveform", 17, "tint"))
        self.chord_count_label = label("", "secondary")
        bottom.addWidget(self.chord_count_label)
        self.tip_label = ElideLabel(tone="tint", px=13, family="Microsoft YaHei UI")
        self.tip_label.setAlignment(Qt.AlignCenter)
        self.feedback_timer.timeout.connect(self.tip_label.clear)
        bottom.addWidget(self.tip_label, 1)
        self.zoom = QSlider(Qt.Horizontal)
        self.zoom.setAccessibleName("时间线缩放")
        self.zoom.setRange(60, 250)
        self.zoom.setFixedSize(100, 28)
        self.zoom.setValue(100)
        self.zoom.valueChanged.connect(self._zoom)
        self.zoom_label = label("100%", "muted")
        self.zoom_label.setFixedWidth(40)
        bottom.addWidget(Action("scan-line", "还原缩放", lambda: self.zoom.setValue(100), size=27, glyph=16))
        bottom.addWidget(self.zoom)
        bottom.addWidget(self.zoom_label)
        layout.addLayout(bottom)

    def _zoom(self, value):
        self.flow_widget.set_zoom(value / 100.)
        self.zoom_label.setText(f"{value}%")

    def paintEvent(self, event):
        paint_material(self, QPainter(self), QRectF(self.rect()), False)

    def apply_theme(self, is_dark):
        apply_window_theme(self, is_dark)

    def showEvent(self, event):
        super().showEvent(event)
        dark = getattr(self.parent(), "is_dark_theme", self.is_dark)
        if dark != self.is_dark:
            self.apply_theme(dark)

    def hideEvent(self, event):
        self.stop_play()
        super().hideEvent(event)

    def add_chord(self, notes, label="Chord", beats=2):
        block = ModernChordBlock(notes, label, beats=beats, scale_factor=self.flow_widget.zoom_level)
        self.flow_widget.add_block(block)
        self.flow_widget.handle_block_clicked(block)
        self.scroll_area.ensureVisible(0, self.flow_widget.minimumHeight())

    def _refresh_actions(self):
        blocks = self.flow_widget.blocks
        beats = sum(b.beats for b in blocks)
        self.chord_count_label.setText(f"{len(blocks)} 个和弦    ·    {beats} 拍")
        self.undo_btn.setEnabled(len(self.undo_stack) > 1)
        self.redo_btn.setEnabled(bool(self.redo_stack))
        for button in (self.clear_btn, self.play_btn, self.export_midi_btn,
                       self.export_text_btn, self.save_preset_btn):
            button.setEnabled(bool(blocks))

    def save_state(self):
        data = self.get_progression_data()
        if not self.undo_stack or self.undo_stack[-1] != data:
            if self.is_playing:
                self.stop_play()
            self.undo_stack.append(data)
            self.undo_stack = self.undo_stack[-self.max_history:]
            self.redo_stack.clear()
        self._refresh_actions()

    def undo(self):
        if len(self.undo_stack) > 1:
            self.redo_stack.append(self.undo_stack.pop())
            self.restore_state(self.undo_stack[-1])

    def redo(self):
        if self.redo_stack:
            self.undo_stack.append(self.redo_stack.pop())
            self.restore_state(self.undo_stack[-1])

    def restore_state(self, state_data):
        flow = self.flow_widget
        # Validate the complete replacement before releasing the previous timeline.
        blocks = [flow._block_from_data(item) for item in state_data]
        self.stop_play()
        previous = flow.blockSignals(True)
        try:
            flow.anim_group.stop()
            for block in flow.blocks:
                block.hide()
                block.deleteLater()
            flow.blocks = []
            flow.add_blocks_batch(blocks, animated=False)
        finally:
            flow.blockSignals(previous)
        self._refresh_actions()

    def get_progression_data(self):
        return [block.get_data() for block in self.flow_widget.blocks]

    def set_progression_data(self, state_data):
        if state_data is not None:
            self.restore_state(state_data)
            self.undo_stack, self.redo_stack = [], []
            self.save_state()

    def keyPressEvent(self, event):
        ctrl = event.modifiers() & Qt.ControlModifier
        shift = event.modifiers() & Qt.ShiftModifier
        key = event.key()
        if ctrl and not shift and key == Qt.Key_Z:
            self.undo()
        elif ctrl and (key == Qt.Key_Y or (shift and key == Qt.Key_Z)):
            self.redo()
        elif ctrl and key in (Qt.Key_C, Qt.Key_X):
            self.flow_widget.copy_selection()
            if key == Qt.Key_X:
                self.flow_widget.delete_selection()
        elif ctrl and key == Qt.Key_A:
            for block in self.flow_widget.blocks:
                block.set_selected(True)
        elif ctrl and key == Qt.Key_V:
            self.flow_widget.paste_selection()
        elif key in (Qt.Key_Delete, Qt.Key_Backspace):
            self.flow_widget.delete_selection()
        elif key == Qt.Key_Space:
            self.toggle_play()
        elif key == Qt.Key_Escape:
            self.stop_play()
            self.flow_widget.handle_block_clicked(None)
        else:
            return super().keyPressEvent(event)
        event.accept()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Wheel and event.modifiers() & Qt.ControlModifier:
            self.wheelEvent(event)
            return True
        return super().eventFilter(obj, event)

    def wheelEvent(self, event):
        if event.modifiers() & Qt.ControlModifier:
            self.zoom.setValue(self.zoom.value() + (10 if event.angleDelta().y() > 0 else -10))
            event.accept()
        else:
            super().wheelEvent(event)

    def toggle_play(self):
        if self.is_playing:
            self.stop_play()
        elif self.flow_widget.blocks:
            self.is_playing = True
            self.play_btn.set_action("square", "停止播放")
            self.play_idx = -1
            self.play_step()

    def stop_play(self):
        if self.is_playing and self.synth:
            self.synth.stop()
        self.is_playing = False
        self.play_timer.stop()
        self.play_btn.set_action("play", "播放进行")
        for block in self.flow_widget.blocks:
            if block.active_playing:
                block.set_active_playing(False)
        self.play_idx = -1

    def play_step(self):
        blocks = self.flow_widget.blocks
        if not self.is_playing or not blocks:
            self.stop_play()
            return
        if 0 <= self.play_idx < len(blocks):
            blocks[self.play_idx].set_active_playing(False)
        self.play_idx += 1
        if self.play_idx >= len(blocks):
            if not self.settings["loop"]:
                self.stop_play()
                return
            self.play_idx = 0
        current = blocks[self.play_idx]
        duration = round(60000 * current.beats / self.bpm_spin.value())
        current.set_active_playing(True, duration)
        self.scroll_area.ensureWidgetVisible(current)
        self.play_timer.start(duration)
        self.preview_chord_requested.emit(current.notes, current.label_edit.text())

    def clear_all(self):
        if self.flow_widget.blocks:
            self.restore_state([])
            self.save_state()

    def open_presets_dialog(self):
        self.stop_play()
        dialog = PresetsDialog(synth_engine=self.synth, parent=self)
        dialog.load_preset_requested.connect(self.load_preset_data)
        dialog.exec_()
        dialog.deleteLater()

    def load_preset_data(self, preset):
        try:
            bpm = int(preset.get("bpm", self.bpm_spin.value()))
            self.restore_state(preset["chords"])
        except (KeyError, ValueError, TypeError, OverflowError):
            self._feedback("预设数据无效")
            return
        self.bpm_spin.setValue(bpm)
        self.save_state()

    def _feedback(self, message):
        self.tip_label.setText(message)
        self.tip_label.setToolTip(message)
        self.feedback_timer.start(3500)

    def export_to_midi(self):
        if not self.flow_widget.blocks:
            return
        path, _ = QFileDialog.getSaveFileName(self, "导出 MIDI", "progression.mid", "MIDI (*.mid)")
        if not path:
            return
        try:
            data = build_progression_midi(self.get_progression_data(), bpm=self.bpm_spin.value())
            with open(path, "wb") as output:
                output.write(data)
            self._feedback("已导出  " + os.path.basename(path))
        except (OSError, ValueError) as error:
            self._feedback(f"导出失败  {error}")

    def export_to_text(self):
        if self.flow_widget.blocks:
            score = export_progression_as_text(self.get_progression_data(), bpm=self.bpm_spin.value())
            QApplication.clipboard().setText(score)
            self._feedback("文本谱已复制")

    def _pin_icon(self):
        self.pin_btn.set_action("pin-off" if self.is_pinned else "pin", "取消置顶" if self.is_pinned else "窗口置顶")

    def toggle_pin(self):
        self.is_pinned = self.pin_btn.isChecked()
        settings_for("ChordStudioPro").setValue("prog_studio_pinned", self.is_pinned)
        self._pin_icon()
        self.setWindowFlag(Qt.WindowStaysOnTopHint, self.is_pinned)
        self.show()

    def save_as_preset(self):
        if self.flow_widget.blocks:
            dialog = SavePresetDialog(self.get_progression_data(), self.bpm_spin.value(), self)
            if dialog.exec_():
                self._feedback("已保存到预设库")
            dialog.deleteLater()
