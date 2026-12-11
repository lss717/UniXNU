#!/usr/bin/env python3
"""Read-only check of PurpleBuddy skip-setup preferences in a packed Data seed."""

import json
import plistlib
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "drivers/DarwinBoot/Test"))
import packed_ramdisk


def pref(mount: Path, name: str) -> dict:
    path = mount / "mobile/Library/Preferences" / f"{name}.plist"
    if not path.is_file():
        raise SystemExit(f"missing preference {name}")
    return plistlib.loads(path.read_bytes())


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: verify-packed-skip-setup.py FILE.dbr")
    source = Path(sys.argv[1]).resolve()
    logical, extents = packed_ramdisk.regions(source.read_bytes())
    with tempfile.TemporaryDirectory(prefix="verify-skip-") as td:
        raw = Path(td) / "seed.raw"
        mount = Path(td) / "mount"
        mount.mkdir()
        with raw.open("wb") as stream:
            stream.truncate(logical)
            for offset, data in extents:
                stream.seek(offset)
                stream.write(data)
        attached = plistlib.loads(subprocess.check_output([
            "hdiutil", "attach", "-imagekey", "diskimage-class=CRawDiskImage",
            "-readonly", "-nobrowse", "-owners", "off", "-mountpoint", str(mount),
            "-plist", str(raw),
        ]))
        device = attached["system-entities"][0]["dev-entry"]
        try:
            buddy = pref(mount, "com.apple.purplebuddy")
            migration = pref(mount, "com.apple.migration")
            springboard = pref(mount, "com.apple.springboard")
        finally:
            subprocess.run(["hdiutil", "detach", device], check=True)
    checks = {
        "ForceNoBuddy": buddy.get("ForceNoBuddy") is True,
        "SetupDone": buddy.get("SetupDone") is True,
        "SetupFinishedAllSteps": buddy.get("SetupFinishedAllSteps") is True,
        "daemonizeNeedsToRun": buddy.get("daemonizeNeedsToRun") is False,
        "LastSystemVersion": migration.get("LastSystemVersion") == "21H461",
        "SBDisableIdleSleep": springboard.get("SBDisableIdleSleep") is True,
    }
    print(json.dumps({"file": str(source), "checks": checks}, indent=2))
    if not all(checks.values()):
        raise SystemExit(2)


if __name__ == "__main__":
    main()
