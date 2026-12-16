"""Menus and appearance panels live in the editor, without floating native windows."""
from weakref import ref

from PyQt5 import sip
from PyQt5.QtCore import QPoint, QRect, QRectF, Qt
from PyQt5.QtGui import QColor, QPainter, QPainterPath, QRegion
from PyQt5.QtWidgets import QGraphicsOpacityEffect, QLineEdit, QWidget

from controls import Combo
from harmonic_advice import get_chord_advice_data
from harmonic_matrix import ChordAdvicePopup
from option_menu import OptionMenu
from styles import animate, theme, transition


class InlineMenu(OptionMenu):
    """Use the desktop choice model, delegate and keyboard navigation in-place."""
    def __init__(self, combo, overlays):
        super().__init__(combo)
        self.overlays = overlays
        self.prior = None
        self.setParent(overlays.window, Qt.Widget)
        self.hide()
        self.setAttribute(Qt.WA_TranslucentBackground, False)
        self.setAttribute(Qt.WA_NoSystemBackground, False)
        self.setAutoFillBackground(False)
        self.fade = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self.fade)
        self.motion = transition(self, self.fade.setOpacity)
        combo.destroyed.connect(self.deleteLater)
        # A menu is a sibling of its owner's panel so it can paint outside
        # the panel. Either object can go away first during a preset reload.
        owner = ref(combo)
        def forget_menu():
            control = owner()
            if control is not None and not sip.isdeleted(control):
                control.menu = None
                control._open = False
        self.destroyed.connect(forget_menu)

    def _geometry(self):
        window = self.overlays.window
        anchor = self.combo.mapTo(window, QPoint())
        desired = super()._geometry().size()
        width = min(window.width(), desired.width())
        below = window.height() - anchor.y() - self.combo.height()
        above = anchor.y()
        up = below < desired.height() - 2 * self.MARGIN and above > below
        height = min(desired.height(), (above if up else below) + self.MARGIN - 3)
        x = min(window.width() - width, max(0, anchor.x() - self.MARGIN))
        y = (anchor.y() - height + self.MARGIN - 4 if up
             else anchor.y() + self.combo.height() - self.MARGIN + 4)
        return QRect(x, max(0, min(y, window.height() - height)), width, height)

    def _sample(self):
        window = self.overlays.window
        area = self.geometry().intersected(window.rect())
        if area.width() > 10 and area.height() > 10:
            self.backing = window.grab(area).toImage().scaled(
                max(2, area.width() // 25), max(2, area.height() // 25),
                Qt.IgnoreAspectRatio, Qt.SmoothTransformation)

    def reveal(self, keyboard):
        overlays = self.overlays
        overlays.close_menu()
        overlays.menu = self
        self.prior = overlays.window.focusWidget()
        self.is_dark = theme(self.combo).dark
        self.keyboard = keyboard
        if self.search:
            self.search.clear()
        self.model.invalidate()
        self.setGeometry(self._geometry())
        self._sample()
        current = self.model.mapFromSource(self.combo.model().index(self.combo.currentIndex(), 0))
        if not current.isValid():
            current = self.model.index(0, 0)
        self.list.setCurrentIndex(current)
        self.show()
        self.raise_()
        self.list.scrollToTop()
        self.list.scrollTo(current)
        (self.search or self.list).setFocus(Qt.PopupFocusReason)
        animate(self, self.motion, .80, 1., 95, self.fade.setOpacity)

    def hideEvent(self, event):
        if self.overlays.menu is self:
            self.overlays.menu = None
        if not sip.isdeleted(self.combo):
            super().hideEvent(event)
        if self.prior and not sip.isdeleted(self.prior) and self.prior.isVisible():
            self.prior.setFocus(Qt.PopupFocusReason)
        self.prior = None


class Panel(QWidget):
    """A local modal backdrop. The editor can keep polling MIDI while it is open."""
    def __init__(self, parent, dialog):
        super().__init__(parent)
        self.dialog = dialog
        self.setGeometry(parent.rect())
        dialog._native_frame = False
        dialog.setParent(self, Qt.Widget)
        dialog.setWindowModality(Qt.NonModal)
        dialog.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName(dialog.windowTitle())
        self.center()

    def center(self):
        self.setGeometry(self.parentWidget().rect())
        self.dialog.move(self.rect().center() - self.dialog.rect().center())
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.dialog.rect()), 15, 15)
        self.dialog.setMask(QRegion(path.toFillPolygon().toPolygon()))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(4, 11, 16, 135))
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        box = QRectF(self.dialog.geometry()).translated(0, 4)
        for margin in range(14, 0, -1):
            painter.setBrush(QColor(1, 9, 13, 15 - margin))
            painter.drawRoundedRect(box.adjusted(-margin, -margin, margin, margin),
                                    15 + margin, 15 + margin)

    def mousePressEvent(self, event):
        event.accept()


class InlineAdvice(ChordAdvicePopup):
    """Keep harmonic advice within the same input and paint surface."""
    def show_near_block(self, block):
        window = block.window()
        self.setParent(window, Qt.Widget)
        self.setAttribute(Qt.WA_TranslucentBackground, False)
        self.setAttribute(Qt.WA_NoSystemBackground, False)
        bounds = window.rect().adjusted(10, 10, -10, -10)
        anchor = QRect(block.mapTo(window, QPoint()), block.size())
        width = min(430, bounds.width())
        height = min(510, bounds.height(), max(230, self.content_lbl.heightForWidth(width - 54) + 116))
        x = max(bounds.left(), min(anchor.center().x() - width // 2, bounds.right() - width))
        y = anchor.top() - height - 8
        if y < bounds.top() and anchor.bottom() + height + 8 <= bounds.bottom():
            y = anchor.bottom() + 8
        self.setGeometry(x, max(bounds.top(), y), width, height)
        self.show()
        self.raise_()


class Overlays:
    def __init__(self, window):
        self.window, self.menu, self.panels = window, None, []

    def prepare(self, combo):
        if isinstance(combo, Combo) and combo.menu is None:
            combo.menu = InlineMenu(combo, self)

    def bind_advice(self, block):
        if not getattr(block, "_inline_advice", False):
            block.right_clicked.disconnect(block.parentWidget()._on_block_right_clicked)
            block.right_clicked.connect(self.show_advice)
            block._inline_advice = True

    def show_advice(self, block):
        matrix = block.parentWidget()
        current = matrix.active_advice_popup
        same = current and current.target_block is block
        self.window.harmony_panel.close_advice()
        data = get_chord_advice_data(block.mode_name, block.degree_idx)
        if same or not data:
            return
        popup = InlineAdvice(data, block.chord_name, block.roman, block.mode_name,
                             block, theme(block).dark, matrix)
        popup.closed.connect(matrix._on_popup_closed)
        matrix.active_advice_popup = popup
        popup.show_near_block(block)

    def close_menu(self):
        if self.menu is not None:
            menu, self.menu = self.menu, None
            if not sip.isdeleted(menu) and not sip.isdeleted(menu.combo):
                menu.combo.hidePopup()

    def outside_press(self, widget):
        deck = self.window.harmony_panel
        for row in [deck.main] + deck.rows:
            popup = row.active_advice_popup
            if (popup and widget is not popup and widget is not popup.target_block
                    and not popup.isAncestorOf(widget)):
                row.close_advice_popup()
        if not self.menu or self.menu is widget or self.menu.isAncestorOf(widget):
            return False
        origin = self.menu.combo
        same = origin is widget or (origin.isHidden() and origin.parentWidget() is widget)
        self.close_menu()
        return same

    def show(self, dialog, accept):
        self.close_menu()
        self.window.harmony_panel.close_advice()
        prior = self.window.focusWidget()
        panel = Panel(self.window, dialog)
        self.panels.append(panel)

        def finish(result):
            self.close_menu()
            if result:
                accept(dialog)
            if panel in self.panels:
                self.panels.remove(panel)
            panel.hide()
            panel.deleteLater()
            if prior and not sip.isdeleted(prior) and prior.isVisible():
                prior.setFocus(Qt.OtherFocusReason)
        dialog.finished.connect(finish)
        panel.show()
        panel.raise_()
        dialog.show()
        # QWidget children do not get QDialog's automatic size adjustment.
        # Include the painted header and the palette's captions in the fit.
        dialog.resize(dialog.size().expandedTo(dialog.minimumSizeHint()))
        panel.center()
        dialog.cancel_button.setFocus(Qt.OtherFocusReason)

    def resize(self):
        self.close_menu()
        if hasattr(self.window, "harmony_panel"):
            self.window.harmony_panel.close_advice()
        for panel in self.panels:
            panel.center()

    def key(self, key, mods):
        if self.menu:
            if key == Qt.Key_Escape:
                self.close_menu()
                return True
            return False
        if self.panels:
            panel = self.panels[-1]
            dialog = panel.dialog
            if key == Qt.Key_Escape:
                dialog.reject()
                return True
            if key in (Qt.Key_Tab, Qt.Key_Backtab):
                forward = key != Qt.Key_Backtab and not mods & Qt.ShiftModifier
                widget = self.window.focusWidget() or panel
                for _ in range(len(self.window.findChildren(QWidget)) + 2):
                    widget = widget.nextInFocusChain() if forward else widget.previousInFocusChain()
                    if (dialog.isAncestorOf(widget) and widget.isVisible() and widget.isEnabled()
                            and widget.focusPolicy() & Qt.TabFocus):
                        widget.setFocus(Qt.TabFocusReason if forward else Qt.BacktabFocusReason)
                        break
                return True
            if key in (Qt.Key_Enter, Qt.Key_Return) and isinstance(self.window.focusWidget(), QLineEdit):
                dialog.confirm_button.click()
                return True
        return False
