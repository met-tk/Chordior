"""One themed, keyboard-operable choice list for all Chordior selectors."""
from PyQt5.QtCore import (QEvent, QPoint, QPointF, QRect, QRectF, QSize,
                          QSortFilterProxyModel, Qt)
from PyQt5.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PyQt5.QtWidgets import (QAbstractItemView, QApplication, QFrame, QListView,
                             QStyle, QStyledItemDelegate, QVBoxLayout, QWidget)

from controls import SearchField, draw_icon, label
from scale_ui import draw_intervals, mode_ink, mode_intervals
from styles import alpha, animate, font, theme, transition
from theory_engine import CHORD_TYPES, NOTE_NAMES


GROUP = Qt.UserRole + 1
SWATCHES = Qt.UserRole + 2


def normalize(text):
    return text.casefold().replace("♯", "#").replace("♭", "b").replace(" ", "")


class Choices(QSortFilterProxyModel):
    """Map filtered results to the original combo without modifying its contents."""

    def __init__(self, combo, parent):
        super().__init__(parent)
        self.query = ""
        self.setSourceModel(combo.model())

    def search(self, text):
        self.query = normalize(text)
        self.invalidateFilter()

    def filterAcceptsRow(self, row, parent):
        index = self.sourceModel().index(row, 0, parent)
        # Disabled rows are placeholders. An enabled empty value can disconnect a device.
        if not index.flags() & Qt.ItemIsEnabled:
            return False
        if not self.query:
            return True
        return any(self.query in normalize(text) for text in (
            index.data() or "", str(index.data(Qt.UserRole) or ""), index.data(GROUP) or ""))


def group_title(index):
    title = index.data(GROUP)
    if title and (index.row() == 0 or index.sibling(index.row() - 1, 0).data(GROUP) != title):
        return title
    return ""


class OptionDelegate(QStyledItemDelegate):
    ROW, SECTION = 35, 27

    def sizeHint(self, option, index):
        return QSize(80, self.ROW + (self.SECTION if group_title(index) else 0))

    def paint(self, p, option, index):
        menu = self.parent()
        combo = menu.combo
        c = theme(combo)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(option.rect).adjusted(2, 1, -3, -1)
        group = group_title(index)
        if group:
            p.setPen(QColor(c.sub))
            p.setFont(font(12, QFont.DemiBold, "Microsoft YaHei UI"))
            title = r.adjusted(10, 0, -10, 0)
            title.setHeight(self.SECTION)
            p.drawText(title, Qt.AlignVCenter, group)
            x = title.left() + p.fontMetrics().horizontalAdvance(group) + 12
            p.setPen(QPen(c.veil(39), 1))
            p.drawLine(QPointF(x, title.center().y()), QPointF(title.right(), title.center().y()))
            r.adjust(0, self.SECTION, 0, 0)
        value = index.data(Qt.UserRole)
        chosen = combo.currentIndex() == menu.model.mapToSource(index).row()
        cursor = menu.list.currentIndex() == index
        hover = bool(option.state & QStyle.State_MouseOver)
        accent = mode_ink(value, c.dark) if combo.kind == "mode" else c.tint
        p.setBrush(alpha(accent, 34 if c.dark else 24) if chosen else c.veil(22) if hover or cursor else Qt.NoBrush)
        p.setPen(QPen(alpha(c.gold, 214), 1.2) if cursor and menu.keyboard else Qt.NoPen)
        p.drawRoundedRect(r, 8, 8)
        cy = r.center().y()
        if chosen:
            draw_icon(p, "check", accent, r.left() + 14, cy, 15)
        left, right = r.left() + 29, r.right() - 12
        text, _, detail = index.data().partition("  ·  ")
        if combo.kind in ("chord", "mode", "pitch"):
            if combo.kind == "chord":
                intervals = {n % 12 for n in CHORD_TYPES.get(value, ())}
            elif combo.kind == "mode":
                intervals = mode_intervals(value)
            else:
                intervals = (NOTE_NAMES.index(value),)
                text = text.replace("/", "  /  ")
            draw_intervals(p, right - 45, cy, intervals,
                           accent if chosen or combo.kind == "mode" else c.sub)
            right -= 63
        elif index.data(SWATCHES):
            for i, color in enumerate(reversed(index.data(SWATCHES))):
                p.setPen(QPen(c.veil(58), 1))
                p.setBrush(QColor(color))
                p.drawEllipse(QPointF(right - 6 - i * 16, cy), 5.4, 5.4)
            right -= 16 * len(index.data(SWATCHES)) + 7
        elif combo.kind == "beats":
            p.setPen(QPen(QColor(c.tint if chosen else c.sub), 2.3, Qt.SolidLine, Qt.RoundCap))
            for i in range(index.row() + 1):
                x = right - i * 7
                p.drawLine(QPointF(x, cy - 4), QPointF(x, cy + 4))
            right -= 36
        p.setPen(QColor(accent if chosen or combo.kind == "mode" else c.ink))
        p.setFont(font(14, QFont.DemiBold if detail or chosen else QFont.Medium,
                       "Segoe UI" if detail or combo.kind == "pitch" else "Microsoft YaHei UI"))
        available = max(20, int(right - left))
        p.drawText(QRectF(left, r.top(), available, r.height()), Qt.AlignVCenter,
                   p.fontMetrics().elidedText(text, Qt.ElideRight, available))
        if detail:
            occupied = p.fontMetrics().horizontalAdvance(text)
            next_x = left + max(occupied + 13, 95 if combo.kind == "chord" else 0)
            p.setFont(font(12, family="Microsoft YaHei UI"))
            p.setPen(QColor(c.sub))
            room = max(0, int(right - next_x))
            p.drawText(QRectF(next_x, r.top(), room, r.height()), Qt.AlignVCenter,
                       p.fontMetrics().elidedText(detail, Qt.ElideRight, room))
        p.restore()


class OptionMenu(QWidget):
    """Local glass popup. Only the owning window can contribute to its blur."""

    MARGIN = 11
    INSET = 7

    def __init__(self, combo):
        super().__init__(combo, Qt.Popup | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        self.combo = combo
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAccessibleName(combo.accessibleName())
        self.setObjectName("Choices")
        self.setStyleSheet("""
            QWidget#Choices, QListView#ChoiceList { background: transparent; border: none; outline: none; }
            QListView#ChoiceList::item { padding: 0; border: none; background: transparent; }
            QLineEdit#ChoiceSearch { border: 0; padding: 6px 10px; border-radius: 8px; }
        """)
        self.keyboard = False
        self.backing = None
        self.motion = transition(self, self.setWindowOpacity)
        self.model = Choices(combo, self)
        self.list = QListView(self)
        self.list.setObjectName("ChoiceList")
        self.list.setAccessibleName(combo.accessibleName())
        self.list.setModel(self.model)
        self.list.setItemDelegate(OptionDelegate(self))
        self.list.setFrameShape(QFrame.NoFrame)
        self.list.setMouseTracking(True)
        self.list.setCursor(Qt.PointingHandCursor)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.list.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.list.viewport().setAutoFillBackground(False)
        self.list.clicked.connect(self.choose)
        self.list.installEventFilter(self)
        self.list.viewport().installEventFilter(self)
        column = QVBoxLayout(self)
        inset = self.MARGIN + self.INSET
        column.setContentsMargins(inset, inset, inset, inset)
        column.setSpacing(5)
        self.search = None
        if combo.kind in ("chord", "mode"):
            placeholder = "查找和弦类型" if combo.kind == "chord" else "查找调式"
            self.search = SearchField(self)
            self.search.setObjectName("ChoiceSearch")
            self.search.setAccessibleName(placeholder)
            self.search.setPlaceholderText(placeholder)
            self.search.setFixedHeight(33)
            self.search.installEventFilter(self)
            self.search.textChanged.connect(self._filter)
            column.addWidget(self.search)
        self.empty = label("没有匹配项", "secondary")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.hide()
        column.addWidget(self.empty, 1)
        column.addWidget(self.list, 1)

    def _filter(self, text):
        self.model.search(text)
        empty = not self.model.rowCount()
        self.empty.setVisible(empty)
        self.list.setVisible(not empty)
        self.list.setCurrentIndex(self.model.index(0, 0))
        self.list.scrollToTop()
        self.keyboard = True

    def _geometry(self):
        combo = self.combo
        screen = combo.screen() or QApplication.primaryScreen()
        bounds = screen.availableGeometry()
        origin = combo.mapToGlobal(QPoint())
        margin = self.MARGIN
        items = self.model.rowCount()
        content = sum(OptionDelegate.ROW + (OptionDelegate.SECTION if group_title(self.model.index(i, 0)) else 0)
                      for i in range(min(items, combo.maxVisibleItems())))
        base = 2 * self.INSET + (38 if self.search else 0)
        standard = max([combo.fontMetrics().horizontalAdvance(combo.itemText(i))
                        for i in range(combo.count())] or [40]) + 70
        width = {"chord": 335, "mode": 364, "pitch": 192, "beats": 144,
                 "palette": 280}.get(combo.kind, max(standard, 166))
        width = min(max(combo.width(), width), max(80, bounds.width() - 2 * margin))
        below = bounds.bottom() + 1 - origin.y() - combo.height() - 6
        above = origin.y() - bounds.top() - 6
        desired = base + content
        up = below < desired and above > below
        h = min(desired, max(base + 52, max(above, below) - margin))
        h = min(h, bounds.height() - 2 * margin)
        x = max(bounds.left() + margin, min(origin.x(), bounds.right() + 1 - width - margin))
        y = origin.y() - 6 - h if up else origin.y() + combo.height() + 6
        y = max(bounds.top() + margin, min(y, bounds.bottom() + 1 - h - margin))
        return QRect(x - margin, y - margin, width + margin * 2, h + margin * 2)

    def reveal(self, keyboard):
        self.is_dark = theme(self.combo).dark
        if self.search:
            self.search.clear()
        self.keyboard = keyboard
        self.model.invalidate()
        self.setGeometry(self._geometry())
        self._sample()
        current = self.model.mapFromSource(self.combo.model().index(self.combo.currentIndex(), 0))
        if not current.isValid():
            current = self.model.index(0, 0)
        self.list.setCurrentIndex(current)
        self.show()
        self.list.scrollToTop()
        self.list.scrollTo(current, QAbstractItemView.EnsureVisible)
        target = self.search if self.search else self.list
        target.setFocus(Qt.PopupFocusReason)
        if QApplication.platformName() == "windows":
            animate(self, self.motion, .72, 1., 105, self.setWindowOpacity)

    def _sample(self):
        window = self.combo.window()
        pos = window.mapFromGlobal(self.geometry().topLeft())
        clipped = QRect(pos, self.size()).intersected(window.rect())
        self.backing = None
        if clipped.width() > 10 and clipped.height() > 10 and window.isVisible():
            # Reduce an in-app sample before reconstruction so underlying labels never show through.
            image = window.grab(clipped).toImage()
            self.backing = image.scaled(max(2, clipped.width() // 25), max(2, clipped.height() // 25),
                                        Qt.IgnoreAspectRatio, Qt.SmoothTransformation)

    def choose(self, index):
        if not index.isValid():
            return
        src = self.model.mapToSource(index)
        row, text = src.row(), src.data()
        combo = self.combo
        combo.hidePopup()
        combo.setCurrentIndex(row)
        combo.activated[int].emit(row)
        combo.activated[str].emit(text)
        if hasattr(combo, "textActivated"):
            combo.textActivated.emit(text)

    def hideEvent(self, event):
        self.motion.stop()
        self.backing = None
        self.combo.popup_closed()
        super().hideEvent(event)

    def mousePressEvent(self, event):
        if not self.rect().adjusted(11, 11, -11, -11).contains(event.pos()):
            if self.combo.rect().contains(self.combo.mapFromGlobal(event.globalPos())):
                self.setAttribute(Qt.WA_NoMouseReplay)
            self.combo.hidePopup()
        event.accept()

    def eventFilter(self, obj, event):
        if obj is self.list.viewport():
            if event.type() == QEvent.MouseMove:
                self.keyboard = False
                index = self.list.indexAt(event.pos())
                if index.isValid() and index != self.list.currentIndex():
                    self.list.selectionModel().setCurrentIndex(index, self.list.selectionModel().NoUpdate)
                self.list.viewport().update()
            if event.type() in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease):
                idx = self.list.indexAt(event.pos())
                if idx.isValid() and group_title(idx) and event.pos().y() - self.list.visualRect(idx).y() < OptionDelegate.SECTION:
                    return True
        if event.type() == QEvent.ShortcutOverride:
            event.accept()
            return True
        if event.type() == QEvent.KeyPress:
            key = event.key()
            self.keyboard = True
            if key in (Qt.Key_Escape, Qt.Key_F4) or (key == Qt.Key_Up and event.modifiers() & Qt.AltModifier):
                self.combo.hidePopup()
                return True
            if key in (Qt.Key_Return, Qt.Key_Enter) or (key == Qt.Key_Space and not self.search):
                self.choose(self.list.currentIndex())
                return True
            if key in (Qt.Key_Tab, Qt.Key_Backtab):
                self.combo.hidePopup()
                self.combo.focusNextPrevChild(key == Qt.Key_Tab and not event.modifiers() & Qt.ShiftModifier)
                return True
            if obj is self.search and key in (Qt.Key_Up, Qt.Key_Down, Qt.Key_PageUp, Qt.Key_PageDown):
                QApplication.sendEvent(self.list, event)
                return True
            self.list.viewport().update()
        return super().eventFilter(obj, event)

    def paintEvent(self, event):
        c = theme(self.combo)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        d = self.MARGIN
        r = QRectF(self.rect()).adjusted(d, d, -d, -d)
        p.setPen(Qt.NoPen)
        for radius in range(10, 0, -1):
            p.setBrush(QColor(2, 15, 18, int((11 - radius) * (1.8 if c.dark else .72))))
            p.drawRoundedRect(r.adjusted(-radius, -radius + 2, radius, radius + 2),
                              14 + radius, 14 + radius)
        path = QPainterPath()
        path.addRoundedRect(r, 14, 14)
        p.setClipPath(path)
        p.fillPath(path, QColor("#17272F" if c.dark else "#F1F8F6"))
        if self.backing is not None:
            p.setOpacity(.13 if c.dark else .15)
            p.drawImage(r, self.backing)
            p.setOpacity(1.)
        shine = QLinearGradient(r.topLeft(), r.bottomRight())
        shine.setColorAt(0, c.veil(17 if c.dark else 11))
        shine.setColorAt(1, c.veil(0))
        p.fillPath(path, shine)
