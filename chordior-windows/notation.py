"""Display spellings. Recognition, MIDI and saved sessions keep canonical pitch classes."""
from functools import lru_cache

from theory_engine import (CIRCLE_OF_FIFTHS, CIRCLE_RELATIVE_MINORS, MODES, NOTE_NAMES,
                           note_name_to_pitch_class)


SHARPS = tuple(n.split("/")[0] for n in NOTE_NAMES)
FLATS = tuple(n.split("/")[-1] for n in NOTE_NAMES)
_LETTERS = "CDEFGAB"
_NATURALS = (0, 2, 4, 5, 7, 9, 11)


def tonic_name(root, mode):
    """Use the same side of the enharmonic pair as the selected wheel segment."""
    pc = note_name_to_pitch_class(root)
    if pc is None:
        return ""
    ring = CIRCLE_RELATIVE_MINORS if "Minor" in mode else CIRCLE_OF_FIFTHS
    return next(key.split("/")[0] for key in ring if note_name_to_pitch_class(key) == pc)


@lru_cache(maxsize=256)
def scale_spellings(root, mode):
    """Spell seven-note scales by diatonic step, including B-sharp and C-flat."""
    intervals = MODES.get(mode, ())
    tonic = tonic_name(root, mode)
    if not tonic or not intervals:
        return SHARPS
    ring = CIRCLE_RELATIVE_MINORS if "Minor" in mode else CIRCLE_OF_FIFTHS
    index = next(i for i, key in enumerate(ring) if key.split("/")[0] == tonic)
    names = list(FLATS if index >= 6 else SHARPS)
    if len(intervals) == 7:
        pc, letter = note_name_to_pitch_class(root), _LETTERS.index(tonic[0])
        for interval in intervals:
            offset = (pc - _NATURALS[letter] + 6) % 12 - 6
            if -1 <= offset <= 1:
                names[pc] = _LETTERS[letter] + {-1: "b", 0: "", 1: "#"}[offset]
            pc = (pc + interval) % 12
            letter = (letter + 1) % 7
    return tuple(names)


def octave(index, name):
    return index // 12 + 2 + (1 if name == "Cb" else -1 if name == "B#" else 0)


def pitch_name(index, names=SHARPS):
    name = names[index % 12]
    return name + str(octave(index, name))


def staff_step(index, names=SHARPS):
    name = names[index % 12]
    return (octave(index, name) - 2) * 7 + _LETTERS.index(name[0])
