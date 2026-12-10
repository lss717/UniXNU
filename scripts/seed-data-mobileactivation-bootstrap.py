#!/usr/bin/env python3
"""Prepare the owner Data image for mobileactivationd without kernel-time mkdir.

  seed-data-mobileactivation-bootstrap.py BASE.dbr OUTPUT.dbr

The H918-era Data seed marks Setup complete but lacks the root migration
preference and the mobileactivation system-group directories.  The daemon then
sees an empty migration version and fails while loading the UCRT certificate.
This tool edits a disposable copy of the packed Data image, writes the same
21H461 migration record under the root account, creates the directory parents
the daemon expects, verifies the postconditions, and packs the result while
preserving the APFS volume UUID.
"""

import argparse
import hashlib
import json
import os
import plistlib
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "drivers/DarwinBoot/Test"))
import packed_ramdisk  # noqa: E402


BUILD = "21H461"
DIRECTORIES = (
    "containers/Shared/SystemGroup/systemgroup.com.apple.mobileactivationd/Library/ucrt",
    "containers/Shared/SystemGroup/systemgroup.com.apple.mobileactivationd/Library/dcrt",
    "containers/Shared/SystemGroup/systemgroup.com.apple.mobileactivationd/Library/internal",
    "mobile/Library/mad",
    "hardware/MobileActivation",
    "hardware/dcrt",
    "hardware/sdcrt",
    "hardware/factory",
    "root/Library/Preferences",
)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--mobileactivationd", type=Path,
                        help="optional patched binary to place under the H860 /usr/libexec overlay")
    args = parser.parse_args()

    base = args.base.resolve()
    output = args.output.resolve()
    if output.exists():
        raise SystemExit("Refuse to overwrite " + str(output))
    if not base.is_file():
        raise SystemExit("Missing packed Data seed: " + str(base))

    logical, extents = packed_ramdisk.regions(base.read_bytes())
    (ROOT / "build").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="data-mobileactivation-", dir=ROOT / "build") as temporary:
        raw = Path(temporary) / "seed.raw"
        with raw.open("wb") as handle:
            handle.truncate(logical)
            for offset, data in extents:
                handle.seek(offset)
                handle.write(data)

        mount = Path(temporary) / "mount"
        mount.mkdir()
        attached = plistlib.loads(subprocess.check_output([
            "hdiutil", "attach", "-imagekey", "diskimage-class=CRawDiskImage",
            "-nobrowse", "-owners", "off", "-mountpoint", str(mount),
            "-plist", str(raw),
        ]))
        device = attached["system-entities"][0]["dev-entry"]
        migration_sha256 = None
        try:
            if not (mount / "mobile").is_dir() or not (mount / "containers").is_dir():
                raise SystemExit("The Data seed has no mobile/containers tree; wrong base image?")
            created = []
            for relative in DIRECTORIES:
                path = mount / relative
                if not path.is_dir():
                    path.mkdir(parents=True)
                    os.chmod(path, 0o755)
                    created.append(relative)

            migration = mount / "root/Library/Preferences/com.apple.migration.plist"
            values = plistlib.loads(migration.read_bytes()) if migration.exists() else {}
            values.update({
                "LastSystemVersion": BUILD,
                "DMUserDataDisposition": {
                    "SyntheticDidUpgrade": False,
                    "buildVersion": BUILD,
                },
                "DMLastMigrationResults": {
                    "success": True,
                    "buildVersion": BUILD,
                },
            })
            migration.write_bytes(plistlib.dumps(values, fmt=plistlib.FMT_BINARY))
            os.chmod(migration, 0o600)

            missing = [relative for relative in DIRECTORIES if not (mount / relative).is_dir()]
            if missing:
                raise SystemExit("Missing postcondition directories: " + ", ".join(missing))
            if not migration.is_file():
                raise SystemExit("Root migration preference was not created")
            packed_values = plistlib.loads(migration.read_bytes())
            if packed_values.get("LastSystemVersion") != BUILD:
                raise SystemExit("Root migration preference did not retain LastSystemVersion")
            migration_sha256 = sha256(migration)
            mobileactivationd = None
            if args.mobileactivationd:
                source = args.mobileactivationd.resolve()
                if not source.is_file():
                    raise SystemExit("Missing patched mobileactivationd: " + str(source))
                destination = mount / "private/var/ngpu/backboardd-h860/mobileactivationd"
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(source.read_bytes())
                os.chmod(destination, 0o755)
                mobileactivationd = {
                    "source": str(source),
                    "source_sha256": sha256(source),
                    "destination": "/private/var/ngpu/backboardd-h860/mobileactivationd",
                }
        finally:
            subprocess.run(["hdiutil", "detach", device], check=True)

        if raw.read_bytes()[32:36] != b"NXSB":
            raise SystemExit("Edited image is not an APFS container")
        metadata = packed_ramdisk.pack(raw, output)

    report = {
        "base": str(base),
        "base_identity": packed_ramdisk.inspect(base)[0],
        "directories": list(DIRECTORIES),
        "created": created,
        "root_migration": {
            "path": "/root/Library/Preferences/com.apple.migration.plist",
            "sha256": migration_sha256,
            "build": BUILD,
        },
        "mobileactivationd_overlay": mobileactivationd,
        "output": metadata,
        "preserved_volume_uuid": True,
    }
    output.with_suffix(".json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
