"""Exercise the real WinMM callback boundary without opening a physical device."""
import ctypes
from threading import Thread, get_ident
from unittest.mock import patch

from test_support import DesktopTestCase
from PyQt5.QtCore import QEvent, QObject
import midi_input as midi


class _FakeInput:
    def __init__(self):
        self.devices = ["USB Keys", None, "键盘", "键盘"]
        self.calls = []
        self.callbacks = []
        self.open_error = self.start_error = 0

    def midiInGetNumDevs(self):
        return len(self.devices)

    def midiInGetDevCapsW(self, number, address, size):
        if self.devices[number] is None:
            return 2
        caps = ctypes.cast(address, ctypes.POINTER(midi._InputCaps)).contents
        caps.szPname = self.devices[number]
        return 0

    def midiInOpen(self, address, number, callback, instance, flags):
        self.calls.append(("open", number, flags))
        if self.open_error:
            return self.open_error
        # Reuse the handle so only the per-session token distinguishes old events.
        ctypes.cast(address, ctypes.POINTER(ctypes.c_void_p)).contents.value = 777
        self.callbacks.append(lambda msg, word=0: callback(777, msg, instance, word, 0))
        self.callbacks[-1](0x3C1)
        return 0

    def midiInStart(self, handle):
        self.calls.append(("start", handle.value))
        return self.start_error

    def midiInStop(self, handle):
        self.calls.append(("stop", handle.value))
        return 0

    def midiInReset(self, handle):
        self.calls.append(("reset", handle.value))
        return 0

    def midiInClose(self, handle):
        self.calls.append(("close", handle.value))
        self.callbacks[-1](0x3C2)
        return 0

    def send(self, status, pitch=0, velocity=0):
        self.callbacks[-1](0x3C3, status | (pitch << 8) | (velocity << 16))


class MidiInputTests(DesktopTestCase):
    def setUp(self):
        super().setUp()
        self.api = _FakeInput()
        self._patch(patch.object(midi, "_winmm", self.api))
        self.reader = midi.MidiInput()
        self.addCleanup(self.reader.close)
        self.events, self.errors = [], []
        self.reader.note_on.connect(lambda p, v: self.events.append((p, v)))
        self.reader.note_off.connect(lambda p: self.events.append((p, 0)))
        self.reader.error_occurred.connect(self.errors.append)

    def send(self, *messages):
        for message in messages:
            self.api.send(*message)
        self.settle()

    def test_enumeration_keeps_real_ids_and_does_not_open_ports(self):
        self.assertEqual(midi.input_names(), ["USB Keys", "键盘", "键盘 (2)"])
        self.assertEqual(self.api.calls, [])
        with patch.object(midi, "_winmm", None):
            self.assertEqual(midi.input_names(), [])
            self.assertFalse(self.reader.open("USB Keys"))
        self.assertFalse(self.reader.open("missing"))
        self.assertFalse(self.reader.open("USB Keys", 17))
        self.assertEqual(self.api.calls, [])
        self.assertTrue(self.reader.open("键盘 (2)", 16))
        self.assertTrue(self.reader.open("键盘 (2)", 16))
        self.assertEqual(self.api.calls, [("open", 3, 0x30000), ("start", 777)])
        self.assertEqual(self.reader.device, "键盘 (2)")
        self.assertEqual(self.reader.last_error, "")
        self.assertTrue(self.reader.open(""))
        self.reader.close()
        self.assertEqual(self.api.calls[2:], [("stop", 777), ("reset", 777), ("close", 777)])
        self.assertEqual(self.reader.device, "")

    def test_worker_delivery_channel_filter_velocity_zero_and_malformed_data(self):
        self.assertTrue(self.reader.open("USB Keys", 16))
        threads = []
        self.reader.note_on.connect(lambda *_: threads.append(get_ident()))

        def worker():
            self.api.send(0x90, 36, 100)
            self.api.send(0x9F, 127, 127)
            self.api.send(0x9F, 127, 0)
            self.api.send(0x9F, 0, 1)
            self.api.send(0x8F, 0, 64)
            self.api.send(0x9F, 128, 10)
            self.api.send(0x9F, 20, 128)
            self.api.send(0xF8)
            self.api.callbacks[-1](0x3CC, 0x9F | 63 << 8 | 42 << 16)

        thread = Thread(target=worker)
        thread.start()
        thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(self.events, [])
        self.settle()
        self.assertEqual(self.events, [(127, 127), (127, 0), (0, 1), (0, 0), (63, 42)])
        self.assertEqual(threads, [get_ident()] * 3)

    def test_pedals_retrigger_and_shared_pitch_release_per_channel(self):
        self.assertTrue(self.reader.open("USB Keys"))
        self.send((0xB0, 64, 64), (0x90, 60, 80), (0x80, 60), (0x91, 60, 90),
                  (0x81, 60), (0x90, 60, 100), (0xB0, 64, 63))
        self.assertEqual(self.events, [(60, 80), (60, 90), (60, 100)])
        self.send((0x90, 60, 0), (0x80, 60))
        self.assertEqual(self.events[3:], [(60, 0)])
        self.send((0xB0, 64, 127), (0x90, 62, 40), (0x90, 64, 50), (0x80, 62),
                  (0xB0, 121, 0), (0x80, 64))
        self.assertEqual(self.events[4:], [(62, 40), (64, 50), (62, 0), (64, 0)])

    def test_all_notes_off_and_reset_do_not_leave_stuck_notes(self):
        self.assertTrue(self.reader.open("USB Keys"))
        self.send((0x90, 48, 64), (0x91, 48, 96), (0xB0, 64, 127),
                  (0x90, 53, 75), (0x80, 53), (0xB0, 123, 0))
        self.assertEqual(self.events, [(48, 64), (48, 96), (53, 75), (53, 0)])
        self.send((0xB1, 120, 0), (0x90, 62, 99), (0xFF,))
        self.assertEqual(self.events[4:], [(48, 0), (62, 99), (62, 0)])
        self.assertFalse(self.errors)

    def test_switch_and_close_drop_late_callbacks_and_queued_data(self):
        self.assertTrue(self.reader.open("USB Keys"))
        self.send((0x90, 75, 93), (0x91, 75, 90))
        self.api.send(0x90, 61, 49)
        self.assertTrue(self.reader.open("键盘"))
        self.api.callbacks[0](0x3C3, 0x90 | 63 << 8 | 95 << 16)
        self.api.callbacks[0](0x3C2)
        self.send((0x90, 62, 50), (0xB0, 64, 127), (0x80, 62))
        self.assertEqual(self.reader.device, "键盘")
        self.reader.close()
        self.api.send(0x90, 77, 99)
        self.settle()
        self.assertEqual(self.events, [(75, 93), (75, 90), (75, 0), (62, 50), (62, 0)])
        self.assertFalse(self.errors)

    def test_open_start_error_retry_and_invalid_message(self):
        self.api.open_error = 4
        self.assertFalse(self.reader.open("USB Keys"))
        self.assertIn("占用", self.reader.last_error)
        self.assertEqual(self.errors, [self.reader.last_error])
        self.api.open_error, self.api.start_error = 0, 6
        self.assertFalse(self.reader.open("USB Keys"))
        self.assertEqual(self.reader.device, "")
        self.assertEqual(self.api.calls[-1], ("close", 777))
        self.api.start_error = 0
        self.assertTrue(self.reader.open("USB Keys"))
        self.send((0x90, 48, 88))
        self.api.callbacks[-1](0x3C5)
        self.settle()
        self.assertEqual(self.events[-1], (48, 0))
        self.assertIn("无效", self.errors[-1])
        self.send((0x90, 54, 97))
        self.assertEqual(self.events[-1], (54, 97))

    def test_disconnect_with_or_without_a_driver_notification(self):
        self.assertTrue(self.reader.open("USB Keys"))
        self.send((0x90, 70, 127))
        self.api.callbacks[-1](0x3C2)
        self.settle()
        self.assertEqual(self.events[-1], (70, 0))
        self.assertEqual(self.reader.device, "")
        self.assertEqual(self.api.calls[-1], ("start", 777))
        self.assertTrue(self.reader.open("USB Keys"))
        self.send((0x90, 40, 50))
        self.api.devices.remove("USB Keys")
        self.reader._watch.timeout.emit()
        self.assertEqual(self.events[-1], (40, 0))
        self.assertEqual(self.reader.device, "")
        self.assertEqual(self.api.calls[-1], ("close", 777))
        self.assertFalse(self.reader._watch.isActive())
        self.assertEqual(len(self.errors), 2)
        self.assertIn("断开", self.reader.last_error)

    def test_parent_destruction_closes_handle_and_rejects_late_data(self):
        owner = QObject()
        reader = midi.MidiInput(owner)
        self.assertTrue(reader.open("USB Keys"))
        token = reader._port.token
        owner.deleteLater()
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertNotIn(token, midi._sessions)
        self.assertEqual(self.api.calls[-1], ("close", 777))
        self.api.send(0x90, 48, 85)
        self.settle()
