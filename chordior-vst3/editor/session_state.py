"""Small, explicit project state. Never deserialize Qt or Python objects from a host."""
import json

from PyQt5.QtGui import QColor

from audio_settings_dialog import COORDINATED_PRESETS, SWATCHES, VOICINGS
from theory_engine import CHORD_CATEGORIES, MODES, NOTE_NAMES, note_name_to_pitch_class


LIMIT = 65536
_BOOL = ("is_dark_theme", "highlight_guitar_root", "distinguish_guitar_octaves")
_RANGE = {
    "instrument_view_mode": (0, 2), "left_tab_index": (0, 1),
    "scale_sort_mode": (0, 1), "scales_list_font_size": (8, 20),
    "matrix_depth_idx": (0, 2), "prog_studio_bpm": (20, 300),
    "sidebar_percent": (15, 40), "progression_zoom": (60, 250),
}
_OPTIONS = {
    "current_scale_root": [""] + NOTE_NAMES,
    "current_scale_mode": [""] + list(MODES),
    "search_chord_root": [""] + NOTE_NAMES,
    "search_chord_type_data": [""] + [chord[0] for group in CHORD_CATEGORIES.values() for chord in group],
    "scales_list_density": ["compact", "ultra", "comfortable"],
    "voicing_strategy": [value for _, value in VOICINGS],
    "contraction_interval": [3, 4, 6, 8],
    "color_preset_name": list(COORDINATED_PRESETS),
}


def _progression(value):
    if not isinstance(value, list) or len(value) > 768:
        return []
    result = []
    for chord in value:
        if not isinstance(chord, dict):
            continue
        notes, title, beats = chord.get("notes"), chord.get("label"), chord.get("beats")
        if (isinstance(title, str) and len(title) <= 1024 and type(beats) is int and 1 <= beats <= 4
                and isinstance(notes, list) and 0 < len(notes) <= 50
                and all(isinstance(n, str) and len(n) <= 16 and note_name_to_pitch_class(n) is not None
                        for n in notes)):
            result.append(dict(notes=notes, label=title, beats=beats))
    return result


def _presets(records):
    result = []
    if isinstance(records, list):
        for record in records:
            if not isinstance(record, dict):
                continue
            info = {k: record.get(k, "") for k in ("name", "category", "desc")}
            bpm = record.get("bpm")
            if (not all(isinstance(v, str) for v in info.values()) or not info["name"]
                    or type(bpm) is not int or not 20 <= bpm <= 300):
                continue
            chords = _progression(record.get("chords"))
            if chords:
                result.append(dict(info, chords=chords, bpm=bpm))
    return result


def _mode(record):
    return (isinstance(record, dict) and record.get("root") in NOTE_NAMES
            and isinstance(record.get("mode"), str) and record["mode"] in MODES
            and record.get("depth") in ("Triad", "7th", "9th"))


def _clean(data):
    """A project can originate on an untrusted system. Only accept known musical data."""
    result = {key: data[key] for key in _BOOL if type(data.get(key)) is bool}
    for key, (lower, upper) in _RANGE.items():
        value = data.get(key)
        if type(value) is int and lower <= value <= upper:
            result[key] = value
    for key, options in _OPTIONS.items():
        value = data.get(key)
        if type(value) is type(options[0]) and value in options:
            result[key] = value
    opacity = data.get("guitar_octave_fade_opacity")
    if type(opacity) in (float, int) and .15 <= opacity <= 1.:
        result["guitar_octave_fade_opacity"] = opacity
    notes = data.get("piano_active_indices")
    if isinstance(notes, list):
        result["piano_active_indices"] = sorted({v for v in notes if type(v) is int and 0 <= v < 50})
    origin = data.get("origin")
    if (isinstance(origin, (list, tuple)) and len(origin) == 2 and origin[0] in NOTE_NAMES
            and isinstance(origin[1], str) and origin[1] in MODES):
        result["origin"] = list(origin)
    comparisons = data.get("comparisons")
    if isinstance(comparisons, list):
        result["comparisons"] = [{k: row[k] for k in ("root", "mode", "depth")}
                                 for row in comparisons[:128] if _mode(row)]
    for instrument, keys in SWATCHES.items():
        palette = data.get(instrument)
        if isinstance(palette, dict):
            result[instrument] = {k: palette[k] for k, _ in keys if isinstance(palette.get(k), str)
                                  and len(palette[k]) <= 9 and QColor.isValidColor(palette[k])}
    if "progression" in data:
        result["progression"] = _progression(data["progression"])
    if "presets" in data:
        result["presets"] = _presets(data["presets"])
    return result


def decode(raw):
    if not raw or len(raw) > LIMIT:
        return {}
    try:
        parsed = json.loads(raw.decode("utf-8"))
        if not isinstance(parsed, dict) or parsed.get("version") != 1:
            return {}
        cleaned = _clean(parsed)
        # Escaped, unpaired UTF-16 surrogates must not reach an editor or a new chunk.
        json.dumps(cleaned, ensure_ascii=False).encode("utf-8")
        return cleaned
    except (ValueError, TypeError, OverflowError, RecursionError):
        return {}


class ProjectSettings:
    """QSettings-compatible subset in memory, scoped to one editor instance."""

    def __init__(self, data):
        self.data = dict(data)
        for source, target in (("comparisons", "comparison_scales_json"), ("origin", "note_origin_json"),
                               ("piano", "piano_color_scheme_json"),
                               ("guitar", "guitar_color_scheme_json")):
            if source in data:
                self.data[target] = json.dumps(data[source])

    def value(self, key, default=None, type=None):
        value = self.data.get(key, default)
        return type(value) if type is not None else value

    def contains(self, key):
        return key in self.data

    def setValue(self, key, value):
        self.data[key] = value


def encode(window, legacy):
    """Persist manual selections and the workspace. Never persist sounding notes."""
    root, chord = (window._input_lookup if window._input_lookup is not None else
                   (window.root_combo.currentData(), window.type_combo.currentData()))
    state = dict(window.play_settings)
    # Round-trip old projects without loading a progression editor or
    # touching any of the standalone app's user preset files.
    state.update(legacy)
    state.update(
        is_dark_theme=window.is_dark_theme, instrument_view_mode=window.current_view_mode,
        left_tab_index=int(window.circle_toggle.isChecked()), scale_sort_mode=window.scale_sort_mode,
        scales_list_font_size=window.scales_list.font_size, scales_list_density=window.scales_list.density_mode,
        search_chord_root=root, search_chord_type_data=chord,
        current_scale_root=window.current_scale_root, current_scale_mode=window.current_scale_mode,
        matrix_depth_idx=window.harmonic_matrix.depth_combo.currentIndex(),
        comparisons=window.harmony_panel.snapshot(), origin=window._note_origin,
        piano_active_indices=window.piano_view.selected_indices(),
        piano=window.play_settings["piano_color_scheme"], guitar=window.play_settings["guitar_color_scheme"])
    if window._manual_split:
        state["sidebar_percent"] = round(100 * window.sidebar.width() / max(1, window.width()))
    data = _clean(state)
    data["version"] = 1
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
