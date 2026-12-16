"""Local, per-instance VST3 editor bridge. See src/session.h for the wire layout."""
import ctypes as ct
from ctypes import wintypes as wt
import math
import mmap
import os
import struct
import time

from PyQt5.QtCore import QPoint, Qt, QTimer
from PyQt5.QtWidgets import QApplication

from embedded_input import EmbeddedInput
from raster import FramePublisher

_SIZE, _LIMIT, _COMMIT = 209640, 65536, 65968
_CLEAR, _APPLIED = 197316, 197320
# Bytes 197324..197331 are reserved in the CHRMN004 wire layout.
_SCALE, _WRITE, _READ, _CANCELLED, _DIMENSIONS = 197332, 197336, 197340, 197344, 197348
_INPUT, _CAPACITY = 197352, 1024
_packet = struct.Struct("<III")
_u32 = struct.Struct("<I")
_user = ct.WinDLL("user32", use_last_error=True)
_user.IsWindow.argtypes = [wt.HWND]
_user.GetWindowThreadProcessId.argtypes = [wt.HWND, ct.POINTER(wt.DWORD)]
_user.SetPropW.argtypes = [wt.HWND, wt.LPCWSTR, wt.HANDLE]


class MonitorBridge:
    def __init__(self, token):
        name, epoch = token.rsplit(":", 1)
        if not name.startswith("Local\\ChordiorMonitor-{"):
            raise ValueError("Invalid monitor instance")
        self.name, self.epoch = name, int(epoch)
        self.mem = mmap.mmap(-1, _SIZE, tagname=name, access=mmap.ACCESS_WRITE)
        self.parent, = struct.unpack_from("<Q", self.mem, 16)
        self.writable = self.alive()
        self.revision = self.read(424)
        self._seq = None
        self._attacks = None
        self._pulses = {}
        self._delivered = None
        self._geometry = None
        self.scale = 1.
        self._cancelled = self.read(_CANCELLED)
        self._capture = os.environ.get("CHORDIOR_MONITOR_CAPTURE")
        self._probe = os.environ.get("CHORDIOR_MONITOR_TEST_INPUT") == "1"

    def read(self, offset):
        return _u32.unpack_from(self.mem, offset)[0]

    def alive(self):
        if (self.mem[:8] != b"CHRMN004" or self.read(12) != self.epoch
                or not self.parent or not _user.IsWindow(self.parent)):
            return False
        owner = wt.DWORD()
        _user.GetWindowThreadProcessId(self.parent, ct.byref(owner))
        return owner.value == self.read(8)

    def restore(self):
        for _ in range(6):
            rev = self.read(424)
            if rev & 1:
                time.sleep(.001)
                continue
            tick = self.read(_COMMIT)
            offset = _COMMIT + 4 + (tick & 1) * (_LIMIT + 8)
            if not tick or self.read(offset) != rev:
                offset = 424
            length = self.read(offset + 4)
            data = self.mem[offset + 8:offset + 8 + min(_LIMIT, length)]
            if self.read(424) == rev and self.read(_COMMIT) == tick:
                self.revision = rev
                return data
        return b""

    def save(self, raw):
        if not self.writable or len(raw) > _LIMIT or self.read(424) != self.revision:
            return
        # A detached or superseded editor must never overwrite its successor.
        if self.read(12) != self.epoch:
            return
        tick = (self.read(_COMMIT) + 1) & 0x7fffffff or 2
        offset = _COMMIT + 4 + (tick & 1) * (_LIMIT + 8)
        struct.pack_into("<II", self.mem, offset, self.revision, len(raw))
        self.mem[offset + 8:offset + 8 + len(raw)] = raw
        # The Win64 bridge has one editor writer. An aligned x64 DWORD store
        # publishes the completed slot, never a partially copied JSON payload.
        ct.c_uint32.from_buffer(self.mem, _COMMIT).value = tick

    def attach(self, window, callback):
        self.window = window
        self.callback = callback
        self.timer = QTimer(window)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self._poll)
        if not self.alive() or QApplication.platformName() != "offscreen":
            QTimer.singleShot(0, QApplication.instance().quit)
            return
        # Qt has no native parent, child or owner relationship with the DAW.
        # Its only interface to the host is pixels and a queue of input values.
        window.setWindowFlags(Qt.Window | Qt.FramelessWindowHint)
        self._frames = FramePublisher(window, self.name, self.parent, self.epoch, self.revision)
        self._clicks = EmbeddedInput(window, self.parent, self.epoch)
        self._resize()
        window.show()
        QApplication.setActiveWindow(window)
        self.timer.start(8)

    def _resize(self):
        stamp = self.read(_DIMENSIONS)
        if stamp & 1 or stamp == self._geometry:
            return
        w, h = struct.unpack_from("<II", self.mem, 24)
        scale = self.read(_SCALE) / 1000.
        if (stamp != self.read(_DIMENSIONS) or not .75 <= scale <= 4.
                or not 0 < w <= 6144 or not 0 < h <= 4096):
            return
        self._geometry, self.scale = stamp, scale
        self.window.setGeometry(0, 0, math.ceil(w / scale), math.ceil(h / scale))
        self._frames.resize(w, h, scale)

    def _input(self):
        cancelled = self.read(_CANCELLED)
        start, end = self.read(_READ), self.read(_WRITE)
        pending = (end - start) & 0xffffffff
        if cancelled != self._cancelled or pending > _CAPACITY:
            self._cancelled = cancelled
            self._clicks.dispatch(0x1f, 0, 0, self.scale)
        elif not pending:
            return
        else:
            move = None
            for index in range(start, start + pending):
                packet = _packet.unpack_from(self.mem, _INPUT + index % _CAPACITY * _packet.size)
                if packet[0] == 0x200:
                    move = packet
                    continue
                if move:
                    self._clicks.dispatch(*move, self.scale)
                    move = None
                self._clicks.dispatch(*packet, self.scale)
            if move:
                self._clicks.dispatch(*move, self.scale)
        if self.read(12) == self.epoch:
            ct.c_uint32.from_buffer(self.mem, _READ).value = end

    def _publish_test_points(self):
        # The regression host sends input only to its own VST container. Let it
        # verify both hit testing and the resulting musical edit at any DPI.
        window = self.window
        piano = window.piano_view
        scale = self.scale
        handle = self.parent
        def point(name, widget, local):
            pt = widget.mapTo(window, local)
            _user.SetPropW(handle, name, round(pt.x() * scale) | (round(pt.y() * scale) << 16))
        key = dict(piano._get_key_rects()[0])[24]
        point("ChordiorPianoPoint", piano, QPoint(round(key.center().x()), piano.height() - 12))
        point("ChordiorClearPoint", window.clear_btn, window.clear_btn.rect().center())
        point("ChordiorChoicePoint", window.root_combo, window.root_combo.rect().center())
        point("ChordiorSearchPoint", window.filter_btn, window.filter_btn.rect().center())
        point("ChordiorSettingsPoint", window.settings_btn, window.settings_btn.rect().center())
        _user.SetPropW(handle, "ChordiorPanelCount", 1 + len(window.overlays.panels))
        _user.SetPropW(handle, "ChordiorSearchLength", 1 + len(window.filter_edit.text()))
        _user.SetPropW(handle, "ChordiorMenuOpen", 2 if window.overlays.menu else 1)
        _user.SetPropW(handle, "ChordiorSelection", 1 + sum(1 << i for i in piano.selected_indices()))
        _user.SetPropW(handle, "ChordiorRevision", self.revision + 1)
        _user.SetPropW(handle, "ChordiorInputReady", self._clicks.count + 1)

    def clear_notes(self):
        if not self.writable or not self.alive() or self.read(424) != self.revision:
            return
        self._pulses.clear()
        self._delivered = self._seq = None
        # Ignore pending visual strikes from before the click. The processor
        # applies this request before it handles the next block of MIDI.
        self._attacks = bytes(128)
        ct.c_uint32.from_buffer(self.mem, _CLEAR).value = (self.read(_CLEAR) + 1) & 0xffffffff
        if self._probe:
            _user.SetPropW(self.parent, "ChordiorMonitorMask", 1)

    def _poll(self):
        revision = self.read(424)
        restart = revision != self.revision and not revision & 1
        if not self.alive() or restart:
            self.timer.stop()
            self.writable = False
            self._frames.close()
            self.window.close()
            self.mem.close()
            QApplication.instance().exit(23 if restart else 0)
            return
        self._resize()
        self._input()
        self._update_notes()
        if self._probe:
            self._publish_test_points()
        self._frames.publish()

    def _update_notes(self):
        seq = self.read(32)
        if (seq & 1 or self.read(_CLEAR) != self.read(_APPLIED)
                or (seq == self._seq and not self._pulses)):
            return
        playing = bool(self.read(36))
        velocities = bytearray(self.mem[40:168])
        flags = bytearray(self.mem[168:296])
        attacks = self.mem[296:424]
        levels = self.mem[197060:197188]
        sources = self.mem[197188:197316]
        if self.read(32) != seq:
            return
        self._seq = seq
        now = time.monotonic()
        # A very short note can start and end within one audio block. Its
        # attack counter keeps it visible for one repaint without latching it.
        stopped = self._delivered is not None and self._delivered[2] and not playing
        if stopped:
            self._pulses.clear()
        if self._attacks is not None and not stopped:
            for pitch, (a, b) in enumerate(zip(self._attacks, attacks)):
                if a != b and not velocities[pitch]:
                    self._pulses[pitch] = (now + .035, levels[pitch], sources[pitch])
        self._attacks = attacks
        for pitch, (end, level, source) in list(self._pulses.items()):
            if velocities[pitch] or end <= now:
                del self._pulses[pitch]
            else:
                velocities[pitch], flags[pitch] = level, source
        current = (bytes(velocities), bytes(flags), playing)
        if self._delivered == current:
            return
        self._delivered = current
        self.callback(*current)
        if not self._probe and not self._capture:
            return
        mask = 0
        for pitch, value in enumerate(velocities):
            if value:
                mask |= 1 << (pitch % 12)
        if self._probe:
            _user.SetPropW(self.parent, "ChordiorMonitorMask", mask + 1)
        if self._capture and mask == 0x891:
            self._frames.capture, self._capture = self._capture, None
            self._frames.dirty = True
