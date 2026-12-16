"""Chordior for Windows. Instruments, recognition and harmony share one selection."""
import json
import os
import sys

import PyQt5


def _prepare_qt():
    """Resolve the local Qt distribution even on hosts with restricted DLL lookup."""
    base = os.path.dirname(PyQt5.__file__)
    for subdir in ("Qt5", "Qt", ""):
        root = os.path.join(base, subdir)
        platforms = os.path.join(root, "plugins", "platforms")
        if os.path.isdir(platforms):
            os.environ.setdefault("QT_QPA_PLATFORM_PLUGIN_PATH", platforms)
            if sys.platform == "win32" and sys.version_info < (3, 8):
                import ctypes
                for module in ("Core", "Gui", "Widgets", "Svg"):
                    library = os.path.join(root, "bin", "Qt5" + module + ".dll")
                    if os.path.isfile(library):
                        ctypes.WinDLL(library)
            break


_prepare_qt()

def resource_path(relative_path):
    """获取资源绝对路径，兼容 PyInstaller 单文件打包临时解压目录与源码所在目录"""
    if hasattr(sys, '_MEIPASS'):
        return os.path.join(sys._MEIPASS, relative_path)
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), relative_path)

from PyQt5.QtCore import QEvent, QSignalBlocker, Qt, QTimer
from PyQt5.QtGui import QColor, QFont, QGuiApplication, QIcon, QKeySequence
from PyQt5.QtWidgets import (QApplication, QHBoxLayout, QMainWindow,
                             QShortcut, QSlider, QSplitter, QToolTip, QVBoxLayout,
                             QWidget)

from analysis_views import LiveStaff, Segments, ZoomableScalesListWidget, mode_names
from audio_settings_dialog import (AudioSettingsDialog, COORDINATED_PRESETS, PLAY_MODES, TIMBRES,
                                   populate_timbres, update_timbre_tip)
from audio_synth import SynthEngine
from circle_of_fifths import CircleOfFifthsWidget
from controls import Action, CaptionButtons, Combo, ElideLabel, Glyph, SearchField, label, rule
from guitar_widget import DEFAULT_GUITAR_SCHEME, GuitarFretboardView
from harmony_deck import HarmonyDeck
from midi_input import MidiInput
from notation import pitch_name, scale_spellings, tonic_name
from piano_widget import DEFAULT_COLOR_SCHEME, ZoomablePianoView
from preferences import settings_for
from progression_studio import ProgressionStudioWidget
from scale_ui import MAJOR, MINOR
from styles import Backdrop, Dissolve, GlassBand, animate, apply_window_theme, transition
from window_frame import WindowFrame
from theory_engine import (CHORD_CATEGORIES, MODES, NOTE_NAMES, analyze_chord_structure,
                           get_all_scales, get_chord_notes, note_name_to_pitch_class)


INSTRUMENTS = (("keys", "仅钢琴"), ("guitar", "仅吉他"), ("rows-2", "钢琴与吉他"))


def _row(parent=None, spacing=8, margin=(0, 0, 0, 0)):
    row = QHBoxLayout(parent)
    row.setContentsMargins(*margin)
    row.setSpacing(spacing)
    return row


def _column(parent, margin=0, spacing=8):
    col = QVBoxLayout(parent)
    col.setContentsMargins(margin, margin, margin, margin)
    col.setSpacing(spacing)
    return col


def _set_combo(combo, value):
    idx = combo.findData(value)
    if idx >= 0:
        lock = QSignalBlocker(combo)
        combo.setCurrentIndex(idx)
        del lock


class ChordStudioMainWindow(WindowFrame, QMainWindow):
    VIEW_MODE_PIANO_ONLY = 0
    VIEW_MODE_GUITAR_ONLY = 1
    VIEW_MODE_BOTH = 2

    def __init__(self, store=None, synth=None):
        super().__init__()
        self.setWindowTitle("Chordior")
        self.setWindowIcon(QIcon(resource_path("assets/app_icon_hd.ico")))
        self.setMinimumSize(940, 610)
        self.settings_store = store if store is not None else settings_for()
        store = self.settings_store
        self.is_dark_theme = store.value("is_dark_theme", True, type=bool)
        self.current_view_mode = store.value("instrument_view_mode", 2, type=int)
        if self.current_view_mode not in range(3):
            self.current_view_mode = 2
        self.scale_sort_mode = int(store.value("scale_sort_mode", 0, type=int) == 1)
        self.current_scale_root, self.current_scale_mode = "", ""
        self.current_scale_pitch_classes = set()
        self.all_scales = get_all_scales()
        self.scale_index = [(name.split(" ", 1)[0], name.split(" ", 1)[1],
                             tuple(note_name_to_pitch_class(n) for n in notes))
                            for name, notes in self.all_scales.items()]
        self._analysis = analyze_chord_structure([])
        self._restoring = True
        self._undo, self._redo, self._last = [], [], None
        self._manual_split = False
        self._preview = None
        self._comparison_scale = None
        self._note_origin = None
        self.synth = synth if synth is not None else SynthEngine(self)
        self.midi_input = MidiInput(self)
        self._input_dialog = None
        self._input_keys = set()
        self._input_lookup = None
        self._input_timer = QTimer(self)
        self._input_timer.setSingleShot(True)
        self._input_timer.setTimerType(Qt.PreciseTimer)
        self._input_timer.timeout.connect(self._display_input)
        self.midi_input.note_on.connect(self._input_note_on)
        self.midi_input.note_off.connect(self._input_note_off)
        self.midi_input.error_occurred.connect(self._input_error)
        self.load_audio_settings()
        self.prog_studio = ProgressionStudioWidget(synth_engine=self.synth, parent=self)
        self.prog_studio.preview_chord_requested.connect(self.on_progression_chord_preview)
        self.prog_studio.add_curr_btn.clicked.connect(self.add_current_to_progression)
        self.prog_studio.installEventFilter(self)
        self.init_ui()
        self.init_frame(self.toolbar)
        self._normal_geometry = None
        self._normal_state = Qt.WindowNoState
        self._sound_motion = transition(self, self._sound_frame)
        if hasattr(self.synth, "notes_played"):
            self.synth.notes_played.connect(self._sound_started)
        if hasattr(self.synth, "error_occurred"):
            self.synth.error_occurred.connect(self._audio_error)
        self.apply_theme(self.is_dark_theme)
        self.restore_full_ui_state()
        self._restoring = False
        self._update_analysis_and_scales_list(keep_scale=True)
        self._last = self._selection_state()
        if self.settings_store.contains("search_chord_root"):
            self._sync_chord_dropdowns(store.value("search_chord_root", ""), store.value("search_chord_type_data", ""))
        self._bind_shortcuts()
        self.workspace.setFocusPolicy(Qt.ClickFocus)
        self.workspace.setFocus()
        self._connect_input(self.play_settings["midi_input_device"], self.play_settings["midi_input_channel"])

    def _bind_shortcuts(self):
        for key, slot in [("Space", self.play_current_selection), ("Ctrl+P", self.toggle_progression_window),
                          ("Ctrl+G", self.cycle_instrument_view_mode), ("Ctrl+D", self.toggle_theme),
                          ("Ctrl+F", self.focus_search), ("Ctrl+Return", self.add_current_to_progression),
                          ("Ctrl+Z", self.undo_selection), ("Ctrl+Y", self.redo_selection),
                          ("Ctrl+Shift+Z", self.redo_selection), ("Esc", self.escape_selection),
                          ("Ctrl+,", self.open_audio_settings), ("Ctrl+M", self.open_input_settings),
                          ("F11", self.toggle_full_screen)]:
            QShortcut(QKeySequence(key), self, slot)

    def load_audio_settings(self):
        self.voice_leading_step_count = 0
        preset_name = self.settings_store.value('color_preset_name', next(iter(COORDINATED_PRESETS)))
        matched_preset = COORDINATED_PRESETS.get(preset_name)

        default_piano = dict(DEFAULT_COLOR_SCHEME)
        default_guitar = dict(DEFAULT_GUITAR_SCHEME)
        if matched_preset:
            default_piano.update(matched_preset["piano"])
            default_guitar.update(matched_preset["guitar"])

        # 优先读取 JSON 整体配置，多级安全容错
        def read_scheme(prefix, default_dict):
            raw_json = self.settings_store.value(f"{prefix}_color_scheme_json", "")
            if raw_json:
                try:
                    data = json.loads(raw_json) if isinstance(raw_json, str) else raw_json
                    if isinstance(data, dict):
                        res = dict(default_dict)
                        res.update({k: v for k, v in data.items()
                                    if k in res and isinstance(v, str) and QColor(v).isValid()})
                        return res
                except Exception:
                    pass

            res = dict(default_dict)
            for k in default_dict.keys():
                v = self.settings_store.value(f"{prefix}_{k}")
                if not v:
                    short_k = k.replace('_color', '')
                    v = self.settings_store.value(f"{prefix}_{short_k}")
                if not v:
                    v = self.settings_store.value(k)
                if v and QColor(str(v)).isValid():
                    res[k] = str(v)
            return res

        piano_scheme = read_scheme('piano', default_piano)
        guitar_scheme = read_scheme('guitar', default_guitar)

        self.play_settings = {
            'voicing_strategy': self.settings_store.value('voicing_strategy', 'Voice-Leading Compact'),
            'contraction_interval': int(self.settings_store.value('contraction_interval', 4)),
            'scales_list_density': self.settings_store.value('scales_list_density', 'compact'),
            'timbre': self.settings_store.value('timbre', 'Grand Piano'),
            'velocity': max(1, min(127, self.settings_store.value('velocity', 84, type=int))),
            'midi_input_device': self.settings_store.value('midi_input_device', '', type=str),
            'midi_input_channel': max(0, min(16, self.settings_store.value('midi_input_channel', 0, type=int))),
            'mode': self.settings_store.value('mode', 'Simultaneous'),
            'pattern': self.settings_store.value('pattern', 'Up'),
            'speed': float(self.settings_store.value('speed', 0.12)),
            'volume': float(self.settings_store.value('volume', 0.85)),
            'octave_shift': int(self.settings_store.value('octave_shift', 0)),
            'highlight_guitar_root': bool(self.settings_store.value('highlight_guitar_root', True, type=bool)),
            'distinguish_guitar_octaves': bool(self.settings_store.value('distinguish_guitar_octaves', True, type=bool)),
            'guitar_octave_fade_opacity': float(self.settings_store.value('guitar_octave_fade_opacity', 0.38)),
            'color_preset_name': preset_name,
            'piano_color_scheme': piano_scheme,
            'guitar_color_scheme': guitar_scheme
        }

        if self.play_settings["timbre"] not in dict(TIMBRES).values():
            self.play_settings["timbre"] = "Grand Piano"

    def save_audio_settings(self):
        for k, v in self.play_settings.items():
            if k == 'piano_color_scheme' and isinstance(v, dict):
                self.settings_store.setValue("piano_color_scheme_json", json.dumps(v))
                for ck, cv in v.items():
                    self.settings_store.setValue(f"piano_{ck}", cv)
                    self.settings_store.setValue(f"piano_{ck.replace('_color', '')}", cv)
            elif k == 'guitar_color_scheme' and isinstance(v, dict):
                self.settings_store.setValue("guitar_color_scheme_json", json.dumps(v))
                for ck, cv in v.items():
                    self.settings_store.setValue(f"guitar_{ck}", cv)
                    self.settings_store.setValue(f"guitar_{ck.replace('_color', '')}", cv)
            elif isinstance(v, dict):
                for ck, cv in v.items():
                    self.settings_store.setValue(ck, cv)
            else:
                self.settings_store.setValue(k, v)


    def init_ui(self):
        self.workspace = Backdrop()
        self.setCentralWidget(self.workspace)
        self.outer_layout = _column(self.workspace, 0, 0)
        self._make_toolbar()
        self.workspace_splitter = QSplitter(Qt.Horizontal)
        self.workspace_splitter.setHandleWidth(5)
        self.workspace_splitter.setChildrenCollapsible(False)
        self.outer_layout.addWidget(self.workspace_splitter, 1)
        self.stage = QWidget()
        self.stage_layout = _column(self.stage, spacing=12)
        self._make_readout()
        self._make_instruments()
        self._make_harmony()
        self.workspace_splitter.addWidget(self.stage)
        self._make_sidebar()
        self.workspace_splitter.addWidget(self.sidebar)
        self.workspace_splitter.setStretchFactor(0, 1)
        self.workspace_splitter.setStretchFactor(1, 0)
        self.workspace_splitter.setSizes([1030, 346])
        self.workspace_splitter.splitterMoved.connect(self._splitter_moved)
        self.dissolve = Dissolve(self.workspace)

    def _make_toolbar(self):
        self.toolbar = GlassBand()
        self.toolbar.setFixedHeight(62)
        self.bar = _row(self.toolbar, 6, (22, 0, 7, 0))
        self.mark = Glyph("brand", 28, "tint")
        self.bar.addWidget(self.mark)
        self.brand = label("Chordior", "brand")
        self.bar.addWidget(self.brand)
        self.bar.addSpacing(12)
        self.bar.addWidget(rule(True, 24))
        self.quick_timbre_combo = Combo("音色", icon="audio-lines", width=143, quiet=True)
        self.quick_mode_combo = Combo("演奏方式", icon="chart-no-axes-column-increasing", width=142, quiet=True)
        populate_timbres(self.quick_timbre_combo)
        for display, key in PLAY_MODES:
            self.quick_mode_combo.addItem(display, key)
        _set_combo(self.quick_timbre_combo, self.play_settings["timbre"])
        update_timbre_tip(self.quick_timbre_combo)
        _set_combo(self.quick_mode_combo, self.play_settings["mode"])
        self.bar.addWidget(self.quick_timbre_combo)
        self.bar.addWidget(self.quick_mode_combo)
        self.quick_timbre_combo.currentIndexChanged.connect(
            lambda: self.on_quick_timbre_changed(self.quick_timbre_combo.currentData()))
        self.quick_mode_combo.currentIndexChanged.connect(
            lambda: self.on_quick_mode_changed(self.quick_mode_combo.currentData()))
        self.input_btn = Action("midi", "MIDI 键盘输入", self.open_input_settings,
                                size=30, glyph=19, shortcut="Ctrl+M")
        self.bar.addWidget(self.input_btn)
        self.volume_btn = Action("volume-2", "静音", self.toggle_mute, size=30, glyph=17)
        self.volume_slider = QSlider(Qt.Horizontal)
        self.volume_slider.setAccessibleName("主音量")
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setFixedWidth(95)
        self.volume_slider.setFixedHeight(30)
        self.volume_slider.valueChanged.connect(self._volume_changed)
        self.last_volume = 85
        self.bar.addWidget(self.volume_btn)
        self.bar.addWidget(self.volume_slider)
        self.bar.addStretch()
        self.view_modes = Segments(INSTRUMENTS, size=32)
        self.view_modes.setAccessibleName("乐器视图")
        self.view_modes.setCurrentIndex(self.current_view_mode)
        self.view_modes.currentChanged.connect(self.update_instrument_view_mode)
        self.bar.addWidget(self.view_modes)
        self.bar.addSpacing(6)
        self.bar.addWidget(rule(True, 24))
        self.prog_open_btn = Action("list-music", "和弦进行工坊", self.toggle_progression_window,
                                    checkable=True, shortcut="Ctrl+P")
        self.theme_btn = Action("sun", "浅色主题", self.toggle_theme, shortcut="Ctrl+D")
        self.settings_btn = Action("settings-2", "声音与外观", self.open_audio_settings, shortcut="Ctrl+,")
        self.fullscreen_btn = Action("fullscreen", "全屏练习", self.toggle_full_screen, shortcut="F11")
        for btn in (self.prog_open_btn, self.theme_btn, self.settings_btn, self.fullscreen_btn):
            self.bar.addWidget(btn)
        self.caption_rule = rule(True, 22)
        self.bar.addWidget(self.caption_rule)
        self.caption_buttons = CaptionButtons(self)
        self.bar.addWidget(self.caption_buttons)
        self.outer_layout.addWidget(self.toolbar)

    def _make_readout(self):
        self.readout = QWidget()
        self.readout.setFixedHeight(125)
        self.readout_row = _row(self.readout, 14, (23, 10, 17, 10))
        self.result_col = _column(None, spacing=0)
        self.result_col.addStretch()
        self.chord_display_label = ElideLabel(px=40, weight=QFont.DemiBold, minimum=20)
        self.chord_display_label.setAccessibleName("和弦识别结果")
        self.chord_notes_label = ElideLabel(px=16, weight=QFont.DemiBold, tone="tint")
        self.chord_notes_label.setAccessibleName("构成音")
        self.result_col.addWidget(self.chord_display_label)
        self.result_col.addWidget(self.chord_notes_label)
        self.result_col.addStretch()
        self.readout_row.addLayout(self.result_col, 10)
        self.staff = LiveStaff()
        self.readout_row.addWidget(self.staff, 9)
        self.readout_row.addWidget(rule(True, 59))
        self.lookup = _column(None, spacing=5)
        self.lookup.addStretch()
        self.root_combo = Combo("和弦根音", small=True, kind="pitch")
        self.root_combo.setMaximumWidth(208)
        self.root_combo.setMaxVisibleItems(14)
        self.root_combo.addItem("根音", "")
        for n in NOTE_NAMES:
            self.root_combo.addItem(n, n)
        self.type_combo = Combo("和弦类型", small=True, kind="chord")
        self.type_combo.setMaximumWidth(208)
        self.type_combo.addItem("和弦类型", "")
        for group, items in CHORD_CATEGORIES.items():
            for name, _, description in items:
                self.type_combo.addItem(name + "  ·  " + description.split(" (")[0], name)
                self.type_combo.setItemData(self.type_combo.count() - 1, group, Qt.UserRole + 1)
        for combo in (self.root_combo, self.type_combo):
            combo.model().item(0).setEnabled(False)
        self.lookup.addWidget(self.root_combo)
        self.lookup.addWidget(self.type_combo)
        self.lookup.addStretch()
        self.readout_row.addLayout(self.lookup, 7)
        self.type_combo.activated.connect(self.on_search_preset_chord)
        self.root_combo.activated.connect(self.on_search_preset_chord)
        self.actions_grid = _column(None, spacing=2)
        self.undo_btn = Action("undo-2", "撤销选音", self.undo_selection, size=30, glyph=16, shortcut="Ctrl+Z")
        self.redo_btn = Action("redo-2", "重做选音", self.redo_selection, size=30, glyph=16, shortcut="Ctrl+Y")
        self.clear_btn = Action("eraser", "清空选音与调式", self.clear_all_selection, size=30, glyph=17)
        self.add_to_prog_btn = Action("list-plus", "加入和弦进行", self.add_current_to_progression,
                                      size=30, glyph=18, shortcut="Ctrl+Enter")
        for buttons in ((self.undo_btn, self.redo_btn), (self.clear_btn, self.add_to_prog_btn)):
            line = _row(spacing=2)
            for btn in buttons:
                line.addWidget(btn)
            self.actions_grid.addLayout(line)
        self.readout_row.addLayout(self.actions_grid)
        self.play_btn = Action("play", "试听当前选音", self.play_current_selection,
                               size=53, glyph=22, kind="play", shortcut="Space")
        self.readout_row.addWidget(self.play_btn)
        self.stage_layout.addWidget(self.readout)

    def _make_instruments(self):
        self.instruments_panel = QWidget()
        self.instruments_layout = _column(self.instruments_panel, 0, 13)
        self.piano_view = ZoomablePianoView()
        self.guitar_view = GuitarFretboardView()
        self.piano_view.notes_changed.connect(self.refresh_analysis_from_piano)
        self.piano_view.key_pressed.connect(self.on_single_piano_key_pressed)
        self.guitar_view.fret_clicked.connect(self.on_guitar_fret_clicked)
        self.piano_view.pitch_hovered.connect(self.guitar_view.set_linked_pitch)
        self.guitar_view.pitch_hovered.connect(self.piano_view.set_linked_pitch)
        self.pitch_labels = []
        self.instrument_headers = []
        for view, name, icon, extent in ((self.piano_view, "钢琴", "keys", "C2 – B5"),
                                         (self.guitar_view, "吉他指板", "guitar", "E  A  D  G  B  E")):
            section = QWidget()
            col = _column(section, spacing=9)
            caption = QWidget()
            self.instrument_headers.append(caption)
            header = _row(caption, spacing=9)
            header.addWidget(Glyph(icon, 18))
            header.addWidget(label(name, "section"))
            header.addWidget(label(extent, "muted"))
            header.addStretch()
            note = label("", "metric")
            header.addWidget(note)
            self.pitch_labels.append(note)
            col.addWidget(caption)
            col.addWidget(view, 1)
            if view is self.piano_view:
                self.piano_container = section
            else:
                self.guitar_container = section
            self.instruments_layout.addWidget(section, 9 if view is self.piano_view else 11)
        self.piano_view.pitch_hovered.connect(self._show_pitch)
        self.guitar_view.pitch_hovered.connect(self._show_pitch)
        self.stage_layout.addWidget(self.instruments_panel, 1)

    def _show_pitch(self, index):
        for target in self.pitch_labels:
            target.setText(pitch_name(index, self.piano_view.note_names) if index >= 0 else "")

    def _make_harmony(self):
        self.harmony_panel = HarmonyDeck()
        self.harmonic_matrix = self.harmony_panel.main
        self.harmony_panel.comparison_chord.connect(self._play_comparison)
        self.harmony_panel.rows_changed.connect(self._adapt_layout)
        self.harmonic_matrix.scale_changed.connect(self.on_harmonic_matrix_scale_changed)
        self.harmonic_matrix.chord_triggered.connect(self.on_harmonic_matrix_chord_triggered)
        self.stage_layout.addWidget(self.harmony_panel)

    def _make_sidebar(self):
        self.sidebar = GlassBand(side=True)
        self.sidebar.setMinimumWidth(248)
        self.sidebar.setMaximumWidth(480)
        self.side_layout = _column(self.sidebar, 17, 9)
        self.circle_widget = CircleOfFifthsWidget()
        self.circle_widget.key_selected.connect(self.on_circle_key_selected)
        self.side_layout.addWidget(self.circle_widget)
        self.side_divider = rule()
        self.side_layout.addWidget(self.side_divider)
        results = _row(spacing=5)
        self.matches_title = label("匹配调式", "section")
        results.addWidget(self.matches_title)
        self.scales_tip_label = label("180", "metric")
        results.addWidget(self.scales_tip_label)
        results.addStretch()
        self.filter_btn = Action("search", "筛选调式", self._toggle_search, size=30,
                                 glyph=16, checkable=True, shortcut="Ctrl+F")
        self.sort_btn = Action("list-tree", "按调式分组", self.on_scale_sort_changed,
                               size=30, glyph=16, checkable=True)
        self.sort_btn.setChecked(self.scale_sort_mode == 1)
        self.circle_toggle = Action("panel-top-close", "收起五度圈", self._side_mode,
                                    size=30, glyph=16, checkable=True)
        results.addWidget(self.filter_btn)
        results.addWidget(self.sort_btn)
        results.addWidget(self.circle_toggle)
        self.side_layout.addLayout(results)
        self.filter_edit = SearchField()
        self.filter_edit.setPlaceholderText("主音或调式")
        self.filter_edit.setAccessibleName("筛选匹配调式")
        self.filter_edit.textChanged.connect(self._refresh_matches)
        self.filter_edit.returnPressed.connect(self._choose_first_result)
        self.filter_edit.hide()
        self.side_layout.addWidget(self.filter_edit)
        self.scales_list = ZoomableScalesListWidget()
        for source in (self.scales_list, self.circle_widget):
            source.comparison_requested.connect(self.harmony_panel.add)
            source.dragging_scale.connect(self.harmony_panel.show_source)
        self.scales_list.itemClicked.connect(self.on_scale_item_clicked)
        self.scales_list.preview_changed.connect(self._preview_mode)
        self.side_layout.addWidget(self.scales_list, 1)
        self.sidebar.installEventFilter(self)

    def _side_mode(self, collapsed):
        self.circle_widget.setVisible(not collapsed)
        self.side_divider.setVisible(not collapsed)
        self.circle_toggle.setChecked(collapsed)
        self.circle_toggle.set_action("panel-top-open" if collapsed else "panel-top-close",
                                      "显示五度圈" if collapsed else "收起五度圈")
        self._fit_circle()

    def _fit_circle(self, *_):
        if not hasattr(self, "circle_widget"):
            return
        extra = 6 if self.filter_edit.isHidden() else 45
        ideal = min(self.sidebar.width() - 31, round(self.sidebar.height() * .47),
                    self.sidebar.height() - 242 - extra, 388)
        self.circle_widget.setFixedHeight(max(212, ideal))

    def _splitter_moved(self, *_):
        self._manual_split = True
        self._fit_circle()

    def _toggle_search(self, checked):
        self.filter_edit.setVisible(checked)
        if checked:
            self.filter_edit.setFocus()
            self.filter_edit.selectAll()
        else:
            self.filter_edit.clear()
        self._fit_circle()

    def focus_search(self):
        self.filter_btn.setChecked(True)
        self._toggle_search(True)

    def _choose_first_result(self):
        item = self.scales_list.item(0)
        if item and item.data(Qt.UserRole):
            self.on_scale_item_clicked(item)
            self.scales_list.setFocus()

    def eventFilter(self, obj, event):
        if obj is getattr(self, "sidebar", None) and event.type() == QEvent.Resize:
            self._fit_circle()
        if obj is self.prog_studio and hasattr(self, "prog_open_btn"):
            if event.type() in (QEvent.Show, QEvent.Hide):
                self.prog_open_btn.setChecked(event.type() == QEvent.Show)
        return super().eventFilter(obj, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not hasattr(self, "dissolve"):
            return
        self.dissolve.reset()
        self._adapt_layout()

    def _adapt_layout(self):
        compact = self.height() < 810 or self.width() < 1160
        short = self.height() < 680
        narrow = self.width() < 1120
        self.toolbar.setFixedHeight(46 if short else 52 if compact else 59)
        self.readout.setFixedHeight(77 if short else 93 if compact else 116)
        gap = 3 if short else 6 if compact else 10
        available = self.height() - self.toolbar.height() - self.readout.height() - gap * 2
        minimum = self.piano_view.minimumHeight() + self.guitar_view.minimumHeight() + 5
        self.harmony_panel.fit(self.height(), available - minimum)
        room = available - self.harmony_panel.height()
        tight = self.current_view_mode == 2 and room < 318
        for caption in self.instrument_headers:
            caption.setVisible(not tight)
        self.instruments_layout.setSpacing(4 if tight or short else 9 if compact else 15)
        for container in (self.piano_container, self.guitar_container):
            container.layout().setSpacing(3 if short else 5 if compact else 7)
        self.readout_row.setSpacing(7 if narrow else 14)
        self.readout_row.setContentsMargins(3, 4, 0, 3)
        outer = 13 if narrow else 18 if compact else 25
        self.bar.setContentsMargins(outer, 0, 6, 0)
        self.stage_layout.setContentsMargins(outer, 0, outer - 5, 0)
        self.stage_layout.setSpacing(gap)
        self.side_layout.setContentsMargins(*(11 if compact else 17,) * 4)
        self.sidebar.setMaximumWidth(min(480, max(250, int(self.width()*.329))))
        self.volume_slider.setVisible(not narrow)
        self.quick_timbre_combo.setFixedWidth(121 if narrow else 143)
        self.quick_mode_combo.setFixedWidth(122 if narrow else 142)
        self.brand.setVisible(self.width() >= 1000)
        if not self._manual_split:
            side = min(410, max(248, int(self.width() * .267)))
            self.workspace_splitter.setSizes([self.width() - side - self.workspace_splitter.handleWidth(), side])
        self._fit_circle()

    def toggle_full_screen(self):
        if self.isFullScreen():
            self.setWindowState(self._normal_state)
            self.fullscreen_btn.set_action("fullscreen", "全屏练习")
        else:
            self._normal_state = self.windowState()
            self._normal_geometry = self.saveGeometry()
            self.showFullScreen()
            self.fullscreen_btn.set_action("shrink", "退出全屏")
        self.caption_rule.setVisible(not self.isFullScreen())
        self.caption_buttons.sync_state()

    def apply_theme(self, is_dark):
        self.is_dark_theme = bool(is_dark)
        self.theme_btn.set_action("sun" if is_dark else "moon", "切换到浅色主题" if is_dark else "切换到深色主题")
        apply_window_theme(self, self.is_dark_theme)
        self.prog_studio.apply_theme(self.is_dark_theme)
        for row in [self.harmonic_matrix] + self.harmony_panel.rows:
            row.apply_theme(self.is_dark_theme)
        if not self._restoring:
            self.settings_store.setValue("is_dark_theme", self.is_dark_theme)

    def toggle_theme(self):
        self.dissolve.capture()
        self.apply_theme(not self.is_dark_theme)
        self.dissolve.reveal()

    def center_on_screen(self):
        available = (self.screen() or QApplication.primaryScreen()).availableGeometry()
        w, h = max(940, min(1540, round(available.width()*.92))), max(610, min(955, round(available.height()*.89)))
        self.resize(w, h)
        self.move(available.center() - self.rect().center())

    def on_scale_sort_changed(self):
        self.scale_sort_mode = int(self.sort_btn.isChecked())
        self.settings_store.setValue("scale_sort_mode", self.scale_sort_mode)
        self._refresh_matches()

    def cycle_instrument_view_mode(self):
        self.update_instrument_view_mode((self.current_view_mode + 1) % 3)

    def update_instrument_view_mode(self, mode):
        if mode not in (0, 1, 2):
            return
        change = not self._restoring and mode != self.current_view_mode
        if change:
            self.dissolve.capture()
        self.current_view_mode = mode
        blocker = QSignalBlocker(self.view_modes)
        self.view_modes.setCurrentIndex(mode)
        del blocker
        self.piano_container.setVisible(mode != self.VIEW_MODE_GUITAR_ONLY)
        self.guitar_container.setVisible(mode != self.VIEW_MODE_PIANO_ONLY)
        self._adapt_layout()
        self.guitar_view.set_linked_pitch(-1)
        self.piano_view.set_linked_pitch(-1)
        self._show_pitch(-1)
        if change:
            self.settings_store.setValue("instrument_view_mode", mode)
            self.instruments_layout.activate()
            self.dissolve.reveal()

    def toggle_progression_window(self):
        if self.prog_studio.isVisible():
            self.prog_studio.hide()
        else:
            self.prog_studio.show()
            self.prog_studio.raise_()
            self.prog_studio.activateWindow()

    def _apply_preferences(self):
        settings = self.play_settings
        self.piano_view.set_color_scheme(settings["piano_color_scheme"])
        self.guitar_view.set_color_scheme(settings["guitar_color_scheme"])
        self.guitar_view.set_highlight_root(settings["highlight_guitar_root"])
        self.guitar_view.set_octave_fade_opacity(settings["guitar_octave_fade_opacity"])
        self.guitar_view.set_distinguish_octaves(settings["distinguish_guitar_octaves"])
        _set_combo(self.quick_timbre_combo, settings["timbre"])
        update_timbre_tip(self.quick_timbre_combo)
        _set_combo(self.quick_mode_combo, settings["mode"])
        self.volume_slider.setValue(round(settings["volume"] * 100))
        self._volume_changed(self.volume_slider.value())
        if self.scales_list.density_mode != settings["scales_list_density"]:
            self.scales_list.apply_density(settings["scales_list_density"])

    def open_input_settings(self):
        self.open_audio_settings(focus_input=True)

    def open_audio_settings(self, *, focus_input=False):
        dialog = AudioSettingsDialog(self.play_settings, self, is_dark=self.is_dark_theme)
        self._input_dialog = dialog
        dialog.input_changed.connect(self._connect_input)
        self._input_status(self.midi_input.last_error)
        if focus_input:
            dialog.midi_device_combo.setFocus(Qt.ShortcutFocusReason)
        if dialog.exec_():
            self.synth.stop()
            self.play_settings.update(dialog.get_settings())
            self._apply_preferences()
            self.save_audio_settings()
        self._input_dialog = None
        self._connect_input(self.play_settings["midi_input_device"], self.play_settings["midi_input_channel"])
        dialog.deleteLater()

    def _connect_input(self, device, channel):
        if (device, channel) != (self.midi_input.device, self.midi_input.channel):
            self._clear_input()
        if self.midi_input.open(device, channel):
            self._input_status()

    def _input_status(self, error=""):
        port = self.midi_input.device
        channel = self.midi_input.channel
        detail = f"通道 {channel}" if channel else "全部通道"
        description = error or (f"{port}  ·  {detail}" if port else "未连接")
        self.input_btn.kind = "danger" if error else "tonal" if port else "plain"
        self.input_btn.set_action("midi", "MIDI 键盘输入    " + description)
        if self._input_dialog is not None:
            idle = "未连接" if self._input_dialog.devices else "未检测到设备"
            self._input_dialog.set_input_status(error or ("已连接" if port else idle), bool(error))

    def _input_error(self, message):
        self._clear_input()
        self._input_status(message)

    def _input_note_on(self, pitch, velocity):
        dialog = self._input_dialog
        settings = dialog.get_settings() if dialog is not None else self.play_settings
        self.synth.play_input_note(pitch, velocity, settings)
        if dialog is not None:
            dialog.show_input_note(pitch, velocity)
        self._input_keys.add(pitch)
        self.input_btn.kind = "primary"
        self.input_btn.update()
        # Deliver every attack immediately. Coalesce the expensive scale-list
        # updates when a keyboard sends several chord tones in one USB packet.
        if not self._input_timer.isActive():
            self._input_timer.start(6)

    def _input_note_off(self, pitch):
        if pitch not in self._input_keys:
            return
        self.synth.release_input_note(pitch)
        self._input_keys.discard(pitch)
        if not self._input_timer.isActive():
            self._input_timer.start(6)

    def _clear_input(self):
        self._input_timer.stop()
        if self._input_keys or self.piano_view.input_indices:
            self.synth.stop_input_notes()
            self._input_keys.clear()
            self._display_input()

    def _display_input(self):
        live = self.piano_view.input_indices
        if not self._input_keys:
            self.input_btn.kind = "tonal" if self.midi_input.device else "plain"
            self.input_btn.update()
            if not live:
                return
        elif not live:
            self._input_lookup = self.root_combo.currentData(), self.type_combo.currentData()
        self.piano_view.set_input_indices(pitch - 36 for pitch in self._input_keys)
        self._update_analysis_and_scales_list(keep_scale=True)
        if not self._input_keys and self._input_lookup is not None:
            self._sync_chord_dropdowns(*self._input_lookup)
            self._input_lookup = None

    def _volume_changed(self, value):
        if value == 0 and self.play_settings["volume"]:
            self.synth.stop()
        self.play_settings["volume"] = value / 100.
        if value:
            self.last_volume = value
        self.volume_btn.set_action("volume-2" if value else "volume-x", "静音" if value else "恢复音量")
        self.volume_slider.setToolTip(f"主音量  {value}%")

    def toggle_mute(self):
        self.volume_slider.setValue(0 if self.volume_slider.value() else self.last_volume)

    def _sound_started(self, indices):
        for view in (self.piano_view, self.guitar_view, self.staff):
            view.sounding = indices
        self._sound_frame(1.)
        animate(self, self._sound_motion, 1., 0., 315, self._sound_frame)

    def _sound_frame(self, value):
        for view in (self.piano_view, self.guitar_view, self.staff):
            view.pressure = value
            view.update()

    def on_quick_timbre_changed(self, timbre_name):
        self.synth.stop()
        self.play_settings["timbre"] = timbre_name
        self.settings_store.setValue("timbre", timbre_name)

    def _audio_error(self, message):
        if self._input_dialog is not None:
            self._input_dialog.status_label.setText(message)
            self._input_dialog.status_label.setToolTip(message)
            return
        if QApplication.activeModalWidget() is not None:
            return
        combo = self.quick_timbre_combo
        QToolTip.showText(combo.mapToGlobal(combo.rect().bottomLeft()), message, combo)

    def on_quick_mode_changed(self, mode_name):
        self.play_settings["mode"] = mode_name
        self.settings_store.setValue("mode", mode_name)

    def on_single_piano_key_pressed(self, abs_idx):
        self.synth.play_single_key(abs_idx, self.play_settings)

    def on_guitar_fret_clicked(self, abs_idx, note_name):
        self.piano_view.toggle_index(abs_idx)

    def on_search_preset_chord(self):
        root, chord_type = self.root_combo.currentData(), self.type_combo.currentData()
        if root and chord_type:
            notes = get_chord_notes(root, chord_type)
            if notes:
                self.apply_notes_to_instruments(notes, strategy="Strict Root", play=True)
                self._sync_chord_dropdowns(root, chord_type)

    def on_circle_key_selected(self, key_name, is_minor):
        self.apply_scale_selection(key_name, MINOR if is_minor else MAJOR)

    def on_harmonic_matrix_scale_changed(self, root, mode):
        if root and mode:
            self.apply_scale_selection(root, mode, update_matrix=False)
        else:
            self.clear_scale_selection()

    def on_harmonic_matrix_chord_triggered(self, notes, chord_name, chord_root, chord_type):
        self.apply_notes_to_instruments(notes, previous_indices=self.piano_view.get_active_indices())

    def _play_comparison(self, row, notes):
        # The comparison supplies its own voicing anchor. Auditioning an outside
        # chord must never clear the scale the user is comparing it against.
        self._comparison_scale = (row.root_combo.currentData(), row.mode_combo.currentData())
        try:
            self.apply_notes_to_instruments(notes, previous_indices=self.piano_view.get_active_indices())
        finally:
            self._comparison_scale = None

    def on_scale_item_clicked(self, item):
        data = item.data(Qt.UserRole) if item else None
        if isinstance(data, dict) and data.get("root") and data.get("mode"):
            self.apply_scale_selection(data["root"], data["mode"], data.get("degree", ""))

    def _preview_mode(self, data):
        # Preview is transient. Do not change history, selected pitches or saved mode.
        if data and (data["root"], data["mode"]) == (self.current_scale_root, self.current_scale_mode):
            data = None
        if data == self._preview:
            return
        self._preview = data
        pitches = self.current_scale_pitch_classes
        if data:
            root, mode = data["root"], data["mode"]
            pitches = {note_name_to_pitch_class(n) for n in self.all_scales[root+" "+mode]}
            preview_name = tonic_name(root, mode) + "  " + mode_names(mode)[0]
        else:
            root, mode, preview_name = self.current_scale_root, self.current_scale_mode, ""
        for target in self.pitch_labels:
            target.setText(preview_name)
        names = scale_spellings(root, mode) if data else self._selection_names()
        self.piano_view.set_scale_pitch_classes(pitches, names)
        self.guitar_view.set_scale_pitch_classes(pitches, names)
        self.circle_widget.set_current_key(root, "Minor" in mode, mode_names(mode)[1])

    def apply_scale_selection(self, root_name, mode_name, highlight_roman=None, update_matrix=True):
        self.scales_list.clear_preview()
        if not self._restoring:
            self._note_origin = None
        pc = note_name_to_pitch_class(root_name.split("/")[0]) if root_name else None
        if pc is None or mode_name not in MODES:
            self.clear_scale_selection()
            return
        root = NOTE_NAMES[pc]
        self.current_scale_root, self.current_scale_mode = root, mode_name
        self.current_scale_pitch_classes = {note_name_to_pitch_class(n) for n in self.all_scales[root+" "+mode_name]}
        names = self._selection_names()
        self.piano_view.set_scale_pitch_classes(self.current_scale_pitch_classes, names)
        self.guitar_view.set_scale_pitch_classes(self.current_scale_pitch_classes, names)
        self.circle_widget.set_current_key(root, "Minor" in mode_name, mode_names(mode_name)[1])
        if update_matrix:
            self.harmonic_matrix.set_mode(root, mode_name, highlight_roman=highlight_roman)
        self.scales_list.mark_current(root, mode_name)
        if not highlight_roman:
            self.harmonic_matrix.mark_notes(self.piano_view.get_active_notes())
        self._refresh_readout()
        self._remember_selection()

    def clear_scale_selection(self):
        self.scales_list.clear_preview()
        if not self._restoring:
            self._note_origin = None
        self.current_scale_root = self.current_scale_mode = ""
        self.current_scale_pitch_classes.clear()
        self.piano_view.set_scale_pitch_classes(set())
        self.guitar_view.set_scale_pitch_classes(set())
        self.circle_widget.set_current_key("")
        self.harmonic_matrix.set_blank()
        self.scales_list.mark_current("", "")
        self._refresh_readout()
        self._remember_selection()

    def on_progression_chord_preview(self, notes, label):
        self.apply_notes_to_instruments(notes, previous_indices=self.piano_view.get_active_indices(), play=False)
        duration = self.prog_studio.play_timer.interval() if self.prog_studio.is_playing else None
        self.play_current_selection(duration)

    def _selection_names(self):
        """Keep the reference's spellings on played notes, the main scale on all others."""
        names = scale_spellings(self.current_scale_root, self.current_scale_mode)
        if not self._note_origin or self.piano_view.input_indices:
            return names
        origin = scale_spellings(*self._note_origin)
        active = {i % 12 for i in self.piano_view.get_active_indices()}
        return tuple(origin[pc] if pc in active else name for pc, name in enumerate(names))

    def add_current_to_progression(self):
        indices = self.piano_view.get_active_indices()
        if not indices:
            return
        spellings = self._selection_names()
        notes = [spellings[index % 12] for index in indices]
        name = self.chord_display_label.text()
        if not self._analysis["is_valid"]:
            name = " · ".join(dict.fromkeys(notes))
        self.prog_studio.add_chord(notes, label=name, beats=2)
        if not self.prog_studio.isVisible():
            self.prog_studio.show()

    def apply_notes_to_instruments(self, notes, strategy=None, previous_indices=None, play=True):
        self.voice_leading_step_count += 1
        self.piano_view.set_active_notes(
            notes, scale_root=self._comparison_scale[0] if self._comparison_scale else self.current_scale_root,
            strategy=strategy or self.play_settings["voicing_strategy"],
            previous_indices=previous_indices, step_count=self.voice_leading_step_count,
            contraction_interval=max(1, self.play_settings["contraction_interval"]))
        if play:
            self.play_current_selection()

    def clear_all_selection(self):
        self._restoring = True
        self._note_origin = None
        self.voice_leading_step_count = 0
        self.piano_view.clear_all()
        self.clear_scale_selection()
        self.filter_btn.setChecked(False)
        self._toggle_search(False)
        self._restoring = False
        self._update_analysis_and_scales_list()

    def escape_selection(self):
        if self.harmony_panel.close_advice():
            return
        elif self.filter_btn.isChecked():
            self.filter_btn.setChecked(False)
            self._toggle_search(False)
        elif self.isFullScreen():
            self.toggle_full_screen()
        elif self.piano_view.get_active_indices():
            self.piano_view.set_active_indices([])
        elif self.current_scale_root:
            self.clear_scale_selection()

    def _selection_state(self):
        return (tuple(self.piano_view.selected_indices()), self.current_scale_root,
                self.current_scale_mode, self._note_origin)

    def _remember_selection(self):
        if self._restoring:
            return
        state = self._selection_state()
        if self._last is not None and self._last != state:
            self._undo.append(self._last)
            self._undo = self._undo[-80:]
            self._redo.clear()
        self._last = state
        self.undo_btn.setEnabled(bool(self._undo))
        self.redo_btn.setEnabled(bool(self._redo))

    def _traverse_history(self, source, dest):
        if not source:
            return
        dest.append(self._selection_state())
        indices, root, mode, self._note_origin = self._last = source.pop()
        self._restoring = True
        self.piano_view.set_active_indices(indices)
        self.apply_scale_selection(root, mode)
        self._restoring = False
        self._update_analysis_and_scales_list(keep_scale=True)

    def undo_selection(self):
        self._traverse_history(self._undo, self._redo)

    def redo_selection(self):
        self._traverse_history(self._redo, self._undo)

    def refresh_analysis_from_piano(self):
        if not self._restoring:
            self._note_origin = self._comparison_scale
            self._update_analysis_and_scales_list()

    def _sync_chord_dropdowns(self, root_name, chord_type_name):
        pc = note_name_to_pitch_class(root_name)
        _set_combo(self.root_combo, NOTE_NAMES[pc] if pc is not None else "")
        _set_combo(self.type_combo, chord_type_name if self.type_combo.findData(chord_type_name) >= 0 else "")

    def _refresh_matches(self):
        count = self.scales_list.show_matches(
            self.scale_index, self.piano_view.get_active_indices(), self._analysis["root"],
            self.scale_sort_mode, (self.current_scale_root, self.current_scale_mode), self.filter_edit.text())
        self.scales_tip_label.setText(str(count))
        self.sort_btn.set_action("list-tree" if not self.scale_sort_mode else "list-ordered",
                                 "按调式分组" if not self.scale_sort_mode else "按主音分组")

    def _refresh_readout(self):
        indices = self.piano_view.get_active_indices()
        info = self._analysis
        can_play = bool(indices)
        self.play_btn.setEnabled(can_play)
        self.add_to_prog_btn.setEnabled(can_play)
        self.prog_studio.add_curr_btn.setEnabled(can_play)
        self.clear_btn.setEnabled(bool(indices or self.current_scale_root))
        pitches = indices
        names = self._selection_names()
        if self.piano_view.note_names != names and not self._preview:
            self.piano_view.set_scale_pitch_classes(self.current_scale_pitch_classes, names)
            self.guitar_view.set_scale_pitch_classes(self.current_scale_pitch_classes, names)
        if indices:
            root = names[note_name_to_pitch_class(info["root"])] if info["root"] else ""
            notes = "   ".join(pitch_name(i, names) for i in indices)
            if info["is_valid"]:
                title = root + " " + info["type"]
                if info["inv"]:
                    title += " / " + names[indices[0] % 12]
                    notes = f'{info["inv"]} 转位    ' + notes
            elif len({i % 12 for i in indices}) == 1:
                title = pitch_name(indices[0], names)
                if len(indices) == 1:
                    notes = info["root"] + "    ·    单音"
            elif info["type"] and info["root"]:
                title = info["type"]
            else:
                title = "未识别和弦"
            tooltip = info["name"]
        elif self.current_scale_root:
            full = self.current_scale_root + " " + self.current_scale_mode
            title = tonic_name(self.current_scale_root, self.current_scale_mode) + "  " + mode_names(self.current_scale_mode)[0]
            notes = "   ".join(names[note_name_to_pitch_class(n)] for n in self.all_scales[full])
            start = NOTE_NAMES.index(self.current_scale_root)
            pitches = [24 + start + i for i in range(12) if (start+i) % 12 in self.current_scale_pitch_classes]
            tooltip = full
        else:
            title, notes, tooltip = "—", "在琴键或指板上选音", ""
        self.chord_display_label.setText(title)
        self.chord_display_label.setToolTip(tooltip)
        self.chord_notes_label.setText(notes)
        self.chord_notes_label.setToolTip(notes)
        self.staff.set_notes(pitches, scale_only=not indices, names=names)

    def _update_analysis_and_scales_list(self, keep_scale=False):
        indices = self.piano_view.get_active_indices()
        notes = self.piano_view.get_active_notes()
        info = self._analysis = analyze_chord_structure(indices)
        if info["is_valid"]:
            self._sync_chord_dropdowns(info["root"], info["type"])
        elif indices or not self._restoring:
            self._sync_chord_dropdowns("", "")
        pcs = {i % 12 for i in indices}
        if (not keep_scale and not self._comparison_scale and self.current_scale_pitch_classes
                and not pcs.issubset(self.current_scale_pitch_classes)):
            self._restoring = True
            self.clear_scale_selection()
            self._restoring = False
        self.guitar_view.set_chord_notes(notes, root_note=info["root"] or None, exact_indices=indices)
        self.circle_widget.set_pitches(pcs)
        self.harmony_panel.mark_notes(notes)
        self._refresh_readout()
        self._refresh_matches()
        self._remember_selection()

    def play_current_selection(self, duration_ms=None):
        indices = self.piano_view.get_active_indices()
        if indices:
            settings = dict(self.play_settings, duration_ms=duration_ms) if duration_ms else self.play_settings
            self.synth.play_chord(indices, settings)

    def save_full_ui_state(self):
        store = self.settings_store
        if not self.isMinimized():
            geometry = self._normal_geometry if self.isFullScreen() else self.saveGeometry()
            if geometry:
                store.setValue("main_window_geometry", geometry)
        values = {
            "workspace_layout_v2": self.workspace_splitter.saveState(),
            "is_dark_theme": self.is_dark_theme,
            "instrument_view_mode": self.current_view_mode,
            "left_tab_index": int(self.circle_toggle.isChecked()),
            "scale_sort_mode": self.scale_sort_mode,
            "scales_list_font_size": self.scales_list.font_size,
            "search_chord_root": self.root_combo.currentData(),
            "search_chord_type_data": self.type_combo.currentData(),
            "matrix_root": self.harmonic_matrix.root_combo.currentData(),
            "matrix_mode": self.harmonic_matrix.mode_combo.currentData(),
            "matrix_depth_idx": self.harmonic_matrix.depth_combo.currentIndex(),
            "comparison_scales_json": json.dumps(self.harmony_panel.snapshot(), ensure_ascii=False),
            "note_origin_json": json.dumps(self._note_origin, ensure_ascii=False),
            "current_scale_root": self.current_scale_root,
            "current_scale_mode": self.current_scale_mode,
            "piano_active_indices": self.piano_view.selected_indices(),
            "prog_studio_geometry": self.prog_studio.saveGeometry(),
            "prog_studio_bpm": self.prog_studio.bpm_spin.value(),
            "prog_studio_loop": self.prog_studio.loop_check.isChecked(),
            "prog_studio_visible": self.prog_studio.isVisible(),
            "prog_studio_chords_json": json.dumps(self.prog_studio.get_progression_data()),
        }
        for key, value in values.items():
            store.setValue(key, value)
        self.play_settings["scales_list_density"] = self.scales_list.density_mode
        self.save_audio_settings()
        store.sync()

    def restore_full_ui_state(self):
        store = self.settings_store
        geometry = store.value("main_window_geometry")
        if not geometry or not self.restoreGeometry(geometry):
            self.center_on_screen()
        self._adapt_layout()
        splitter = store.value("workspace_layout_v2")
        if splitter:
            self._manual_split = self.workspace_splitter.restoreState(splitter)
        self._side_mode(store.value("left_tab_index", 0, type=int) == 1)
        self._apply_preferences()
        self.scales_list.font_size = store.value("scales_list_font_size", self.scales_list.font_size, type=int)
        self.scales_list.apply_font()
        self.update_instrument_view_mode(self.current_view_mode)
        depth = store.value("matrix_depth_idx", 0, type=int)
        if depth in range(3):
            self.harmonic_matrix.depth_combo.setCurrentIndex(depth)
        try:
            references = json.loads(store.value("comparison_scales_json", "[]"))
        except (ValueError, TypeError):
            references = []
        self.harmony_panel.restore(references)
        self._adapt_layout()
        saved = store.value("piano_active_indices", [])
        if isinstance(saved, (int, str)):
            saved = [saved]
        self.piano_view.set_active_indices([int(i) for i in (saved or []) if str(i).isdigit() and int(i) < 50])
        try:
            origin = json.loads(store.value("note_origin_json", "null"))
            if (isinstance(origin, list) and len(origin) == 2 and origin[0] in NOTE_NAMES
                    and isinstance(origin[1], str) and origin[1] in MODES):
                self._note_origin = tuple(origin)
        except (TypeError, ValueError):
            pass
        first = not store.contains("piano_active_indices") and not store.contains("current_scale_root")
        root = store.value("current_scale_root", store.value("matrix_root", "C" if first else ""))
        mode = store.value("current_scale_mode", store.value("matrix_mode", MAJOR if first else ""))
        if root and mode:
            self.apply_scale_selection(root, mode)
        else:
            self.clear_scale_selection()
        studio = self.prog_studio
        geometry = store.value("prog_studio_geometry")
        if geometry:
            studio.restoreGeometry(geometry)
        studio.bpm_spin.setValue(store.value("prog_studio_bpm", 120, type=int))
        studio.loop_check.setChecked(store.value("prog_studio_loop", True, type=bool))
        try:
            data = json.loads(store.value("prog_studio_chords_json", "[]"))
            if isinstance(data, list) and data:
                studio.set_progression_data(data)
        except (ValueError, KeyError, TypeError, OverflowError):
            pass
        if store.value("prog_studio_visible", False, type=bool):
            studio.show()

    def closeEvent(self, event):
        self.midi_input.close()
        self._clear_input()
        self.harmony_panel.close_advice()
        self.save_full_ui_state()
        self.prog_studio.stop_play()
        self.prog_studio.close()
        self.synth.stop()
        self.synth.close()
        super().closeEvent(event)


def _check_workspace(app, window):
    """Exercise the bundled UI, including menus loaded on first use."""
    from option_menu import OptionMenu
    from keyboard_audio import KeyboardAudio
    from sample_bank import INSTRUMENTS
    offline = KeyboardAudio(KeyboardAudio.OFFLINE)
    try:
        take = window.synth.bank.read("Grand Piano", 60, 1)
        if not offline.start(60, take, .5) or not offline.render(4410).any():
            return False
        offline.release(60)
        if offline.render(8820)[-1024:].any():
            return False
    finally:
        offline.close()
    for timbre in INSTRUMENTS:
        samples = window.synth.render_chord_wave([12, 16, 19, 23], {"timbre": timbre})
        if not samples.any():
            return False
    window.setAttribute(Qt.WA_DontShowOnScreen)
    window.show()
    app.processEvents()
    if window.quick_timbre_combo.count() != len(INSTRUMENTS) + 1:
        return False
    # Exercise the input UI without opening or sending to any MIDI device.
    old_volume = window.play_settings["volume"]
    window.play_settings["volume"] = 0
    for pitch in (60, 64, 67):
        window.midi_input.note_on.emit(pitch, 90)
    window._display_input()
    if window._analysis["name"] != "C Maj" or window.staff.indices != [24, 28, 31]:
        return False
    window._clear_input()
    window.play_settings["volume"] = old_volume
    if any(child.testAttribute(Qt.WA_NativeWindow) for child in
           (window.workspace, window.toolbar, window.workspace_splitter)):
        # A child HWND would receive mouse hits before the window frame.
        return False
    window.piano_view.set_active_indices([12, 16, 19, 23])
    if (window._analysis["name"] != "C Maj7" or window.scales_list.count() != 18
            or window.grab().isNull() or window.windowIcon().isNull()):
        return False
    deck = window.harmony_panel
    reference = deck.add("G", MAJOR, "7th")
    deck.add("A", MINOR, "9th")
    before = deck.snapshot()
    window.on_circle_key_selected("F", False)
    window.apply_theme(False)
    app.processEvents()
    if (len(before) != 2 or before != deck.snapshot() or reference.scale_notes.different != {6, 11}
            or not deck.rect().contains(deck.target.geometry()) or window.grab().isNull()):
        return False
    combo = window.type_combo
    combo.menu = OptionMenu(combo)
    combo.menu.setAttribute(Qt.WA_DontShowOnScreen)
    combo.showPopup()
    app.processEvents()
    valid = combo.menu.model.rowCount() == 42 and not combo.menu.grab().isNull()
    combo.hidePopup()
    return valid


def main():
    if sys.platform == 'win32':
        import ctypes
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("TaketoAudio.Chordior.App")
        except Exception:
            pass

    if hasattr(Qt, 'AA_EnableHighDpiScaling'):
        QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    if hasattr(Qt, 'AA_UseHighDpiPixmaps'):
        QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    if hasattr(QGuiApplication, "setHighDpiScaleFactorRoundingPolicy"):
        QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)

    app = QApplication(sys.argv)
    app.setApplicationName("Chordior")
    app.setStartDragDistance(15)

    app.setWindowIcon(QIcon(resource_path("assets/app_icon_hd.ico")))
    if "--self-test" in sys.argv:
        # Smoke-test the actual single-file build without opening a visible window,
        # playing audio or reading the user's saved settings.
        from tempfile import TemporaryDirectory
        with TemporaryDirectory(prefix="chordior-") as profile:
            os.environ["CHORDIOR_CONFIG_DIR"] = profile
            window = ChordStudioMainWindow()
            try:
                valid = _check_workspace(app, window)
            finally:
                window.close()
            sys.exit(0 if valid else 1)
    window = ChordStudioMainWindow()
    window.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
