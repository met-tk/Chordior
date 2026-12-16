"""Linked major/minor key wheel with a moving sector indicator."""
import math

from PyQt5.QtCore import QPointF, QRectF, QSize, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QRadialGradient
from PyQt5.QtWidgets import QApplication, QSizePolicy, QWidget

from scale_ui import MAJOR, MINOR, drag_scale
from styles import alpha, animate, contrast, font, mix, theme, transition
from theory_engine import CIRCLE_OF_FIFTHS, CIRCLE_RELATIVE_MINORS, NOTE_NAMES, note_name_to_pitch_class


def spelling(key):
    return key.split("/")[0].replace("b", "♭").replace("#", "♯")


def canonical(key):
    return note_name_to_pitch_class(key.split("/")[0])


class CircleOfFifthsWidget(QWidget):
    key_selected = pyqtSignal(str, bool)
    comparison_requested = pyqtSignal(str, str)
    dragging_scale = pyqtSignal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(212, 212)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName("五度圈")
        self.setAccessibleDescription("外圈大调，内圈关系小调。左右移动，上下换圈，回车选调，Shift+Enter 添加对照。")
        self.setToolTip("单击选调，拖到顺阶和弦下方添加对照    Shift+Enter")
        self._press = None
        self.setMouseTracking(True)
        self.current_sector = -1
        self.is_minor = False
        self.mode = ""
        self.hover_sector = -1
        self.hover_is_inner = False
        self._cursor = 0
        self._inner = self._keyboard = False
        self._angle = 0.
        self._animation = transition(self, self._frame)
        self.selected_pcs = set()
        self._trace = 1.
        self._trace_motion = transition(self, self._trace_frame)

    def sizeHint(self):
        return QSize(308, 308)

    def set_pitches(self, pitches):
        current = set(pitches)
        if current == self.selected_pcs:
            return
        self.selected_pcs = current
        animate(self, self._trace_motion, 0., 1., 165, self._trace_frame)
        self.update()

    def _trace_frame(self, value):
        self._trace = value
        self.update()

    def _pitch_map(self, painter, radius, colors):
        """The centre follows the same fifths as the dial, one vertex per selected pitch."""
        points = []
        for i, key in enumerate(CIRCLE_OF_FIFTHS):
            angle = math.radians(i * 30. - 90.)
            point = QPointF(math.cos(angle) * radius, math.sin(angle) * radius)
            if canonical(key) in self.selected_pcs:
                points.append(point)
            painter.setPen(Qt.NoPen)
            painter.setBrush(colors.veil(95))
            painter.drawEllipse(point, 1.5, 1.5)
        if len(points) > 1:
            path = QPainterPath(points[0])
            for point in points[1:]:
                path.lineTo(point)
            if len(points) > 2:
                path.closeSubpath()
            painter.setPen(QPen(alpha(colors.tint, 110 + 120*self._trace), 1.45,
                                Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.setBrush(alpha(colors.tint, 31*self._trace))
            painter.drawPath(path)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(colors.tint))
        for point in points:
            painter.drawEllipse(point, 2.3 + self._trace, 2.3 + self._trace)

    def _frame(self, angle):
        self._angle = float(angle)
        self.update()

    def set_current_key(self, root_name, is_minor=False, mode=""):
        pc = canonical(root_name) if root_name else None
        names = CIRCLE_RELATIVE_MINORS if is_minor else CIRCLE_OF_FIFTHS
        target = next((i for i, n in enumerate(names) if canonical(n) == pc), -1)
        old = self.current_sector
        self.current_sector = target
        self.is_minor, self.mode = is_minor, mode
        if target >= 0:
            self._cursor, self._inner = target, is_minor
            angle = target * 30.
            diff = (angle - self._angle + 180.) % 360. - 180.
            animate(self, self._animation, self._angle if old >= 0 else angle,
                    self._angle + diff if old >= 0 else angle, 200, self._frame)
        else:
            self._animation.stop()
        self.update()

    @staticmethod
    def get_related_indices(center_idx):
        return {(center_idx + d) % 12 for d in (-1, 0, 1)} if center_idx >= 0 else set()

    def _radius(self):
        return min(self.width(), self.height()) * .5 - 8

    def _hit(self, pos):
        dx = pos.x() - self.width()/2
        dy = pos.y() - self.height()/2
        ratio = math.hypot(dx, dy) / max(1, self._radius())
        if .365 <= ratio <= 1.04:
            return int((math.degrees(math.atan2(dy, dx)) + 105.) % 360. // 30.), ratio < .697
        return -1, False

    @staticmethod
    def sector(inside, outside, degrees, gap=.62):
        outer = QRectF(-outside, -outside, 2 * outside, 2 * outside)
        inner = QRectF(-inside, -inside, 2 * inside, 2 * inside)
        a = 105. - degrees - gap
        span = 30. - 2 * gap
        path = QPainterPath()
        path.arcMoveTo(outer, a)
        path.arcTo(outer, a, -span)
        path.arcTo(inner, a - span, span)
        path.closeSubpath()
        return path

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = theme(self)
        p.translate(self.width()/2., self.height()/2.)
        r = self._radius()
        related = self.get_related_indices(self.current_sector)
        surface = QColor("#192B32" if c.dark else "#EFF7F6")
        origin = QPointF(0, 0)
        dial = QRadialGradient(0, 0, r)
        dial.setColorAt(0, alpha(c.tint, 12))
        dial.setColorAt(1, alpha(c.base, 94))
        p.setBrush(dial)
        p.setPen(Qt.NoPen)
        p.drawEllipse(origin, r, r)
        for i in range(72):
            a = math.radians(5 * i - 90)
            vx, vy = math.cos(a), math.sin(a)
            long = i % 6 == 0
            p.setPen(QPen(alpha(c.sub, 155 if long else 65), 1.4 if long else .85))
            p.drawLine(QPointF((r + 3)*vx, (r + 3)*vy),
                       QPointF((r + (7 if long else 5))*vx, (r + (7 if long else 5))*vy))
        for inner, names in [(False, CIRCLE_OF_FIFTHS), (True, CIRCLE_RELATIVE_MINORS)]:
            inside, outside = ((.377, .689) if inner else (.703, 1.))
            ring_ink = c.gold if inner else c.tint
            for i, key in enumerate(names):
                a = math.radians(i * 30 - 90)
                selected = i == self.current_sector and inner == self.is_minor
                hover = i == self.hover_sector and inner == self.hover_is_inner
                focused = self.hasFocus() and self._keyboard and (i, inner) == (self._cursor, self._inner)
                fill = mix(surface, c.ink, .025 if inner else .06)
                if i in related:
                    fill = mix(fill, ring_ink, .145 if inner == self.is_minor else .065)
                if hover or focused:
                    fill = mix(fill, ring_ink, .20)
                ink = c.sub if inner else c.ink
                if selected:
                    fill = QColor(ring_ink)
                    ink = c.on_tint if not inner else contrast(fill).name()
                path = self.sector(inside*r, outside*r, i*30)
                p.fillPath(path, fill)
                p.setPen(QPen(QColor(c.gold), 1.6) if focused else QPen(c.veil(19), .7))
                p.setBrush(Qt.NoBrush)
                p.drawPath(path)
                d = r * ((inside + outside)/2)
                x, y = d*math.cos(a), d*math.sin(a)
                name = spelling(key) + ("m" if inner else "")
                size = min(19, max(11, round(r * (.088 if inner else .119))))
                if inner and len(name) > 2:
                    size = max(10, size - 1)
                p.setPen(QColor(ink))
                p.setFont(font(size, QFont.DemiBold if selected or not inner else QFont.Medium))
                p.drawText(QRectF(x-26, y-14, 52, 28), Qt.AlignCenter, name)
                if not inner and canonical(key) in self.selected_pcs:
                    p.setPen(Qt.NoPen)
                    p.setBrush(QColor(c.on_tint if selected else c.tint))
                    p.drawEllipse(QPointF(r*.956*math.cos(a), r*.956*math.sin(a)), 2., 2.)
        if self.current_sector >= 0:
            angle = self._angle
            radius = (.697 if self.is_minor else 1.006) * r
            p.setPen(QPen(QColor(c.gold if self.is_minor else c.tint), 2.45, Qt.SolidLine, Qt.RoundCap))
            p.setBrush(Qt.NoBrush)
            p.drawArc(QRectF(-radius, -radius, radius*2, radius*2), round((77-angle)*16), 26*16)
        p.setPen(QPen(c.veil(38), 1))
        p.setBrush(alpha(c.base, 60))
        p.drawEllipse(origin, r * .353, r * .353)
        if self.current_sector >= 0:
            name = (CIRCLE_RELATIVE_MINORS if self.is_minor else CIRCLE_OF_FIFTHS)[self.current_sector]
            name = spelling(name)
            sub = self.mode or ("自然小调" if self.is_minor else "自然大调")
        elif self.selected_pcs:
            self._pitch_map(p, r * .265, c)
            return
        else:
            name, sub = "—", "未选调"
        p.setPen(QColor(c.gold if self.is_minor else c.tint))
        p.setFont(font(min(37, int(r*.24)), QFont.DemiBold))
        p.drawText(QRectF(-r*.34, -r*.235, .68*r, .30*r), Qt.AlignCenter, name)
        p.setPen(QColor(c.sub))
        p.setFont(font(max(10, min(13, round(.083*r))), QFont.Normal, "Microsoft YaHei UI"))
        p.drawText(QRectF(-r*.35, .075*r, .7*r, 17), Qt.AlignCenter,
                   p.fontMetrics().elidedText(sub, Qt.ElideRight, int(.67*r)))

    @staticmethod
    def _scale_at(sector, inner):
        key = (CIRCLE_RELATIVE_MINORS if inner else CIRCLE_OF_FIFTHS)[sector]
        return NOTE_NAMES[canonical(key)], MINOR if inner else MAJOR

    def _select(self, sector, inner):
        self.key_selected.emit(self._scale_at(sector, inner)[0], inner)

    def mousePressEvent(self, event):
        sector, inner = self._hit(event.pos())
        if event.button() == Qt.LeftButton and sector >= 0:
            self._keyboard = False
            self._press = (event.pos(), sector, inner)
            event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self._press:
            _, sector, inner = self._press
            self._press = None
            if self._hit(event.pos()) == (sector, inner):
                self._select(sector, inner)
            event.accept()

    def mouseMoveEvent(self, event):
        if self._press and event.buttons() & Qt.LeftButton:
            pos, sector, inner = self._press
            if (event.pos() - pos).manhattanLength() >= QApplication.startDragDistance():
                self._press = None
                self.hover_sector = -1
                self.update()
                drag_scale(self, *self._scale_at(sector, inner))
                return
        hover = self._hit(event.pos())
        if hover != (self.hover_sector, self.hover_is_inner):
            self.hover_sector, self.hover_is_inner = hover
            self.setCursor(Qt.PointingHandCursor if hover[0] >= 0 else Qt.ArrowCursor)
            self.update()

    def leaveEvent(self, event):
        self.hover_sector = -1
        self.update()
        super().leaveEvent(event)

    def focusInEvent(self, event):
        self._keyboard = event.reason() != Qt.MouseFocusReason
        self.update()
        super().focusInEvent(event)

    def focusOutEvent(self, event):
        self.update()
        super().focusOutEvent(event)

    def keyPressEvent(self, event):
        key = event.key()
        if key in (Qt.Key_Left, Qt.Key_Right):
            self._cursor = (self._cursor + (1 if key == Qt.Key_Right else -1)) % 12
        elif key in (Qt.Key_Up, Qt.Key_Down):
            self._inner = key == Qt.Key_Down
        elif key in (Qt.Key_Return, Qt.Key_Enter):
            if event.modifiers() & Qt.ShiftModifier:
                self.comparison_requested.emit(*self._scale_at(self._cursor, self._inner))
            else:
                self._select(self._cursor, self._inner)
        else:
            return super().keyPressEvent(event)
        self._keyboard = True
        self.update()
        event.accept()
