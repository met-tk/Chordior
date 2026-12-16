"""Browse, audition, save and maintain chord progressions."""
import json
import re

from PyQt5.QtCore import QEvent, Qt, pyqtSignal, QTimer, QSettings
from PyQt5.QtGui import QFont, QColor
from PyQt5.QtWidgets import (QHBoxLayout, QListWidget, QListWidgetItem, QLineEdit, QSplitter,
                             QTextEdit, QVBoxLayout, QFormLayout, QHeaderView, QTableWidget,
                             QTableWidgetItem, QAbstractItemView, QWidget)

from audio_synth import notes_to_piano_indices
from controls import Action, GlassDialog, NoteEditor, SearchField, ask_text, confirm_delete, label, rule
from preferences import settings_for
from styles import GlassPane, apply_window_theme, font, theme
from theory_engine import note_name_to_pitch_class


PROGRESSION_PRESETS = [
    {
        "category": "流行热单 (Pop Hits)",
        "name": "4-5-3-6-2-5-1 (流行神级走向)",
        "desc": "华语流行乐与欧美热单中最经典的顶级和弦套路，富有层次与戏剧性解决感。",
        "bpm": 115,
        "chords": [
            {"label": "F Maj", "notes": ["F", "A", "C"], "beats": 2},
            {"label": "G Maj", "notes": ["G", "B", "D"], "beats": 2},
            {"label": "E min", "notes": ["E", "G", "B"], "beats": 2},
            {"label": "A min", "notes": ["A", "C", "E"], "beats": 2},
            {"label": "D min", "notes": ["D", "F", "A"], "beats": 2},
            {"label": "G 7",   "notes": ["G", "B", "D", "F"], "beats": 2},
            {"label": "C Maj", "notes": ["C", "E", "G"], "beats": 4}
        ]
    },
    {
        "category": "流行热单 (Pop Hits)",
        "name": "1-5-6-4 (卡农流行进行)",
        "desc": "无数流行金曲的基石 (Let It Be / Someone Like You / 稻香)，旋律感极强。",
        "bpm": 120,
        "chords": [
            {"label": "C Maj", "notes": ["C", "E", "G"], "beats": 2},
            {"label": "G Maj", "notes": ["G", "B", "D"], "beats": 2},
            {"label": "A min", "notes": ["A", "C", "E"], "beats": 2},
            {"label": "F Maj", "notes": ["F", "A", "C"], "beats": 2}
        ]
    },
    {
        "category": "流行热单 (Pop Hits)",
        "name": "6-4-1-5 (伤感流行进行)",
        "desc": "小调开头的深情伤感进行，催泪且充满张力 (Faded / Numb / 默)。",
        "bpm": 125,
        "chords": [
            {"label": "A min", "notes": ["A", "C", "E"], "beats": 2},
            {"label": "F Maj", "notes": ["F", "A", "C"], "beats": 2},
            {"label": "C Maj", "notes": ["C", "E", "G"], "beats": 2},
            {"label": "G Maj", "notes": ["G", "B", "D"], "beats": 2}
        ]
    },
    {
        "category": "流行热单 (Pop Hits)",
        "name": "1-6-4-5 (50年代复古抒情 Doo-Wop)",
        "desc": "经典百老汇、早期摇滚与复古流行进行 (Stand By Me)。",
        "bpm": 105,
        "chords": [
            {"label": "C Maj", "notes": ["C", "E", "G"], "beats": 2},
            {"label": "A min", "notes": ["A", "C", "E"], "beats": 2},
            {"label": "F Maj", "notes": ["F", "A", "C"], "beats": 2},
            {"label": "G Maj", "notes": ["G", "B", "D"], "beats": 2}
        ]
    },
    {
        "category": "日系二次元与 ACG (J-Pop / Anime)",
        "name": "4-5-3-6 王道进行 (Royal Road)",
        "desc": "日系二次元与 J-Pop 统治级的王道和弦，明亮热血又略带忧伤 (丸之内虐待狂 / 夜驱)。",
        "bpm": 128,
        "chords": [
            {"label": "F M7",  "notes": ["F", "A", "C", "E"], "beats": 2},
            {"label": "G 7",   "notes": ["G", "B", "D", "F"], "beats": 2},
            {"label": "E m7",  "notes": ["E", "G", "B", "D"], "beats": 2},
            {"label": "A m7",  "notes": ["A", "C", "E", "G"], "beats": 2}
        ]
    },
    {
        "category": "日系二次元与 ACG (J-Pop / Anime)",
        "name": "Just The Two Of Us 进行 (都市律动)",
        "desc": "融合副属和弦与降VII级离调，极富爵士与 Neo-Soul 律动感 (椎名林檎 / 流行R&B)。",
        "bpm": 96,
        "chords": [
            {"label": "F M7",  "notes": ["F", "A", "C", "E"], "beats": 2},
            {"label": "E 7",   "notes": ["E", "G#/Ab", "B", "D"], "beats": 2},
            {"label": "A m7",  "notes": ["A", "C", "E", "G"], "beats": 2},
            {"label": "G m7",  "notes": ["G", "A#/Bb", "D", "F"], "beats": 1},
            {"label": "C 7",   "notes": ["C", "E", "G", "A#/Bb"], "beats": 1}
        ]
    },
    {
        "category": "日系二次元与 ACG (J-Pop / Anime)",
        "name": "4-5-b7-1 (J-Pop 标志离调惊喜)",
        "desc": "副歌高潮常使用的借用降VII级和弦，带来开阔与振奋情绪。",
        "bpm": 132,
        "chords": [
            {"label": "F Maj", "notes": ["F", "A", "C"], "beats": 2},
            {"label": "G Maj", "notes": ["G", "B", "D"], "beats": 2},
            {"label": "A#/Bb", "notes": ["A#/Bb", "D", "F"], "beats": 2},
            {"label": "C Maj", "notes": ["C", "E", "G"], "beats": 2}
        ]
    },
    {
        "category": "爵士与 R&B (Jazz & City Pop)",
        "name": "大调经典 2-5-1 (Major ii-V-I)",
        "desc": "爵士音乐最核心的句法骨架，所有爵士乐手的必练进阶套路 (Autumn Leaves)。",
        "bpm": 110,
        "chords": [
            {"label": "D m7",  "notes": ["D", "F", "A", "C"], "beats": 4},
            {"label": "G 7",   "notes": ["G", "B", "D", "F"], "beats": 4},
            {"label": "C M7",  "notes": ["C", "E", "G", "B"], "beats": 4}
        ]
    },
    {
        "category": "爵士与 R&B (Jazz & City Pop)",
        "name": "小调爵士 2-5-1 (Minor ii-V-i)",
        "desc": "半减七 + 属七降九和弦解决至小和弦，神秘而优雅的爵士质感。",
        "bpm": 100,
        "chords": [
            {"label": "D m7b5", "notes": ["D", "F", "G#/Ab", "C"], "beats": 4},
            {"label": "G 7b9",  "notes": ["G", "B", "D", "F", "G#/Ab"], "beats": 4},
            {"label": "C min",  "notes": ["C", "D#/Eb", "G"], "beats": 4}
        ]
    },
    {
        "category": "爵士与 R&B (Jazz & City Pop)",
        "name": "City Pop 浪漫下行 4-3-2-1",
        "desc": "日本 80 年代 City Pop 标志性浪漫下行七和弦 (Plastic Love / Stay With Me)。",
        "bpm": 112,
        "chords": [
            {"label": "F M7",  "notes": ["F", "A", "C", "E"], "beats": 2},
            {"label": "E m7",  "notes": ["E", "G", "B", "D"], "beats": 2},
            {"label": "D m7",  "notes": ["D", "F", "A", "C"], "beats": 2},
            {"label": "C M7",  "notes": ["C", "E", "G", "B"], "beats": 2}
        ]
    },
    {
        "category": "影视配乐与游戏史诗 (Cinematic & Epic)",
        "name": "1-b6-b7-1 (史诗英雄凯旋进行)",
        "desc": "好莱坞与大片配乐常客 (加勒比海盗 / 指环王 / 权力的游戏)，气势恢宏。",
        "bpm": 120,
        "chords": [
            {"label": "C min",   "notes": ["C", "D#/Eb", "G"], "beats": 2},
            {"label": "G#/Ab",   "notes": ["G#/Ab", "C", "D#/Eb"], "beats": 2},
            {"label": "A#/Bb",   "notes": ["A#/Bb", "D", "F"], "beats": 2},
            {"label": "C min",   "notes": ["C", "D#/Eb", "G"], "beats": 2}
        ]
    }
]



def _user_presets():
    store = settings_for("ChordStudioPro")
    raw = store.value("user_progression_presets", "")
    if not raw:
        raw = settings_for("ChordStudioApp", "ChordStudio").value("user_progression_presets", "[]")
    values = json.loads(raw)
    if not isinstance(values, list) or not all(isinstance(row, dict) for row in values):
        raise ValueError("无法识别已有预设格式")
    return values


def _save_presets(items):
    store = settings_for("ChordStudioPro")
    store.setValue("user_progression_presets", json.dumps(items, ensure_ascii=False))
    store.sync()
    if store.status() != QSettings.NoError:
        raise OSError("写入预设失败")


def _playable(preset):
    """Skip an incomplete legacy entry without changing the user's saved data."""
    chords = preset.get("chords")
    return (isinstance(preset.get("name"), str) and
            isinstance(preset.get("desc", ""), str) and
            isinstance(preset.get("bpm", 120), (float, int)) and
            20 <= preset.get("bpm", 120) <= 300 and
            isinstance(chords, list) and bool(chords) and all(
                isinstance(chord, dict) and isinstance(chord.get("label"), str) and
                isinstance(chord.get("notes"), list) and 0 < len(chord["notes"]) <= 50 and
                all(note_name_to_pitch_class(note) is not None for note in chord["notes"]) and
                chord.get("beats", 2) in (1, 2, 3, 4) for chord in chords))


class SavePresetDialog(GlassDialog):
    def __init__(self, chords_data, current_bpm=120, parent=None):
        super().__init__("保存进行预设", parent)
        self.chords_data, self.current_bpm = chords_data, current_bpm
        self.resize(465, 351)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 16)
        layout.setSpacing(13)
        layout.addWidget(label(f"{len(chords_data)} 个和弦    ·    {current_bpm} BPM", "section"))
        form = QFormLayout()
        form.setSpacing(11)
        self.name_edit = QLineEdit(f"我的进行（{len(chords_data)} 个和弦）")
        self.name_edit.setAccessibleName("预设名称")
        self.name_edit.selectAll()
        form.addRow("名称", self.name_edit)
        self.cat_edit = QLineEdit("我的预设")
        self.cat_edit.setAccessibleName("预设分类")
        form.addRow("分类", self.cat_edit)
        layout.addLayout(form)
        self.desc_edit = NoteEditor()
        self.desc_edit.setAccessibleName("个人标注")
        self.desc_edit.setPlaceholderText("个人标注")
        layout.addWidget(self.desc_edit)
        row = QHBoxLayout()
        self.status = label("", "warning")
        row.addWidget(self.status)
        row.addLayout(self.actions(self.on_save, "保存到预设库"))
        layout.addLayout(row)
        self.name_edit.textChanged.connect(lambda value: self.confirm_button.setEnabled(bool(value.strip())))

    def on_save(self):
        name = self.name_edit.text().strip()
        if not name:
            self.name_edit.setFocus()
            return
        try:
            values = _user_presets()
            values.append(dict(name=name, category=self.cat_edit.text().strip() or "我的预设",
                               desc=self.desc_edit.toPlainText().strip(), bpm=self.current_bpm,
                               chords=self.chords_data, is_user=True))
            _save_presets(values)
        except (ValueError, TypeError, OSError):
            self.status.setText("无法保存，请检查预设文件或权限")
            return
        self.accept()


class PresetsDialog(GlassDialog):
    load_preset_requested = pyqtSignal(dict)

    def __init__(self, synth_engine=None, parent=None):
        super().__init__("和弦进行预设", parent)
        self.synth = synth_engine
        self.resize(890, 564)
        self.setMinimumSize(680, 425)
        self.audition_timer = QTimer(self)
        self.audition_timer.setSingleShot(True)
        self.audition_timer.timeout.connect(self._audition_step)
        self.is_auditioning = False
        self.audition_idx = -1
        self.current_audition_preset = None
        self.init_ui()

    def apply_theme(self, is_dark):
        apply_window_theme(self, is_dark)

    def init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(17, 17, 17, 15)
        split = QSplitter(Qt.Horizontal)
        split.setHandleWidth(15)
        split.setChildrenCollapsible(False)
        layout.addWidget(split)
        catalogue = GlassPane()
        left = QVBoxLayout(catalogue)
        left.setContentsMargins(12, 12, 12, 12)
        self.search = SearchField()
        self.search.setPlaceholderText("搜索名称或分类")
        self.search.setAccessibleName("搜索预设")
        left.addWidget(self.search)
        self.list_widget = QListWidget()
        self.list_widget.setObjectName("PresetList")
        self.list_widget.setAccessibleName("和弦进行预设")
        self.list_widget.setMinimumWidth(210)
        self.list_widget.setTextElideMode(Qt.ElideRight)
        self.list_widget.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        left.addWidget(self.list_widget)
        split.addWidget(catalogue)
        content = QWidget()
        right = QVBoxLayout(content)
        right.setContentsMargins(3, 7, 4, 0)
        right.setSpacing(9)
        self.title_label = label("", "headline")
        self.title_label.setWordWrap(True)
        self.title_label.setMinimumWidth(210)
        self.title_label.setMaximumHeight(86)
        right.addWidget(self.title_label)
        self.metadata = label("", "metric")
        right.addWidget(self.metadata)
        self.desc_text = QTextEdit()
        self.desc_text.setAccessibleName("预设说明")
        self.desc_text.setTabChangesFocus(True)
        self.desc_text.setReadOnly(True)
        self.desc_text.setMaximumHeight(75)
        self.desc_text.setStyleSheet("QTextEdit { border: none; background: transparent; padding: 0; }")
        right.addWidget(self.desc_text)
        self.chords_preview = QTableWidget(0, 4)
        self.chords_preview.setObjectName("PresetSequence")
        self.chords_preview.setTabKeyNavigation(False)
        self.chords_preview.setAccessibleName("和弦顺序和拍数")
        self.chords_preview.setHorizontalHeaderLabels(["序号", "和弦", "构成音", "拍数"])
        self.chords_preview.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.chords_preview.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.chords_preview.setSelectionMode(QAbstractItemView.SingleSelection)
        self.chords_preview.setShowGrid(False)
        header = self.chords_preview.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Stretch)
        for i in (0, 3):
            header.setSectionResizeMode(i, QHeaderView.Fixed)
            self.chords_preview.setColumnWidth(i, 54)
        self.chords_preview.verticalHeader().hide()
        self.chords_preview.verticalHeader().setDefaultSectionSize(35)
        self.chords_preview.cellClicked.connect(self._play_row)
        self.chords_preview.installEventFilter(self)
        right.addWidget(self.chords_preview, 1)
        right.addWidget(rule())
        bottom = QHBoxLayout()
        bottom.setSpacing(5)
        self.edit_note_btn = Action("pencil-line", "修改个人标注", self.edit_user_note)
        self.delete_preset_btn = Action("trash-2", "删除自定义预设", self.delete_user_preset, kind="danger")
        self.audition_btn = Action("play", "试听进行", self.audition_preset, kind="tonal", size=40)
        self.load_btn = Action("arrow-down-to-line", "载入进行工坊", self.load_preset, kind="primary", size=40)
        bottom.addWidget(self.edit_note_btn)
        bottom.addWidget(self.delete_preset_btn)
        bottom.addStretch()
        bottom.addWidget(Action("x", "关闭", self.reject, size=40))
        bottom.addWidget(self.audition_btn)
        bottom.addWidget(self.load_btn)
        right.addLayout(bottom)
        split.addWidget(content)
        split.setSizes([322, 502])
        self.list_widget.currentItemChanged.connect(self.on_item_changed)
        self.list_widget.itemActivated.connect(lambda *_: self.load_preset())
        self.search.textChanged.connect(self.populate_list)
        self.populate_list()

    def populate_list(self, *_):
        self.stop_audition()
        self.list_widget.clear()
        try:
            users = _user_presets()
        except (TypeError, ValueError):
            users = []
            self.search.setPlaceholderText("个人预设读取失败，可搜索内置预设")
        query = self.search.text().strip().casefold()
        current_cat = None
        first = None
        items = [(i, dict(item, is_user=True)) for i, item in enumerate(users)]
        items.extend((None, item) for item in PROGRESSION_PRESETS)
        for user_index, preset in items:
            category = re.sub(r"^[^\w\u4e00-\u9fff]+", "", str(preset.get("category", "我的预设")))
            name = str(preset.get("name", "未命名"))
            if not _playable(preset) or query not in (name + category).casefold():
                continue
            if category != current_cat:
                current_cat = category
                group = QListWidgetItem(category)
                group.setFlags(Qt.NoItemFlags)
                group.setForeground(QColor(theme(self).muted))
                group.setFont(font(12, QFont.DemiBold, "Microsoft YaHei UI"))
                self.list_widget.addItem(group)
            item = QListWidgetItem(name)
            item.setToolTip(name)
            item.setData(Qt.UserRole, preset)
            item.setData(Qt.UserRole+1, user_index)
            self.list_widget.addItem(item)
            if first is None:
                first = item
        if first:
            self.list_widget.setCurrentItem(first)
        else:
            self.on_item_changed(None, None)

    def _current(self):
        item = self.list_widget.currentItem()
        return item.data(Qt.UserRole) if item else None

    def on_item_changed(self, current, previous):
        self.stop_audition()
        preset = current.data(Qt.UserRole) if current else None
        is_user = bool(preset and preset.get("is_user"))
        self.edit_note_btn.setVisible(is_user)
        self.delete_preset_btn.setVisible(is_user)
        self.audition_btn.setEnabled(bool(preset and self.synth))
        self.load_btn.setEnabled(bool(preset))
        self.chords_preview.setRowCount(0)
        if not preset:
            self.title_label.setText("没有匹配的预设")
            self.metadata.clear()
            self.desc_text.clear()
            return
        self.title_label.setText(preset["name"])
        self.title_label.setToolTip(preset["name"])
        chords = preset.get("chords", [])
        self.metadata.setText(f'{preset.get("bpm", 120)} BPM    ·    {len(chords)} 个和弦')
        self.desc_text.setPlainText(preset.get("desc", ""))
        self.chords_preview.setRowCount(len(chords))
        for i, chord in enumerate(chords):
            notes = "  ".join(n.split("/")[0] for n in chord["notes"])
            for j, value in enumerate((str(i+1), chord["label"], notes, str(chord.get("beats", 2)))):
                cell = QTableWidgetItem(value)
                cell.setTextAlignment(Qt.AlignCenter)
                cell.setToolTip(value)
                self.chords_preview.setItem(i, j, cell)

    def _change_user(self, item, new_note=None):
        index = item.data(Qt.UserRole+1)
        try:
            values = _user_presets()
            current = item.data(Qt.UserRole)
            if index is None or index >= len(values) or dict(values[index], is_user=True) != current:
                self.populate_list()
                return
            if new_note is None:
                values.pop(index)
            else:
                values[index]["desc"] = new_note.strip()
            _save_presets(values)
        except (ValueError, TypeError, OSError):
            self.metadata.setText("个人预设更新失败")
            return
        self.populate_list()
        if new_note is not None:
            for i in range(self.list_widget.count()):
                candidate = self.list_widget.item(i)
                if candidate.data(Qt.UserRole+1) == index:
                    self.list_widget.setCurrentItem(candidate)
                    break

    def edit_user_note(self):
        item = self.list_widget.currentItem()
        preset = self._current()
        if preset and preset.get("is_user"):
            note, ok = ask_text(self, "个人标注", preset.get("desc", ""), multiline=True)
            if ok:
                self._change_user(item, note)

    def delete_user_preset(self):
        item = self.list_widget.currentItem()
        preset = self._current()
        if preset and preset.get("is_user") and confirm_delete(self, f'删除预设“{preset["name"]}”？'):
            self._change_user(item)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.KeyPress and event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            row = self.chords_preview.currentRow()
            if row >= 0:
                self.stop_audition()
                self._play_row(row)
                return True
        return super().eventFilter(obj, event)

    def _play_row(self, row, column=0, duration_ms=None):
        if not self.synth or not self._current():
            return
        if self.sender() is self.chords_preview:
            self.stop_audition()
            self.chords_preview.selectRow(row)
        chord = self._current()["chords"][row]
        settings = getattr(self.parent(), "play_settings", {})
        if duration_ms:
            settings = dict(settings, duration_ms=duration_ms)
        self.synth.play_chord(notes_to_piano_indices(chord["notes"]), settings)
        self._row_playing = True

    def audition_preset(self):
        if self.is_auditioning:
            self.stop_audition()
            return
        preset = self._current()
        if not preset or not self.synth or not preset.get("chords"):
            return
        self.current_audition_preset = preset
        self.is_auditioning = True
        self.audition_btn.set_action("square", "停止试听")
        self.audition_idx = -1
        self._audition_step()

    def _audition_step(self):
        if not self.is_auditioning or not self.current_audition_preset:
            return
        self.audition_idx += 1
        chords = self.current_audition_preset["chords"]
        if self.audition_idx >= len(chords):
            self.stop_audition()
            return
        self.chords_preview.selectRow(self.audition_idx)
        bpm = max(20, self.current_audition_preset.get("bpm", 120))
        duration = round(60000 / bpm * chords[self.audition_idx].get("beats", 2))
        self._play_row(self.audition_idx, duration_ms=duration)
        self.audition_timer.start(duration)

    def stop_audition(self):
        if (self.is_auditioning or getattr(self, "_row_playing", False)) and self.synth:
            self.synth.stop()
        self._row_playing = False
        self.is_auditioning = False
        self.audition_timer.stop()
        self.audition_btn.set_action("play", "试听进行")
        self.current_audition_preset = None

    def load_preset(self):
        preset = self._current()
        if preset:
            self.stop_audition()
            self.load_preset_requested.emit(preset)
            self.accept()

    def done(self, result):
        self.stop_audition()
        super().done(result)
