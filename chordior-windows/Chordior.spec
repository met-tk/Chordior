# -*- mode: python ; coding: utf-8 -*-

from importlib.util import find_spec
import os
from pathlib import Path
import subprocess
import sys

block_cipher = None

project = Path(SPECPATH)
audio_source = project / 'native' / 'keyboard_audio.cpp'
audio_dll = audio_source.with_name('ChordiorAudio.dll')
if not audio_dll.is_file() or (audio_source.is_file() and
                               audio_source.stat().st_mtime_ns > audio_dll.stat().st_mtime_ns):
    subprocess.run([sys.executable, str(project / 'tools' / 'build_audio.py')],
                   cwd=str(project), env=dict(os.environ, PYTHONUTF8='1'), check=True)

# Include the platform integration even when PyInstaller's isolated Qt probe
# cannot import QtCore on a host with restricted DLL lookup.
package = Path(find_spec('PyQt5').origin).parent
qt = next(folder for folder in ('Qt5', 'Qt') if (package / folder / 'plugins').is_dir())
plugins = [
    'platforms/qwindows.dll',
    'platforms/qoffscreen.dll',
    'styles/qwindowsvistastyle.dll',
    'imageformats/qico.dll',
    'imageformats/qsvg.dll',
    'iconengines/qsvgicon.dll',
]
qt_binaries = [
    (str(package / qt / 'plugins' / plugin), str(Path('PyQt5') / qt / 'plugins' / Path(plugin).parent))
    for plugin in plugins
]

a = Analysis(
    ['chord_finder.py'],
    pathex=[],
    binaries=qt_binaries + [(str(audio_dll), 'native')],
    datas=[
        ('assets/app_icon_hd.ico', 'assets'),
        ('assets/lucide.json', 'assets'),
        ('assets/LUCIDE-LICENSE.txt', 'assets'),
        ('assets/samples', 'assets/samples'),
    ],
    hiddenimports=[
        'numpy',
        'PyQt5.QtSvg',
        'theory_engine',
        'audio_synth',
        'midi_utils',
        'styles',
        'piano_widget',
        'guitar_widget',
        'circle_of_fifths',
        'harmonic_matrix',
        'harmonic_advice',
        'progression_studio',
        'presets_dialog',
        'audio_settings_dialog',
        'color_picker_dialog',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='Chordior',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['assets/app_icon.ico'],
)
