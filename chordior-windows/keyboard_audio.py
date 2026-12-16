"""Event-driven Windows sampler. The device thread never calls into Python."""
import ctypes as ct
from functools import lru_cache
from pathlib import Path

import numpy as np

from sample_bank import SAMPLE_RATE


@lru_cache(maxsize=1)
def _library():
    path = Path(__file__).resolve().parent / "native" / "ChordiorAudio.dll"
    lib = ct.CDLL(str(path))
    ptr, uint, integer = ct.c_void_p, ct.c_uint, ct.c_int
    lib.keyboard_open.argtypes = [integer]
    lib.keyboard_open.restype = ptr
    lib.keyboard_close.argtypes = [ptr]
    lib.keyboard_close.restype = None
    lib.keyboard_start.argtypes = [ptr, integer, ptr, uint, uint, uint, ct.c_float]
    lib.keyboard_start.restype = integer
    lib.keyboard_release.argtypes = [ptr, integer]
    lib.keyboard_release.restype = None
    lib.keyboard_render.argtypes = [ptr, ptr, uint]
    lib.keyboard_render.restype = integer
    lib.keyboard_status.argtypes = [ptr, ct.POINTER(uint), ct.POINTER(uint)]
    lib.keyboard_status.restype = integer
    return lib


def looped_take(take, frequency):
    """Splice a sustained section near a whole cycle, away from the recorded fade."""
    start, end = len(take) // 3, len(take) * 4 // 5
    overlap = min(SAMPLE_RATE // 5, (end - start) // 2)
    if overlap <= 1:
        return take, 0
    period = SAMPLE_RATE / frequency
    cycles = round((end - start - overlap) / period)
    aligned = end - overlap - round(cycles * period)
    if 0 <= aligned <= end - 2 * overlap:
        start = aligned
    result = take[:end].copy()
    weight = np.linspace(0., 1., overlap, dtype=np.float32)[:, None]
    result[-overlap:] *= 1. - weight
    result[-overlap:] += take[start:start + overlap] * weight
    return result, start + overlap


class KeyboardAudio:
    # Offline executes the identical C++ mixer without touching the device.
    # Silent mode exercises the actual endpoint with AUDCLNT_BUFFERFLAGS_SILENT.
    PLAYBACK, OFFLINE, SILENT = range(3)

    def __init__(self, mode=PLAYBACK):
        self.mode = mode
        self.handle = None
        self.lib = None

    def open(self):
        if self.handle:
            return True
        try:
            self.lib = _library()
            self.handle = self.lib.keyboard_open(self.mode)
        except (OSError, AttributeError):
            return False
        return bool(self.handle)

    def start(self, pitch, take, gain, loop=0):
        if not self.open():
            return False
        pcm = np.ascontiguousarray(take, dtype=np.float32)
        # The native voice owns a copy before the call returns. Evicting the
        # cached NumPy array while a long note is held is therefore safe.
        if self.lib.keyboard_start(self.handle, pitch, pcm.ctypes.data, len(pcm),
                                   pcm.shape[1], loop, gain):
            return True
        self.close()
        return False

    def release(self, pitch):
        if self.handle:
            self.lib.keyboard_release(self.handle, pitch)

    def stop(self):
        self.release(-1)

    def close(self):
        if self.handle:
            self.lib.keyboard_close(self.handle)
            self.handle = None

    def render(self, frames):
        if self.mode != self.OFFLINE or not self.handle:
            raise RuntimeError("Offline mixer required")
        pcm = np.zeros((frames, 2), dtype=np.float32)
        self.lib.keyboard_render(self.handle, pcm.ctypes.data, frames)
        return pcm

    def status(self):
        frames, empty = ct.c_uint(), ct.c_uint()
        ok = self.handle and self.lib.keyboard_status(self.handle, ct.byref(frames), ct.byref(empty))
        return bool(ok), frames.value, empty.value

    def __del__(self):
        self.close()
