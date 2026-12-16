"""The VST3 UI tests exercise the real workspace with no host, ports or audio devices."""
import json
import mmap
import os
from pathlib import Path
import sys
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "editor"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from main import AnalyzerWindow, AppearanceDialog, create_app, run_editor
if os.name == "nt" and sys.version_info < (3, 8):
    import ctypes
    import PyQt5
    # In Python 3.7 the Qt wheel's bin directory may not be on the DLL path.
    _qtest = ctypes.WinDLL(str(Path(PyQt5.__file__).parent / "Qt5/bin/Qt5Test.dll"))
from PyQt5.QtCore import QEvent, QObject, QPoint, Qt, QTimer
from PyQt5.QtGui import QFont, QFontDatabase
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QAbstractButton, QShortcut, QWidget
from scale_ui import MAJOR, MINOR
from session_state import LIMIT, decode


class FakeBridge:
    def __init__(self, saved=b""):
        self.saved, self.writes = saved, 0
        self.clears = 0

    def clear_notes(self):
        self.clears += 1

    def save(self, data):
        assert isinstance(data, bytes) and len(data) <= LIMIT
        self.saved = data
        self.writes += 1

    def restore(self):
        return self.saved


def snapshot(*pitches, flags=9, velocity=96):
    levels, sources = bytearray(128), bytearray(128)
    for pitch in pitches:
        levels[pitch] = velocity
        sources[pitch] = flags
    return bytes(levels), bytes(sources)


class EditorCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or create_app([])
        cls.app.setQuitOnLastWindowClosed(False)
        if not QFontDatabase().families():
            fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
            for face in ("segoeui.ttf", "seguisb.ttf", "seguisym.ttf", "msyh.ttc", "msyhbd.ttc", "consola.ttf"):
                if (fonts / face).is_file():
                    QFontDatabase.addApplicationFont(str(fonts / face))
            cls.app.setFont(QFont("Microsoft YaHei UI", 10))

    def setUp(self):
        (ROOT / "build").mkdir(exist_ok=True)
        scratch = TemporaryDirectory(dir=str(ROOT / "build"))
        self.addCleanup(scratch.cleanup)
        environment = patch.dict(os.environ, CHORDIOR_CONFIG_DIR=scratch.name)
        environment.start()
        self.addCleanup(environment.stop)
        self.forbid_devices("chord_finder.SynthEngine", "audio_synth.WaveOutChannel",
                            "keyboard_audio.KeyboardAudio.open")

    def forbid_devices(self, *paths):
        for path in paths:
            guard = patch(path, side_effect=AssertionError("unexpected device access " + path))
            guard.start()
            self.addCleanup(guard.stop)

    def open_window(self, bridge):
        w = AnalyzerWindow(bridge)
        self.addCleanup(self.dispose, w)
        w.resize(1160, 740)
        w.show()
        self.app.processEvents()
        return w

    def dispose(self, w):
        w.close()
        w.deleteLater()
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)


class EmbeddedInputTests(EditorCase):
    """Exercise the same dispatcher that consumes the host's input queue."""
    def setUp(self):
        super().setUp()
        from embedded_input import EmbeddedInput
        self.w = self.open_window(FakeBridge())
        wrapper = patch("embedded_input._user")
        wrapper.start()
        self.addCleanup(wrapper.stop)
        self.input = EmbeddedInput(self.w, 0)
        self.app.setActiveWindow(self.w)
        self.app.processEvents()

    def point(self, widget, local=None):
        return widget.mapTo(self.w, widget.rect().center() if local is None else local)

    def click(self, widget, pos=None, right=False):
        point = self.point(widget, pos)
        self.input.mouse(0x200, 0, point)
        self.input.mouse(0x204 if right else 0x201, 2 if right else 1, point)
        self.input.mouse(0x205 if right else 0x202, 0, point)
        self.app.processEvents()
        self.assertTrue(self.w.isVisible())
        self.assertIsNone(self.app.activePopupWidget())
        self.assertIsNone(self.app.activeModalWidget())

    def test_host_queue_wrap_move_bursts_cancel_and_dpi(self):
        from bridge import MonitorBridge, _CAPACITY, _INPUT, _READ, _WRITE, _CANCELLED, _SIZE
        link = MonitorBridge.__new__(MonitorBridge)
        link.mem = mmap.mmap(-1, _SIZE)
        self.addCleanup(link.mem.close)
        link._clicks, link._cancelled, link.epoch = self.input, 0, 3
        struct.pack_into("<I", link.mem, 12, link.epoch)
        cursor = 0xffffff00
        struct.pack_into("<I", link.mem, _READ, cursor)
        def queue(kind, keys, point):
            nonlocal cursor
            physical = round(point.x() * link.scale) | (round(point.y() * link.scale) << 16)
            struct.pack_into("<III", link.mem, _INPUT + cursor % _CAPACITY * 12,
                             kind, keys, physical)
            cursor = (cursor + 1) & 0xffffffff
            struct.pack_into("<I", link.mem, _WRITE, cursor)
        piano = self.w.piano_view
        pt = self.point(piano, QPoint(10, piano.height() - 12))
        for scale in (1., 1.25, 1.5, 2.):
            link.scale = scale
            for i in range(350):
                queue(0x200, 0, QPoint(i, 1))
            for _ in range(17):
                queue(0x201, 1, pt)
                queue(0x202, 0, pt)
            with patch.object(self.input, "dispatch", wraps=self.input.dispatch) as deliver:
                link._input()
                self.assertEqual(deliver.call_count, 35)
            self.assertEqual(link.read(_READ), cursor)
            self.assertIsNone(self.input.pressed)
            self.assertEqual(piano.selected_indices(), [0] if scale in (1., 1.5) else [])
        self.assertEqual(self.input.count, 68)
        queue(0x201, 1, self.point(self.w.settings_btn))
        link._input()
        self.assertIsNotNone(self.input.pressed)
        queue(0x202, 0, self.point(self.w.settings_btn))
        struct.pack_into("<I", link.mem, _CANCELLED, 1)
        link._input()
        self.assertIsNone(self.input.pressed)
        self.assertFalse(self.w.overlays.panels)
        self.assertEqual(link.read(_READ), cursor)

    def test_offscreen_frames_wait_for_ack_and_skip_unchanged_ui(self):
        from raster import FramePublisher
        from uuid import uuid4
        w = self.w
        name = "Local\\ChordiorMonitor-" + str(uuid4())
        publisher = FramePublisher(w, name, 111, 8, 16)
        self.addCleanup(publisher.close)
        publisher.resize(w.width(), w.height(), 1.)
        with patch("raster._user") as api, patch("raster.time") as clock:
            clock.monotonic.return_value = 1.
            self.assertTrue(publisher.publish())
            first = publisher.serial
            api.PostMessageW.assert_called_once_with(111, 0x9400, 8, first)
            frame = publisher.mem
            stride = publisher.stride
            self.assertEqual(struct.unpack_from("<6I", frame), (1, 0, w.width(), w.height(), stride, 16))
            content = frame[64 + stride:64 + stride + w.width() * w.height() * 4]
            self.assertGreater(len(set(content[:8192])), 8)
            w.toggle_theme()
            self.app.processEvents()
            self.assertTrue(publisher.dirty)
            clock.monotonic.return_value = 1.3
            self.assertFalse(publisher.publish())
            self.assertEqual(api.PostMessageW.call_count, 2)  # retry notification only
            self.assertEqual(publisher.sequence, 1)
            struct.pack_into("<I", frame, 4, 1)
            self.assertTrue(publisher.publish())
            self.assertEqual(publisher.sequence, 2)
            self.assertNotEqual(frame[64:64 + len(content)], content)
            self.assertEqual(frame[64 + stride:64 + stride + len(content)], content)
            struct.pack_into("<I", frame, 4, 2)
            clock.monotonic.return_value = 1.6
            self.assertFalse(publisher.publish())
            publisher.resize(w.width() * 2, w.height() * 2, 2.)
            self.assertTrue(publisher.publish())
            self.assertGreater(publisher.serial, first)
            self.assertTrue(frame.closed)
            self.assertEqual(publisher.sequence, 1)
            self.assertGreaterEqual(publisher.stride, 16 * w.width() * w.height())

    def test_tooltip_is_drawn_inside_the_editor_without_native_focus(self):
        target = self.w.settings_btn
        pos = self.point(target)
        with patch("embedded_input._user") as api:
            self.input.dispatch(0x200, 0, pos.x() | (pos.y() << 16), 1.)
            self.input._tooltip()
            self.assertTrue(self.input.hint.isVisible())
            self.assertIs(self.input.hint.window(), self.w)
            self.assertTrue(self.w.rect().contains(self.input.hint.geometry()))
            self.assertNotIn(0x9501, [call[0][1] for call in api.PostMessageW.call_args_list])
            self.input.dispatch(0x2a3, 0, 0, 1.)
            self.assertFalse(self.input.hint.isVisible())

    def test_inline_choices_search_typing_and_click_dismissal(self):
        w = self.w
        self.click(w.type_combo)
        menu = w.overlays.menu
        self.assertIs(menu.window(), w)
        self.assertFalse(menu.isWindow())
        self.assertTrue(menu.search.hasFocus())
        for ch in "maj7":
            self.input.key(0x102, ord(ch), 0)
        self.assertEqual(menu.search.text(), "maj7")
        self.assertLess(menu.model.rowCount(), w.type_combo.count())
        self.input.key(0x100, 13, 0)
        self.assertIsNone(w.overlays.menu)
        self.assertIn("maj7", w.type_combo.currentText().lower())
        self.click(w.root_combo)
        menu = w.overlays.menu
        index = menu.model.index(3, 0)
        expected = index.data(Qt.UserRole)
        self.click(menu.list.viewport(), menu.list.visualRect(index).center())
        self.assertIsNone(w.overlays.menu)
        self.assertEqual(w.root_combo.currentData(), expected)
        self.click(w.root_combo)
        self.click(w.workspace, QPoint(2, 2))
        self.assertIsNone(w.overlays.menu)
        self.click(w.filter_btn)
        self.assertTrue(w.filter_edit.hasFocus())
        for ch in "ionian":
            self.input.key(0x102, ord(ch), 0)
        self.assertEqual(w.filter_edit.text(), "ionian")
        self.input.key(0x100, 27, 0)
        self.assertFalse(w.filter_edit.isVisible())

    def test_drag_from_both_sources_and_cancel_without_changing_the_main_scale(self):
        w = self.w
        deck = w.harmony_panel
        initial = w.current_scale_root, w.current_scale_mode
        scale_list, wheel = w.scales_list, w.circle_widget
        item = scale_list.item(2)
        pair = item.data(Qt.UserRole)
        start = self.point(scale_list.viewport(), scale_list.visualItemRect(item).center())
        def gesture(source, cancel=False):
            destination = self.point(deck.target)
            self.input.mouse(0x201, 1, source)
            self.input.mouse(0x200, 1, destination)
            self.assertTrue(deck.target.over and self.input.drag)
            if cancel:
                self.input.key(0x100, 27, 0)
            self.input.mouse(0x202, 0, destination)
            self.app.processEvents()
            self.assertFalse(self.input.drag or deck.target.over)
        gesture(start, True)
        self.assertFalse(deck.rows)
        gesture(start)
        self.assertEqual(len(deck.rows), 1)
        self.assertEqual(deck.snapshot()[0]["mode"], pair["mode"])
        self.assertEqual(deck.snapshot()[0]["root"], pair["root"])
        local = wheel.rect().center() + QPoint(round(.82 * wheel._radius()), 0)
        expected = wheel._scale_at(*wheel._hit(local))
        gesture(self.point(wheel, local))
        self.assertEqual(len(deck.rows), 2)
        self.assertEqual((deck.snapshot()[1]["root"], deck.snapshot()[1]["mode"]), expected)
        self.assertEqual((w.current_scale_root, w.current_scale_mode), initial)
        references = deck.snapshot()
        w.apply_scale_selection("F", MINOR)
        self.assertEqual(deck.snapshot(), references)
        self.click(deck.rows[1].reset_button)
        self.assertEqual(len(deck.rows), 1)

    def test_right_click_advice_settings_and_palette_use_no_top_level_window(self):
        w = self.w
        w.resize(940, 610)
        self.app.processEvents()
        row = w.harmonic_matrix
        self.click(row.blocks[0], right=True)
        popup = row.active_advice_popup
        self.assertIs(popup.window(), w)
        self.assertTrue(w.rect().contains(popup.geometry()))
        self.input.key(0x100, 27, 0)
        self.assertIsNone(row.active_advice_popup)
        self.click(w.settings_btn)
        panel = w.overlays.panels[-1]
        dialog = panel.dialog
        self.assertIs(dialog.window(), w)
        self.assertTrue(panel.rect().contains(dialog.geometry()))
        self.click(dialog.density_combo)
        self.assertIs(w.overlays.menu.window(), w)
        self.input.key(0x100, 27, 0)
        self.assertTrue(panel.isVisible())
        swatch = next(iter(dialog.swatches.values()))
        self.click(swatch)
        picker = w.overlays.panels[-1].dialog
        self.assertIs(picker.window(), w)
        self.assertTrue(w.rect().contains(picker.geometry()))
        self.click(picker.hex_edit)
        self.input.key(0x100, ord("A"), 8)
        for ch in "#e07433":
            self.input.key(0x102, ord(ch), 0)
        self.click(picker.confirm_button)
        self.assertEqual(len(w.overlays.panels), 1)
        self.assertEqual(swatch.color.name(), "#e07433")
        self.click(dialog.confirm_button)
        self.assertFalse(w.overlays.panels)
        self.assertIn("#e07433", w.play_settings["piano_color_scheme"].values())

    def test_forwarded_guitar_piano_wheel_and_control_shortcut(self):
        w = self.w
        g = w.guitar_view
        nut, step, spacing, top = g._get_geometry()
        pos = QPoint(round(nut + step * 3.5), round(top + spacing * 3))
        index = g.fret_matrix[3][4]["abs_idx"]
        self.click(g, pos)
        self.assertIn(index, w.piano_view.selected_indices())
        self.click(w.clear_btn)
        self.assertFalse(w.piano_view.selected_indices())
        self.click(w.piano_view, QPoint(10, w.piano_view.height() - 12))
        self.assertEqual(w.piano_view.selected_indices(), [0])
        self.input.key(0x100, ord("Z"), 8)
        self.assertFalse(w.piano_view.selected_indices())
        viewport = w.scales_list.viewport()
        scrollbar = w.scales_list.verticalScrollBar()
        before = scrollbar.value()
        self.input.mouse(0x20a, (-120 & 0xffff) << 16, self.point(viewport))
        self.assertGreater(scrollbar.value(), before)
        self.input.key(0x100, ord("P"), 8)
        self.input.key(0x100, 13, 8)
        self.assertFalse(w.overlays.panels)


class EditorTests(EditorCase):
    def setUp(self):
        super().setUp()
        self.bridge = FakeBridge()
        self.w = self.open_window(self.bridge)

    def test_instrument_uses_host_midi_even_with_legacy_device_settings(self):
        import midi_input
        self.assertEqual(Path(midi_input.__file__).resolve(), ROOT / "editor" / "midi_input.py")
        self.assertFalse(hasattr(midi_input, "input_names") or hasattr(midi_input.MidiInput, "open"))
        saved = json.dumps(dict(version=1, midi_input_device="USB Keys", midi_input_channel=1))
        w = self.open_window(FakeBridge(saved.encode()))
        self.assertEqual(w.windowTitle(), "Chordior Monitor")
        self.assertFalse(w.input_btn.isEnabled() or w.input_btn.isVisible())
        self.assertFalse(w.editor_shortcut(Qt.Key_M, Qt.ControlModifier))
        self.assertEqual(w.host_monitor.accessibleName(), "宿主 MIDI 输入")
        for playing, keys, expected in ((True, (), "回放中"), (True, (60, 67), "回放  2"),
                                        (False, (), "待机")):
            w.receive_notes(*snapshot(*keys), playing)
            self.assertEqual(w.host_monitor.accessibleDescription(), expected)

    def test_only_host_notes_drive_analysis(self):
        w = self.w
        w.piano_view.set_active_indices([15, 19, 22])
        manual = w._selection_state()
        w.receive_notes(*snapshot(60, 64, 67, 71), True)
        self.assertEqual(w.chord_display_label.text(), "C Maj7")
        self.assertEqual(w.staff.indices, [24, 28, 31, 35])
        self.assertEqual(w.guitar_view.exact_active_indices, {24, 28, 31, 35})
        self.assertEqual(w.scales_list.count(), 18)
        self.assertEqual(w.host_monitor.summary, "回放  4")
        w.receive_notes(*snapshot(64, 67, 72, flags=5), False)
        self.assertEqual((w._analysis["inv"], w._analysis["bass"]), (1, "E"))
        self.assertEqual(w.host_monitor.summary, "实时  3")
        w.receive_notes(*snapshot(64, 67, 72, flags=6), False)
        self.assertEqual(w.staff.indices, [28, 31, 36])
        w.hold_btn.click()
        w.receive_notes(*snapshot(28, 91), True)
        self.assertEqual(w.staff.indices, [28, 31, 36])
        w.hold_btn.click()
        self.assertEqual(w.staff.indices, [-8, 55])
        self.assertEqual(w.piano_view._input_keys, {4, 43})
        w.receive_notes(*snapshot(), False)
        self.assertEqual(w.piano_view.get_active_indices(), [15, 19, 22])
        self.assertEqual(w._selection_state(), manual)
        self.assertFalse(w.hold_btn.isEnabled())

    def test_mixed_live_colour_tracks_source_even_on_unchanged_pitches(self):
        w = self.w
        levels, flags = snapshot(60, 64, 67)
        w.receive_notes(levels, flags, True)
        self.assertFalse(w.staff.sounding)
        mixed = bytearray(flags)
        mixed[64] = 5
        w.receive_notes(levels, mixed, True)
        self.assertEqual(w.host_monitor.summary, "混合  3")
        for view in (w.staff, w.piano_view, w.guitar_view):
            self.assertEqual(view.sounding, (28,))
        w.receive_notes(*snapshot(28, 91, flags=5), False)
        self.assertEqual(w.piano_view.sounding, (4, 43))
        self.assertEqual(w.staff.sounding, (-8, 55))
        w.piano_view.toggle_index(20)
        self.assertFalse(w.piano_view.sounding)
        self.assertEqual(w.staff.indices, [20])

    def test_clear_resets_otherwise_restorable_manual_and_frozen_notes(self):
        w = self.w
        w.piano_view.set_active_indices([14, 17, 21])
        w.receive_notes(*snapshot(60, 64, 67, flags=5), False)
        self.assertTrue(w._input_lookup)
        w.hold_btn.click()
        w.receive_notes(*snapshot(60, 64, flags=6), False)
        self.assertEqual(w.piano_view.get_active_indices(), [24, 28, 31])
        QTest.mouseClick(w.clear_btn, Qt.LeftButton)
        self.assertEqual(self.bridge.clears, 1)
        self.assertFalse(w.hold_btn.isChecked() or w.hold_btn.isEnabled())
        self.assertFalse(w._input_keys or w._host_keys or w._input_lookup)
        self.assertFalse(w.host_monitor.voices or w.staff.indices or w.staff.sounding)
        self.assertFalse(w.guitar_view.exact_active_indices or w.piano_view.get_active_indices())
        saved = decode(self.bridge.saved)
        self.assertEqual(saved["piano_active_indices"], [])
        self.assertFalse(saved.get("search_chord_root") or saved.get("current_scale_root"))
        w.receive_notes(*snapshot(62, flags=5), False)
        self.assertEqual(w.piano_view.get_active_indices(), [26])
        w.receive_notes(*snapshot(), False)
        self.assertFalse(w.piano_view.get_active_indices() or w.staff.indices)
        w.receive_notes(*snapshot(62, flags=5), False)
        self.assertEqual(w.piano_view.get_active_indices(), [26])

    def test_clear_ignores_stale_midi_until_audio_thread_acknowledges(self):
        from bridge import MonitorBridge, _SIZE, _CLEAR, _APPLIED
        w = self.w
        link = MonitorBridge.__new__(MonitorBridge)
        link.mem = mmap.mmap(-1, _SIZE)
        self.addCleanup(link.mem.close)
        link._seq = link._delivered = link._attacks = None
        link.revision, link._pulses, link._capture = 0, {}, None
        link.window, link.callback = w, w.receive_notes
        link.writable, link.alive = True, lambda: True
        link._probe = False
        def publish(seq, keys):
            levels, flags = snapshot(*keys, flags=5)
            link.mem[40:168], link.mem[168:296] = levels, flags
            struct.pack_into("<I", link.mem, 32, seq)
            link._update_notes()
        with patch("bridge._user"):
            link.mem[296 + 60] = 1
            publish(2, (60, 64))
            self.assertEqual(w.staff.indices, [24, 28])
            link._pulses[66] = (float("inf"), 90, 5)
            with patch.object(self.bridge, "clear_notes", link.clear_notes):
                w.clear_btn.click()
            self.assertEqual(link.read(_CLEAR), 1)
            self.assertFalse(link._pulses)
            publish(4, (60, 64, 67))
            self.assertFalse(w.staff.indices)
            struct.pack_into("<I", link.mem, _APPLIED, 1)
            link.mem[296:424] = bytes(128)
            link.mem[296 + 60] = 1  # same key and attack count as before clear
            link.mem[197060 + 60] = 96
            link.mem[197188 + 60] = 5
            publish(6, ())
            self.assertEqual(w.staff.indices, [24])
            QTest.qWait(50)
            link._update_notes()
            self.assertFalse(w.staff.indices)
            publish(8, (62,))
            self.assertEqual(w.staff.indices, [26])

    def test_dynamic_chords_leave_focus_alone_but_search_still_accepts_typing(self):
        w = self.w
        row = w.harmony_panel.add("G", MAJOR, "7th")
        self.app.processEvents()
        w.settings_btn.setFocus(Qt.OtherFocusReason)
        for target in (w.harmony_panel.target, w.harmonic_matrix.blocks[0],
                       row.blocks[0], row.reset_button):
            self.assertEqual(target.focusPolicy(), Qt.TabFocus)
        QTest.mouseClick(row.blocks[0], Qt.LeftButton)
        self.assertTrue(w.settings_btn.hasFocus())
        QTest.mouseClick(w.filter_btn, Qt.LeftButton)
        self.assertTrue(w.filter_edit.hasFocus())
        QTest.keyClicks(w.filter_edit, "ionian")
        self.assertEqual(w.filter_edit.text(), "ionian")

    def test_mouse_selection_keeps_editor_visible_and_stable(self):
        bridge, w = self.bridge, self.w
        self.assertEqual(w.workspace.focusPolicy(), Qt.NoFocus)
        for widget in (w.settings_btn, w.clear_btn, w.piano_view):
            self.assertEqual(widget.focusPolicy(), Qt.TabFocus)
        events = []
        class Watcher(QObject):
            def eventFilter(self, obj, event):
                if event.type() in (QEvent.Hide, QEvent.Show, QEvent.WinIdChange, QEvent.Close):
                    events.append(event.type())
                return False
        watcher = Watcher()
        w.installEventFilter(watcher)
        w.save_full_ui_state()
        writes = bridge.writes
        w.settings_btn.setFocus(Qt.OtherFocusReason)
        self.app.processEvents()
        self.assertTrue(w.settings_btn.hasFocus())
        for target in (w.workspace, w.stage, w.toolbar):
            QTest.mouseClick(target, Qt.LeftButton, pos=QPoint(2, 2))
            self.app.processEvents()
            self.assertTrue(w.settings_btn.hasFocus())
        QTest.qWait(245)
        self.assertEqual(bridge.writes, writes)
        piano = w.piano_view
        white = dict(piano._get_key_rects()[0])
        for idx in (24, 28, 31):
            pos = QPoint(round(white[idx].center().x()), piano.height() - 12)
            QTest.mouseClick(piano, Qt.LeftButton, pos=pos)
            self.app.processEvents()
        QTest.qWait(245)
        self.assertEqual(w.staff.indices, [24, 28, 31])
        self.assertEqual(decode(bridge.saved)["piano_active_indices"], [24, 28, 31])
        self.assertEqual(events, [])
        self.assertTrue(w.isVisible())
        w.removeEventFilter(watcher)

    def test_silent_editor_retains_instruments_themes_without_a_workshop(self):
        w = self.w
        for size in ((940, 610), (1600, 900), (1150, 710)):
            w.resize(*size)
            self.app.processEvents()
            self.assertEqual(w.frame_hit(QPoint(2, 1)), 1)
            self.assertFalse(w._native_frame)
            self.assertTrue(w.host_monitor.isVisible())
            self.assertGreater(w.host_monitor.width(), 250)
            for button in (w.volume_btn, w.volume_slider, w.input_btn, w.caption_buttons,
                           w.fullscreen_btn, w.quick_timbre_combo, w.quick_mode_combo, w.play_btn):
                self.assertFalse(button.isVisible())
        active = [s.key().toString() for s in w.findChildren(QShortcut) if s.isEnabled()]
        for key in ("F11", "Ctrl+M", "Space", "Ctrl+P", "Ctrl+Return"):
            self.assertNotIn(key, active)
        w.piano_view.toggle_index(24)
        w.on_guitar_fret_clicked(28, "E")
        w.piano_view.toggle_index(31)
        w.play_current_selection()
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertNotIsInstance(w.prog_studio, QWidget)
        self.assertNotIn("presets_dialog", sys.modules)
        for button in w.findChildren(QAbstractButton):
            self.assertNotIn("和弦进行", button.accessibleName())
        self.assertTrue(w.hold_btn.isVisible() and w.clear_btn.isVisible())
        self.assertTrue(w.harmony_panel.target.isVisible())
        w.save_full_ui_state()
        self.assertFalse({"progression", "presets", "prog_studio_bpm", "progression_zoom"}
                         & set(json.loads(self.bridge.saved)))
        w.toggle_theme()
        self.assertFalse(w.is_dark_theme)
        self.assertFalse(w.grab().isNull())
        d = AppearanceDialog(w.play_settings, w, is_dark=False)
        d.show()
        self.app.processEvents()
        self.assertFalse(d.preview_btn.isVisible())
        self.assertFalse(hasattr(d, "midi_device_combo"))
        self.assertTrue(d.voicing_combo.isVisible())
        self.assertIn("piano_color_scheme", d.get_settings())
        d.reject()
        d.deleteLater()

    def test_state_round_trip_excludes_transient_notes_and_device_settings(self):
        legacy = dict(version=1, progression_zoom=135, prog_studio_bpm=112,
                      progression=[dict(notes=["C", "E", "G"], label="C Maj", beats=3)])
        legacy["presets"] = [dict(name="测试", category="进行", desc="个人", bpm=105,
                                  chords=legacy["progression"])]
        bridge = FakeBridge(json.dumps(legacy).encode())
        w = self.open_window(bridge)
        w.piano_view.set_active_indices([14, 17, 21])
        w.apply_scale_selection("D", MINOR)
        w.harmony_panel.add("G", MAJOR, "7th")
        w.harmony_panel.add("F", MINOR, "9th")
        w.apply_theme(False)
        w.update_instrument_view_mode(0)
        w.receive_notes(*snapshot(60, 64, 67, 71), True)
        QTest.qWait(250)
        self.assertGreater(bridge.writes, 0)
        last = bridge.writes
        w.save_full_ui_state()
        self.assertEqual(bridge.writes, last)
        state = json.loads(bridge.saved.decode("utf-8"))
        for key in ("midi_input_device", "timbre", "volume", "main_window_geometry"):
            self.assertNotIn(key, state)
        self.assertEqual(state["piano_active_indices"], [14, 17, 21])
        self.assertEqual(state["search_chord_root"], "D")
        self.assertEqual(len(state["comparisons"]), 2)
        self.assertEqual(state["presets"][0]["name"], "测试")
        w.close()
        second = self.open_window(bridge)
        self.assertFalse(second.is_dark_theme)
        self.assertEqual(second.current_view_mode, 0)
        self.assertEqual(second.current_scale_mode, MINOR)
        self.assertEqual(second.piano_view.get_active_indices(), [14, 17, 21])
        self.assertEqual(second.harmony_panel.snapshot(), state["comparisons"])
        second.save_full_ui_state()
        for key, value in legacy.items():
            self.assertEqual(json.loads(bridge.saved)[key], value)
        self.assertNotIsInstance(second.prog_studio, QWidget)

    def test_invalid_chunks_are_ignored(self):
        for raw in (b"", b"\x80", b"{}", b"[]", bytes(LIMIT+1), b'{"version":2}'):
            self.assertEqual(decode(raw), {})
        raw = json.dumps(dict(version=1, piano_active_indices=[0, 49, 50, [], True],
                              midi_input_device="bad", custom_path="other", left_tab_index=3,
                              comparisons=[{}, dict(root="C", mode=[], depth="Triad")],
                              piano={"white_chord_color": "bad"}, presets=["untrusted"],
                              search_chord_root={}, progression=[dict(notes=[None], label="bad", beats=1)]))
        result = decode(raw.encode("utf-8"))
        self.assertEqual(result["piano_active_indices"], [0, 49])
        self.assertNotIn("midi_input_device", result)
        self.assertNotIn("custom_path", result)
        self.assertNotIn("left_tab_index", result)
        for key in ("comparisons", "progression", "presets"):
            self.assertEqual(result[key], [])

    def test_reload_discards_old_window_and_restarts_event_loop(self):
        app = self.app
        class LinkedBridge(FakeBridge):
            def attach(self, window, callback):
                self.theme = window.is_dark_theme
                callback(*snapshot(60, 64, 67), True)
                def close():
                    window.close()
                    app.exit(self.status)
                QTimer.singleShot(15, close)

        for expected, status in ((True, 23), (False, 0)):
            bridge = LinkedBridge(json.dumps({"version": 1, "is_dark_theme": expected}).encode())
            bridge.status = status
            self.assertEqual(run_editor(app, bridge), status)
            self.assertEqual(bridge.theme, expected)


if __name__ == "__main__":
    unittest.main()
