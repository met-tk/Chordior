"""Exercise the complete keyboard path without opening a user's MIDI or audio ports."""
from unittest.mock import patch

from test_support import DesktopTestCase
from PyQt5.QtCore import QTimer, Qt
from PyQt5.QtTest import QTest

import midi_input
from chord_finder import ChordStudioMainWindow
from preferences import settings_for
from test_midi_input import _FakeInput


class KeyboardWorkspaceTests(DesktopTestCase):
    def setUp(self):
        super().setUp()
        self.api = _FakeInput()
        self._patch(patch.object(midi_input, "_winmm", self.api))
        self.w = ChordStudioMainWindow()
        self.w.resize(1320, 760)
        self.w.show()
        self.addCleanup(self.w.close)
        self.settle()

    def connect(self, device="USB Keys", channel=0):
        self.w.play_settings.update(midi_input_device=device, midi_input_channel=channel)
        self.w._connect_input(device, channel)

    def send(self, *messages):
        for message in messages:
            self.api.send(*message)
        self.settle(35)

    def test_midi_tracks_voicing_without_losing_manual_notes_or_scale(self):
        w = self.w
        self.assertEqual(self.api.calls, [])
        self.connect()
        w.piano_view.set_active_indices([12, 16, 19])
        before = w._selection_state(), list(w._undo), list(w._redo)
        with patch.object(w.synth, "play_input_note") as play:
            self.send((0x90, 60, 64), (0x90, 64, 85), (0x90, 67, 101), (0x90, 71, 55))
            self.assertEqual(w.chord_display_label.text(), "C Maj7")
            self.assertEqual(w.piano_view.get_active_indices(), [24, 28, 31, 35])
            self.assertEqual(w.staff.indices, [24, 28, 31, 35])
            self.assertEqual(w.guitar_view.exact_active_indices, {24, 28, 31, 35})
            self.assertEqual(w.scales_list.count(), 18)
            self.assertEqual(play.call_count, 4)
            self.assertEqual(play.call_args[0][:2], (71, 55))
            self.send((0x80, 60), (0x80, 71), (0x90, 72, 89))
            self.assertEqual(w._analysis["inv"], 1)
            self.assertEqual(w._analysis["bass"], "E")
            self.send((0xB0, 64, 127), (0x80, 64), (0x80, 67), (0x90, 72, 0))
            self.assertEqual(w.piano_view.get_active_indices(), [28, 31, 36])
            self.send((0xB0, 64, 0))
            self.assertEqual(w.piano_view.get_active_indices(), [12, 16, 19])
            self.assertEqual(w._analysis["name"], "C Maj")
            self.send((0x90, 61, 82))
            self.assertEqual(w.current_scale_root, "C")
            self.send((0x80, 61))
            self.assertEqual(before, (w._selection_state(), w._undo, w._redo))

    def test_muted_keys_outside_piano_range_and_disconnect(self):
        w = self.w
        w.volume_slider.setValue(0)
        self.connect(channel=3)
        self.send((0x90, 48, 99), (0x92, 28, 98), (0x92, 91, 86))
        self.assertEqual(w.piano_view.get_active_indices(), [-8, 55])
        self.assertEqual(w.piano_view._input_keys, {4, 43})
        self.assertEqual(w.staff.indices, [-8, 55])
        self.assertIn("E1", w.chord_notes_label.text())
        self.assertIn("G6", w.chord_notes_label.text())
        self.assertIsNone(w.synth._input.handle)
        self.api.devices.remove("USB Keys")
        w.midi_input._watch.timeout.emit()
        self.settle(25)
        self.assertFalse(w.piano_view.get_active_indices())
        self.assertIn("断开", w.input_btn.toolTip())
        self.assertEqual(w.input_btn.kind, "danger")

    def test_keyboard_drives_real_sampler_with_selected_timbre(self):
        w = self.w
        self.connect()
        w.quick_timbre_combo.setCurrentIndex(w.quick_timbre_combo.findData("Nylon Guitar"))
        with patch.object(w.synth.bank, "read", wraps=w.synth.bank.read) as read:
            self.send((0x90, 60, 72))
            read.assert_called_once_with("Nylon Guitar", 60, 1)
            self.assertTrue(w.synth._input.render(4410).any())
            self.send((0x80, 60))
        self.assertFalse(w.piano_view.input_indices)

    def test_settings_preview_cancel_confirm_and_restart(self):
        w = self.w
        self.connect()
        results = []

        def audition():
            d = w._input_dialog
            results.append(d.input_status.text())
            d.midi_device_combo.setCurrentIndex(d.midi_device_combo.findData("键盘"))
            d.midi_channel_combo.setCurrentIndex(d.midi_channel_combo.findData(3))
            d.timbre_combo.setCurrentIndex(d.timbre_combo.findData("Electric Piano"))
            self.api.send(0x92, 61, 116)
            self.settle(25)
            results.append((d.input_note.text(), w.midi_input.channel, w.midi_input.device))
            d.reject()

        with patch.object(w.synth, "play_input_note") as play:
            QTimer.singleShot(30, audition)
            QTest.keyClick(w, Qt.Key_M, Qt.ControlModifier)
            self.assertEqual(play.call_args[0][2]["timbre"], "Electric Piano")
        self.assertEqual(results[0], "已连接")
        self.assertIn("C#4", results[1][0])
        self.assertIn("116", results[1][0])
        self.assertEqual(results[1][1:], (3, "键盘"))
        self.assertEqual((w.midi_input.device, w.midi_input.channel), ("USB Keys", 0))
        self.assertFalse(w.piano_view.input_indices)
        self.assertEqual(w.play_settings["timbre"], "Grand Piano")

        def confirm():
            d = w._input_dialog
            d.midi_device_combo.setCurrentIndex(d.midi_device_combo.findData("键盘"))
            d.midi_channel_combo.setCurrentIndex(16)
            d.timbre_combo.setCurrentIndex(d.timbre_combo.findData("Synth Pad"))
            d.confirm_button.click()

        QTimer.singleShot(30, confirm)
        w.input_btn.click()
        w.close()
        restored = ChordStudioMainWindow()
        self.addCleanup(restored.close)
        self.assertEqual(restored.quick_timbre_combo.currentData(), "Synth Pad")
        self.assertEqual((restored.midi_input.device, restored.midi_input.channel), ("键盘", 16))

    def test_legacy_output_does_not_open_an_input_or_hide_a_timbre(self):
        self.w.close()
        store = settings_for()
        store.setValue("timbre", "External MIDI")
        store.setValue("midi_device", "USB Keys")
        store.setValue("midi_channel", 1)
        restored = ChordStudioMainWindow(store)
        self.addCleanup(restored.close)
        self.assertEqual(restored.quick_timbre_combo.count(), 5)
        self.assertEqual(restored.quick_timbre_combo.currentData(), "Grand Piano")
        self.assertEqual(restored.play_settings["midi_input_device"], "")
        self.assertEqual(self.api.calls, [])
