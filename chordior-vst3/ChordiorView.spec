# -*- mode: python ; coding: utf-8 -*-
"""Build the monitor editor as a folder so opening a view needs no extraction."""
from importlib.util import find_spec
from pathlib import Path
import sys


project = Path(SPECPATH)
editor = project / "editor"
workspace = project.parent / "chordior-windows"
assets = workspace / "assets"
package = Path(find_spec("PyQt5").origin).parent
qt = next(d for d in ("Qt5", "Qt") if (package / d / "plugins").is_dir())
plugins = [
    "platforms/qwindows.dll", "platforms/qoffscreen.dll",
    "styles/qwindowsvistastyle.dll", "imageformats/qico.dll",
    "imageformats/qsvg.dll", "iconengines/qsvgicon.dll",
]
# PyInstaller's isolated Qt probe can fail on restricted DLL search paths.
binaries = [
    (str(package / qt / "plugins" / name),
     str(Path("PyQt5") / qt / "plugins" / Path(name).parent))
    for name in plugins
]
datas = [(str(assets / name), "assets") for name in
         ("app_icon_hd.ico", "lucide.json", "LUCIDE-LICENSE.txt")]

# Retain the runtime and bundled-library notices shipped with the installed wheels.
for dependency in ("PyQt5", "PyQt5_Qt5", "PyQt5_sip", "numpy"):
    for dist in package.parent.glob(dependency + "-*.dist-info"):
        for notice in dist.glob("LICENSE*"):
            if notice.is_file():
                datas.append((str(notice), "licenses/" + dependency))
python_license = Path(sys.base_prefix) / "LICENSE.txt"
if python_license.is_file():
    datas.append((str(python_license), "licenses/Python"))

a = Analysis(
    [str(editor / "main.py")],
    pathex=[str(editor), str(workspace)],
    binaries=binaries,
    datas=datas,
    hiddenimports=["bridge", "chord_finder", "PyQt5.sip", "PyQt5.QtSvg", "numpy"],
    runtime_hooks=[str(project / "tools" / "editor_runtime.py")],
    excludes=["tkinter", "matplotlib", "scipy", "clr", "clr_loader", "pythonnet",
              "presets_dialog"],
    noarchive=False,
)
for adapter in ("progression_studio", "midi_input"):
    assert any(name == adapter and Path(path).resolve() == (editor / (adapter + ".py")).resolve()
               for name, path, _ in a.pure), "Expected plug-in adapter for " + adapter
# PyInstaller's PyQt hook can also collect WebGL, QML, platform integrations
# and translations. This editor uses the raster QWidget stack and the six
# plug-ins listed above. Keep its payload identical across Qt probe results.
def used_by_editor(entry):
    path = Path(entry[0])
    base = Path("PyQt5") / qt
    if base not in path.parents:
        return True
    relative = path.relative_to(base).as_posix().lower()
    if relative.startswith("plugins/"):
        return relative[8:] in plugins
    if relative.startswith("bin/"):
        return (path.name.lower() in {"qt5core.dll", "qt5gui.dll", "qt5widgets.dll", "qt5svg.dll"}
                or path.name.lower().startswith(("msvcp", "vcruntime", "concrt", "api-ms-win-", "ucrtbase")))
    return not relative.startswith("translations/")

a.binaries = [entry for entry in a.binaries if used_by_editor(entry)]
a.datas = [entry for entry in a.datas if used_by_editor(entry)]
pyz = PYZ(a.pure, a.zipped_data)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True, name="ChordiorView", debug=False, strip=False,
    upx=False, console=False, icon=str(assets / "app_icon_hd.ico"),
)
coll = COLLECT(
    exe, a.binaries, a.zipfiles, a.datas,
    strip=False, upx=False, name="ChordiorView",
)
