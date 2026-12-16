"""Four-octave piano, with absolute-pitch selection shared with the fretboard."""
from PyQt5.QtCore import QPointF, QRectF, QSize, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen
from PyQt5.QtWidgets import QSizePolicy, QWidget

from audio_synth import notes_to_piano_indices
from notation import SHARPS, octave
from styles import alpha, animate, contrast, font, mix, theme, transition
from theory_engine import NOTE_NAMES


DEFAULT_COLOR_SCHEME = {
    "white_chord_color": "#80E2C2", "black_chord_color": "#94EACF",
    "scale_color": "#259580", "both_accent_color": "#116C62",
}


class ZoomablePianoView(QWidget):
    notes_changed = pyqtSignal()
    key_pressed = pyqtSignal(int)
    pitch_hovered = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumSize(500, 98)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName("钢琴，C2 至 B5")
        self.setAccessibleDescription("左右移动半音，上下移动八度，回车选音。")
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.color_scheme = dict(DEFAULT_COLOR_SCHEME)
        self.num_white_keys = 28
        self.white_note_offsets = (0, 2, 4, 5, 7, 9, 11)
        self.black_note_offsets = (1, 3, 6, 8, 10)
        self.black_positions = (0, 1, 3, 4, 5)
        self.scale_pitch_classes = set()
        self.note_names = SHARPS
        self.hover_key = self.linked_pitch = -1
        self.cursor_key = 24
        self.keyboard_navigation = False
        self._rects = None
        self._build_key_geometry()
        self.active_keys = [False] * 48
        # E4 + 20/21 frets are C6 and C#6. Do not collapse them onto B5.
        self.extra_indices = set()
        self.input_indices = ()
        self._input_keys = set()
        self._attacks = set()
        self._strength = 0.
        self.sounding, self.pressure = (), 0.
        self._animation = transition(self, self._on_frame)

    def sizeHint(self):
        return QSize(880, 186)

    def set_color_scheme(self, scheme):
        if scheme:
            self.color_scheme.update(scheme)
            self.update()

    def _build_key_geometry(self):
        self.key_info = [
            dict(index=i, name=NOTE_NAMES[i % 12].split("/")[0], full_name=NOTE_NAMES[i % 12],
                 pitch_class=i % 12, octave=i // 12 + 2, is_black=i % 12 in self.black_note_offsets)
            for i in range(48)
        ]

    def set_scale_pitch_classes(self, pitch_classes, names=SHARPS):
        self.note_names = names
        self.scale_pitch_classes = set(pitch_classes or ())
        self.update()

    def set_active_notes(self, notes, scale_root=None, strategy="Voice-Leading Compact",
                         previous_indices=None, step_count=0, contraction_interval=4):
        indices = notes_to_piano_indices(notes, scale_root=scale_root, strategy=strategy,
                                         previous_indices=previous_indices, step_count=step_count,
                                         contraction_interval=contraction_interval)
        self.set_active_indices(indices)

    def selected_indices(self):
        return [i for i, on in enumerate(self.active_keys) if on] + sorted(self.extra_indices)

    def get_active_indices(self):
        return list(self.input_indices) if self.input_indices else self.selected_indices()

    def set_input_indices(self, indices):
        """Keep concert pitches for analysis and temporarily light the visible octave."""
        self.input_indices = tuple(sorted(indices))
        self._input_keys = {i if 0 <= i < 48 else i % 12 + (36 if i > 47 else 0)
                            for i in self.input_indices}
        self.update()

    def set_active_indices(self, indices):
        self.set_input_indices(())
        selected = set(indices or ())
        self._attacks = selected.difference(self.get_active_indices())
        self.active_keys = [i in selected for i in range(48)]
        self.extra_indices = selected.intersection((48, 49))
        if self._attacks:
            self._strength = 1.
            animate(self, self._animation, 1., 0., 165, self._on_frame)
        self.update()
        self.notes_changed.emit()

    def _on_frame(self, value):
        self._strength = value
        self.update()

    def get_active_notes(self):
        return [NOTE_NAMES[i % 12] for i in self.get_active_indices()]

    def clear_all(self):
        self.scale_pitch_classes.clear()
        self.set_active_indices([])

    def toggle_index(self, index):
        if not 0 <= index <= 49:
            return
        selected = set(self.selected_indices())
        selected.symmetric_difference_update((index,))
        if index in selected:
            self.key_pressed.emit(index)
        self.set_active_indices(selected)

    def _get_key_rects(self):
        if self._rects is not None:
            return self._rects
        w, h = self.width() / 28., self.height()
        white, black = [], []
        for octave in range(4):
            for pos, semi in enumerate(self.white_note_offsets):
                white.append((12 * octave + semi, QRectF((7 * octave + pos) * w, 0, w, h)))
            for pos, semi in zip(self.black_positions, self.black_note_offsets):
                x = (7 * octave + pos + 1) * w
                black.append((12 * octave + semi, QRectF(x - w * .311, 0, w * .622, h * .595)))
        self._rects = white, black
        return self._rects

    def resizeEvent(self, event):
        self._rects = None
        super().resizeEvent(event)

    def _hit_test(self, pos):
        white, black = self._get_key_rects()
        for group in (black, white):
            for index, rect in group:
                if rect.contains(QPointF(pos)):
                    return index
        return -1

    def set_linked_pitch(self, pitch):
        self.linked_pitch = pitch
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        c = theme(self)
        selected = [QColor(self.color_scheme[k]) for k in ("white_chord_color", "black_chord_color")]
        scale = QColor(self.color_scheme["scale_color"])
        overlap = QColor(self.color_scheme["both_accent_color"])
        painter.fillRect(self.rect(), QColor("#131B20"))
        for black, group in enumerate(self._get_key_rects()):
            for idx, r in group:
                active = idx in self._input_keys if self.input_indices else self.active_keys[idx]
                in_scale = idx % 12 in self.scale_pitch_classes
                focus = self.hasFocus() and self.keyboard_navigation and self.cursor_key == idx
                hover = idx == self.hover_key or idx == self.linked_pitch or focus
                if black:
                    shadow = r.adjusted(-1.5, 1, 1.5, 3.5)
                    painter.setPen(Qt.NoPen)
                    painter.setBrush(QColor(5, 12, 15, 62))
                    painter.drawRoundedRect(shadow, 4, 4)
                rect = r.adjusted(.65, -3, -.65, -1)
                base = QColor("#293039" if black else "#F6F5ED")
                if active:
                    base = mix(selected[black], "#FFFFFF",
                               .23 * self._strength if idx in self._attacks else 0.)
                elif hover:
                    base = mix(base, selected[black], .38)
                pressure = self.pressure if idx in self.sounding else 0.
                if pressure:
                    base = mix(base, c.gold, .7 * pressure)
                depth = 3 if active else (7 if black else 5)
                painter.setPen(Qt.NoPen)
                painter.setBrush(base.darker(175 if black else 128))
                painter.drawRoundedRect(rect, 3.5, 4.5)
                face = rect.adjusted(0, 0, 0, -depth + 2 * pressure)
                ramp = QLinearGradient(face.topLeft(), face.bottomLeft())
                if black and not active:
                    ramp.setColorAt(0, base.darker(160))
                    ramp.setColorAt(.79, base)
                    ramp.setColorAt(.97, base.lighter(122))
                    ramp.setColorAt(1, base.lighter(153))
                else:
                    ramp.setColorAt(0, base.darker(115))
                    ramp.setColorAt(.1, base.darker(103))
                    ramp.setColorAt(.77, base)
                    ramp.setColorAt(1, base.lighter(103))
                painter.setBrush(ramp)
                painter.drawRoundedRect(face, 3.5, 4.)
                if active or hover or focus:
                    painter.setBrush(Qt.NoBrush)
                    edge = c.gold if focus else (overlap if in_scale and active else selected[black])
                    painter.setPen(QPen(QColor(edge), 2 if focus else 1.2))
                    painter.drawRoundedRect(face.adjusted(1, 0, -1, -1), 3, 3)
                name = self.note_names[idx % 12]
                text = name + (str(octave(idx, name)) if name == "C" else "")
                size = max(9, min(13 if black else 15, int(rect.width() * (.53 if black else .47))))
                ty = face.bottom() - (13 if black else min(23, self.height() * .112))
                if active or hover:
                    ink = contrast(base)
                elif black:
                    ink = QColor("#E2EFEE" if in_scale else "#BAC5CC")
                else:
                    ink = QColor("#253B41" if in_scale or idx % 12 == 0 else "#5B6A70")
                if not black or active or hover or in_scale:
                    painter.setFont(font(size, QFont.DemiBold if active or idx % 12 == 0 else QFont.Normal))
                    painter.setPen(ink)
                    painter.drawText(QRectF(r.left()-1, ty-11, r.width()+2, 22), Qt.AlignCenter, text)
                if in_scale:
                    marker = overlap if active else scale
                    painter.setPen(Qt.NoPen)
                    painter.setBrush(marker)
                    cx = r.center().x()
                    y = ty - size * .93 - (2 if black else 4)
                    if active:
                        painter.drawRoundedRect(QRectF(cx-4.5, y-1.8, 9, 3.6), 1.8, 1.8)
                    else:
                        painter.drawEllipse(QPointF(cx, y), 2.35, 2.35)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.keyboard_navigation = False
            idx = self._hit_test(event.pos())
            if idx >= 0:
                self.cursor_key = idx
                self.toggle_index(idx)
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        idx = self._hit_test(event.pos())
        if idx != self.hover_key:
            self.hover_key = idx
            self.pitch_hovered.emit(idx)
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self.hover_key = -1
        self.pitch_hovered.emit(-1)
        self.update()
        super().leaveEvent(event)

    def focusInEvent(self, event):
        self.keyboard_navigation = event.reason() != Qt.MouseFocusReason
        if self.keyboard_navigation:
            self.pitch_hovered.emit(self.cursor_key)
        self.update()
        super().focusInEvent(event)

    def focusOutEvent(self, event):
        self.pitch_hovered.emit(-1)
        self.update()
        super().focusOutEvent(event)

    def keyPressEvent(self, event):
        steps = {Qt.Key_Left: -1, Qt.Key_Right: 1, Qt.Key_Up: 12, Qt.Key_Down: -12}
        if event.key() in steps:
            self.cursor_key = max(0, min(47, self.cursor_key + steps[event.key()]))
        elif event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.toggle_index(self.cursor_key)
        else:
            return super().keyPressEvent(event)
        self.keyboard_navigation = True
        self.pitch_hovered.emit(self.cursor_key)
        self.update()
        event.accept()
