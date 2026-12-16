"""Prepare the four bundled instruments from the recordings in CREDITS.md.

Run once from chordior-windows with Python, NumPy, SciPy and SoundFile.
The source directory contains grand/ (Salamander FLAC), rhodes/ (jRhodes3d
mono FLAC), strings/ (VSCO sustains) and the FreePats SpanishClassicalGuitar
SFZ+FLAC archive extracted into its own subdirectory. The app only reads PCM.
"""
import argparse
from fractions import Fraction
from pathlib import Path
import re

import numpy as np
from scipy.ndimage import uniform_filter1d
from scipy.signal import butter, resample_poly, sosfilt
import soundfile as sf


RATE = 44100
NOTES = "C C# D D# E F F# G G# A A# B".split()


def midi(note):
    return 12 * (int(note[-1]) + 1) + NOTES.index(note[:-1])


def sources(root):
    for file in sorted((root / "grand").glob("*.flac")):
        note, layer = file.stem.split("v")
        key = midi(note)
        if layer == "10" or (36 <= key <= 84 and layer in ("6", "13")):
            yield "grand", key, {"6": 0, "10": 1, "13": 2}[layer], file
    for file in sorted((root / "rhodes").glob("A_*.flac")):
        layer = file.stem[-1]
        if layer in "234":
            yield "rhodes", int(file.stem[2:5]), 4 - int(layer), file
    for file in sorted(next(root.glob("SpanishClassicalGuitar*")).rglob("*.flac")):
        yield "nylon", midi(file.stem), 1, file
    # VSCO labels middle C as C3. Use cello up to C4 and violin above it.
    for file in sorted((root / "strings").glob("*.wav")):
        key = midi(re.search(r"_([A-G]#?\d)_", file.stem).group(1)) + 12
        if file.stem.startswith("VlnEns_") == (key > 60):
            yield "strings", key, 1, file


def detune(audio, rate, key):
    """Estimate the centre of a played note from its strongest low partials."""
    mono = audio[int(rate * .10):int(rate * 1.35)].mean(axis=1)
    spectrum = np.abs(np.fft.rfft(mono * np.hanning(len(mono)), n=rate * 4))
    root = 440 * 2 ** ((key - 69) / 12)
    offsets, weights = [], []
    for harmonic in range(1, 5):
        centre = root * harmonic * 4
        low, high = round(centre * .974), round(centre * 1.026)
        found = low + np.argmax(spectrum[low:high])
        # Parabolic interpolation reduces tuning errors on low bass notes.
        a, b, c = np.log(spectrum[found - 1:found + 2] + 1.e-8)
        peak = found + np.clip(.5 * (a - c) / (a - 2 * b + c + 1.e-8), -.5, .5)
        offsets.append(1200 * np.log2(peak / centre))
        weights.append(spectrum[found] ** 2 / harmonic)
    return np.average(offsets, weights=weights)


def convert(name, key, file):
    with sf.SoundFile(str(file)) as source:
        rate = source.samplerate
        audio = source.read(round(4.6 * rate), always_2d=True)
    cutoff = min(32, 440 * 2 ** ((key - 69) / 12) * .55)
    audio = sosfilt(butter(2, cutoff, "highpass", fs=rate, output="sos"), audio, axis=0)
    onset = np.argmax(np.abs(audio).max(axis=1) > np.abs(audio).max() * .018)
    audio = audio[max(0, onset - round(rate * .003)):]
    # Preserve the natural spread and vibrato of the string sections.
    cents = 0 if name == "strings" else detune(audio, rate, key)
    ratio = Fraction(RATE / rate * 2 ** (cents / 1200)).limit_denominator(4096)
    audio = resample_poly(audio, ratio.numerator, ratio.denominator, axis=0)
    audio = audio[:round(RATE * 3.8)]
    if name == "strings":
        # The ensemble recordings swell over several seconds. Even out the
        # long crescendo so a short tap still gives a clear, bowed pitch.
        power = np.mean(audio ** 2, axis=1)
        envelope = np.sqrt(np.maximum(0., uniform_filter1d(power, round(RATE * .26))))
        audio /= np.maximum(envelope, .045 * envelope.max())[:, None] ** .78
        audio[:round(RATE * .055)] *= np.linspace(0, 1, round(RATE * .055))[:, None]
    audio[:32] *= np.linspace(0, 1, 32)[:, None]
    end = min(len(audio) // 5, round(RATE * .38))
    audio[-end:] *= np.cos(np.linspace(0, np.pi / 2, end))[:, None] ** 2
    rms = np.sqrt(np.mean(audio[:round(RATE * .55)] ** 2))
    target = {"grand": .145, "rhodes": .112, "nylon": .136, "strings": .108}[name]
    return audio * min(target / rms, .80 / np.abs(audio).max())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", type=Path, default=Path("assets/samples"))
    args = parser.parse_args()
    counts = {}
    for name, key, layer, file in sources(args.source):
        folder = args.output / name
        folder.mkdir(exist_ok=True, parents=True)
        audio = convert(name, key, file)
        sf.write(str(folder / f"{key:03}-{layer}.wav"), audio, RATE, subtype="PCM_16")
        counts[name] = counts.get(name, 0) + 1
    print(counts)


if __name__ == "__main__":
    main()
