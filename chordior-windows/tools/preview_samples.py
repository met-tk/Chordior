"""Render the same eight-second phrase through each of Chordior's sampler presets."""
from pathlib import Path
import sys
from unittest.mock import patch
import wave

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from chord_finder import SynthEngine
from PyQt5.QtCore import QCoreApplication
from sample_bank import SAMPLE_RATE, INSTRUMENTS


def main():
    app = QCoreApplication([])
    score = [
        # Start time, duration, keys relative to C2, velocity.
        (0.00, 1200, [12], 77), (.28, 1060, [19], 68),
        (.56, 940, [23], 80), (.84, 830, [28], 94),
        (1.85, 1300, [14, 17, 24, 28], 80),
        (3.35, 1350, [7, 17, 23, 28], 86),
        (4.85, 2200, [12, 19, 23, 26, 28], 78),
    ]
    audio = np.zeros((SAMPLE_RATE * 8 * len(INSTRUMENTS), 2), dtype=np.float32)
    with patch("audio_synth.WaveOutChannel") as device:
        synth = SynthEngine()
        for section, instrument in enumerate(INSTRUMENTS):
            offset = 8 * section * SAMPLE_RATE
            for start, duration, indices, velocity in score:
                synth.play_chord(indices, dict(timbre=instrument, duration_ms=duration, velocity=velocity))
                data = device.return_value.play_pcm_bytes.call_args[0][0]
                block = np.frombuffer(data, dtype="<i2").reshape((-1, 2))
                first = offset + round(start * SAMPLE_RATE)
                audio[first:first + len(block)] += block
            segment = audio[offset:offset + SAMPLE_RATE * 8] / 32768
            print(8 * section, instrument, "peak", round(np.max(np.abs(segment)), 3),
                  "RMS", round(np.std(segment), 3))
        synth.close()
    assert np.max(np.abs(audio)) < 32767
    output = Path("dist/Chordior-sounds.wav")
    output.parent.mkdir(exist_ok=True)
    with wave.open(str(output), "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(audio.astype("<i2").tobytes())


if __name__ == "__main__":
    main()
