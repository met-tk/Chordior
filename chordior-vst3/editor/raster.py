"""Render Qt into double-buffered pixels. No native Qt window belongs to the DAW."""
import ctypes as ct
from ctypes import wintypes as wt
from itertools import count
import mmap
import struct
import time

from PyQt5 import sip
from PyQt5.QtCore import QEvent, QObject
from PyQt5.QtGui import QImage

_user = ct.WinDLL("user32", use_last_error=True)
_user.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
_READY = 0x9400
_HEADER = 64
_serials = count(1)  # A preset reload can reuse the same process and session.


class FramePublisher(QObject):
    """One producer, one host UI thread. Never draw over the frame being shown."""
    def __init__(self, window, name, parent, epoch, revision):
        super().__init__(window)
        self.window, self.parent_hwnd = window, parent
        self.prefix = f"{name}-frame-{epoch}-"
        self.epoch, self.revision = epoch, revision
        self.mem = None
        self.stride = self.serial = self.sequence = 0
        self.size = None
        self.dirty, self.drawing = True, False
        self.last_frame = self.notified = 0.
        self.capture = None
        window.installEventFilter(self)

    def eventFilter(self, obj, event):
        # Qt coalesces child widget updates into a top-level UpdateRequest.
        if not self.drawing and event.type() in (QEvent.UpdateRequest, QEvent.Paint):
            self.dirty = True
        return False

    def resize(self, w, h, scale):
        if self.size != (w, h, scale):
            self.size = w, h, scale
            self.dirty = True

    def close(self):
        self.window.removeEventFilter(self)
        if self.mem is not None:
            self.mem.close()
            self.mem = None

    def _allocate(self, needed):
        stride = (needed + 0xfffff) & ~0xfffff
        serial = next(_serials)
        mem = mmap.mmap(-1, _HEADER + 2 * stride, tagname=self.prefix + str(serial),
                        access=mmap.ACCESS_WRITE)
        if self.mem is not None:
            self.mem.close()  # The host retains its own view until the new frame arrives.
        self.mem, self.stride, self.serial = mem, stride, serial
        self.sequence = 0

    def _notify(self, now):
        self.notified = now
        _user.PostMessageW(self.parent_hwnd, _READY, self.epoch, self.serial)

    def publish(self):
        if not self.size or self.drawing:
            return False
        now = time.monotonic()
        if self.mem is not None and self.sequence != struct.unpack_from("<I", self.mem, 4)[0]:
            if now - self.notified >= .25:
                self._notify(now)
            return False
        if not self.dirty or now - self.last_frame < .014:
            return False
        w, h, scale = self.size
        needed = w * h * 4
        if needed > self.stride:
            self._allocate(needed)
        seq = (self.sequence + 1) & 0xffffffff or 2
        offset = _HEADER + (seq & 1) * self.stride
        address = ct.addressof(ct.c_char.from_buffer(self.mem, offset))
        # The writable sip.voidptr overload renders directly into the inactive
        # mapping slot. RGB32 corresponds to a top-down 32-bit BI_RGB DIB.
        self.drawing = True
        try:
            image = QImage(sip.voidptr(address), w, h, w * 4, QImage.Format_RGB32)
            image.setDevicePixelRatio(scale)
            self.window.render(image)
            if self.capture:
                image.save(self.capture, "PNG")
                self.capture = None
        finally:
            self.drawing = False
        struct.pack_into("<4I", self.mem, 8, w, h, self.stride, self.revision)
        # Aligned release store on x64, paired with the host's interlocked read.
        ct.c_uint32.from_buffer(self.mem, 0).value = seq
        self.sequence, self.last_frame, self.dirty = seq, now, False
        self._notify(now)
        return True
