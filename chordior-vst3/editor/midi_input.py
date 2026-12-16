"""Inert adapter for the shared workspace. The host owns all MIDI ports."""
from PyQt5.QtCore import QObject, pyqtSignal


class MidiInput(QObject):
    # ChordStudioMainWindow wires these signals on construction. Only the
    # VST3 bridge supplies notes to AnalyzerWindow, so none are emitted here.
    note_on = pyqtSignal(int, int)
    note_off = pyqtSignal(int)
    error_occurred = pyqtSignal(str)
    device = ""

    def close(self):
        pass
