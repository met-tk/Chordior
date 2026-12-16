"""Shared test harness. No system audio, clipboard or Windows settings are required."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtCore import QEvent, Qt
from PyQt5.QtGui import QFont, QFontDatabase, QGuiApplication
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

import audio_synth
from keyboard_audio import KeyboardAudio


class DesktopTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if not QApplication.instance():
            QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)
            QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps)
            if hasattr(QGuiApplication, "setHighDpiScaleFactorRoundingPolicy"):
                QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)
        # The offscreen plugin has no system font discovery on Windows.
        if cls.app.platformName() == "offscreen" and not QFontDatabase().families():
            directory = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
            for face in ("segoeui.ttf", "seguisb.ttf", "segoeuib.ttf", "seguisym.ttf",
                         "msyh.ttc", "msyhbd.ttc", "consola.ttf"):
                if (directory / face).is_file():
                    QFontDatabase.addApplicationFont(str(directory / face))
            cls.app.setFont(QFont("Microsoft YaHei UI", 10))

    def setUp(self):
        super().setUp()
        scratch = Path(__file__).parent / "scratch"
        scratch.mkdir(exist_ok=True)
        profile = TemporaryDirectory(dir=str(scratch))
        self.addCleanup(profile.cleanup)
        self.profile = Path(profile.name)
        self._patch(patch.dict(os.environ, CHORDIOR_CONFIG_DIR=profile.name))
        self.channels = self._patch(patch.object(audio_synth, "WaveOutChannel"))
        self._patch(patch.object(audio_synth, "KeyboardAudio",
                                 side_effect=lambda: KeyboardAudio(KeyboardAudio.OFFLINE)))
        self.addCleanup(self._close_windows)

    def _patch(self, patcher):
        result = patcher.start()
        self.addCleanup(patcher.stop)
        return result

    def _close_windows(self):
        for widget in self.app.topLevelWidgets():
            if widget.isVisible():
                widget.close()
            if widget.parentWidget() is None:
                widget.deleteLater()
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        self.app.processEvents()

    def settle(self, ms=1):
        self.app.processEvents()
        QTest.qWait(ms)
        self.app.processEvents()
