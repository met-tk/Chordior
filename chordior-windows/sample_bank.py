"""Offline multisamples. The runtime needs only NumPy and the standard WAV reader."""
from pathlib import Path
import wave

import numpy as np


SAMPLE_RATE = 44100
BANK_PATH = Path(__file__).resolve().parent / "assets" / "samples"
INSTRUMENTS = {
    "Grand Piano": "grand",
    "Electric Piano": "rhodes",
    "Synth Pad": "strings",  # Existing profiles keep their pad slot.
    "Nylon Guitar": "nylon",
}


def layer_for(timbre, velocity):
    if timbre in ("Grand Piano", "Electric Piano"):
        return 0 if velocity < 65 else 1 if velocity < 100 else 2
    return 1


class SampleBank:
    """Load the selected take only. An adjacent note never replaces a missing layer."""

    def __init__(self, root=BANK_PATH):
        self.root = root
        self._regions = {}

    def regions(self, timbre):
        if timbre not in self._regions:
            regions = {}
            for path in (self.root / INSTRUMENTS[timbre]).glob("???-?.wav"):
                key, layer = map(int, path.stem.split("-"))
                regions.setdefault(key, {})[layer] = path
            if not regions:
                raise FileNotFoundError(timbre)
            self._regions[timbre] = regions
        return self._regions[timbre]

    def read(self, timbre, pitch, layer):
        regions = self.regions(timbre)
        key = min(regions, key=lambda k: (abs(k - pitch), k))
        takes = regions[key]
        path = takes[min(takes, key=lambda v: (abs(v - layer), v))]
        with wave.open(str(path), "rb") as stream:
            channels, frames = stream.getnchannels(), stream.getnframes()
            if (stream.getsampwidth() != 2 or stream.getframerate() != SAMPLE_RATE
                    or channels not in (1, 2) or frames < 32):
                raise wave.Error(str(path))
            raw = np.frombuffer(stream.readframes(frames), dtype="<i2")
            if raw.size != frames * channels:
                raise wave.Error(str(path))
        audio = raw.reshape((-1, channels)).astype(np.float32) / 32768.
        if pitch == key:
            return audio
        # Both channels use exactly the same playback clock. Trim excessively
        # long bass transpositions to the maximum useful recorded duration.
        step = 2. ** ((pitch - key) / 12.)
        target_size = int((frames - 1) / step)
        positions = np.arange(min(target_size, SAMPLE_RATE * 4)) * step
        source = np.arange(frames, dtype=np.float64)
        result = np.empty((len(positions), channels), dtype=np.float32)
        for channel in range(channels):
            result[:, channel] = np.interp(positions, source, audio[:, channel])
        if len(result) < target_size:
            result[-8820:] *= np.linspace(1., 0., 8820)[:, None]
        return result
