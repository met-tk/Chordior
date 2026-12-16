"""WinMM keyboard input. All note and pedal state lives on the Qt owner thread."""
import ctypes
from itertools import count

from PyQt5.QtCore import QCoreApplication, QObject, Qt, QTimer, pyqtSignal, pyqtSlot


_MIM_CLOSE, _MIM_DATA, _MIM_ERROR, _MIM_MOREDATA = 0x3C2, 0x3C3, 0x3C5, 0x3CC
_CALLBACK_FUNCTION = 0x30000
_Handle, _UInt, _Ptr = ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t
_MidiInProc = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)(
    None, _Handle, _UInt, _Ptr, _Ptr, _Ptr)


class _InputCaps(ctypes.Structure):
    _fields_ = [
        ("wMid", ctypes.c_ushort), ("wPid", ctypes.c_ushort),
        ("vDriverVersion", ctypes.c_uint32), ("szPname", ctypes.c_wchar * 32),
        ("dwSupport", ctypes.c_uint32),
    ]


def _load_winmm():
    try:
        api = ctypes.WinDLL("winmm")
    except (AttributeError, OSError):
        return None
    api.midiInGetNumDevs.argtypes = []
    api.midiInGetDevCapsW.argtypes = [_Ptr, ctypes.POINTER(_InputCaps), _UInt]
    api.midiInOpen.argtypes = [ctypes.POINTER(_Handle), _UInt, _MidiInProc, _Ptr, _UInt]
    for func in (api.midiInStart, api.midiInStop, api.midiInReset, api.midiInClose):
        func.argtypes = [_Handle]
    for func in (api.midiInGetNumDevs, api.midiInGetDevCapsW, api.midiInOpen,
                 api.midiInStart, api.midiInStop, api.midiInReset, api.midiInClose):
        func.restype = _UInt
    return api


_winmm = _load_winmm()


def _devices():
    devices = {}
    if _winmm is None:
        return devices
    for number in range(_winmm.midiInGetNumDevs()):
        caps = _InputCaps()
        if _winmm.midiInGetDevCapsW(number, ctypes.byref(caps), ctypes.sizeof(caps)):
            continue
        name = caps.szPname.strip()
        if not name:
            continue
        label, suffix = name, 2
        while label in devices:
            label = f"{name} ({suffix})"
            suffix += 1
        devices[label] = number
    return devices


def input_names():
    """List inputs without opening them, preserving the driver's device order."""
    return list(_devices())


_sessions = {}
_tokens = count(1)


@_MidiInProc
def _receive(handle, message, token, data, timestamp):
    # WinMM can deadlock if the callback calls another multimedia function.
    # Keep one permanent native entry point, including during device changes.
    if message in (_MIM_DATA, _MIM_MOREDATA):
        if data & 0xF0 not in (0x80, 0x90, 0xB0) and data & 0xFF != 0xFF:
            return
    elif message not in (_MIM_CLOSE, _MIM_ERROR):
        return
    port = _sessions.get(token)
    if port is not None:
        port.packet.emit(token, message, data & 0xFFFFFF)


class _Port(QObject):
    """Outlive the receiver until WinMM finishes invoking its callback."""
    packet = pyqtSignal(object, int, int)
    handle = None
    token = None

    def start(self, number):
        self.token = next(_tokens)
        _sessions[self.token] = self
        handle = _Handle()
        result = _winmm.midiInOpen(ctypes.byref(handle), number, _receive,
                                   self.token, _CALLBACK_FUNCTION)
        if not result:
            self.handle = handle
            result = _winmm.midiInStart(handle)
        if result:
            self.close()
        return result

    @pyqtSlot()
    def close(self):
        # Invalidate queued events before stop/reset can trigger more callbacks.
        _sessions.pop(self.token, None)
        self.token = None
        handle, self.handle = self.handle, None
        if handle is not None:
            _winmm.midiInStop(handle)
            _winmm.midiInReset(handle)
            _winmm.midiInClose(handle)


class MidiInput(QObject):
    """Select an input by name and a one-based channel (zero accepts all)."""
    note_on = pyqtSignal(int, int)
    note_off = pyqtSignal(int)
    error_occurred = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.device = self.last_error = ""
        self.channel = 0
        self._keys = {}  # (channel, pitch) -> True if pressed, False if sustained
        self._pedals = set()
        self._port = _Port()
        self._port.packet.connect(self._dispatch, Qt.QueuedConnection)
        self.destroyed.connect(self._port.close)
        app = QCoreApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self.close)
        # Some USB drivers stop sending messages without an unsolicited MIM_CLOSE.
        self._watch = QTimer(self)
        self._watch.setInterval(1500)
        self._watch.timeout.connect(self._check_device)

    def _error(self, message):
        self.last_error = message
        self.error_occurred.emit(message)
        return False

    def open(self, device, channel=0):
        self.last_error = ""
        if not device:
            self.close()
            return True
        if not isinstance(channel, int) or not 0 <= channel <= 16:
            return self._error("MIDI 输入通道无效")
        number = _devices().get(device)
        if number is not None and (self.device, self.channel) == (device, channel):
            return True
        self.close()
        if number is None:
            return self._error("找不到 MIDI 输入设备")
        result = self._port.start(number)
        if result:
            return self._error("MIDI 输入设备正被占用" if result == 4 else f"无法打开 MIDI 输入设备（{result}）")
        self.device, self.channel = device, channel
        self._watch.start()
        return True

    @pyqtSlot()
    def close(self):
        self._watch.stop()
        self._port.close()
        self.device, self.channel = "", 0
        self._reset()

    def _check_device(self):
        if self.device and self.device not in _devices():
            self.close()
            self._error("MIDI 输入设备已断开")

    def _release(self, keys):
        pitches = set()
        for key in keys:
            del self._keys[key]
            pitches.add(key[1])
        # A held or pedalled key on another channel can still own this pitch.
        pitches.difference_update(pitch for _, pitch in self._keys)
        for pitch in sorted(pitches):
            self.note_off.emit(pitch)

    def _reset(self, channel=None, pedal_only=False):
        if channel is None:
            self._pedals.clear()
        else:
            self._pedals.discard(channel)
        self._release([key for key, down in self._keys.items()
                       if (channel is None or key[0] == channel) and not (pedal_only and down)])

    @pyqtSlot(object, int, int)
    def _dispatch(self, token, message, data):
        if token != self._port.token:
            return
        if message == _MIM_CLOSE:
            self._port.handle = None  # WinMM has already invalidated the handle.
            self.close()
            self._error("MIDI 输入设备已断开")
            return
        if message == _MIM_ERROR:
            self._reset()
            self._error("收到无效的 MIDI 输入数据")
            return
        if data & 0xFF == 0xFF:
            self._reset()
            return
        channel = (data & 15) + 1
        if self.channel and channel != self.channel:
            return
        status, pitch, value = data & 0xF0, (data >> 8) & 255, (data >> 16) & 255
        if pitch > 127 or value > 127:
            return
        key = channel, pitch
        if status == 0x90 and value:
            self._keys[key] = True
            self.note_on.emit(pitch, value)
        elif status in (0x80, 0x90) and key in self._keys:
            if channel in self._pedals:
                self._keys[key] = False
            else:
                self._release([key])
        elif status == 0xB0:
            if pitch == 64 and value >= 64:
                self._pedals.add(channel)
            elif pitch in (64, 121):  # Sustain released or Reset All Controllers
                self._reset(channel, pedal_only=True)
            elif pitch == 120 or 123 <= pitch <= 127:  # All Sound/Notes Off or mode change
                self._reset(channel)
