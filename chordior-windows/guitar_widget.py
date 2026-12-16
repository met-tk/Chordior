"""Six strings and 21 frets. Every marker and pointer uses one geometry."""
from PyQt5.QtCore import QPointF, QRectF, QSize, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF
from PyQt5.QtWidgets import QSizePolicy, QWidget

from notation import SHARPS
from styles import alpha, animate, contrast, font, mix, theme, transition
from theory_engine import NOTE_NAMES, note_name_to_pitch_class


DEFAULT_GUITAR_SCHEME = {
    "chord_color": "#8CE8CD", "scale_color": "#93B6BB",
    "both_accent_color": "#66CEB1", "root_color": "#F5C183"
}


class GuitarFretboardView(QWidget):
    fret_clicked = pyqtSignal(int, str)
    pitch_hovered = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(505, 144)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName("吉他指板，六弦二十一品")
        self.setAccessibleDescription("方向键移动，回车选音，Home 回到空弦。")
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.color_scheme = dict(DEFAULT_GUITAR_SCHEME)
        self.string_open_pitches = [28, 23, 19, 14, 9, 4]
        self.num_frets = 21
        self.chord_pitch_classes = set()
        self.chord_root_pitch_class = None
        self.scale_pitch_classes = set()
        self.note_names = SHARPS
        self.exact_active_indices = set()
        self.highlight_root = self.distinguish_octaves = True
        self.octave_fade_opacity = .38
        self.hover_string = self.hover_fret = self.linked_pitch = -1
        self.cursor_cell = (3, 2)
        self.keyboard_navigation = False
        self._attacks = set()
        self._strength = 0.
        self.sounding, self.pressure = (), 0.
        self._animation = transition(self, self._on_frame)
        self._build_fret_matrix()

    def sizeHint(self):
        return QSize(880, 215)

    def _on_frame(self, value):
        self._strength = value
        self.update()

    def set_color_scheme(self, scheme):
        if scheme:
            self.color_scheme.update(scheme)
            self.update()

    def _build_fret_matrix(self):
        self.fret_matrix = []
        for s, pitch in enumerate(self.string_open_pitches):
            frets = []
            for f in range(self.num_frets + 1):
                index = pitch + f
                note = NOTE_NAMES[index % 12]
                frets.append(dict(string=s, fret=f, abs_idx=index, pitch_class=index % 12,
                                  note_name=note.split("/")[0], full_name=note))
            self.fret_matrix.append(frets)

    def set_chord_notes(self, notes, root_note=None, exact_indices=None):
        self.chord_pitch_classes = {note_name_to_pitch_class(n) for n in notes}
        self.chord_root_pitch_class = note_name_to_pitch_class(root_note)
        selected = set(exact_indices or ())
        self._attacks = selected - self.exact_active_indices
        self.exact_active_indices = selected
        if self._attacks:
            self._strength = 1.
            animate(self, self._animation, 1., 0., 185, self._on_frame)
        self.update()

    def set_distinguish_octaves(self, enable):
        self.distinguish_octaves = bool(enable)
        self.update()

    def set_octave_fade_opacity(self, opacity):
        self.octave_fade_opacity = max(.1, min(1., float(opacity)))
        self.distinguish_octaves = self.octave_fade_opacity < .98
        self.update()

    def set_scale_pitch_classes(self, pitch_classes, names=SHARPS):
        self.note_names = names
        self.scale_pitch_classes = set(pitch_classes or ())
        self.update()

    def set_highlight_root(self, enable):
        self.highlight_root = enable
        self.update()

    def highlight_notes(self, notes, root_note=None):
        self.set_chord_notes(notes, root_note)

    def clear(self):
        self.set_scale_pitch_classes(set())
        self.set_chord_notes([])

    def set_linked_pitch(self, pitch):
        self.linked_pitch = pitch
        self.update()

    def _get_geometry(self):
        nut = max(31., min(self.width() * .047, 48.))
        pitch = (self.width() - nut - 1) / self.num_frets
        spacing = (self.height() - 23.) / 6.
        return nut, pitch, spacing, spacing * .5 + 1

    def _hit_test(self, pos):
        nut, step, spacing, top = self._get_geometry()
        x, y = pos.x(), pos.y()
        if not (0 <= x < self.width() and 0 <= y < top + 5.5 * spacing):
            return -1, -1
        string = max(0, min(5, int((y - top) / spacing + .5)))
        fret = 0 if x < nut else min(self.num_frets, int((x - nut) / step) + 1)
        return string, fret

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = theme(self)
        nut, step, spacing, top = self._get_geometry()
        board = QRectF(.5, .5, self.width() - 1, 6 * spacing + 1)
        path = QPainterPath()
        path.addRoundedRect(board, 10., 10.)
        dark = c.dark
        ground = QColor("#17252B" if dark else "#DCE7E6")
        wire = QColor("#63777B" if dark else "#849795")
        post = QColor("#3D5259" if dark else "#B1C5C3")
        root, chord, scale, overlap = [QColor(self.color_scheme[k]) for k in
                                      ("root_color", "chord_color", "scale_color", "both_accent_color")]
        p.save()
        p.setClipPath(path)
        ramp = QLinearGradient(board.topLeft(), board.bottomLeft())
        ramp.setColorAt(0., ground.darker(109 if dark else 101))
        ramp.setColorAt(.42, ground.lighter(106 if dark else 102))
        ramp.setColorAt(1., ground)
        p.fillPath(path, ramp)
        p.fillRect(QRectF(0, 0, nut - 2, board.height()), c.veil(14))
        p.fillRect(QRectF(nut - 2, 0, 2.5, board.height()), QColor("#99ADAE" if dark else "#849B9B"))
        for f in range(1, 22):
            x = nut + f * step
            p.setPen(QPen(post, 1.2))
            p.drawLine(QPointF(x, 0), QPointF(x, board.bottom()))
            if f in (3, 5, 7, 9, 12, 15, 17, 19, 21):
                # Pearl diamonds distinguish fret markers from playable round notes.
                hw = min(4.2, step * .105, spacing * .125) * (.9 if f == 12 else 1.)
                hh = hw * 1.6
                cx = x - step * .5
                for y in ((2, 4) if f == 12 else (3,)):
                    cy = y * spacing + 1
                    pearl = QLinearGradient(cx - hw, cy - hh, cx + hw, cy + hh)
                    pearl.setColorAt(0, QColor("#D9E9E6" if dark else "#FAFFFF"))
                    pearl.setColorAt(.46, QColor("#8BA8A5" if dark else "#AEC7C4"))
                    pearl.setColorAt(1, QColor("#405B60" if dark else "#668885"))
                    p.setPen(QPen(QColor("#91ABA9" if dark else "#7F9F9E"), .6))
                    p.setBrush(pearl)
                    p.drawPolygon(QPolygonF([QPointF(cx, cy - hh), QPointF(cx + hw, cy),
                                             QPointF(cx, cy + hh), QPointF(cx - hw, cy)]))
        for s in range(6):
            y = top + s * spacing
            p.setPen(QPen(wire, .72 + s * .17))
            p.drawLine(QPointF(nut, y), QPointF(self.width(), y))
        p.restore()
        p.setPen(QPen(c.veil(28), 1))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        num = font(11, QFont.Medium)
        p.setFont(num)
        for f in range(22):
            x = nut * .5 if not f else nut + (f - .5) * step
            p.setPen(QColor(c.ink if f in (0, 3, 5, 7, 9, 12, 15, 17, 19, 21) else c.muted))
            p.drawText(QRectF(x - step * .5, board.bottom(), step, 21), Qt.AlignCenter, str(f))
        radius = min(13., step * .419, spacing * .408)
        for s, row in enumerate(self.fret_matrix):
            for f, note in enumerate(row):
                idx, pc = note["abs_idx"], note["pitch_class"]
                is_note = pc in self.chord_pitch_classes
                in_scale = pc in self.scale_pitch_classes
                is_root = self.highlight_root and pc == self.chord_root_pitch_class
                focused = self.hasFocus() and self.keyboard_navigation and self.cursor_cell == (s, f)
                hover = (s, f) == (self.hover_string, self.hover_fret) or idx == self.linked_pitch or focused
                if not (is_note or in_scale or hover or f == 0):
                    continue
                x = nut * .5 - 1 if not f else nut + (f - .5) * step
                y = top + s * spacing
                point = QPointF(x, y)
                exact = not self.distinguish_octaves or not self.exact_active_indices or idx in self.exact_active_indices
                r = radius
                outline = None
                if is_note:
                    color = root if is_root else chord
                    if exact:
                        fill = color
                        ink = contrast(color)
                        if in_scale:
                            outline = overlap
                        if idx in self._attacks and self._strength > 0:
                            r *= 1. + self._strength * .14
                    else:
                        fill = mix(ground, color, self.octave_fade_opacity * .74)
                        outline = mix(ground, color, .34 + .6 * self.octave_fade_opacity)
                        ink = contrast(fill)
                        r *= .88
                elif in_scale:
                    fill = mix(ground, scale, .14)
                    outline = mix(ground, scale, .69)
                    ink = contrast(fill)
                    r *= .82
                else:
                    fill = ground
                    ink = QColor(c.ink)
                if hover:
                    if not is_note:
                        fill, ink = QColor(c.wash), QColor(c.tint)
                    outline = QColor(c.gold if focused else c.tint)
                    r = radius
                if self.pressure and idx in self.sounding:
                    fill = mix(fill, c.gold, self.pressure * .75)
                    ink = contrast(fill)
                    outline = mix(fill, c.ink, self.pressure * .55)
                p.setBrush(fill if f or is_note or in_scale or hover else Qt.NoBrush)
                p.setPen(QPen(outline, 1.6 if hover else .98) if outline is not None else Qt.NoPen)
                p.drawEllipse(point, r, r)
                if is_root and exact:
                    p.setBrush(Qt.NoBrush)
                    p.setPen(QPen(alpha(root, 175), .96))
                    p.drawEllipse(point, r + 1.9, r + 1.9)
                p.setPen(ink)
                name = self.note_names[pc]
                size = max(9, min(13, int(r * (1.16 if len(name) == 1 else 1.02))))
                p.setFont(font(size, QFont.DemiBold if is_note or hover or f == 0 else QFont.Medium))
                p.drawText(QRectF(x - step/2, y - 10, step, 20), Qt.AlignCenter, name)

    def _activate(self, cell):
        s, f = cell
        info = self.fret_matrix[s][f]
        self.fret_clicked.emit(info["abs_idx"], info["full_name"])

    def mousePressEvent(self, event):
        cell = self._hit_test(event.pos())
        if event.button() == Qt.LeftButton and cell[0] >= 0:
            self.keyboard_navigation = False
            self.cursor_cell = cell
            self._activate(cell)
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        s, f = self._hit_test(event.pos())
        if (s, f) != (self.hover_string, self.hover_fret):
            self.hover_string, self.hover_fret = s, f
            self.pitch_hovered.emit(self.fret_matrix[s][f]["abs_idx"] if s >= 0 else -1)
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self.hover_string = self.hover_fret = -1
        self.pitch_hovered.emit(-1)
        self.update()
        super().leaveEvent(event)

    def focusInEvent(self, event):
        self.keyboard_navigation = event.reason() != Qt.MouseFocusReason
        if self.keyboard_navigation:
            s, f = self.cursor_cell
            self.pitch_hovered.emit(self.fret_matrix[s][f]["abs_idx"])
        self.update()
        super().focusInEvent(event)

    def focusOutEvent(self, event):
        self.pitch_hovered.emit(-1)
        self.update()
        super().focusOutEvent(event)

    def keyPressEvent(self, event):
        s, f = self.cursor_cell
        key = event.key()
        if key == Qt.Key_Left:
            f = max(0, f - 1)
        elif key == Qt.Key_Right:
            f = min(self.num_frets, f + 1)
        elif key == Qt.Key_Up:
            s = max(0, s - 1)
        elif key == Qt.Key_Down:
            s = min(5, s + 1)
        elif key == Qt.Key_Home:
            f = 0
        elif key == Qt.Key_End:
            f = self.num_frets
        elif key in (Qt.Key_Return, Qt.Key_Enter):
            self._activate((s, f))
        else:
            return super().keyPressEvent(event)
        self.cursor_cell = s, f
        self.keyboard_navigation = True
        self.pitch_hovered.emit(self.fret_matrix[s][f]["abs_idx"])
        self.update()
        event.accept()
