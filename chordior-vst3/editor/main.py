"""Chordior VST3 editor. Audio remains entirely in the host."""
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

if not getattr(sys, "frozen", False):
    sys.dont_write_bytecode = True
    # Prefer the plug-in's own desktop adapters in source and frozen builds.
    sys.path.insert(1, str(Path(__file__).resolve().parents[2] / "chordior-windows"))

# Import the shared UI first so its Qt library discovery runs before Qt loads.
from chord_finder import ChordStudioMainWindow, resource_path
from PyQt5.QtCore import QEvent, QRectF, Qt, QTimer
from PyQt5.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QIcon, QKeySequence, QPainter
from PyQt5.QtWidgets import QAbstractButton, QApplication, QShortcut, QWidget

from audio_settings_dialog import AudioSettingsDialog, CUSTOM
from color_picker_dialog import StudioColorPickerDialog
from controls import Action, Combo, draw_icon
from harmonic_matrix import DraggableHarmonicBlock
from overlays import Overlays
from session_state import LIMIT, ProjectSettings, decode, encode
from styles import alpha, font, theme
from window_frame import HTCLIENT


class SilentOutput:
    """The shared controls can request auditions, but this editor has no playback backend."""
    def stop(self, *args):
        pass

    close = stop_input_notes = play_single_key = play_chord = stop


class AppearanceDialog(AudioSettingsDialog):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setWindowTitle("乐器与配色")
        self.sound_column.parentWidget().hide()
        self.setMinimumWidth(390)
        self.resize(432, 544)

    def _build_midi_row(self, layout):
        # Never enumerate hardware, even while opening settings. Keep the voicing
        # controls used by the editor's manual chord lookup.
        self._field(layout, "排列方式", self.voicing_combo)
        self.interval_label = self._field(layout, "收缩周期", self.interval_combo)

    def _pick(self, group, key):
        swatch = self.swatches[group, key]
        picker = StudioColorPickerDialog(swatch.color, self, swatch.accessibleName(), self.is_dark)
        def apply_color(dialog):
            color = dialog.get_color()
            if color.isValid() and color != swatch.color:
                self.schemes[group][key] = color.name()
                swatch.set_color(color)
                self.preset_combo.setCurrentIndex(self.preset_combo.findData(CUSTOM))
        self.window().overlays.show(picker, apply_color)

    def get_settings(self):
        return dict(
            voicing_strategy=self.voicing_combo.currentData(),
            contraction_interval=self.interval_combo.currentData(),
            highlight_guitar_root=self.highlight_root_check.isChecked(),
            guitar_octave_fade_opacity=self.octave_fade_slider.value() / 100.,
            distinguish_guitar_octaves=self.octave_fade_slider.value() < 98,
            scales_list_density=self.density_combo.currentData(),
            color_preset_name=self.preset_combo.currentData(),
            piano_color_scheme=dict(self.schemes["piano"]),
            guitar_color_scheme=dict(self.schemes["guitar"]))


class HostMonitor(QWidget):
    """A fixed-pitch velocity strip. Colour shows which events the host marks live."""
    def __init__(self):
        super().__init__()
        self.setFixedSize(322, 36)
        self.setAccessibleName("宿主 MIDI 输入")
        self.setToolTip("音高从左至右递增，柱高表示力度。琥珀色为宿主标记的实时输入，底部横线表示延音。")
        self.voices = ()
        self.playing = False
        self.summary = "待机"
        self.setAccessibleDescription(self.summary)
        self.overflow = False

    def show_notes(self, velocities, flags, playing):
        voices = tuple((i, v, flags[i]) for i, v in enumerate(velocities) if v)
        if voices == self.voices and self.playing == playing:
            return
        self.voices, self.playing = voices, playing
        live = any(f & 4 for _, _, f in voices)
        track = any(f & 8 for _, _, f in voices)
        if not voices:
            self.summary = "回放中" if playing else "待机"
        else:
            source = "混合" if live and track else "实时" if live else "回放" if playing else "输入"
            self.summary = f"{source}  {len(voices)}"
        self.setAccessibleDescription(self.summary)
        self.update()

    def paintEvent(self, event):
        c = theme(self)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        draw_icon(p, "midi", c.tint if self.voices else c.muted, 15, 18, 18)
        p.setFont(font(12, QFont.DemiBold))
        p.setPen(QColor(c.sub))
        p.drawText(QRectF(30, 0, 40, 36), Qt.AlignVCenter, "VST3")
        # One tick per semitone, one taller marker for each C. All 128 notes
        # fit, including those outside the larger 48-key instrument display.
        p.setPen(Qt.NoPen)
        for pitch in range(128):
            height = 6 if pitch % 12 == 0 else 2
            p.setBrush(alpha(c.sub, 106 if height == 6 else 56))
            p.drawRect(QRectF(71 + 1.4 * pitch, 28 - height, 1, height))
        for pitch, velocity, flags in self.voices:
            color = c.gold if flags & 4 else c.tint
            x, h = 71 + 1.4 * pitch, 5 + 18 * velocity / 127
            p.setBrush(alpha(color, 255 if flags & 1 else 146))
            p.drawRoundedRect(QRectF(x - .8, 28 - h, 2.6, h), 1, 1)
            if flags & 2:
                p.setBrush(QColor(color))
                p.drawRect(QRectF(x - 2, 30, 5, 1.5))
        p.setFont(font(12, QFont.DemiBold, "Microsoft YaHei UI"))
        p.setPen(QColor(c.danger if self.overflow else c.tint if self.voices or self.playing else c.muted))
        p.drawText(QRectF(262, 0, 60, 36), Qt.AlignVCenter, "状态已满" if self.overflow else self.summary)


class AnalyzerWindow(ChordStudioMainWindow):
    def __init__(self, bridge):
        self.bridge = bridge
        self._saved = bridge.restore()
        data = decode(self._saved)
        self._host_keys = set()
        self._closing = False
        self.overlays = Overlays(self)
        self._legacy = {key: data.pop(key) for key in
                        ("progression", "presets", "progression_zoom", "prog_studio_bpm")
                        if key in data}
        super().__init__(store=ProjectSettings(data), synth=SilentOutput())
        # Blank workspace clicks should not interrupt an active control.
        # Focus inside Qt is logical only. The host keeps the actual HWND.
        self.workspace.setFocusPolicy(Qt.NoFocus)
        self.workspace.clearFocus()
        self.setWindowTitle("Chordior Monitor")
        self.prog_studio.removeEventFilter(self)
        if "sidebar_percent" in data:
            share = data["sidebar_percent"]
            self.workspace_splitter.setSizes([100 - share, share])
            self._manual_split = True
        self._save_timer = QTimer(self)
        self._save_timer.setInterval(200)
        self._save_timer.timeout.connect(self.save_full_ui_state)
        self._save_timer.start()
        self._input_save = QTimer(self)
        self._input_save.setSingleShot(True)
        self._input_save.timeout.connect(self.save_full_ui_state)
        QApplication.instance().installEventFilter(self)

    def init_frame(self, *args, **kwargs):
        # Only the DAW manages native chrome and resize hits.
        super().init_frame()
        self._native_frame = False

    def frame_hit(self, point):
        return HTCLIENT

    def _make_toolbar(self):
        super()._make_toolbar()
        self.bar.removeWidget(self.prog_open_btn)
        self.prog_open_btn.clicked.disconnect()
        self.prog_open_btn.hide()
        self.prog_open_btn.deleteLater()
        del self.prog_open_btn
        for item in (self.quick_timbre_combo, self.quick_mode_combo,
                     self.volume_btn, self.volume_slider, self.fullscreen_btn, self.input_btn,
                     self.caption_rule, self.caption_buttons):
            item.hide()
            item.setEnabled(False)
        self.settings_btn.set_action("settings-2", "乐器与配色")
        self.host_monitor = HostMonitor()
        self.bar.insertWidget(self.bar.indexOf(self.input_btn) + 1, self.host_monitor)

    def _make_readout(self):
        super()._make_readout()
        self.play_btn.hide()
        controls = self.actions_grid.itemAt(1).layout()
        controls.removeWidget(self.add_to_prog_btn)
        self.add_to_prog_btn.clicked.disconnect()
        self.add_to_prog_btn.hide()
        self.add_to_prog_btn.deleteLater()
        self.add_to_prog_btn = self.prog_studio.add_curr_btn
        self.hold_btn = Action("pin", "冻结当前音符", self._hold_changed,
                               checkable=True, kind="tonal", size=30, glyph=17)
        self.hold_btn.setEnabled(False)
        controls.addWidget(self.hold_btn)

    def toggle_progression_window(self):
        pass

    add_current_to_progression = on_progression_chord_preview = toggle_progression_window

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.overlays.resize()

    def _adapt_layout(self):
        super()._adapt_layout()
        self.volume_slider.hide()
        self.caption_buttons.hide()

    def _bind_shortcuts(self):
        self._editor_actions = {}
        bindings = [("Ctrl+G", self.cycle_instrument_view_mode), ("Ctrl+D", self.toggle_theme),
                    ("Ctrl+F", self.focus_search), ("Ctrl+Z", self.undo_selection),
                    ("Ctrl+Y", self.redo_selection), ("Ctrl+Shift+Z", self.redo_selection),
                    ("Esc", self.escape_selection), ("Ctrl+,", self.open_audio_settings)]
        for key, slot in bindings:
            sequence = QKeySequence(key)
            self._editor_actions[sequence[0]] = slot
            QShortcut(sequence, self, slot)

    def editor_shortcut(self, key, modifiers):
        if self.overlays.menu or self.overlays.panels:
            return False
        action = self._editor_actions.get(int(modifiers) | key)
        if action:
            action()
            return True
        return False

    def eventFilter(self, obj, event):
        if (event.type() == QEvent.Show and isinstance(obj, DraggableHarmonicBlock)
                and obj.window() is self):
            self.overlays.bind_advice(obj)
        if (event.type() in (QEvent.MouseButtonPress, QEvent.KeyPress)
                and isinstance(obj, Combo) and obj.window() is self):
            self.overlays.prepare(obj)
        # Harmony blocks and comparison controls are rebuilt on demand. Apply
        # the same policy whenever a control first joins this editor surface.
        if (event.type() == QEvent.Show and hasattr(self, "_input_save")
                and isinstance(obj, QWidget) and obj.window() is self and obj is not self.filter_btn
                and (isinstance(obj, (QAbstractButton, DraggableHarmonicBlock)) or obj in
                     (self.piano_view, self.guitar_view, self.scales_list, self.circle_widget))
                and obj.focusPolicy() & Qt.ClickFocus and obj.focusPolicy() & Qt.TabFocus):
            obj.setFocusPolicy(Qt.TabFocus)
        if (not self._closing and hasattr(self, "_input_save") and event.type() in
                (QEvent.MouseButtonRelease, QEvent.KeyRelease, QEvent.Drop, QEvent.Wheel)):
            # Serialize after the control has processed the gesture. Do not
            # leave the most recent edit waiting for the periodic fallback.
            self._input_save.start(0)
        return super().eventFilter(obj, event)

    def _connect_input(self, device, channel):
        # The shared constructor asks to restore desktop MIDI preferences.
        # Instrument instances receive their notes exclusively from the host.
        pass

    def open_audio_settings(self, **kwargs):
        if self.overlays.panels:
            return
        def apply_settings(dialog):
            self.play_settings.update(dialog.get_settings())
            self._apply_preferences()
            self.save_full_ui_state()
        dialog = AppearanceDialog(self.play_settings, self, is_dark=self.is_dark_theme)
        self.overlays.show(dialog, apply_settings)

    def _hold_changed(self, checked):
        self.hold_btn.set_action("pin-off" if checked else "pin", "继续跟随输入" if checked else "冻结当前音符")
        if not checked:
            self._follow_host()

    def clear_all_selection(self):
        # Clearing also releases a frozen display. The base workspace restores
        # manual selections after MIDI release, so clear both layers at once.
        self.bridge.clear_notes()
        self._input_timer.stop()
        self._host_keys.clear()
        self._input_keys.clear()
        self._input_lookup = None
        self._set_live_ink(())
        self.host_monitor.show_notes(bytes(128), bytes(128), self.host_monitor.playing)
        self.hold_btn.setChecked(False)
        self.hold_btn.set_action("pin", "冻结当前音符")
        self.hold_btn.setEnabled(False)
        super().clear_all_selection()
        self.save_full_ui_state()

    def receive_notes(self, velocities, flags, playing):
        if self._closing or len(velocities) != 128 or len(flags) != 128:
            return
        self.host_monitor.show_notes(velocities, flags, playing)
        self._host_keys = {pitch for pitch, _, _ in self.host_monitor.voices}
        if not self.hold_btn.isChecked():
            self._follow_host()

    def _follow_host(self):
        self.hold_btn.setEnabled(bool(self._host_keys))
        # Live provenance is optional. Unmarked events keep the user's normal
        # chord colours, even when a host mixes live and recorded notes.
        self._set_live_ink(tuple(p - 36 for p, _, f in self.host_monitor.voices if f & 4))
        if self._input_keys == self._host_keys and bool(self._input_keys) == bool(self.piano_view.input_indices):
            return
        self._input_keys = self._host_keys.copy()
        self._display_input()

    def _set_live_ink(self, indices):
        if self.staff.sounding == indices:
            return
        folded = tuple(i if 0 <= i < 48 else i % 12 + (36 if i > 47 else 0) for i in indices)
        for view in (self.staff, self.piano_view, self.guitar_view):
            view.sounding = folded if view is self.piano_view else indices
            view.pressure = 1. if indices else 0.
            view.update()

    def refresh_analysis_from_piano(self):
        if not self._restoring and not self.piano_view.input_indices:
            self._input_keys.clear()
            self._input_lookup = None
            self._set_live_ink(())
        super().refresh_analysis_from_piano()

    def save_full_ui_state(self):
        raw = encode(self, self._legacy)
        overflow = len(raw) > LIMIT
        if overflow != self.host_monitor.overflow:
            self.host_monitor.overflow = overflow
            self.host_monitor.update()
        if not overflow and raw != self._saved:
            self.bridge.save(raw)
            self._saved = raw

    def closeEvent(self, event):
        if self._closing:
            event.accept()
            return
        self._closing = True
        self.overlays.close_menu()
        QApplication.instance().removeEventFilter(self)
        self._input_save.stop()
        self._save_timer.stop()
        super().closeEvent(event)


def create_app(argv):
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    if hasattr(QGuiApplication, "setHighDpiScaleFactorRoundingPolicy"):
        QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(argv)
    app.setApplicationName("Chordior VST3")
    if app.platformName() == "offscreen" and not QFontDatabase().families():
        fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
        for name in ("segoeui.ttf", "seguisb.ttf", "segoeuib.ttf", "seguisym.ttf",
                     "msyh.ttc", "msyhbd.ttc", "consola.ttf"):
            if (fonts / name).is_file():
                QFontDatabase.addApplicationFont(str(fonts / name))
        app.setFont(QFont("Microsoft YaHei UI", 10))
    app.setStartDragDistance(15)
    app.setWindowIcon(QIcon(resource_path("assets/app_icon_hd.ico")))
    return app


def self_test(app):
    class Probe:
        def clear_notes(self):
            pass

        def restore(self):
            return b""

        def save(self, raw):
            self.raw = raw

    probe = Probe()
    window = AnalyzerWindow(probe)
    window.setAttribute(Qt.WA_DontShowOnScreen)
    window.resize(1024, 660)
    window.show()
    try:
        app.processEvents()
        notes = bytearray(128)
        for pitch in (60, 64, 67, 71):
            notes[pitch] = 99
        window.receive_notes(notes, bytes([9]) * 128, True)
        if (window._analysis["name"] != "C Maj7" or window.scales_list.count() != 18
                or window.staff.indices != [24, 28, 31, 35] or window.grab().isNull()
                or window.input_btn.isVisible() or window.volume_slider.isVisible()):
            return 1
        window.hold_btn.click()
        window.receive_notes(bytes(128), bytes(128), False)
        if not window.piano_view.input_indices:
            return 2
        window.hold_btn.click()
        window.toggle_theme()
        window.save_full_ui_state()
        if window.piano_view.input_indices or decode(probe.raw).get("is_dark_theme") is not False:
            return 3
        return 0
    finally:
        window.close()


def run_editor(app, bridge):
    window = AnalyzerWindow(bridge)
    try:
        bridge.attach(window, window.receive_notes)
        return app.exec_()
    finally:
        # Closing saves remaining edits. The bridge rejects stale writes after
        # a host preset switch. Destroy old timers before reading the new chunk.
        window.close()
        window.deleteLater()
        app.sendPostedEvents(None, QEvent.DeferredDelete)


def main(argv):
    if argv[1:] != ["--self-test"] and not (len(argv) == 3 and argv[1] == "--vst-view" and argv[2]):
        return 2
    os.environ.update(QT_QPA_PLATFORM="offscreen", QT_FONT_DPI="96", QT_SCALE_FACTOR="1")
    app = create_app(argv[:1])
    app.setQuitOnLastWindowClosed(False)
    while True:
        with TemporaryDirectory(prefix="chordior-view-") as profile:
            # The shared preset library uses only this per-instance scratch
            # profile. A fresh directory also isolates a host preset reload.
            os.environ["CHORDIOR_CONFIG_DIR"] = profile
            if argv[1] == "--self-test":
                return self_test(app)
            from bridge import MonitorBridge
            result = run_editor(app, MonitorBridge(argv[2]))
        if result != 23:
            return result


if __name__ == "__main__":
    sys.exit(main(sys.argv))
