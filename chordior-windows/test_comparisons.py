"""Windows regression tests for dragging and playing independent harmony rows."""
import json
import math
from unittest.mock import patch

from test_support import DesktopTestCase
from PyQt5.QtCore import QEvent, QMimeData, QPoint, QPointF, Qt
from PyQt5.QtGui import (QDrag, QDragEnterEvent, QDragLeaveEvent, QDragMoveEvent,
                         QDropEvent, QMouseEvent)
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from chord_finder import ChordStudioMainWindow
from scale_ui import MAJOR, MINOR, SCALE_MIME, mode_ink, read_scale, scale_mime
from theory_engine import MODES, MODE_COLORS, NOTE_NAMES


def sector_position(wheel, sector, inner=False):
    a = math.radians(30 * sector - 90)
    r = wheel._radius() * (.54 if inner else .84)
    return QPoint(round(wheel.width() / 2 + r * math.cos(a)),
                  round(wheel.height() / 2 + r * math.sin(a)))


def move_pressed(widget, position):
    event = QMouseEvent(QEvent.MouseMove, QPointF(position), Qt.NoButton, Qt.LeftButton, Qt.NoModifier)
    QApplication.sendEvent(widget, event)


class ComparisonTests(DesktopTestCase):
    def setUp(self):
        super().setUp()
        self.win = ChordStudioMainWindow()
        self.win.resize(1440, 900)
        self.win.show()
        self.settle(15)
        self.deck = self.win.harmony_panel

    def tearDown(self):
        self.win.close()
        super().tearDown()

    def deliver(self, data):
        pos = self.deck.target.geometry().center()
        enter = QDragEnterEvent(pos, Qt.CopyAction, data, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(self.deck, enter)
        self.assertTrue(enter.isAccepted())
        self.assertTrue(self.deck.target.over)
        drop = QDropEvent(QPointF(pos), Qt.CopyAction, data, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(self.deck, drop)
        self.assertTrue(drop.isAccepted())
        self.assertFalse(self.deck.target.over)
        self.assertIsNone(self.deck.target.candidate)

    def test_drag_from_both_wheel_rings_keeps_reference(self):
        wheel = self.win.circle_widget
        before = self.win._selection_state()
        for i, inner, root in ((1, False, "G"), (0, True, "A"), (6, True, "D#/Eb")):
            source = sector_position(wheel, i, inner)
            with patch("circle_of_fifths.drag_scale") as start:
                QTest.mousePress(wheel, Qt.LeftButton, pos=source)
                move_pressed(wheel, source + QPoint(27, 20))
                QTest.mouseRelease(wheel, Qt.LeftButton, pos=source)
                start.assert_called_once_with(wheel, root, MINOR if inner else MAJOR)
                self.deliver(scale_mime(*start.call_args[0][1:]))
            self.assertEqual(self.win._selection_state(), before)
        self.assertEqual(len(self.deck.rows), 3)
        self.assertEqual([r.root_combo.currentData() for r in self.deck.rows], ["G", "A", "D#/Eb"])
        QTest.mouseClick(wheel, Qt.LeftButton, pos=sector_position(wheel, 2))
        self.assertEqual(self.win.current_scale_root, "D")
        self.assertEqual(self.deck.rows[0].root_combo.currentData(), "G")

    def test_whole_window_drag_routing_from_scale_to_studio(self):
        # Exercise Qt's child hit-testing and event propagation. Only the OS drag
        # loop is replaced so a test never moves the user's pointer.
        win, studio = self.win, self.win.prog_studio
        win.piano_view.set_active_indices([12, 16, 19, 23])
        accepted = []

        class RoutedDrag(QDrag):
            def exec_(drag, actions):
                dest, target = ((win, win.harmony_panel.target) if read_scale(drag.mimeData())
                                else (studio, studio.flow_widget))
                pos = target.mapTo(dest, target.rect().center())
                for kind in (QDragEnterEvent, QDragMoveEvent, QDropEvent):
                    point = QPointF(pos) if kind == QDropEvent else pos
                    event = kind(point, actions, drag.mimeData(), Qt.LeftButton, Qt.NoModifier)
                    QApplication.sendEvent(dest.windowHandle(), event)
                    accepted.append(event.isAccepted())
                    if not event.isAccepted():
                        return Qt.IgnoreAction
                return Qt.CopyAction

        def drag(source, pos):
            QTest.mousePress(source, Qt.LeftButton, pos=pos)
            move_pressed(source, pos + QPoint(35, 12))
            QTest.mouseRelease(source, Qt.LeftButton, pos=pos)
            self.settle()

        with patch("scale_ui.QDrag", RoutedDrag), patch("harmonic_matrix.QDrag", RoutedDrag):
            view = win.scales_list
            drag(view.viewport(), view.visualItemRect(view.item(3)).center())
            drag(win.circle_widget, sector_position(win.circle_widget, 7))
            self.assertEqual(accepted, [True] * 6)
            self.assertEqual(win.current_scale_root, "C")
            self.assertEqual([row.root_combo.currentData() for row in self.deck.rows], ["D", "C#/Db"])
            studio.show()
            self.settle()
            block = self.deck.rows[-1].blocks[0]
            drag(block, block.rect().center())
            self.assertEqual(accepted, [True] * 9)
            self.assertEqual(studio.get_progression_data()[0],
                             {"label": "Db Maj", "beats": 2, "notes": ["Db", "F", "Ab"]})
            self.assertEqual(win.current_scale_root, "C")

    def test_match_list_drag_and_keyboard_add_do_not_commit_preview(self):
        self.win.piano_view.set_active_indices([12, 16, 19, 23])
        view = self.win.scales_list
        before = self.win._selection_state()
        view.setFocus()
        item = view.item(1)
        data = item.data(Qt.UserRole)
        p = view.visualItemRect(item).center()
        with patch("analysis_views.drag_scale") as start:
            QTest.mousePress(view.viewport(), Qt.LeftButton, pos=p)
            move_pressed(view.viewport(), p - QPoint(45, 0))
            QTest.mouseRelease(view.viewport(), Qt.LeftButton, pos=p)
            start.assert_called_once_with(view, data["root"], data["mode"])
            self.deliver(scale_mime(*start.call_args[0][1:]))
        self.assertEqual(self.win._selection_state(), before)
        self.assertIsNone(self.win._preview)
        view.setCurrentRow(3)
        QTest.keyClick(view, Qt.Key_Return, Qt.ShiftModifier)
        self.assertEqual(self.deck.rows[1].root_combo.currentData(), "D")
        self.assertEqual(self.win._selection_state(), before)
        wheel = self.win.circle_widget
        wheel.setFocus()
        QTest.keyClick(wheel, Qt.Key_Down)
        QTest.keyClick(wheel, Qt.Key_Return, Qt.ShiftModifier)
        self.assertEqual(self.deck.rows[2].mode_combo.currentData(), MINOR)
        self.assertEqual(self.win._selection_state(), before)

    def test_cancelled_drag_clears_preview_without_changing_selection_or_history(self):
        win, deck = self.win, self.deck
        win.piano_view.set_active_indices([12, 16, 19, 23])
        before, history = win._selection_state(), list(win._undo)
        view = win.scales_list
        item = view.item(1)
        view.itemEntered.emit(item)
        self.settle(105)
        self.assertIsNotNone(win._preview)
        feedback = []

        class CancelledDrag(QDrag):
            def exec_(drag, actions):
                point = deck.target.mapTo(win, deck.target.rect().center())
                enter = QDragEnterEvent(point, actions, drag.mimeData(), Qt.LeftButton, Qt.NoModifier)
                QApplication.sendEvent(win.windowHandle(), enter)
                feedback.append((enter.isAccepted(), deck.target.over))
                QApplication.sendEvent(win.windowHandle(), QDragLeaveEvent())
                feedback.append((bool(deck.target.candidate), deck.target.over))
                return Qt.IgnoreAction

        pos = view.visualItemRect(item).center()
        with patch("scale_ui.QDrag", CancelledDrag):
            QTest.mousePress(view.viewport(), Qt.LeftButton, pos=pos)
            move_pressed(view.viewport(), pos + QPoint(38, 12))
            QTest.mouseRelease(view.viewport(), Qt.LeftButton, pos=pos)
        self.assertEqual(feedback, [(True, True), (True, False)])
        self.assertIsNone(deck.target.candidate)
        self.assertFalse(deck.rows)
        self.assertIsNone(win._preview)
        self.assertEqual(win._selection_state(), before)
        self.assertEqual(win._undo, history)

    def test_drops_over_existing_rows_append_and_reveal_the_newest_scale(self):
        win, deck = self.win, self.deck
        win.resize(1024, 670)
        win.clear_all_selection()
        deck.target.click()
        self.settle(10)
        self.assertEqual(deck.rows[0].root_combo.currentData(), "C")
        self.assertFalse(win.current_scale_root)
        for root in ("G", "D", "A", "E", "B"):
            for over_menu in (True, False):
                last = deck.rows[-1]
                child = last.mode_combo if over_menu else last.blocks[3]
                point = child.mapTo(win, child.rect().center())
                self.assertTrue(deck.scroll.rect().contains(deck.scroll.mapFrom(win, point)))
                data = scale_mime(root, MINOR)
                for kind in (QDragEnterEvent, QDragMoveEvent, QDropEvent):
                    coord = QPointF(point) if kind == QDropEvent else point
                    event = kind(coord, Qt.CopyAction, data, Qt.LeftButton, Qt.NoModifier)
                    QApplication.sendEvent(win.windowHandle(), event)
                    self.assertTrue(event.isAccepted(), (root, child, kind))
                self.settle(12)
                last = deck.rows[-1]
                self.assertEqual(last.root_combo.currentData(), root)
                bar = deck.scroll.verticalScrollBar()
                self.assertEqual(bar.value(), bar.maximum())
        self.assertEqual(len(deck.rows), 11)
        self.assertFalse(win.current_scale_root)
        self.assertEqual(deck.rows[0].mode_combo.currentData(), MAJOR)

    def test_played_flat_reference_round_trips_to_staff_and_studio(self):
        row = self.deck.add("Db", MAJOR)
        row.blocks[0].clicked.emit(row.blocks[0])
        self.win.save_full_ui_state()
        restored = ChordStudioMainWindow()
        try:
            self.assertEqual(restored.current_scale_root, "C")
            self.assertEqual(restored._selection_state(), self.win._selection_state())
            self.assertEqual(restored.staff.note_names[1], "Db")
            restored.add_current_to_progression()
            progression = restored.prog_studio.get_progression_data()
            self.assertEqual(set(progression[0]["notes"]), {"Db", "F", "Ab"})
            self.assertTrue(progression[0]["label"].startswith("Db Maj"))
        finally:
            restored.close()

    def test_depth_edit_play_advice_and_removal_are_independent(self):
        self.win.harmonic_matrix.depth_combo.setCurrentIndex(1)
        row = self.deck.add("Db", MAJOR)
        other = self.deck.add("A", MINOR, "9th")
        self.assertEqual(row.depth_combo.currentData(), "7th")
        self.assertEqual(row.blocks[0].chord_name, "Db Maj7")
        self.assertEqual(len(other.blocks[0].notes), 5)
        row.depth_combo.setCurrentIndex(0)
        self.assertEqual(self.deck.main.depth_combo.currentData(), "7th")
        self.assertEqual(len(row.blocks[0].notes), 3)
        QTest.mouseClick(row.blocks[0], Qt.LeftButton)
        self.assertTrue(self.channels.return_value.play_pcm_bytes.called)
        self.assertEqual(self.win.current_scale_root, "C")
        self.assertEqual(self.win.harmonic_matrix.root_combo.currentData(), "C")
        self.assertTrue(self.win.chord_display_label.text().startswith("Db Maj"))
        self.assertEqual(self.win.staff.note_names[1], "Db")
        self.assertEqual(self.win.harmonic_matrix.mode_combo.currentData(), MAJOR)
        self.assertTrue(row.blocks[0].is_highlighted)
        self.win.undo_selection()
        self.win.redo_selection()
        self.assertEqual(self.win.current_scale_root, "C")
        self.assertEqual(self.win.guitar_view.note_names[1], "Db")
        QTest.mouseClick(row.blocks[0], Qt.RightButton)
        self.assertTrue(row.active_advice_popup.isVisible())
        self.win.escape_selection()
        self.assertIsNone(row.active_advice_popup)
        row.root_combo.setCurrentIndex(row.root_combo.findData("E"))
        row.mode_combo.setCurrentIndex(2)
        self.assertEqual(self.win.current_scale_root, "C")
        self.assertEqual(other.root_combo.currentData(), "A")
        self.win.clear_all_selection()
        self.assertTrue(row.blocks and other.blocks)
        row.reset_button.click()
        self.assertEqual(self.deck.rows, [other])
        self.assertEqual(other.caption.text(), "对照 1")

    def test_comparisons_round_trip_without_following_primary(self):
        self.deck.add("F", MAJOR, "7th")
        self.deck.add("F", MAJOR, "9th")
        self.deck.add("A#/Bb", list(MODES)[10], "Triad")
        saved = self.deck.snapshot()
        self.win.on_circle_key_selected("D", True)
        self.win.toggle_theme()
        self.assertEqual(self.deck.snapshot(), saved)
        self.win.save_full_ui_state()
        restored = ChordStudioMainWindow()
        try:
            self.assertEqual(restored.harmony_panel.snapshot(), saved)
            self.assertEqual(restored.current_scale_root, "D")
            self.assertEqual(restored.current_scale_mode, MINOR)
            self.assertEqual(len(restored.harmony_panel.rows[-1].blocks), 5)
        finally:
            restored.close()

    def test_reference_difference_tracks_main_without_transposing(self):
        reference = self.deck.add("G", MAJOR)
        self.assertEqual(reference.scale_notes.names, ("G", "A", "B", "C", "D", "E", "F#"))
        self.assertEqual(reference.scale_notes.different, {6})
        self.win.on_circle_key_selected("F", False)
        self.assertEqual(reference.scale_notes.different, {6, 11})
        self.assertEqual(reference.root_combo.currentData(), "G")
        self.assertEqual(reference.mode_combo.currentData(), MAJOR)
        reference.mode_combo.setCurrentIndex(2)
        self.assertEqual(reference.scale_notes.different, set())
        self.win.clear_scale_selection()
        self.assertTrue(reference.scale_notes.names)
        self.assertFalse(reference.scale_notes.different)

    def test_small_window_pins_primary_and_scrolls_references(self):
        for root in NOTE_NAMES[:6]:
            self.deck.add(root, MAJOR)
        for width, height in ((940, 610), (1280, 720), (1440, 900), (1920, 1080)):
            self.win.resize(width, height)
            self.settle(12)
            self.assertEqual(self.win.width(), width)
            self.assertEqual(self.win.height(), height)
            scroll = self.deck.scroll
            self.assertGreater(scroll.verticalScrollBar().maximum(), 0)
            self.assertGreaterEqual(scroll.viewport().height(), self.deck.rows[0].height())
            last = self.deck.rows[-1]
            scroll.ensureWidgetVisible(last, 0, 0)
            self.settle()
            self.assertLessEqual(last.mapTo(scroll.viewport(), QPoint(0, last.height())).y(),
                                 scroll.viewport().height() + 1)
            self.assertTrue(self.deck.rect().contains(self.deck.main.geometry()))
            self.assertTrue(self.deck.rect().contains(self.deck.target.geometry()))
            self.assertGreaterEqual(self.win.guitar_view.height(), 103)
        for row in list(self.deck.rows):
            self.deck.remove(row)
        self.assertTrue(self.deck.scroll.isHidden())
        self.deck.target.click()
        self.assertEqual(self.deck.rows[0].mode_combo.currentData(), MAJOR)

    def test_reject_invalid_mime_and_saved_rows(self):
        self.assertIsNone(read_scale(QMimeData()))
        for bad in (b'\xff', b'0', b'[]', b'{"root":"D"}', b'["G","bad"]', b'["G",[]]', b'x' * 513):
            mime = QMimeData()
            mime.setData(SCALE_MIME, bad)
            self.assertIsNone(read_scale(mime))
        records = [None, [], {}, {"root": 8, "mode": "C"}, {"root": "C", "mode": []},
                   {"root": "A", "mode": MINOR, "depth": "bad"}, {"root": "E", "mode": MAJOR}]
        self.deck.restore(json.loads(json.dumps(records)))
        self.assertEqual(len(self.deck.rows), 1)

    def test_all_original_mode_hues_in_both_themes(self):
        from PyQt5.QtGui import QColor
        self.assertEqual(set(MODES), set(MODE_COLORS))
        for dark in (False, True):
            inks = [mode_ink(key, dark) for key in MODES]
            self.assertEqual(len(set(inks)), len(MODES))
            for key, ink in zip(MODES, inks):
                original = QColor(MODE_COLORS[key]).hslHue()
                self.assertLessEqual(abs(QColor(ink).hslHue() - original), 2)
