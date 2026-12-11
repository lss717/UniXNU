#!/usr/bin/env python3
"""Add only the Dizi-style CPU-renderer display preferences to a packed Data seed."""

import hashlib
import json
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "drivers/DarwinBoot/Test"))
import packed_ramdisk

CA_FRAMEBUFFER = {
    "CAEnableDeepFramebuffer": False,
    "CAEnableFramebufferCompression": False,
    "CAEnableIOSurfaceCompression": False,
}
ACCESSIBILITY = {
    "ReduceMotionEnabled": True,
    "ReduceMotionReduceSlideTransitionsPreference": True,
    "ReduceTransparencyEnabled": True,
    "EnhancedBackgroundContrastEnabled": True,
}


def merge_pref(root: Path, name: str, values: dict) -> dict:
    path = root / "mobile/Library/Preferences" / f"{name}.plist"
    path.parent.mkdir(parents=True, exist_ok=True)
    old = plistlib.loads(path.read_bytes()) if path.is_file() else {}
    mode = (path.stat().st_mode & 0o777) if path.is_file() else 0o600
    merged = dict(old)
    merged.update(values)
    path.write_bytes(plistlib.dumps(merged, fmt=plistlib.FMT_BINARY, sort_keys=True))
    os.chmod(path, mode)
    return {
        "path": str(path.relative_to(root)),
        "old_sha256": hashlib.sha256(plistlib.dumps(old, fmt=plistlib.FMT_BINARY, sort_keys=True)).hexdigest() if old else None,
        "new_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "values": values,
    }


def main() -> int:
    if len(sys.argv) != 3:
        raise SystemExit(__doc__ + "\nusage: seed-data-ui-compat.py BASE.dbr OUTPUT.dbr")
    source, output = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    if output.exists():
        raise SystemExit(f"Refuse to overwrite {output}")

    logical, extents = packed_ramdisk.regions(source.read_bytes())
    with tempfile.TemporaryDirectory(prefix="data-ui-compat-", dir=str(ROOT / "build")) as td:
        td = Path(td)
        raw, mount, fsevents_backup = td / "seed.raw", td / "mount", td / "fseventsd"
        mount.mkdir()
        with raw.open("wb") as handle:
            handle.truncate(logical)
            for offset, data in extents:
                handle.seek(offset)
                handle.write(data)
        attached = plistlib.loads(subprocess.check_output([
            "hdiutil", "attach", "-imagekey", "diskimage-class=CRawDiskImage",
            "-nobrowse", "-owners", "off", "-mountpoint", str(mount), "-plist", str(raw),
        ]))
        device = attached["system-entities"][0]["dev-entry"]
        try:
            fsevents = mount / ".fseventsd"
            if fsevents.exists():
                shutil.copytree(fsevents, fsevents_backup)
            reports = [
                merge_pref(mount, "backboardd", CA_FRAMEBUFFER),
                merge_pref(mount, ".GlobalPreferences", CA_FRAMEBUFFER),
                merge_pref(mount, "com.apple.Accessibility", ACCESSIBILITY),
            ]
            if fsevents_backup.exists():
                shutil.rmtree(fsevents, ignore_errors=True)
                shutil.copytree(fsevents_backup, fsevents)
        finally:
            subprocess.run(["hdiutil", "detach", device], check=True, stdout=subprocess.DEVNULL)
        metadata = packed_ramdisk.pack(raw, output)

    report = {
        "base_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "output": metadata,
        "changes": reports,
        "scope": "software-renderer display preferences only",
        "reference": "UniXNU-Dizi-Ruan a7a5c282b6bd721411626bb0bf02b52f2162d7b7",
    }
    output.with_suffix(".json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
