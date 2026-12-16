"""Rebuild Chordior's native keyboard mixer using the installed VS 2022 x64 tools."""
import os
from pathlib import Path
import subprocess


ROOT = Path(__file__).resolve().parents[1]


def _vcvars():
    roots = [Path(os.environ[key]) / "Microsoft Visual Studio"
             for key in ("ProgramFiles(x86)", "ProgramW6432", "ProgramFiles") if key in os.environ]
    for root in roots:
        vswhere = root / "Installer" / "vswhere.exe"
        if vswhere.is_file():
            path = subprocess.check_output([
                str(vswhere), "-latest", "-products", "*", "-version", "[17.0,18.0)",
                "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                "-property", "installationPath", "-utf8",
            ], encoding="utf-8-sig").strip()
            if path:
                script = Path(path) / "VC/Auxiliary/Build/vcvars64.bat"
                if script.is_file():
                    return script
            break
    for root in roots:
        for script in root.glob("2022/*/VC/Auxiliary/Build/vcvars64.bat"):
            return script
    raise FileNotFoundError("VS 2022 x64 C++ tools not found (vcvars64.bat)")


def _environment():
    # Run in the batch file's directory so cmd.exe never needs to parse a path
    # with spaces. /u makes SET return Unicode even with PYTHONUTF8 enabled.
    settings = subprocess.check_output(
        [os.environ["COMSPEC"], "/d", "/u", "/c", "call vcvars64.bat >nul && set"],
        cwd=str(_vcvars().parent), encoding="utf-16-le",
        env=dict(os.environ, VSCMD_SKIP_SENDTELEMETRY="1"))
    return dict(line.split("=", 1) for line in settings.splitlines()
                if "=" in line and not line.startswith("="))


def build(root=ROOT):
    source = root / "native/keyboard_audio.cpp"
    if not source.is_file():
        raise FileNotFoundError(source)
    output = source.with_name("ChordiorAudio.dll")
    work = root / "build/audio"
    work.mkdir(parents=True, exist_ok=True)
    env = _environment()
    compiler = Path(env["VCToolsInstallDir"]) / "bin/Hostx64/x64/cl.exe"
    subprocess.run([
        str(compiler), "/nologo", "/std:c++17", "/O2", "/MT", "/EHsc", "/utf-8", "/LD",
        "/DNDEBUG", "/Fokeyboard_audio.obj", "/FeChordiorAudio.dll", str(source),
        "/link", "/MACHINE:X64", "/INCREMENTAL:NO", "/IMPLIB:ChordiorAudio.lib",
    ], cwd=str(work), env=env, check=True)
    # Leave the last working DLL intact if compilation or linking fails.
    (work / output.name).replace(output)
    print("Built", output)


if __name__ == "__main__":
    build()
