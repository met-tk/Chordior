"""Non-visual adapter for the desktop workspace's optional progression tools.

The plug-in's import path supplies this module in place of the desktop studio.
No studio window, preset library, playback timer or export action is created.
"""
from PyQt5.QtCore import QObject, pyqtSignal


class ProgressionStudioWidget(QObject):
    # The shared constructor binds the following signals before building the
    # workspace. This adapter has no controls and never emits either signal.
    preview_chord_requested = pyqtSignal(object, str)
    clicked = pyqtSignal()

    def __init__(self, synth_engine, parent):
        super().__init__(parent)
        self.add_curr_btn = self.bpm_spin = self.loop_check = self

    def setEnabled(self, value):
        pass

    setValue = setChecked = apply_theme = setEnabled

    def close(self):
        pass

    stop_play = close
