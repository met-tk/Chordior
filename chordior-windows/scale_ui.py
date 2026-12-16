"""Shared mode colours, small interval diagrams and the scale drag format."""
import json
from functools import lru_cache

from PyQt5.QtCore import QMimeData, QPoint, QPointF, QRectF, Qt
from PyQt5.QtGui import QColor, QDrag, QFont, QFontMetrics, QPainter, QPen, QPixmap

from notation import tonic_name
from styles import alpha, font, theme
from theory_engine import MODES, MODE_COLORS, NOTE_NAMES, note_name_to_pitch_class


MAJOR = "Ionian (自然大调 Major)"
MINOR = "Aeolian (自然小调 Minor)"
SCALE_MIME = "application/x-chordior-scale"


def mode_names(mode):
    name, _, local = mode.partition(" (")
    return name, local.split(" ")[0].rstrip(")").replace("调式", "")


def _luminance(color):
    values = color.getRgbF()[:3]
    return sum(weight * (v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4)
               for weight, v in zip((.2126, .7152, .0722), values))


@lru_cache(maxsize=32)
def mode_ink(mode, dark):
    """Keep the original hue. Lift or deepen only as far as text contrast needs."""
    color = QColor(MODE_COLORS.get(mode, "#37b394"))
    hue, saturation, light, _ = color.getHslF()
    for _ in range(100):
        value = _luminance(color)
        if (dark and value >= .565) or (not dark and value <= .104):
            break
        light = min(1., light + .01) if dark else max(0., light - .01)
        color = QColor.fromHslF(hue, saturation, light)
    return color.name()


@lru_cache(maxsize=32)
def mode_intervals(mode):
    offset = 0
    result = []
    for step in MODES.get(mode, ()):
        result.append(offset)
        offset += step
    return tuple(result)


def draw_intervals(painter, x, y, pitches, color, step=4):
    """A chromatic octave. Long strokes are the tones of this chord or scale."""
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    for i in range(12):
        active = i in pitches
        h = (6.5 if not i else 8) if active else 1.5
        painter.setPen(QPen(alpha(color, 233 if active else 73), 2., Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(QPointF(x + i * step, y - h), QPointF(x + i * step, y + h))
    painter.restore()


def scale_mime(root, mode):
    mime = QMimeData()
    mime.setData(SCALE_MIME, json.dumps([root, mode]).encode("utf-8"))
    return mime


def read_scale(mime):
    if not mime.hasFormat(SCALE_MIME):
        return None
    payload = mime.data(SCALE_MIME)
    if payload.size() > 512:
        return None
    try:
        pair = json.loads(bytes(payload).decode("utf-8"))
    except (ValueError, UnicodeError):
        return None
    if not isinstance(pair, list) or len(pair) != 2 or not all(isinstance(v, str) for v in pair):
        return None
    pc = note_name_to_pitch_class(pair[0])
    if pc is not None and pair[1] in MODES:
        return NOTE_NAMES[pc], pair[1]
    return None


def drag_scale(source, root, mode):
    c = theme(source)
    ink = mode_ink(mode, c.dark)
    name = tonic_name(root, mode) + "   " + mode_names(mode)[0]
    drag = QDrag(source)
    drag.setMimeData(scale_mime(root, mode))
    ratio = source.devicePixelRatioF()
    face = font(15, QFont.DemiBold)
    width, height = max(228, QFontMetrics(face).horizontalAdvance(name) + 96), 46
    image = QPixmap(round(width * ratio), round(height * ratio))
    image.setDevicePixelRatio(ratio)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setBrush(QColor(c.surface))
    painter.setPen(QPen(alpha(ink, 158), 1.2))
    painter.drawRoundedRect(QRectF(1, 1, width - 2, height - 2), 11, 11)
    painter.setPen(QColor(ink))
    painter.setFont(face)
    painter.drawText(QRectF(14, 0, width - 84, height), Qt.AlignVCenter, name)
    draw_intervals(painter, width - 62, height / 2, mode_intervals(mode), ink)
    painter.end()
    drag.setPixmap(image)
    # Keep the drop strip and its scale name visible below the preview.
    drag.setHotSpot(QPoint(18, height + 12))
    source.dragging_scale.emit((root, mode))
    try:
        return drag.exec_(Qt.CopyAction)
    finally:
        source.dragging_scale.emit(None)
        drag.deleteLater()
