"""Keep the Windows profile in INI files, with read-only import of earlier releases."""
import os
from pathlib import Path

from PyQt5.QtCore import QSettings, QStandardPaths


def settings_for(application="Chordior", organization="TaketoAudio"):
    # A portable or test profile is self-contained and never imports the host profile.
    profile = os.environ.get("CHORDIOR_CONFIG_DIR")
    home = Path(profile or QStandardPaths.writableLocation(QStandardPaths.AppConfigLocation))
    store = QSettings(str(home / (application + ".ini")), QSettings.IniFormat)
    store.setIniCodec("UTF-8")
    if not profile and not store.contains("profile_version"):
        legacy = QSettings(organization, application)
        legacy.setFallbacksEnabled(False)
        for key in legacy.allKeys():
            if not store.contains(key):
                store.setValue(key, legacy.value(key))
        store.setValue("profile_version", 2)
    return store
