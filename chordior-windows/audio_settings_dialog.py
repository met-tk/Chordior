"""Pending audio, voicing, density, and independent instrument colours."""
from functools import partial

from PyQt5.QtCore import QSignalBlocker, QTimer, QUrl, Qt, pyqtSignal
from PyQt5.QtGui import QDesktopServices
from PyQt5.QtWidgets import QGridLayout, QHBoxLayout, QSizePolicy, QSlider, QVBoxLayout, QWidget

import midi_input
from color_picker_dialog import StudioColorPickerDialog, Swatch
from controls import Action, Combo, ElideLabel, GlassDialog, Glyph, label, rule
from notation import SHARPS
from styles import GlassPane


TIMBRES = (("三角钢琴  ·  Yamaha C5", "Grand Piano"), ("电钢琴  ·  Rhodes", "Electric Piano"),
           ("弦乐铺底  ·  VSCO 2 CE", "Synth Pad"), ("尼龙吉他  ·  FreePats", "Nylon Guitar"),
           ("正弦波", "Pure Sine"))
SAMPLE_CREDITS = {
    "Grand Piano": ("Salamander Grand Piano v3 · Alexander Holm",
                    "https://github.com/sfzinstruments/SalamanderGrandPiano",
                    "CC BY 3.0 · https://creativecommons.org/licenses/by/3.0/"),
    "Electric Piano": ("jRhodes3d · Jeffrey Learman",
                       "https://github.com/sfzinstruments/jlearman.jRhodes3d",
                       "CC BY 4.0 · https://creativecommons.org/licenses/by/4.0/"),
    "Synth Pad": ("VSCO 2 Community Edition · Sam Gossner、Simon Dalzell",
                  "https://github.com/sgossner/VSCO-2-CE", "CC0 1.0"),
    "Nylon Guitar": ("FreePats Spanish Classical Guitar · roberto@zenvoid.org",
                     "https://freepats.zenvoid.org/Guitar/acoustic-guitar.html", "CC0 1.0"),
}
PLAY_MODES = (("柱式齐奏", "Simultaneous"), ("轻扫弦", "Pop Strum"), ("分解琶音", "Arpeggio"))
VOICINGS = (("平滑紧凑", "Voice-Leading Compact"), ("声部平滑", "Voice-Leading Guided"),
            ("主和弦最低音", "Tonic-Root Base"), ("调式主音锚定", "Key-Anchored"),
            ("严格原位", "Strict Root"))
COORDINATED_PRESETS = {
    "薄荷与琥珀": {
        'piano': {'black_chord_color': '#94eacf', 'white_chord_color': '#80e2c2', 'scale_color': '#259580', 'both_accent_color': '#116c62'},
        'guitar': {'chord_color': '#8ce8cd', 'scale_color': '#93b6bb', 'both_accent_color': '#66ceb1', 'root_color': '#f5c183'}
    },
    "默认电光蓝与象牙白 (Electric Blue & Ivory)": {
        'piano': {'black_chord_color': '#ffffff', 'white_chord_color': '#38bdf8', 'scale_color': '#0ea5e9', 'both_accent_color': '#f59e0b'},
        'guitar': {'chord_color': '#38bdf8', 'scale_color': '#0ea5e9', 'both_accent_color': '#f59e0b', 'root_color': '#f97316'}
    },
    "璀璨金黄与宝石蓝宝 (Sapphire & Imperial Gold)": {
        'piano': {'black_chord_color': '#facc15', 'white_chord_color': '#0284c7', 'scale_color': '#38bdf8', 'both_accent_color': '#f97316'},
        'guitar': {'chord_color': '#facc15', 'scale_color': '#0284c7', 'both_accent_color': '#f97316', 'root_color': '#ef4444'}
    },
    "赛博霓虹粉与薄荷绿 (Cyberpunk Mint & Neon Pink)": {
        'piano': {'black_chord_color': '#f43f5e', 'white_chord_color': '#10b981', 'scale_color': '#8b5cf6', 'both_accent_color': '#eab308'},
        'guitar': {'chord_color': '#f43f5e', 'scale_color': '#8b5cf6', 'both_accent_color': '#eab308', 'root_color': '#06b6d4'}
    },
    "独立个性化自定义 (Custom Studio Palette)": None
}


CUSTOM = list(COORDINATED_PRESETS)[-1]
SWATCHES = {
    "piano": (("black_chord_color", "黑键"), ("white_chord_color", "白键"),
              ("scale_color", "音阶"), ("both_accent_color", "调内和弦")),
    "guitar": (("chord_color", "和弦音"), ("scale_color", "音阶"),
               ("both_accent_color", "调内和弦"), ("root_color", "根音")),
}


def update_timbre_tip(combo):
    combo.setToolTip(combo.currentData(Qt.ToolTipRole) or combo.accessibleName())


def populate_timbres(combo):
    """Use the same grouping and recording credits in both instrument menus."""
    for text, key in TIMBRES:
        group = "参考音" if key == "Pure Sine" else "实录"
        tip = text
        if key in SAMPLE_CREDITS:
            title, source, license_name = SAMPLE_CREDITS[key]
            tip += f"\n采样改编自 {title}\n{source}\n{license_name}"
        combo.addItem(text, key)
        index = combo.count() - 1
        combo.setItemData(index, group, Qt.UserRole + 1)
        combo.setItemData(index, tip, Qt.ToolTipRole)
    combo.currentTextChanged.connect(lambda: update_timbre_tip(combo))
    update_timbre_tip(combo)


class AudioSettingsDialog(GlassDialog):
    input_changed = pyqtSignal(str, int)

    def __init__(self, settings, parent=None, is_dark=False):
        super().__init__("声音与外观", parent, is_dark)
        self.settings = dict(settings)
        self._previewing = False
        self.schemes = {}
        for key in SWATCHES:
            default = dict(next(iter(COORDINATED_PRESETS.values()))[key])
            saved = settings.get(key + "_color_scheme", settings.get("color_scheme", {}))
            default.update({k: saved[k] for k in default if k in saved})
            self.schemes[key] = default
        self.resize(806, 526)
        self.setMinimumWidth(720)
        self.init_ui()

    def _combo(self, name, choices, field, default):
        combo = Combo(name, kind="palette" if field == "color_preset_name" else "")
        for text, data in choices:
            combo.addItem(text, data)
            if combo.kind == "palette" and COORDINATED_PRESETS.get(data):
                colors = COORDINATED_PRESETS[data]["piano"]
                combo.setItemData(combo.count() - 1, list(colors.values()), Qt.UserRole + 2)
        combo.setCurrentIndex(max(0, combo.findData(self.settings.get(field, default))))
        return combo

    @staticmethod
    def _section(layout, icon, name):
        head = QHBoxLayout()
        head.addWidget(Glyph(icon, 19, "tint"))
        head.addWidget(label(name, "section"))
        head.addStretch()
        layout.addLayout(head)
        return head

    @staticmethod
    def _field(layout, name, control):
        row = QHBoxLayout()
        row.setSpacing(10)
        title = label(name)
        title.setMinimumWidth(83)
        title.setBuddy(control)
        row.addWidget(title)
        row.addWidget(control, 1)
        layout.addLayout(row)
        return title

    def _slider(self, layout, title, limits, key, default, formatter, multiplier=100):
        row = QHBoxLayout()
        row.setSpacing(10)
        name = label(title)
        name.setMinimumWidth(83)
        row.addWidget(name)
        slider = QSlider(Qt.Horizontal)
        slider.setRange(*limits)
        slider.setAccessibleName(title)
        slider.setFixedHeight(26)
        slider.setValue(round(multiplier * float(self.settings.get(key, default))))
        row.addWidget(slider, 1)
        value = label(formatter(slider.value()))
        value.setFixedWidth(58)
        value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        slider.valueChanged.connect(lambda v: value.setText(formatter(v)))
        row.addWidget(value)
        layout.addLayout(row)
        return name, slider, value

    def init_ui(self):
        main = QVBoxLayout(self)
        main.setContentsMargins(18, 18, 18, 14)
        main.setSpacing(12)
        columns = QHBoxLayout()
        columns.setSpacing(14)
        main.addLayout(columns, 1)
        sound, appearance = GlassPane(), GlassPane()
        columns.addWidget(sound, 1)
        columns.addWidget(appearance, 1)
        left, right = QVBoxLayout(sound), QVBoxLayout(appearance)
        self.sound_column = left
        for col in (left, right):
            col.setContentsMargins(18, 18, 18, 16)
            col.setSpacing(10)
        heading = self._section(left, "audio-lines", "试听")
        self.status_label = ElideLabel(px=12, tone="muted", family="Microsoft YaHei UI")
        self.status_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        heading.insertWidget(2, self.status_label, 1)
        self.preview_btn = Action("play", "试听当前设置", self._audition, size=30, glyph=15, kind="tonal")
        self.preview_btn.setEnabled(hasattr(self.parent(), "synth"))
        error = getattr(getattr(self.parent(), "synth", None), "error_occurred", None)
        if error is not None:
            error.connect(self._preview_error)
        heading.addWidget(self.preview_btn)
        self.timbre_combo = Combo("音色")
        populate_timbres(self.timbre_combo)
        timbre = self.settings.get("timbre", "Grand Piano")
        self.timbre_combo.setCurrentIndex(max(0, self.timbre_combo.findData(timbre)))
        self.mode_combo = self._combo("演奏方式", PLAY_MODES, "mode", "Simultaneous")
        self._field(left, "音色", self.timbre_combo)
        self._field(left, "演奏方式", self.mode_combo)
        self.pattern_combo = self._combo("琶音方向", [("上行", "Up"), ("下行", "Down"),
                                          ("往复", "Up-Down")], "pattern", "Up")
        self.pattern_label = self._field(left, "琶音方向", self.pattern_combo)
        self.speed_title, self.speed_slider, self.speed_label = self._slider(
            left, "琶音间隔", (5, 40), "speed", .12, lambda v: f"{v * 10} ms")
        velocity_title, self.velocity_slider, self.velocity_label = self._slider(
            left, "试听力度", (1, 127), "velocity", 84, str, multiplier=1)
        for widget in (velocity_title, self.velocity_slider):
            widget.setToolTip("用于鼠标选音和试听，MIDI 键盘使用实际力度")
        _, self.vol_slider, self.vol_label = self._slider(
            left, "主音量", (0, 100), "volume", .85, lambda v: f"{v}%")
        self.octave_combo = self._combo("八度移调", [
            ("原调" if i == 0 else f"{i:+d}  八度", i) for i in (2, 1, 0, -1, -2)], "octave_shift", 0)
        self._field(left, "八度移调", self.octave_combo)
        left.addWidget(rule())
        self._section(left, "rows-3", "声部连接")
        self.voicing_combo = self._combo("排列方式", VOICINGS, "voicing_strategy", "Voice-Leading Compact")
        self._field(left, "排列方式", self.voicing_combo)
        self.interval_combo = self._combo("收缩周期", [(f"每 {v} 个和弦", v) for v in (4, 3, 6, 8)],
                                          "contraction_interval", 4)
        self.interval_label = self._field(left, "收缩周期", self.interval_combo)
        for combo in sound.findChildren(Combo):
            combo.setFixedHeight(30)
        self.timbre_combo.currentIndexChanged.connect(self._update_timbre)
        self.voicing_combo.currentIndexChanged.connect(self._update_interval_visibility)
        self.mode_combo.currentIndexChanged.connect(self._update_pattern)
        left.addStretch()
        right.setSpacing(5)
        self._section(right, "palette", "乐器配色")
        self.preset_combo = self._combo("高亮配色", [(key.split(" (")[0], key) for key in COORDINATED_PRESETS],
                                        "color_preset_name", next(iter(COORDINATED_PRESETS)))
        self.preset_combo.setFixedHeight(30)
        self._field(right, "配色", self.preset_combo)
        self.preset_combo.currentIndexChanged.connect(self._on_preset_changed)
        palette = QGridLayout()
        palette.setHorizontalSpacing(5)
        palette.setVerticalSpacing(2)
        self.swatches = {}
        for i, (instrument, spec) in enumerate(SWATCHES.items()):
            title = "钢琴" if i == 0 else "吉他"
            palette.addWidget(label(title), i*2, 0, 2, 1)
            for col, (key, name) in enumerate(spec, 1):
                swatch = Swatch(self.schemes[instrument][key], title + " · " + name, size=31)
                swatch.clicked.connect(partial(self._pick, instrument, key))
                self.swatches[instrument, key] = swatch
                palette.addWidget(swatch, 2*i, col, Qt.AlignCenter)
                palette.addWidget(label(name, "muted"), 2*i+1, col, Qt.AlignCenter)
        right.addLayout(palette)
        right.addWidget(rule())
        self._section(right, "sliders-horizontal", "显示")
        self.density_combo = self._combo("调式列表密度", [("紧凑", "compact"), ("高密度", "ultra"),
                                              ("宽松", "comfortable")], "scales_list_density", "compact")
        self.density_combo.setFixedHeight(30)
        self._field(right, "调式列表", self.density_combo)
        self.highlight_root_check = Action("toggle-right", "突出吉他根音", checkable=True, size=30, glyph=24)
        self.highlight_root_check.toggled.connect(self._update_root)
        self.highlight_root_check.setChecked(self.settings.get("highlight_guitar_root", True))
        self._update_root(self.highlight_root_check.isChecked())
        self._field(right, "突出吉他根音", self.highlight_root_check)
        _, self.octave_fade_slider, self.octave_fade_label = self._slider(
            right, "其他八度", (15, 100), "guitar_octave_fade_opacity", .38,
            lambda v: "全亮" if v >= 98 else f"{v}%")
        right.addWidget(rule())
        self._build_midi_row(right)
        right.addStretch()
        footer = QHBoxLayout()
        footer.addWidget(label("AI-driven by taketo", "muted"))
        self.author_link = Action("arrow-right", "访问 taketo 的哔哩哔哩主页",
                                  lambda: QDesktopServices.openUrl(QUrl("https://space.bilibili.com/24340298")),
                                  size=28, glyph=15)
        footer.addWidget(self.author_link)
        footer.addStretch()
        footer.addLayout(self.actions(confirm="保存设置"))
        main.addLayout(footer)
        self._update_interval_visibility()
        self._update_pattern()
        self._update_timbre()

    def _build_midi_row(self, layout):
        heading = self._section(layout, "midi", "MIDI 输入")
        self.input_status = ElideLabel(px=12, tone="muted", family="Microsoft YaHei UI")
        self.input_status.setAccessibleName("MIDI 连接状态")
        self.input_note = ElideLabel(px=13, tone="tint")
        self.input_note.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.input_note.setFixedWidth(74)
        self.input_note.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.input_note.setAccessibleName("MIDI 音高与力度")
        self.input_note.setToolTip("音高 · 力度")
        self._note_timer = QTimer(self)
        self._note_timer.setSingleShot(True)
        self._note_timer.timeout.connect(self.input_note.clear)
        self.refresh_btn = Action("repeat-2", "刷新 MIDI 输入端口", self._refresh_inputs, size=28, glyph=16)
        heading.insertWidget(2, self.input_status, 1)
        heading.addWidget(self.input_note)
        heading.addWidget(self.refresh_btn)
        self.midi_row = QWidget()
        row = QHBoxLayout(self.midi_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.midi_device_combo = Combo("MIDI 输入端口", small=True)
        self.midi_channel_combo = Combo("MIDI 输入通道", small=True, width=96)
        self.midi_channel_combo.addItem("全部通道", 0)
        for channel in range(1, 17):
            self.midi_channel_combo.addItem(f"通道 {channel}", channel)
        index = self.midi_channel_combo.findData(self.settings.get("midi_input_channel", 0))
        self.midi_channel_combo.setCurrentIndex(max(0, index))
        row.addWidget(self.midi_device_combo, 1)
        row.addWidget(self.midi_channel_combo)
        layout.addWidget(self.midi_row)
        self._refresh_inputs(notify=False)
        for combo in (self.midi_device_combo, self.midi_channel_combo):
            combo.currentIndexChanged.connect(self._input_changed)

    def _update_timbre(self):
        self._stop_preview()
        self._status("")

    def _refresh_inputs(self, *, notify=True):
        combo = self.midi_device_combo
        device = combo.currentData() if combo.count() else self.settings.get("midi_input_device", "")
        self.devices = midi_input.input_names()
        with QSignalBlocker(combo):
            combo.clear()
            combo.addItem("关闭", "")
            for name in self.devices:
                combo.addItem(name, name)
            # A missing keyboard must never be replaced with the first available port.
            if device and device not in self.devices:
                combo.addItem(device, device)
                combo.model().item(combo.count() - 1).setEnabled(False)
            combo.setCurrentIndex(max(0, combo.findData(device)))
        combo.setToolTip("MIDI 输入端口    " + combo.currentText())
        self._input_changed(notify=notify)

    def _input_changed(self, *, notify=True):
        device = self.midi_device_combo.currentData()
        self._note_timer.stop()
        self.input_note.clear()
        if not device:
            self.set_input_status("未连接" if self.devices else "未检测到设备")
        elif device not in self.devices:
            self.set_input_status("设备离线", error=True)
        else:
            self.set_input_status("连接中")
        if notify:
            self.input_changed.emit(device, self.midi_channel_combo.currentData())

    def set_input_status(self, message, error=False):
        self.input_status.tone = "danger" if error else "muted"
        self.input_status.setText(message)
        self.input_status.setToolTip(message)
        self.input_status.setAccessibleDescription(message)
        self.input_status.update()
        if error:
            self.input_note.clear()

    def show_input_note(self, pitch, velocity):
        if 0 <= pitch <= 127 and 1 <= velocity <= 127:
            self.input_note.setText(f"{SHARPS[pitch % 12]}{pitch // 12 - 1}  ·  {velocity}")
            self._note_timer.start(1000)

    def _status(self, message, error=False):
        self.status_label.tone = "danger" if error else "muted"
        self.status_label.setText(message)
        self.status_label.setToolTip(message)

    def _update_root(self, checked):
        self.highlight_root_check.set_action("toggle-right" if checked else "toggle-left")

    def _audition(self):
        owner = self.parent()
        indices = owner.piano_view.get_active_indices() or [12, 16, 19, 23]
        owner.synth.stop()
        self._status("")
        self._previewing = True
        owner.synth.play_chord(indices, self.get_settings())

    def _preview_error(self, message):
        if self._previewing:
            self._status(message, error=True)

    def _stop_preview(self):
        if self._previewing:
            self._previewing = False
            self.parent().synth.stop()

    def done(self, result):
        self._stop_preview()
        super().done(result)

    def _update_interval_visibility(self):
        compact = self.voicing_combo.currentData() == "Voice-Leading Compact"
        self.interval_combo.setVisible(compact)
        self.interval_label.setVisible(compact)
        self.voicing_combo.setToolTip(self.voicing_combo.currentData())

    def _update_pattern(self):
        arp = self.mode_combo.currentData() == "Arpeggio"
        self.sound_column.setSpacing(5 if arp else 10)
        for widget in (self.pattern_combo, self.pattern_label, self.speed_title, self.speed_slider, self.speed_label):
            widget.setVisible(arp)

    def _on_preset_changed(self):
        preset = COORDINATED_PRESETS.get(self.preset_combo.currentData())
        if preset:
            for group, scheme in preset.items():
                self.schemes[group] = dict(scheme)
                for key, value in scheme.items():
                    self.swatches[group, key].set_color(value)

    def _pick(self, group, key):
        swatch = self.swatches[group, key]
        color = StudioColorPickerDialog.getColor(swatch.color, self, swatch.accessibleName(), self.is_dark)
        if color.isValid() and color != swatch.color:
            self.schemes[group][key] = color.name()
            swatch.set_color(color)
            self.preset_combo.setCurrentIndex(self.preset_combo.findData(CUSTOM))

    def get_settings(self):
        return {
            "voicing_strategy": self.voicing_combo.currentData(),
            "contraction_interval": self.interval_combo.currentData(),
            "timbre": self.timbre_combo.currentData(),
            "velocity": self.velocity_slider.value(),
            "midi_input_device": self.midi_device_combo.currentData(),
            "midi_input_channel": self.midi_channel_combo.currentData(),
            "mode": self.mode_combo.currentData(),
            "pattern": self.pattern_combo.currentData(),
            "speed": self.speed_slider.value() / 100.,
            "volume": self.vol_slider.value() / 100.,
            "octave_shift": self.octave_combo.currentData(),
            "highlight_guitar_root": self.highlight_root_check.isChecked(),
            "guitar_octave_fade_opacity": self.octave_fade_slider.value() / 100.,
            "distinguish_guitar_octaves": self.octave_fade_slider.value() < 98,
            "scales_list_density": self.density_combo.currentData(),
            "color_preset_name": self.preset_combo.currentData(),
            "piano_color_scheme": dict(self.schemes["piano"]),
            "guitar_color_scheme": dict(self.schemes["guitar"]),
        }
