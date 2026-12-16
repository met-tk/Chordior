"""Chord voicing, recorded instruments and live keyboard input on Windows."""

import ctypes
import itertools
import wave
from collections import deque
from functools import lru_cache
import numpy as np

from PyQt5.QtCore import QObject, Qt, QTimer, pyqtSignal
from keyboard_audio import KeyboardAudio, looped_take
from sample_bank import INSTRUMENTS, SAMPLE_RATE, SampleBank, layer_for
from theory_engine import normalize_note_name, note_name_to_pitch_class

try:
    winmm = ctypes.windll.winmm
except Exception as e:
    winmm = None
    print(f"Failed to load winmm.dll: {e}")

class WAVEFORMATEX(ctypes.Structure):
    _fields_ = [
        ('wFormatTag', ctypes.c_ushort),
        ('nChannels', ctypes.c_ushort),
        ('nSamplesPerSec', ctypes.c_ulong),
        ('nAvgBytesPerSec', ctypes.c_ulong),
        ('nBlockAlign', ctypes.c_ushort),
        ('wBitsPerSample', ctypes.c_ushort),
        ('cbSize', ctypes.c_ushort)
    ]

class WAVEHDR(ctypes.Structure):
    pass

WAVEHDR._fields_ = [
    ('lpData', ctypes.c_char_p),
    ('dwBufferLength', ctypes.c_ulong),
    ('dwBytesRecorded', ctypes.c_ulong),
    ('dwUser', ctypes.c_size_t),
    ('dwFlags', ctypes.c_ulong),
    ('dwLoops', ctypes.c_ulong),
    ('lpNext', ctypes.POINTER(WAVEHDR)),
    ('reserved', ctypes.c_size_t)
]


class WaveOutChannel:
    """Windows 原生硬件混音通道 (waveOut Voice Channel)"""

    def __init__(self, sample_rate=44100):
        self.sample_rate = sample_rate
        self.hWaveOut = ctypes.c_void_p()
        self.is_open = False
        self._queued = deque()

    def _init_device(self):
        if not winmm:
            return
        wfx = WAVEFORMATEX()
        wfx.wFormatTag = 1  # WAVE_FORMAT_PCM
        wfx.nChannels = 2  # 立体声
        wfx.nSamplesPerSec = self.sample_rate
        wfx.wBitsPerSample = 16  # 16-bit
        wfx.nBlockAlign = 4  # 2 channels * 2 bytes
        wfx.nAvgBytesPerSec = self.sample_rate * 4
        wfx.cbSize = 0

        res = winmm.waveOutOpen(ctypes.byref(self.hWaveOut), -1, ctypes.byref(wfx), 0, 0, 0)
        if res == 0:
            self.is_open = True
        else:
            self.is_open = False

    def play_pcm_bytes(self, stereo_bytes):
        """将立体声 PCM 字节流直接提交给 Windows 声卡播放"""
        self.stop()
        return self.queue_pcm_bytes(stereo_bytes)

    def queue_pcm_bytes(self, stereo_bytes):
        """Keep the header and its backing PCM alive until WinMM returns it."""
        if not self.is_open:
            self._init_device()
            if not self.is_open:
                return False
        header = WAVEHDR(lpData=stereo_bytes, dwBufferLength=len(stereo_bytes))
        address, size = ctypes.byref(header), ctypes.sizeof(header)
        if winmm.waveOutPrepareHeader(self.hWaveOut, address, size):
            self.close()
            return False
        self._queued.append((header, stereo_bytes))
        if winmm.waveOutWrite(self.hWaveOut, address, size):
            self.close()
            return False
        return True

    def stop(self):
        if self.is_open and self._queued:
            if winmm.waveOutReset(self.hWaveOut):
                return
            while self._queued:
                header = self._queued[0][0]
                if winmm.waveOutUnprepareHeader(self.hWaveOut, ctypes.byref(header), ctypes.sizeof(header)):
                    break
                self._queued.popleft()

    def close(self):
        if self.is_open:
            self.stop()
            if not winmm.waveOutClose(self.hWaveOut):
                self.is_open = False


def notes_to_piano_indices(notes, scale_root=None, strategy="Voice-Leading Compact", previous_indices=None, open_voicing=False, step_count=0, contraction_interval=4):
    """
    智能声部排列引擎：将音名列表映射为钢琴 48 键琴键索引 (0~47，对应 C2~B5)。
    - Voice-Leading Compact: 紧凑平滑声部诱导 + 跨度紧凑度惩罚 + 周期性向心收缩居中 (防止声部无限扩张)；
    - Voice-Leading Guided: 以一前一后和弦声部最小移动为导向；
    - Tonic-Root Base: 调内 I 级主和弦为最低音域基准；
    - Key-Anchored: 顺阶音程平缓上升；
    - Strict Root: 根音落在中低音区，后续各音单调递增。
    """
    if not notes:
        return []

    pcs = []
    for n in notes:
        pc = note_name_to_pitch_class(normalize_note_name(n))
        if pc is not None:
            pcs.append(pc)

    if not pcs:
        return []

    root_pc = pcs[0]
    result_indices = []

    # 1. 平滑声部诱导 (Voice-Leading Compact / Voice-Leading Guided)
    # Each extra voice multiplies the exhaustive search by four. Use the existing
    # ascending voicing for selections larger than a seven-note chord.
    if len(pcs) <= 7 and ("Voice-Leading" in strategy or "Smooth Voice Leading" in strategy):
        is_compact_strategy = ("Compact" in strategy)
        is_contraction_step = is_compact_strategy and (step_count > 0 and step_count % max(1, contraction_interval) == 0)

        candidates_pool = []
        for p in pcs:
            candidates_pool.append([i for i in range(48) if i % 12 == p])

        best_combo = None
        min_cost = float('inf')
        target_center = 24.5  # 48 键黄金听感中心 (C4~E4 附近)

        for combo in itertools.product(*candidates_pool):
            if len(set(combo)) != len(combo):
                continue
            sorted_combo = sorted(combo)
            if sorted_combo[0] % 12 != root_pc:
                continue

            # 跨度惩罚 (Span Penalty)：防止声部距离无限拉大
            span = sorted_combo[-1] - sorted_combo[0]
            span_cost = 0.0
            if is_compact_strategy:
                if span > 16:
                    span_cost = 3.5 * (span - 16)
                if span > 24:
                    span_cost += 30.0

            if previous_indices and len(previous_indices) > 0 and not is_contraction_step:
                p_len = min(len(sorted_combo), len(previous_indices))
                move_cost = sum(abs(a - b) for a, b in zip(sorted_combo[:p_len], previous_indices[:p_len]))
            else:
                move_cost = 0.0

            avg_center = sum(sorted_combo) / float(len(sorted_combo))

            # 中心向心力：收缩步大幅增强向黄金中心 (C4) 收缩回归
            gravity_weight = 4.5 if is_contraction_step else 1.3
            gravity_cost = gravity_weight * abs(avg_center - target_center)

            if avg_center > 36.0 or avg_center < 12.0:
                gravity_cost += 35.0

            total_cost = move_cost + gravity_cost + span_cost
            if total_cost < min_cost:
                min_cost = total_cost
                best_combo = sorted_combo

        if best_combo:
            result_indices = list(best_combo)

    # 2. 主和弦最低基准方案 (Tonic-Root Base)
    elif strategy == "Tonic-Root Base" and scale_root:
        scale_root_pc = note_name_to_pitch_class(normalize_note_name(scale_root))
        if scale_root_pc is not None:
            tonic_base_idx = scale_root_pc + 12  # C3~B3 基准
            interval = (root_pc - scale_root_pc) % 12
            chord_root_idx = tonic_base_idx + interval
            if chord_root_idx >= 34:
                chord_root_idx -= 12

            cur_idx = chord_root_idx
            res = [cur_idx]
            for pc in pcs[1:]:
                found = False
                for cand in range(cur_idx + 1, 48):
                    if cand % 12 == pc:
                        cur_idx = cand
                        res.append(cur_idx)
                        found = True
                        break
                if not found:
                    for cand in range(0, 48):
                        if cand % 12 == pc:
                            res.append(cand)
                            break
            result_indices = sorted(res)

    # 3. 调式主音锚定 (Key-Anchored)
    elif strategy == "Key-Anchored" and scale_root:
        scale_root_pc = note_name_to_pitch_class(normalize_note_name(scale_root))
        if scale_root_pc is not None:
            interval_from_scale_root = (root_pc - scale_root_pc) % 12
            base_key = scale_root_pc + 12
            if base_key < 15:
                base_key += 12
            chord_root_idx = base_key + interval_from_scale_root
            if chord_root_idx >= 34:
                chord_root_idx -= 12

            cur_idx = chord_root_idx
            res = [cur_idx]
            for pc in pcs[1:]:
                found = False
                for cand in range(cur_idx + 1, 48):
                    if cand % 12 == pc:
                        cur_idx = cand
                        res.append(cur_idx)
                        found = True
                        break
                if not found:
                    for cand in range(0, 48):
                        if cand % 12 == pc:
                            res.append(cand)
                            break
            result_indices = sorted(res)

    # 4. 严格原位基础排列 (Strict Root)
    if not result_indices:
        base_root_idx = root_pc + 12  # C3~B3 基准 (12~23)
        if base_root_idx < 16:
            base_root_idx += 12

        cur_idx = base_root_idx
        res = [cur_idx]
        for pc in pcs[1:]:
            found = False
            for cand in range(cur_idx + 1, 48):
                if cand % 12 == pc:
                    cur_idx = cand
                    res.append(cur_idx)
                    found = True
                    break
            if not found:
                for cand in range(0, 48):
                    if cand % 12 == pc:
                        res.append(cand)
                        break
        result_indices = sorted(res)

    # 5. 开放声部排列 (Drop-2 Open Voicing) 处理
    if open_voicing and len(result_indices) >= 4:
        # 在保留最低音为根音的前提下，将次高音提升一个八度，形成开放声部
        sorted_res = sorted(result_indices)
        second_highest = sorted_res[-2]
        if second_highest + 12 < 48:
            sorted_res[-2] = second_highest + 12
            result_indices = sorted(sorted_res)

    return result_indices


class SynthEngine(QObject):
    """Shared recordings for previews, the timeline and live keyboard playing."""

    notes_played = pyqtSignal(tuple)
    error_occurred = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.sample_rate = SAMPLE_RATE
        self.channels = [WaveOutChannel(self.sample_rate) for _ in range(16)]
        self.channel_idx = 0
        self.bank = SampleBank()
        self._input = KeyboardAudio()
        self._input_pitches = set()
        self._idle_audio = QTimer(self)
        self._idle_audio.setSingleShot(True)
        self._idle_audio.setInterval(5000)
        self._idle_audio.timeout.connect(self._input.close)
        # Reuse the unscaled take across volume, tempo and gate changes.
        self._tone = lru_cache(maxsize=48)(self._load_tone)
        self._closed = False
        self._pending = deque()
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.timeout.connect(self._play_next)
        self._sequence_settings = None
        self._route = None

    @staticmethod
    def pitch_to_frequency(absolute_index, octave_shift=0):
        return 440 * 2 ** ((absolute_index - 33) / 12. + octave_shift)

    def _load_tone(self, timbre, pitch, layer):
        if timbre in INSTRUMENTS:
            return self.bank.read(timbre, pitch + 36, layer)
        # Keep a reference sine for pitch checks.
        time = np.arange(4 * self.sample_rate) / self.sample_rate
        tone = .16 * np.sin(2 * np.pi * self.pitch_to_frequency(pitch) * time)
        tone[:220] *= np.linspace(0, 1, 220)
        tone[-220:] *= np.linspace(1, 0, 220)
        return tone.astype(np.float32)[:, None]

    def _mix(self, indices, settings):
        timbre = settings.get("timbre", "Grand Piano")
        velocity = max(1, min(127, int(settings.get("velocity", 84))))
        layer = layer_for(timbre, velocity)
        shift = 12 * int(settings.get("octave_shift", 0))
        # Let the onset retain its dynamics and give every take a quiet release.
        gate = max(20, min(4000, int(settings.get("duration_ms", 1650))))
        release = 420 if timbre == "Synth Pad" else 340
        frames = round((gate + release) * self.sample_rate / 1000)
        chord = np.zeros((frames, 2), dtype=np.float32)
        for index in indices:
            take = self._tone(timbre, index + shift, layer)
            length = min(frames, len(take))
            chord[:length] += take[:length]
        fade = round(release * self.sample_rate / 1000)
        chord[-fade:] *= np.cos(np.linspace(0, np.pi / 2, fade, dtype=np.float32))[:, None] ** 2
        gain = (velocity / 127.) ** .7 / np.sqrt(len(indices))
        peak = float(np.max(np.abs(chord)))
        chord *= min(gain, .95 / max(peak, .001))
        return chord

    def generate_single_tone(self, freq, duration=1.4, timbre="Grand Piano", velocity=.95):
        """Mono rendering for callers that supply a frequency in Hz."""
        pitch = 33 + 12 * np.log2(freq / 440.)
        count = round(self.sample_rate * duration)
        if count <= 0 or velocity <= 0:
            return np.zeros(max(count, 0), dtype=np.float32)
        settings = {"timbre": timbre, "velocity": round(velocity * 127),
                    "duration_ms": round(duration * 1000) - (420 if timbre == "Synth Pad" else 340)}
        audio = self._mix([pitch], settings).mean(axis=1)
        if len(audio) < count:
            return np.pad(audio, (0, count - len(audio)))
        if len(audio) > count:
            fade = min(count, 512)
            audio[count - fade:count] *= np.linspace(1., 0., fade)
        return audio[:count]

    @staticmethod
    def _pcm(audio, volume):
        return (audio * (32767 * max(0., min(1., volume)))).astype("<i2")

    def _play(self, indices, settings):
        volume = float(settings.get("volume", .85))
        if self._closed or volume <= 0:
            return
        try:
            stereo = self._mix(indices, settings)
        except (OSError, EOFError, wave.Error):
            self._cancel_sequence()
            self.error_occurred.emit("无法读取乐器采样，请检查音源文件")
            return
        data = self._pcm(stereo, volume).tobytes()
        if self.channels[self.channel_idx].play_pcm_bytes(data) is False:
            self._cancel_sequence()
            self._output_error()
            return
        self.channel_idx = (self.channel_idx + 1) % len(self.channels)
        self.notes_played.emit(tuple(indices))

    def _output_error(self):
        self.error_occurred.emit("无法播放，请检查 Windows 音频输出设备")

    def play_input_note(self, pitch, velocity, settings):
        """Play a MIDI note at its actual velocity until release or natural decay."""
        if self._closed or not 0 <= pitch <= 127:
            return
        volume = min(1., float(settings.get("volume", .85)))
        if volume <= 0:
            self.stop_input_notes()
            return
        if velocity <= 0:
            self.release_input_note(pitch)
            return
        velocity = min(127, int(velocity))
        timbre = settings.get("timbre", "Grand Piano")
        shifted = max(0, min(127, pitch + 12 * int(settings.get("octave_shift", 0))))
        try:
            take = self._tone(timbre, shifted - 36, layer_for(timbre, velocity))
        except (OSError, EOFError, wave.Error):
            self.error_occurred.emit("无法读取乐器采样，请检查音源文件")
            return
        gain = .72 * volume * (velocity / 127.) ** .7
        loop = 0
        if timbre in ("Synth Pad", "Pure Sine"):
            take, loop = looped_take(take, self.pitch_to_frequency(shifted - 36))
        self._idle_audio.stop()
        had_session = bool(self._input.handle)
        if not self._input.start(pitch, take, gain, loop):
            # A removed or reconfigured playback device invalidates the previous
            # session. Reopen the default device once on the next key press.
            self._input_pitches.clear()
            if not had_session or not self._input.start(pitch, take, gain, loop):
                self._output_error()
                return
        self._input_pitches.add(pitch)
        self.notes_played.emit((pitch - 36,))

    def release_input_note(self, pitch):
        if pitch not in self._input_pitches:
            return
        self._input_pitches.discard(pitch)
        self._input.release(pitch)
        if not self._input_pitches:
            self._idle_audio.start()

    def stop_input_notes(self):
        self._input_pitches.clear()
        self._input.stop()
        if self._input.handle and not self._closed:
            self._idle_audio.start()

    def _prepare(self, settings):
        if self._closed:
            return False
        if float(settings.get("volume", .85)) <= 0:
            self.stop()
            return False
        route = settings.get("timbre", "Grand Piano")
        if self._route and self._route != route:
            self._stop_previews()
        self._route = route
        return True

    def play_single_key(self, abs_idx, settings=None):
        settings = settings or {}
        if self._prepare(settings):
            self._play((abs_idx,), settings)

    def _cancel_sequence(self):
        self._timer.stop()
        self._pending.clear()
        self._sequence_settings = None

    def _play_next(self):
        if self._pending:
            index, duration = self._pending.popleft()
            settings = self._sequence_settings
            if duration is not None:
                settings = dict(settings, duration_ms=duration)
            self._play((index,), settings)
        if not self._pending:
            self._cancel_sequence()

    def play_chord(self, key_indices, settings):
        self._cancel_sequence()
        if not key_indices or not self._prepare(settings):
            return
        indices = sorted(key_indices)
        mode = settings.get("mode", "Simultaneous")
        if mode == "Simultaneous":
            self._play(indices, settings)
            return

        if mode == "Arpeggio":
            pattern = settings.get("pattern", "Up")
            if pattern == "Down":
                indices.reverse()
            elif pattern == "Up-Down":
                indices.extend(indices[-2:0:-1])
        gap = 35 if mode == "Pop Strum" else max(50, int(float(settings.get("speed", .12)) * 1000))
        gate = settings.get("duration_ms")
        for position, index in enumerate(indices):
            remaining = None if gate is None else int(gate) - position * gap
            if remaining is not None and remaining <= 0:
                break
            self._pending.append((index, remaining))
        # Leave headroom when separately played notes overlap in the mixer.
        self._sequence_settings = dict(settings)
        self._sequence_settings["volume"] = float(settings.get("volume", .85)) / np.sqrt(len(indices))
        self._timer.start(gap)
        self._play_next()

    def render_chord_wave(self, key_indices, settings):
        """Render mono PCM without playing on the device."""
        if not key_indices:
            return np.zeros(0, dtype=np.int16)
        return self._pcm(self._mix(key_indices, settings).mean(axis=1),
                         float(settings.get("volume", .85)))

    def _stop_previews(self):
        self._cancel_sequence()
        for channel in self.channels:
            channel.stop()
        self._route = None

    def stop(self):
        self._stop_previews()
        self.stop_input_notes()

    def close(self):
        self._closed = True
        self._idle_audio.stop()
        self.stop()
        self._input.close()
        self._tone.cache_clear()
        for channel in self.channels:
            channel.close()
