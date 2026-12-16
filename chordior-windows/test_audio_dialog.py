"""Exercise audio settings without opening a real MIDI device or audio channel."""
from unittest.mock import Mock, patch

from test_support import DesktopTestCase
from PyQt5.QtCore import QObject, Qt, pyqtSignal
from PyQt5.QtTest import QSignalSpy, QTest
from PyQt5.QtWidgets import QWidget

from audio_settings_dialog import AudioSettingsDialog, TIMBRES, update_timbre_tip


class SilentEngine(QObject):
    error_occurred = pyqtSignal(str)

    def __init__(self, parent):
        super().__init__(parent)
        self.play_chord = Mock()
        self.stop = Mock()


class AudioDialogTests(DesktopTestCase):
    def setUp(self):
        super().setUp()
        self.owner = QWidget()
        self.owner.synth = self.synth = SilentEngine(self.owner)
        self.owner.piano_view = Mock()
        self.owner.piano_view.get_active_indices.return_value = []
        self.inputs = self._patch(patch("midi_input.input_names", return_value=["USB", "Studio Piano"]))

    def dialog(self, **settings):
        dialog = AudioSettingsDialog(settings, self.owner, True)
        dialog.show()
        self.settle()
        return dialog

    def test_timbres_and_velocity_preserve_existing_preferences(self):
        self.assertEqual([data for _, data in TIMBRES],
                         ["Grand Piano", "Electric Piano", "Synth Pad", "Nylon Guitar", "Pure Sine"])
        d = self.dialog(timbre="Pure Sine")
        self.assertEqual(d.get_settings()["timbre"], "Pure Sine")
        self.assertTrue(d.midi_row.isVisible())
        self.assertEqual(d.get_settings()["velocity"], 84)
        for value, expected in ((0, 1), (102, 102), (128, 127)):
            d.velocity_slider.setValue(value)
            self.assertEqual(d.get_settings()["velocity"], expected)
            self.assertEqual(d.velocity_label.text(), str(expected))
        d.timbre_combo.setCurrentIndex(d.timbre_combo.findData("Nylon Guitar"))
        d.preview_btn.click()
        self.synth.play_chord.assert_called_once_with([12, 16, 19, 23], d.get_settings())
        d.reject()
        self.assertEqual(self.synth.stop.call_count, 2)
        self.assertEqual(d.settings, {"timbre": "Pure Sine"})

    def test_dropdown_groups_and_recording_credits_follow_selected_timbre(self):
        d = self.dialog()
        combo = d.timbre_combo
        self.assertEqual([combo.itemData(i, Qt.UserRole + 1) for i in range(combo.count())],
                         ["实录"] * 4 + ["参考音"])
        self.assertIn("Alexander Holm", combo.toolTip())
        self.assertIn("SalamanderGrandPiano", combo.toolTip())
        combo.setCurrentIndex(1)
        self.assertIn("Jeffrey Learman", combo.toolTip())
        self.assertIn("github.com/sfzinstruments/jlearman.jRhodes3d", combo.toolTip())
        self.assertIn("CC BY 4.0", combo.toolTip())
        combo.blockSignals(True)
        combo.setCurrentIndex(3)
        combo.blockSignals(False)
        update_timbre_tip(combo)
        self.assertIn("FreePats", combo.toolTip())
        combo.setCurrentIndex(4)
        self.assertNotIn("FreePats", combo.toolTip())

    def test_preview_uses_selected_notes_independently_of_input(self):
        d = self.dialog(midi_input_device="Studio Piano", midi_input_channel=7)
        changes = QSignalSpy(d.input_changed)
        self.owner.piano_view.get_active_indices.return_value = [9, 12, 16]
        d.preview_btn.click()
        self.synth.play_chord.assert_called_once_with([9, 12, 16], d.get_settings())
        d.timbre_combo.setCurrentIndex(3)
        self.assertEqual(self.synth.stop.call_count, 2)
        self.assertEqual(d.get_settings()["midi_input_device"], "Studio Piano")
        self.assertEqual(d.get_settings()["midi_input_channel"], 7)
        self.assertEqual(len(changes), 0)
        d.preview_btn.click()
        d.accept()
        self.assertEqual(self.synth.stop.call_count, 4)

    def test_legacy_output_preferences_do_not_open_an_input(self):
        d = self.dialog(timbre="External MIDI", midi_device="USB", midi_channel=9)
        settings = d.get_settings()
        self.assertEqual(settings["timbre"], "Grand Piano")
        self.assertNotIn("midi_device", settings)
        self.assertNotIn("midi_channel", settings)
        self.assertEqual(settings["midi_input_device"], "")
        self.assertEqual(settings["midi_input_channel"], 0)
        self.assertEqual(d.midi_device_combo.currentIndex(), 0)
        self.assertEqual(d.midi_channel_combo.count(), 17)
        self.assertEqual([d.midi_channel_combo.itemData(i) for i in range(17)], list(range(17)))
        self.inputs.assert_called_once_with()

    def test_no_automatic_connection_when_keyboard_appears(self):
        self.inputs.return_value = []
        d = self.dialog(midi_input_channel=99)
        changes = QSignalSpy(d.input_changed)
        self.assertTrue(d.midi_device_combo.isEnabled())
        self.assertTrue(d.preview_btn.isEnabled())
        self.assertEqual(d.midi_device_combo.count(), 1)
        self.assertEqual(d.midi_channel_combo.currentData(), 0)
        self.assertTrue(d.refresh_btn.accessibleName())
        self.assertTrue(d.refresh_btn.toolTip())
        self.assertFalse(d.refresh_btn.text())
        self.inputs.return_value = ["USB"]
        QTest.keyClick(d.refresh_btn, Qt.Key_Return)
        self.assertEqual(list(changes), [["", 0]])
        self.assertEqual(d.get_settings()["midi_input_device"], "")
        QTest.keyClick(d.midi_device_combo, Qt.Key_Down)
        d.midi_channel_combo.setCurrentIndex(16)
        self.assertEqual(list(changes), [["", 0], ["USB", 0], ["USB", 16]])

    def test_mouse_selects_and_disconnects_input_from_custom_menu(self):
        d = self.dialog()
        combo = d.midi_device_combo
        changes = QSignalSpy(d.input_changed)
        for row, device in ((2, "Studio Piano"), (0, "")):
            QTest.mouseClick(combo, Qt.LeftButton)
            self.settle()
            menu = combo.menu
            self.assertTrue(menu.isVisible())
            self.assertEqual(menu.model.rowCount(), 3)
            index = menu.model.index(row, 0)
            self.assertEqual(index.data(Qt.UserRole), device)
            QTest.mouseClick(menu.list.viewport(), Qt.LeftButton, pos=menu.list.visualRect(index).center())
            self.settle()
            self.assertFalse(menu.isVisible())
            self.assertEqual(d.get_settings()["midi_input_device"], device)
        self.assertEqual(list(changes), [["Studio Piano", 0], ["", 0]])

    def test_refresh_keeps_offline_port_and_emits_once_per_attempt(self):
        d = self.dialog(midi_input_device="USB", midi_input_channel=9)
        changes = QSignalSpy(d.input_changed)
        self.inputs.return_value = ["Studio Piano"]
        QTest.mouseClick(d.refresh_btn, Qt.LeftButton)
        self.assertEqual(d.midi_device_combo.currentData(), "USB")
        self.assertIn("离线", d.input_status.text())
        self.assertTrue(d.preview_btn.isEnabled())
        self.assertEqual(d.input_status.tone, "danger")
        self.inputs.return_value.append("USB")
        d.input_changed.connect(lambda *_: d.set_input_status("已连接"))
        d.refresh_btn.click()
        self.assertEqual(list(changes), [["USB", 9], ["USB", 9]])
        self.assertEqual(d.midi_device_combo.currentData(), "USB")
        self.assertEqual(d.input_status.text(), "已连接")
        self.assertNotEqual(d.input_status.tone, "danger")

    def test_input_activity_is_transient_and_keeps_preview_velocity_and_geometry(self):
        d = self.dialog(midi_input_device="USB", velocity=42)
        d.set_input_status("已连接")
        self.settle()
        widgets = (d, d.input_status, d.input_note, d.refresh_btn, d.midi_device_combo)
        geometries = [w.geometry() for w in widgets]
        for pitch, velocity, label in ((0, 1, "C-1"), (60, 86, "C4"), (61, 99, "C#4"), (127, 127, "G9")):
            d.show_input_note(pitch, velocity)
            self.settle()
            self.assertEqual(d.input_note.text().replace(" ", ""), f"{label}·{velocity}")
            self.assertEqual([w.geometry() for w in widgets], geometries)
            self.assertEqual(d.get_settings()["velocity"], 42)
        d._note_timer.start(1)
        self.settle(20)
        self.assertFalse(d.input_note.text())
        self.assertEqual(d.input_status.text(), "已连接")
        d.show_input_note(72, 120)
        d.midi_device_combo.setCurrentIndex(0)
        self.assertFalse(d.input_note.text())
        self.synth.play_chord.assert_not_called()

    def test_failed_preview_is_independent_of_input_errors(self):
        d = self.dialog(midi_input_device="USB")
        d.set_input_status("输入设备已被占用", error=True)
        self.synth.play_chord.side_effect = lambda *_: self.synth.error_occurred.emit("音频不可用")
        d.preview_btn.click()
        self.assertEqual(d.status_label.text(), "音频不可用")
        self.assertEqual(d.status_label.tone, "danger")
        self.synth.play_chord.side_effect = None
        d.preview_btn.click()
        self.assertEqual(d.status_label.tone, "muted")
        self.assertEqual(d.input_status.text(), "输入设备已被占用")
        self.assertEqual(d.input_status.toolTip(), d.input_status.text())
        self.assertEqual(d.input_status.tone, "danger")
        d.reject()
        self.synth.error_occurred.emit("其他声音")
        self.assertFalse(d.status_label.text())

    def test_dense_midi_and_arpeggio_layout_fits(self):
        d = self.dialog(mode="Arpeggio", midi_input_channel=16,
                        midi_input_device="A very long MIDI keyboard device name")
        for width in (720, 806):
            d.resize(width, 526)
            self.settle()
            self.assertEqual(d.width(), width)
            self.assertLessEqual(d.height(), 560)
            self.assertTrue(d.pattern_combo.isVisible())
            for control in (d.midi_device_combo, d.midi_channel_combo, d.refresh_btn, d.input_note,
                            d.input_status, d.interval_combo, d.confirm_button):
                self.assertTrue(control.isVisible())
                self.assertTrue(control.parentWidget().rect().contains(control.geometry()))
            self.assertFalse(d.input_note.geometry().intersects(d.refresh_btn.geometry()))
            self.assertFalse(d.input_note.geometry().intersects(d.input_status.geometry()))
            self.assertGreaterEqual(d.midi_device_combo.width(), 130)
            self.assertFalse(d.grab().isNull())
