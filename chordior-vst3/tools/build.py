"""Build, verify and package the x64 Chordior Monitor VST3 instrument."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED

from build_editor import check_bundle
from build_manager import BUNDLE as NAME, SNAPSHOT, release_version

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / ".tools/vst3sdk"
BUILD = ROOT / "build"
NATIVE = BUILD / "native"
BIN = NATIVE / "bin/Release"
MODULE = Path("Contents/x86_64-win") / NAME
DIST = ROOT / "dist"
TAG = "v3.8.1_build_84"
COMMIT = "3cdf9ca5d1f5b1b21e0a86832aa4abe55607bd96"
VERSION = "1.5.0"


def run(*args, **options):
    cmd = [str(arg) for arg in args]
    print("+", subprocess.list2cmdline(cmd), flush=True)
    subprocess.run(cmd, check=True, cwd=str(ROOT), **options)


def checkout():
    if not (SDK / ".git").is_dir():
        SDK.parent.mkdir(parents=True, exist_ok=True)
        run("git", "clone", "--depth", 1, "--branch", TAG,
            "https://github.com/steinbergmedia/vst3sdk.git", SDK)
    head = subprocess.check_output(["git", "-C", str(SDK), "rev-parse", "HEAD"])
    if head.decode("ascii").strip() != COMMIT:
        raise RuntimeError("Unexpected VST SDK revision. Expected " + COMMIT)
    run("git", "-C", SDK, "submodule", "update", "--init", "--jobs", 4,
        "--depth", 1, "base", "cmake", "pluginterfaces", "public.sdk")


def cmake():
    installed = shutil.which("cmake")
    if installed:
        return installed
    locator = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft Visual Studio/Installer/vswhere.exe"
    path = subprocess.check_output([str(locator), "-latest", "-products", "*", "-version",
        "[17.0,18.0)", "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
        "-property", "installationPath", "-utf8"]).decode("utf-8-sig").strip()
    binary = Path(path) / "Common7/IDE/CommonExtensions/Microsoft/CMake/CMake/bin/cmake.exe"
    if not binary.is_file():
        raise RuntimeError("CMake 3.25+ and VS 2022 x64 C++ tools are required")
    return binary


def compile_sources():
    checkout()
    generator = cmake()
    run(generator, "-S", ROOT, "-B", NATIVE, "-G", "Visual Studio 17 2022", "-A", "x64")
    run(generator, "--build", NATIVE, "--config", "Release", "--target",
        "monitor_tools", "ChordiorMonitor", "note_state_test", "host_test", "--parallel", 6)
    run(sys.executable, "-B", ROOT / "tools/build_editor.py")


def digest(path):
    with path.open("rb") as source:
        sha = hashlib.sha256()
        for chunk in iter(lambda: source.read(1048576), b""):
            sha.update(chunk)
        return sha.hexdigest()


def stage(bundle):
    native = NATIVE / "VST3/Release" / NAME
    resources = bundle / "Contents/Resources"
    (bundle / MODULE).parent.mkdir(parents=True)
    shutil.copy2(native / MODULE, bundle / MODULE)
    resources.mkdir(parents=True)
    shutil.copy2(SDK / "LICENSE.txt", resources / "Steinberg-SDK-LICENSE.txt")
    view = resources / "ChordiorView"
    shutil.copytree(BUILD / "editor/ChordiorView", view)
    check_bundle(view)
    (bundle / SNAPSHOT).parent.mkdir()
    shutil.copy2(ROOT / "docs/monitor.png", bundle / SNAPSHOT)
    # The SDK compares forward-slash snapshot paths to the input verbatim.
    # A native backslash path would embed the build machine's absolute path.
    metadata = resources / "moduleinfo.json"
    run(BIN / "moduleinfotool.exe", "-create", "-version", VERSION,
        "-path", bundle.as_posix(), "-output", metadata)
    if release_version(metadata.read_text(encoding="utf-8")) != VERSION:
        raise RuntimeError("The compiled VST3 does not match the release version")
    run(BIN / "moduleinfotool.exe", "-validate", "-path", bundle.as_posix())


def test(bundle):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    for scale in ("1", "1.25", "1.5", "2"):
        run(sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-q",
            env=dict(env, QT_SCALE_FACTOR=scale))
    run(bundle / "Contents/Resources/ChordiorView/ChordiorView.exe", "--self-test", env=env, timeout=45)
    run(BIN / "note_state_test.exe")
    with (BUILD / "validator.log").open("wb") as report:
        run(BIN / "validator.exe", bundle, stdout=report, stderr=subprocess.STDOUT)
    log = (BUILD / "validator.log").read_text(encoding="utf-8", errors="replace")
    print(log.splitlines()[-2:])
    suites = [s.strip() for s in log.splitlines() if s.startswith("TestSuite : Chordior")]
    if " 0 tests failed" not in log or suites != ["TestSuite : Chordior Monitor"]:
        raise RuntimeError("See build/validator.log")
    run(BIN / "host_test.exe", bundle / MODULE, env=dict(os.environ, QT_QPA_PLATFORM="windows"))


def publish(bundle):
    DIST.mkdir(exist_ok=True)
    target = DIST / NAME
    # Publish only to project dist/. Deployment is a separate, interactive step.
    if target.exists():
        backup = BUILD / "previous"
        backup.mkdir(exist_ok=True)
        old = Path(tempfile.mkdtemp(dir=str(backup))) / NAME
        target.rename(old)
        try:
            bundle.rename(target)
        except OSError:
            old.rename(target)
            raise
    else:
        bundle.rename(target)
    filename = DIST / ("Chordior-Monitor-" + VERSION + "-VST3-only-Windows-x64.zip")
    tmp = filename.with_suffix(".zip.tmp")
    with ZipFile(tmp, "w", ZIP_DEFLATED, compresslevel=6) as archive:
        for path in sorted(target.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(DIST).as_posix())
    with ZipFile(tmp, "r") as archive:
        if archive.testzip() is not None:
            raise RuntimeError("ZIP verification failed")
        for name in [MODULE, Path("Contents/Resources/ChordiorView/ChordiorView.exe")]:
            actual = hashlib.sha256(archive.read((Path(NAME) / name).as_posix())).hexdigest()
            if actual != digest(target / name):
                raise RuntimeError("Hash mismatch: " + str(name))
    tmp.replace(filename)
    checksum = digest(filename)
    filename.with_suffix(".zip.sha256").write_text(checksum + "  " + filename.name + "\n",
                                                   encoding="ascii")
    print("Verified", filename, checksum)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package-only", action="store_true",
                        help="re-use existing compiled binaries, run all tests, create the release")
    args = parser.parse_args()
    tmp = BUILD / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    os.environ.update(TEMP=str(tmp), TMP=str(tmp), PYTHONDONTWRITEBYTECODE="1",
                      MSBUILDDISABLENODEREUSE="1", DOTNET_CLI_TELEMETRY_OPTOUT="1")
    if not args.package_only:
        compile_sources()
    with tempfile.TemporaryDirectory(dir=str(BUILD)) as folder:
        bundle = Path(folder) / NAME
        stage(bundle)
        test(bundle)
        publish(bundle)
    run(sys.executable, "-B", ROOT / "tools/build_manager.py", "--setup", "--test")
    run(sys.executable, "-B", ROOT / "tools/build_manager.py", "--setup")


if __name__ == "__main__":
    main()
