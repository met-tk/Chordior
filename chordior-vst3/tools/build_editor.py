"""Bundle the isolated Windows editor without importing a user's DAW or profile."""
import os
from importlib.util import find_spec
from pathlib import Path
import struct
import subprocess
import sys


PROJECT = Path(__file__).resolve().parents[1]
BUILD = PROJECT / "build"
VIEW = BUILD / "editor" / "ChordiorView"


def check_bundle(directory):
    required = {
        "ChordiorView.exe", "assets/app_icon_hd.ico", "assets/lucide.json",
        "assets/LUCIDE-LICENSE.txt", "base_library.zip",
    }
    files = {p.relative_to(directory).as_posix() for p in directory.rglob("*") if p.is_file()}
    missing = required - files
    libraries = {"Qt5Core.dll", "Qt5Gui.dll", "Qt5Widgets.dll", "Qt5Svg.dll",
                 "qwindows.dll", "qoffscreen.dll", "qsvg.dll", "qico.dll"}
    missing.update(libraries - {Path(p).name for p in files})
    if not any(name.startswith(("PyQt5/sip.", "sip.")) and name.endswith(".pyd") for name in files):
        missing.add("PyQt5.sip")
    if missing:
        raise RuntimeError("Incomplete editor bundle: " + ", ".join(sorted(missing)))
    # These 1.0-only paths must remain distinguishable from the current
    # release when the manager inspects a hand-copied installation.
    retired = (PROJECT / "manager/Legacy-1.0.0.files").read_text(encoding="utf-8").splitlines()[2:]
    old_paths = {line.split("\t", 1)[1].casefold() for line in retired}
    overlap = {name for name in files if ("Contents/Resources/ChordiorView/" + name).casefold() in old_paths}
    if overlap:
        raise RuntimeError("Unexpected legacy Qt assets: " + ", ".join(sorted(overlap)))
    for name in files:
        lower = name.lower()
        if (lower.startswith("assets/samples/") or
                lower.endswith(("chordioraudio.dll", ".wav", ".flac", ".mp3"))):
            raise RuntimeError("Unexpected audio asset in monitor: " + name)


def main():
    if sys.platform != "win32" or struct.calcsize("P") != 8:
        raise SystemExit("Build ChordiorView with 64-bit Windows Python.")
    for path in (PROJECT / "editor/main.py", PROJECT / "editor/bridge.py",
                 PROJECT.parent / "chordior-windows/chord_finder.py"):
        if not path.is_file():
            raise SystemExit("Missing editor source: " + str(path))
    env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1",
               PYTHONNOUSERSITE="1", QT_QPA_PLATFORM="offscreen")
    # PyInstaller's Qt probe runs in a fresh subprocess, before the editor
    # can pre-load QtCore. Only its build environment needs this search path.
    wheel = Path(find_spec("PyQt5").origin).parent
    qt_bin = next(wheel / name / "bin" for name in ("Qt5", "Qt")
                  if (wheel / name / "bin/Qt5Core.dll").is_file())
    env["PATH"] = str(qt_bin) + os.pathsep + env.get("PATH", "")
    for name, folder in (("PYINSTALLER_CONFIG_DIR", "pyinstaller-config"),
                         ("PYTHONUSERBASE", "python-profile"), ("TEMP", "editor-temp")):
        path = BUILD / folder
        path.mkdir(parents=True, exist_ok=True)
        env[name] = str(path)
    env["TMP"] = env["TEMP"]
    env.pop("PYTHONPATH", None)
    subprocess.run([
        sys.executable, "-B", "-m", "PyInstaller", "--noconfirm",
        "--workpath", str(BUILD / "editor-work"), "--distpath", str(VIEW.parent),
        str(PROJECT / "ChordiorView.spec"),
    ], env=env, cwd=str(PROJECT), check=True)
    check_bundle(VIEW)
    print("Verified", VIEW / "ChordiorView.exe")


if __name__ == "__main__":
    main()
