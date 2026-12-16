"""Package the verified VST3 ZIP into the offline Windows location manager."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "dist"
DIR = ROOT / "manager"
TMP = ROOT / "build/manager"
FRAMEWORK = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319"
BUNDLE = "Chordior Monitor.vst3"
CID = "49E71FB2BB7640C6BC88A245A210BE72"
SNAPSHOT = "Contents/Resources/Snapshots/" + CID + "_snapshot_1.5x.png"
METADATA = "Contents/Resources/moduleinfo.json"
# Only the 96 paths present in the 1.0.0 ZIP and absent from 1.1.0.
# This resource is checked in so packaging never needs the old release archive.
LEGACY_FILES = DIR / "Legacy-1.0.0.files"


def release_version(raw):
    # The SDK's moduleinfotool emits trailing commas in arrays and objects.
    module = json.loads(re.sub(r",(?=\s*[\]}])", "", raw))
    version = module.get("Version", "")
    if (not re.fullmatch(r"\d+\.\d+\.\d+", version) or
            module.get("Name") != "Chordior Monitor" or
            module.get("Factory Info", {}).get("Vendor") != "Chordior"):
        raise ValueError("Unexpected VST3 module identity")
    # The class ID is also the ownership key in all earlier setup receipts.
    classes = module.get("Classes", [])
    if len(classes) != 1:
        raise ValueError("Expected the Chordior Monitor instrument only")
    entry = classes[0]
    if (entry.get("CID") != CID or entry.get("Name") != "Chordior Monitor" or
            entry.get("Category") != "Audio Module Class" or
            entry.get("Sub Categories") != ["Instrument", "Tools"] or
            entry.get("Vendor") != "Chordior" or entry.get("Version") != version or
            entry.get("Snapshots") != [{"Scale Factor": 1.5, "Path": SNAPSHOT}]):
        raise ValueError("Unexpected VST3 instrument identity or snapshot")
    return version


def compile_manager(test=False, preview=False):
    TMP.mkdir(parents=True, exist_ok=True)
    version = release_version((OUT / BUNDLE / METADATA).read_text(encoding="utf-8"))
    archive = OUT / ("Chordior-Monitor-" + version + "-VST3-only-Windows-x64.zip")
    if sha256(archive.read_bytes()).hexdigest() != archive.with_suffix(".zip.sha256").read_text().split()[0]:
        raise ValueError("VST3 archive checksum mismatch")
    records = [CID, version]
    with ZipFile(archive) as payload:
        snapshots = [key for key in payload.namelist()
                     if key.lower().startswith((BUNDLE + "/Contents/Resources/Snapshots/").lower())]
        if snapshots != [BUNDLE + "/" + SNAPSHOT]:
            raise ValueError("Release must contain only the instrument snapshot")
        # The installer embeds only the single verified VST3 bundle.
        expected = {p.relative_to(OUT).as_posix() for p in (OUT / BUNDLE).rglob("*") if p.is_file()}
        members = payload.namelist()
        if (len(members) != len(expected) or set(members) != expected or
                len({key.casefold() for key in members}) != len(members) or
                any(Path(key).name.casefold() == "chordior midi monitor.dll" for key in members)):
            raise ValueError("VST3 installer must contain exactly one complete bundle")
        if payload.namelist().count(BUNDLE + "/" + METADATA) != 1:
            raise ValueError("Release must contain exactly one moduleinfo.json")
        for key in payload.namelist():
            if not key.startswith(BUNDLE + "/"):
                continue
            relative = key[len(BUNDLE) + 1:]
            if any(x in ("", ".", "..") for x in relative.split("/")) or "\\" in relative or ":" in relative:
                raise ValueError("Invalid member: " + relative)
            h = sha256(payload.read(key)).hexdigest().upper()
            if h != sha256((OUT / key).read_bytes()).hexdigest().upper():
                raise ValueError("Release differs from ZIP: " + key)
            records.append(h + "\t" + relative)
    manifest = TMP / "Payload.files"
    manifest.write_text("\n".join(records) + "\n", encoding="utf-8")
    vi = TMP / "Version.cs"
    vi.write_text('[assembly: System.Reflection.AssemblyVersion("' + version + '.0")]\n', encoding="utf-8")
    icon = OUT / BUNDLE / "Contents/Resources/ChordiorView/assets/app_icon_hd.ico"
    exe = OUT / ("Chordior-Monitor-VST3-Setup-" + version + "-x64.exe")
    if test or preview:
        exe = TMP / ("ManagerTests.exe" if test else "Preview.exe")
    flags = ["/nologo", "/utf8output", "/codepage:65001", "/platform:x64",
             "/optimize+", "/target:" + ("exe" if test or preview else "winexe"),
             "/out:" + str(exe), "/win32icon:" + str(icon),
             "/win32manifest:" + str(DIR / "Manager.manifest"),
             "/resource:" + str(archive) + ",Payload.zip",
             "/resource:" + str(manifest) + ",Payload.files",
             "/resource:" + str(LEGACY_FILES) + ",Legacy-1.0.0.files",
             "/resource:" + str(icon) + ",Icon.ico",
             "/reference:System.IO.Compression.dll", "/reference:System.Xaml.dll"]
    flags += ["/reference:" + str(FRAMEWORK / "WPF" / lib)
              for lib in ("WindowsBase.dll", "PresentationCore.dll", "PresentationFramework.dll")]
    if preview:
        flags.append("/define:PREVIEW")
    sources = ["DeploymentEngine.cs", "ManagerWindow.cs",
               "ManagerTests.cs" if test else "Preview.cs" if preview else "Program.cs"]
    env = dict(os.environ, TMP=str(TMP), TEMP=str(TMP))
    subprocess.run([str(FRAMEWORK / "csc.exe"), *flags, str(vi)] + [str(DIR / s) for s in sources],
                   cwd=str(ROOT), env=env, check=True)
    print("Built", exe, "files", len(records) - 2, flush=True)
    if test:
        with tempfile.TemporaryDirectory(dir=str(TMP.parent)) as sandbox:
            subprocess.run([str(exe), sandbox], cwd=str(ROOT), env=env, check=True)
    elif preview:
        subprocess.run([str(exe), str(TMP)], cwd=str(ROOT), env=env, check=True)
    else:
        exe.with_suffix(".exe.sha256").write_text(
            sha256(exe.read_bytes()).hexdigest() + "  " + exe.name + "\n", encoding="ascii")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--preview", action="store_true")
    parser.add_argument("--setup", action="store_true", help="Build the VST3 installer (default)")
    args = parser.parse_args()
    compile_manager(args.test, args.preview)
