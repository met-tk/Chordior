"""Windows workflow and regression checks against real Qt widgets."""
import json
import math
from unittest.mock import patch

import numpy as np

from test_support import DesktopTestCase
from PyQt5.QtCore import QMimeData, QPoint, QPointF, Qt
from PyQt5.QtGui import QColor, QDropEvent, QPalette
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QAbstractButton, QApplication, QFileDialog

from audio_settings_dialog import AudioSettingsDialog, COORDINATED_PRESETS, CUSTOM
from audio_synth import SynthEngine, notes_to_piano_indices
from chord_finder import ChordStudioMainWindow, MAJOR, MINOR
from color_picker_dialog import StudioColorPickerDialog
from controls import Action, ICONS, NoteEditor
from notation import pitch_name, scale_spellings, staff_step
from preferences import settings_for
from presets_dialog import PROGRESSION_PRESETS, PresetsDialog, SavePresetDialog, _user_presets
from progression_studio import ProgressionStudioWidget
from theory_engine import (CIRCLE_OF_FIFTHS, CIRCLE_RELATIVE_MINORS, MODES, NOTE_NAMES,
                           analyze_chord_structure, note_name_to_pitch_class)


def key_at(piano, index):
    white, black = piano._get_key_rects()
    bounds = dict(white + black)[index]
    return QPoint(round(bounds.center().x()), round(bounds.height() * .78))


def fret_at(guitar, string, fret):
    nut, step, spacing, top = guitar._get_geometry()
    x = nut / 2 if fret == 0 else nut + step * (fret - .5)
    return QPoint(round(x), round(top + string * spacing))


def click(widget, pos):
    QTest.mouseClick(widget, Qt.LeftButton, Qt.NoModifier, pos)


class WorkspaceTests(DesktopTestCase):
    def setUp(self):
        super().setUp()
        self.window = ChordStudioMainWindow()
        self.window.resize(1320, 760)
        self.window.show()
        self.settle()

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        self.settle()
        super().tearDown()

    def test_click_piano_fretboard_and_inversion(self):
        w = self.window
        for index in (12, 16, 19, 23):
            click(w.piano_view, key_at(w.piano_view, index))
        self.assertEqual(w.chord_display_label.text(), "C Maj7")
        self.assertEqual(w.staff.indices, [12, 16, 19, 23])
        self.assertEqual(w.guitar_view.exact_active_indices, {12, 16, 19, 23})
        self.assertEqual(w.guitar_view.chord_root_pitch_class, 0)
        self.assertEqual(w.scales_tip_label.text(), "18")
        click(w.guitar_view, fret_at(w.guitar_view, 4, 3))
        click(w.guitar_view, fret_at(w.guitar_view, 1, 1))
        self.assertEqual(w.piano_view.get_active_indices(), [16, 19, 23, 24])
        self.assertEqual(w.chord_display_label.text(), "C Maj7 / E")
        self.assertEqual(w._analysis["inv"], 1)
        self.assertEqual(w.scales_list.item(0).data(Qt.UserRole)["degree"], "I")
        self.assertEqual(w.staff.indices, [16, 19, 23, 24])
        w.play_btn.click()
        self.assertTrue(self.channels.return_value.play_pcm_bytes.called)
        self.assertEqual(w.staff.sounding, (16, 19, 23, 24))

    def test_pitch_mapping_and_keyboard_at_every_position(self):
        w = self.window
        for idx in range(48):
            self.assertEqual(w.piano_view._hit_test(key_at(w.piano_view, idx)), idx)
        for string in range(6):
            for fret in range(22):
                pt = fret_at(w.guitar_view, string, fret)
                self.assertEqual(w.guitar_view._hit_test(pt), (string, fret))
        w.guitar_view.setFocus()
        w.guitar_view.cursor_cell = (0, 0)
        QTest.keyClick(w.guitar_view, Qt.Key_End)
        QTest.keyClick(w.guitar_view, Qt.Key_Return)
        QTest.keyClick(w.guitar_view, Qt.Key_Left)
        QTest.keyClick(w.guitar_view, Qt.Key_Return)
        self.assertEqual(w.piano_view.get_active_indices(), [48, 49])
        self.assertEqual(w.guitar_view.exact_active_indices, {48, 49})
        self.assertEqual(w.staff.indices, [48, 49])
        w.piano_view.setFocus()
        QTest.keyClick(w.piano_view, Qt.Key_Up)
        QTest.keyClick(w.piano_view, Qt.Key_Return)
        self.assertEqual(w.piano_view.get_active_indices(), [36, 48, 49])
        self.assertEqual(w._analysis["type"], "小二度")
        QTest.keyClick(w.piano_view, Qt.Key_Return)
        self.assertEqual(w.piano_view.get_active_indices(), [48, 49])

    def test_all_major_and_minor_sectors(self):
        w = self.window
        wheel = w.circle_widget
        for inner, keys in enumerate((CIRCLE_OF_FIFTHS, CIRCLE_RELATIVE_MINORS)):
            radius = wheel._radius() * (.54 if inner else .85)
            for sector, key in enumerate(keys):
                angle = math.radians(sector * 30 - 90)
                pos = QPoint(round(wheel.width()/2 + radius*math.cos(angle)),
                             round(wheel.height()/2 + radius*math.sin(angle)))
                click(wheel, pos)
                self.assertEqual(wheel.current_sector, sector)
                self.assertEqual(wheel.is_minor, bool(inner))
                self.assertEqual(w.current_scale_root, NOTE_NAMES[note_name_to_pitch_class(key)])
                self.assertEqual(w.current_scale_mode, MINOR if inner else MAJOR)
                self.assertEqual(len(w.current_scale_pitch_classes), 7)
                self.assertEqual(w.piano_view.scale_pitch_classes, w.guitar_view.scale_pitch_classes)
                self.assertEqual(w.harmonic_matrix.root_combo.currentData(), w.current_scale_root)
        wheel.setFocus()
        QTest.keyClick(wheel, Qt.Key_Up)
        QTest.keyClick(wheel, Qt.Key_Right)
        QTest.keyClick(wheel, Qt.Key_Return)
        self.assertEqual(w.current_scale_root, "C")

    def test_spelling_matches_the_selected_key_and_staff(self):
        w = self.window
        w.on_circle_key_selected("Db", False)
        w.harmonic_matrix.depth_combo.setCurrentIndex(1)
        w.piano_view.set_active_indices([13, 17, 20, 24])
        self.assertEqual(w.chord_display_label.text(), "Db Maj7")
        self.assertEqual(w.chord_notes_label.text().split(), ["Db3", "F3", "Ab3", "C4"])
        self.assertEqual(w.guitar_view.note_names, w.piano_view.note_names)
        self.assertEqual(w.harmonic_matrix.blocks[0].chord_name, "Db Maj7")
        self.assertEqual(w.staff.note_names[1], "Db")
        self.assertEqual(staff_step(13, w.staff.note_names), 8)
        gb = scale_spellings("F#/Gb", MAJOR)
        self.assertEqual(pitch_name(23, gb), "Cb4")
        self.assertEqual(staff_step(23, gb), 14)
        with patch("analysis_views._clef", return_value=None):
            self.assertFalse(w.staff.grab().isNull())

    def test_transient_preview_and_keyboard_commit(self):
        w = self.window
        w.piano_view.set_active_indices([12, 16, 19])
        before = w._selection_state()
        history = list(w._undo)
        view = w.scales_list
        w.focus_search()
        w.filter_edit.setText("G Ionian")
        self.assertEqual(view.count(), 1)
        item = view.item(0)
        view.itemEntered.emit(item)
        self.settle(105)
        self.assertIn(6, w.guitar_view.scale_pitch_classes)
        self.assertNotIn(5, w.piano_view.scale_pitch_classes)
        self.assertEqual(w._selection_state(), before)
        self.assertEqual(history, w._undo)
        view.clear_preview()
        self.assertIn(5, w.guitar_view.scale_pitch_classes)
        self.assertFalse(w._preview)
        QTest.keyClick(w.filter_edit, Qt.Key_Return)
        self.assertEqual(w.current_scale_root, "G")
        self.assertEqual(w._selection_state()[0], before[0])
        self.assertEqual(w.harmonic_matrix.blocks[3].roman, "IV")
        self.assertTrue(w.harmonic_matrix.blocks[3].is_highlighted)
        self.assertEqual(len(w._undo), len(history)+1)
        w.undo_selection()
        self.assertEqual(w._selection_state(), before)

    def test_keyboard_preview_restores_committed_mode_on_tab(self):
        w = self.window
        w.piano_view.set_active_indices([12, 16, 19, 23])
        view = w.scales_list
        view.setFocus(Qt.TabFocusReason)
        self.settle()
        self.assertTrue(view.hasFocus())
        self.assertEqual(view.currentRow(), 0)
        QTest.keyClick(view, Qt.Key_Down)
        self.settle(95)
        self.assertEqual(view.currentRow(), 1)
        self.assertIn(6, w.guitar_view.scale_pitch_classes)
        self.assertEqual(view.committed, ("C", MAJOR))
        QTest.keyClick(view, Qt.Key_Tab)
        self.settle()
        self.assertFalse(view.hasFocus())
        self.assertEqual(view.currentRow(), 0)
        self.assertEqual(w.circle_widget.mode, "自然大调")
        self.assertIn(5, w.piano_view.scale_pitch_classes)
        self.assertNotIn(6, w.guitar_view.scale_pitch_classes)
        self.assertEqual(w.harmonic_matrix.mode_combo.currentData(), MAJOR)
        view.setFocus(Qt.TabFocusReason)
        QTest.keyClick(view, Qt.Key_Down)
        QTest.keyClick(view, Qt.Key_Return)
        self.assertTrue(w.current_scale_mode.startswith("Lydian"))
        self.assertEqual(view.committed, ("C", w.current_scale_mode))

    def test_invalid_colour_keeps_input_until_corrected(self):
        picker = StudioColorPickerDialog(QColor("#112233"), self.window)
        picker.show()
        self.settle()
        editor = picker.hex_edit
        editor.setFocus()
        editor.selectAll()
        QTest.keyClicks(editor, "bad")
        QTest.keyClick(editor, Qt.Key_Tab)
        self.settle()
        self.assertEqual(editor.text(), "bad")
        self.assertTrue(editor.property("invalid"))
        self.assertIn("#RRGGBB", picker.validation.text())
        self.assertFalse(picker.confirm_button.isEnabled())
        picker.accept()
        self.assertTrue(picker.isVisible())
        editor.setFocus()
        editor.selectAll()
        QTest.keyClicks(editor, "#556677")
        self.assertEqual(picker.get_color().name(), "#556677")
        self.assertTrue(picker.confirm_button.isEnabled())
        self.assertFalse(editor.property("invalid"))
        rgb = picker.r_edit
        rgb.setFocus()
        rgb.selectAll()
        QTest.keyClicks(rgb, "300")
        self.assertTrue(rgb.property("invalid"))
        self.assertIn("255", picker.validation.text())
        rgb.selectAll()
        QTest.keyClicks(rgb, "255")
        self.assertEqual(picker.get_color().name(), "#ff6677")
        self.assertFalse(picker.validation.text())
        picker.close()

    def test_filter_empty_group_sort_and_escape(self):
        w = self.window
        w.focus_search()
        w.filter_edit.setText("B♭")
        self.assertEqual(w.scales_list.count(), len(MODES))
        w.filter_edit.setText("d")
        self.assertEqual(w.scales_list.count(), len(MODES))
        for i in range(w.scales_list.count()):
            self.assertEqual(w.scales_list.item(i).data(Qt.UserRole)["root"], "D")
        w.filter_edit.setText("not-a-mode")
        self.assertEqual(w.scales_tip_label.text(), "0")
        w._choose_first_result()
        self.assertEqual(w.current_scale_root, "C")
        w.escape_selection()
        self.assertTrue(w.filter_edit.isHidden())
        w.sort_btn.click()
        self.assertEqual(w.scales_list.sort_mode, 1)
        w.piano_view.set_active_indices(list(range(12)))
        self.assertEqual(w.scales_tip_label.text(), "0")
        self.assertFalse(w.current_scale_root)
        w.escape_selection()
        self.assertEqual(w.scales_tip_label.text(), "180")
        self.assertFalse(w.play_btn.isEnabled())

    def test_lookup_matrix_depth_advice_undo_redo(self):
        w = self.window
        w.root_combo.setCurrentIndex(w.root_combo.findData("C"))
        w.type_combo.setCurrentIndex(w.type_combo.findData("Maj7"))
        w.type_combo.activated[int].emit(w.type_combo.currentIndex())
        self.assertEqual(w._analysis["name"], "C Maj7")
        state = w._selection_state()
        m = w.harmonic_matrix
        m.depth_combo.setCurrentIndex(1)
        self.assertEqual(len(m.blocks), 7)
        self.assertTrue(m.blocks[0].is_highlighted)
        click(m.blocks[1], m.blocks[1].rect().center())
        self.assertEqual(w._analysis["name"], "D m7")
        QTest.mouseClick(m.blocks[1], Qt.RightButton)
        self.assertTrue(m.active_advice_popup.isVisible())
        w.escape_selection()
        self.assertIsNone(m.active_advice_popup)
        w.undo_btn.click()
        self.assertEqual(w._selection_state(), state)
        w.redo_btn.click()
        self.assertEqual(w._analysis["name"], "D m7")
        w.clear_btn.click()
        self.assertFalse(w.current_scale_root)
        self.assertFalse(w.piano_view.get_active_indices())
        w.undo_selection()
        self.assertEqual(w._analysis["name"], "D m7")
        self.assertEqual(w.current_scale_root, "C")

    def test_layout_bounds_and_view_shortcuts(self):
        w = self.window
        for width, height in ((940, 610), (960, 630), (1120, 680), (1280, 720), (1366, 768),
                              (1440, 900), (1920, 1080), (940, 900)):
            w.resize(width, height)
            self.settle()
            self.assertEqual(w.width(), width)
            self.assertEqual(w.height(), height)
            for obj in (w.toolbar, w.sidebar, w.stage, w.piano_view, w.guitar_view, w.staff,
                        w.circle_widget, w.scales_list, w.harmonic_matrix, w.play_btn):
                self.assertTrue(obj.parentWidget().rect().contains(obj.geometry()),
                                (width, height, type(obj), obj.parentWidget().rect(), obj.geometry()))
            self.assertGreaterEqual(w.guitar_view.height(), 144)
            self.assertGreaterEqual(w.circle_widget.height(), 212)
        for expected in (0, 1, 2):
            QTest.keyClick(w, Qt.Key_G, Qt.ControlModifier)
            self.assertEqual(w.current_view_mode, expected)
            self.assertEqual(w.piano_view.isVisible(), expected != 1)
            self.assertEqual(w.guitar_view.isVisible(), expected != 0)
        original = w.is_dark_theme
        QTest.keyClick(w, Qt.Key_D, Qt.ControlModifier)
        self.assertNotEqual(w.is_dark_theme, original)
        self.assertEqual(w.prog_studio.is_dark, w.is_dark_theme)

    def test_theme_state_and_profile_roundtrip(self):
        w = self.window
        w.toggle_theme()
        w.quick_timbre_combo.setCurrentIndex(2)
        w.quick_mode_combo.setCurrentIndex(1)
        w.volume_slider.setValue(31)
        w.update_instrument_view_mode(1)
        w.harmonic_matrix.depth_combo.setCurrentIndex(1)
        w.piano_view.set_active_indices([16, 19, 23, 24])
        w.add_current_to_progression()
        w.prog_studio.bpm_spin.setValue(137)
        w.prog_studio.loop_check.setChecked(False)
        w.prog_studio.close()
        w.save_full_ui_state()
        self.assertTrue((self.profile / "Chordior.ini").exists())
        restored = ChordStudioMainWindow()
        try:
            self.assertFalse(restored.is_dark_theme)
            self.assertEqual(restored._selection_state(), w._selection_state())
            self.assertEqual(restored.current_view_mode, 1)
            self.assertEqual(restored.play_settings["volume"], .31)
            self.assertEqual(restored.quick_mode_combo.currentData(), "Pop Strum")
            self.assertEqual(restored.quick_timbre_combo.currentData(), "Synth Pad")
            self.assertEqual(restored.harmonic_matrix.depth_combo.currentData(), "7th")
            self.assertEqual(restored.prog_studio.get_progression_data(), w.prog_studio.get_progression_data())
            self.assertEqual(restored.prog_studio.bpm_spin.value(), 137)
            self.assertFalse(restored.prog_studio.settings["loop"])
        finally:
            restored.close()

    def test_icon_only_controls_and_preferences(self):
        w = self.window
        w.prog_studio.load_preset_data(PROGRESSION_PRESETS[0])
        settings = AudioSettingsDialog(w.play_settings, w, True)
        picker = StudioColorPickerDialog(QColor("#008880"), settings, is_dark=True)
        presets = PresetsDialog(w.synth, w.prog_studio)
        save = SavePresetDialog(w.prog_studio.get_progression_data(), 120, w.prog_studio)
        settings.mode_combo.setCurrentIndex(2)
        self.assertFalse(settings.pattern_combo.isHidden())
        settings.pattern_combo.setCurrentIndex(2)
        settings.preset_combo.setCurrentIndex(1)
        self.assertEqual(settings.get_settings()["pattern"], "Up-Down")
        self.assertEqual(settings.get_settings()["piano_color_scheme"], list(COORDINATED_PRESETS.values())[1]["piano"])
        with patch.object(StudioColorPickerDialog, "getColor", return_value=QColor("#040506")):
            settings.swatches["piano", "white_chord_color"].click()
        self.assertEqual(settings.preset_combo.currentData(), CUSTOM)
        self.assertEqual(settings.get_settings()["piano_color_scheme"]["white_chord_color"], "#040506")
        picker._on_hex_text_edited("#112233")
        self.assertEqual(picker.get_color().getRgb()[:3], (17, 34, 51))
        picker._on_hex_text_edited("123z")
        self.assertFalse(picker.confirm_button.isEnabled())
        picker.orig_block.click()
        self.assertEqual(picker.get_color().name(), "#008880")
        self.assertGreater(len(w.findChildren(Action)), 60)
        for button in w.findChildren(QAbstractButton):
            if not isinstance(button, Action):
                # Qt supplies private popup scroll buttons and header corner buttons.
                self.assertFalse(button.text(), button)
                continue
            self.assertIn(button.icon_name, ICONS)
            self.assertFalse(button.text())
            self.assertTrue(button.accessibleName())
            self.assertTrue(button.toolTip())
            self.assertTrue(button.focusPolicy() & Qt.TabFocus)
        for dialog in (save, presets, picker, settings):
            dialog.close()



class StudioTests(DesktopTestCase):
    def setUp(self):
        super().setUp()
        self.synth = SynthEngine()
        self.studio = ProgressionStudioWidget(self.synth)
        self.studio.show()
        self.settle()

    def tearDown(self):
        self.studio.close()
        self.studio.deleteLater()
        self.synth.close()
        self.settle()
        super().tearDown()

    def test_batch_history_beats_and_preview(self):
        studio, flow = self.studio, self.studio.flow_widget
        calls = []
        studio.preview_chord_requested.connect(lambda notes, name: calls.append((notes, name)))
        studio.add_chord(["C", "E", "G"], "C Maj")
        studio.load_preset_data(PROGRESSION_PRESETS[0])
        self.assertEqual(len(studio.undo_stack), 3)
        self.assertEqual(studio.bpm_spin.value(), PROGRESSION_PRESETS[0]["bpm"])
        self.assertEqual(studio.get_progression_data(), PROGRESSION_PRESETS[0]["chords"])
        studio.undo()
        self.assertEqual(len(flow.blocks), 1)
        studio.redo()
        flow.blocks[0].beats_combo.setCurrentIndex(3)
        self.assertEqual(flow.blocks[0].beats, 4)
        studio.undo()
        self.assertEqual(flow.blocks[0].beats, 2)
        first = flow.blocks[0]
        QTest.keyClick(first, Qt.Key_Return)
        self.assertEqual(calls[-1], (first.notes, first.label_edit.text()))
        QTest.keyClick(first, Qt.Key_Right, Qt.AltModifier)
        self.assertIs(flow.blocks[1], first)
        studio.undo()
        self.assertEqual(flow.blocks[0].get_data(), PROGRESSION_PRESETS[0]["chords"][0])
        before = studio.get_progression_data()
        for item in flow.blocks[1:4]:
            item.set_selected(True)
        flow.delete_selection()
        self.assertEqual(len(flow.blocks), len(before) - 3)
        studio.undo()
        self.assertEqual(studio.get_progression_data(), before)
        studio.clear_btn.click()
        self.assertFalse(flow.blocks)
        self.assertFalse(studio.export_midi_btn.isEnabled())
        studio.undo()
        self.assertEqual(studio.get_progression_data(), before)

    def test_preset_tab_order_and_placeholder_palette(self):
        s = self.studio
        s.apply_theme(False)
        s.add_chord(["C", "E", "G"], "C Maj")
        self.assertFalse(s.flow_widget.focusPolicy() & Qt.TabFocus)
        editor = SavePresetDialog(s.get_progression_data(), 120, s)
        editor.show()
        self.settle()
        note = editor.desc_edit
        self.assertIsInstance(note, NoteEditor)
        self.assertTrue(note.tabChangesFocus())
        note.setFocus()
        QTest.keyClick(note, Qt.Key_Tab)
        self.assertTrue(editor.cancel_button.hasFocus())
        QTest.keyClick(editor.cancel_button, Qt.Key_Tab)
        self.assertTrue(editor.confirm_button.hasFocus())
        QTest.keyClick(editor.confirm_button, Qt.Key_Backtab, Qt.ShiftModifier)
        QTest.keyClick(editor.cancel_button, Qt.Key_Backtab, Qt.ShiftModifier)
        self.assertTrue(note.hasFocus())
        self.assertEqual(note.toPlainText(), "")
        editor.close()
        library = PresetsDialog(self.synth, s)
        library.show()
        self.settle()
        for field in (library.search, note):
            color = field.palette().color(QPalette.PlaceholderText)
            self.assertEqual(color.name(), "#365359")
            self.assertEqual(color.alpha(), 255)
        library.close()

    def test_clipboard_drop_transpose_and_export(self):
        studio, flow = self.studio, self.studio.flow_widget
        mime = QMimeData()
        mime.setData("application/x-chord-item", json.dumps(PROGRESSION_PRESETS[0]["chords"][0]).encode())
        drop = QDropEvent(QPointF(22, 26), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
        flow.dropEvent(drop)
        self.assertTrue(drop.isAccepted())
        self.assertEqual(len(flow.blocks), 1)
        flow.blocks[0]._transpose(1)
        self.assertEqual(flow.blocks[0].notes, ["F#/Gb", "A#/Bb", "C#/Db"])
        self.assertEqual(flow.blocks[0].label_edit.text(), "F#/Gb Maj")
        flow.blocks[0]._transpose(-1)
        self.assertEqual(flow.blocks[0].label_edit.text(), "F Maj")
        with patch.object(QApplication, "clipboard") as clipboard:
            mock = clipboard.return_value
            flow.blocks[0].set_selected(True)
            QTest.keyClick(flow, Qt.Key_C, Qt.ControlModifier)
            mock.mimeData.return_value = mock.setMimeData.call_args[0][0]
            QTest.keyClick(flow, Qt.Key_V, Qt.ControlModifier)
            self.assertEqual(len(flow.blocks), 2)
            studio.export_text_btn.click()
            score = mock.setText.call_args[0][0]
            self.assertIn("F Maj", score)
            self.assertIn("120", score)
        path = self.profile / "和弦测试.mid"
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), "")):
            studio.export_midi_btn.click()
        raw = path.read_bytes()
        self.assertTrue(raw.startswith(b"MThd"))
        self.assertTrue(raw.endswith(b"\x00\xff\x2f\x00"))
        self.assertEqual(raw.count(b"\x90"), 6)
        before = studio.get_progression_data()
        invalid = QMimeData()
        invalid.setData("application/x-chord-item", b'{"notes":["nope"]}')
        reject = QDropEvent(QPointF(10, 20), Qt.CopyAction, invalid, Qt.LeftButton, Qt.NoModifier)
        flow.dropEvent(reject)
        self.assertFalse(reject.isAccepted())
        self.assertEqual(before, studio.get_progression_data())

    def test_playback_ends_hides_or_empties_cleanly(self):
        s = self.studio
        s.bpm_spin.setValue(900)
        self.assertEqual(s.bpm_spin.value(), 300)
        s.bpm_spin.setValue(0)
        self.assertEqual(s.bpm_spin.value(), 20)
        s.bpm_spin.setValue(120)
        s.add_chord(["D", "F", "A"], "D min", 3)
        s.loop_check.setChecked(False)
        s.toggle_play()
        self.assertTrue(s.is_playing)
        self.assertTrue(s.flow_widget.blocks[0].active_playing)
        self.assertEqual(s.play_timer.interval(), 1500)
        s.play_step()
        self.assertFalse(s.is_playing)
        self.assertFalse(s.play_timer.isActive())
        s.loop_check.setChecked(True)
        s.toggle_play()
        s.play_step()
        self.assertTrue(s.is_playing)
        s.hide()
        self.assertFalse(s.play_timer.isActive())
        self.assertTrue(self.channels.return_value.stop.called)
        s.show()
        s.toggle_play()
        s.flow_widget.remove_block(s.flow_widget.blocks[0])
        self.assertFalse(s.is_playing)
        self.assertFalse(s.play_timer.isActive())

    def test_user_presets_and_audition(self):
        studio = self.studio
        for i in (0, 1):
            data = PROGRESSION_PRESETS[i]["chords"]
            editor = SavePresetDialog(data, 120, studio)
            editor.name_edit.setText("同名测试")
            editor.desc_edit.setPlainText(str(i))
            editor.on_save()
            self.assertEqual(editor.result(), editor.Accepted)
        library = PresetsDialog(self.synth, studio)
        library.search.setText("同名")
        self.assertEqual(library.list_widget.count(), 3)
        library.list_widget.setCurrentRow(2)
        library._change_user(library.list_widget.currentItem(), "第二条")
        self.assertEqual([item["desc"] for item in _user_presets()], ["0", "第二条"])
        library._change_user(library.list_widget.currentItem())
        self.assertEqual([item["desc"] for item in _user_presets()], ["0"])
        library.audition_preset()
        self.assertTrue(library.audition_timer.isActive())
        self.assertTrue(self.channels.return_value.play_pcm_bytes.called)
        library.search.setText("爵士")
        self.assertFalse(library.audition_timer.isActive())
        library.load_preset_requested.connect(studio.load_preset_data)
        expected = library._current()["chords"]
        library.load_preset()
        self.assertEqual(studio.get_progression_data(), expected)
        self.assertFalse(library.is_auditioning)

    def test_old_profile_and_corrupt_data_are_preserved(self):
        old = settings_for("ChordStudioApp", "ChordStudio")
        old.setValue("user_progression_presets", json.dumps([PROGRESSION_PRESETS[0]]))
        old.sync()
        self.assertEqual(_user_presets(), [PROGRESSION_PRESETS[0]])
        store = settings_for("ChordStudioPro")
        store.setValue("user_progression_presets", "bad data")
        store.sync()
        library = PresetsDialog(self.synth, self.studio)
        self.assertIsNotNone(library._current())
        editor = SavePresetDialog(PROGRESSION_PRESETS[0]["chords"], 120, self.studio)
        editor.on_save()
        self.assertTrue(editor.status.text())
        self.assertEqual(store.value("user_progression_presets"), "bad data")


class SoundTests(DesktopTestCase):
    def test_volume_is_applied_to_cached_notes_and_mute(self):
        synth = SynthEngine()
        self.addCleanup(synth.close)
        submit = self.channels.return_value.play_pcm_bytes
        for timbre in ("Grand Piano", "Pure Sine", "Electric Piano", "Synth Pad", "Nylon Guitar"):
            for level in (1., .85, .04, .6):
                synth.play_single_key(24, {"volume": level, "timbre": timbre})
                samples = np.frombuffer(submit.call_args[0][0], dtype=np.int16).reshape((-1, 2))
                if level == 1.:
                    reference = samples.astype(float)
                    self.assertGreater(np.max(np.abs(reference)), 1000)
                    self.assertLess(np.max(np.abs(reference)), 32767)
                    stereo = timbre in ("Grand Piano", "Synth Pad")
                    self.assertEqual(stereo, not np.array_equal(samples[:, 0], samples[:, 1]))
                np.testing.assert_allclose(samples, reference * level, atol=1)
        self.assertEqual(synth._tone.cache_info().hits, 15)
        count = submit.call_count
        synth.play_single_key(24, {"volume": 0})
        synth.play_chord([0, 4, 7], {"volume": 0})
        self.assertEqual(submit.call_count, count)

    def test_stop_and_supersede_delayed_notes(self):
        synth = SynthEngine()
        self.addCleanup(synth.close)
        notes = []
        synth.notes_played.connect(notes.append)
        options = {"mode": "Arpeggio", "pattern": "Down", "speed": .05}
        synth.play_chord([12, 16, 19], options)
        self.assertEqual(notes, [(19,)])
        synth.stop()
        self.settle(125)
        self.assertEqual(notes, [(19,)])
        synth.play_chord([12, 16, 19], {"mode": "Pop Strum"})
        synth.play_chord([24, 28], {"mode": "Simultaneous"})
        self.settle(95)
        self.assertEqual(notes, [(19,), (12,), (24, 28)])
        synth.play_chord([12, 16, 19], dict(options, pattern="Up-Down"))
        self.settle(230)
        self.assertEqual(notes[-4:], [(12,), (16,), (19,), (16,)])
        synth.play_chord([12, 16, 19], options)
        synth.close()
        self.settle(105)
        self.assertEqual(notes[-1], (19,))
        self.assertFalse(synth._timer.isActive())

    def test_enharmonic_and_large_voicing(self):
        for a, b in [("Gb/F#", "F#/Gb"), ("B♭", "A#"), ("E♭/D♯", "D#"), ("Db", "C#")]:
            self.assertEqual(note_name_to_pitch_class(a), note_name_to_pitch_class(b))
        self.assertEqual(analyze_chord_structure([0, 12, 16])["type"], "大三度")
        self.assertEqual({i % 12 for i in notes_to_piano_indices(NOTE_NAMES)}, set(range(12)))
        self.assertTrue(notes_to_piano_indices(["C", "E", "G"], step_count=4, contraction_interval=0))
