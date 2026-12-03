"""Read and verify the owner Data UUID carried by a payload."""

from __future__ import annotations

import plistlib
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def _decode_if_packed(source: Path, destination: Path) -> dict:
    blob = source.read_bytes()
    if blob[:8] != b"DBRDISK1":
        return {"packed": False, "logical_bytes": source.stat().st_size,
                "logical_sha256": None, "encoded_bytes": source.stat().st_size}
    sys.path.insert(0, str(ROOT / "drivers/DarwinBoot/Test"))
    try:
        from packed_ramdisk import logical_hash, regions
    finally:
        sys.path.pop(0)
    logical, extents = regions(blob)
    with destination.open("wb") as output:
        output.truncate(logical)
        for offset, data in extents:
            output.seek(offset)
            output.write(data)
    return {
        "packed": True,
        "logical_bytes": logical,
        "logical_sha256": logical_hash(logical, extents),
        "encoded_bytes": len(blob),
    }


def _run(command: list[str]) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(command, check=True, capture_output=True)
    except subprocess.CalledProcessError as error:
        message = error.stderr.decode(errors="replace").strip()
        raise RuntimeError(f"{command[0]} failed: {message or error.returncode}") from error


def volume_uuid(source: Path) -> dict:
    """Return the APFS volume UUID after a read-only mount of the actual image."""
    if sys.platform != "darwin":
        raise RuntimeError("actual Data UUID verification requires macOS hdiutil")
    source = source.resolve()
    if not source.is_file():
        raise RuntimeError(f"Data ramdisk not found: {source}")
    with tempfile.TemporaryDirectory(prefix="unixnu-owner-data-uuid-") as temporary:
        root = Path(temporary)
        image = source
        metadata = _decode_if_packed(source, root / "owner-data.raw.img")
        if metadata["packed"]:
            image = root / "owner-data.raw.img"
        mount = root / "mount"
        mount.mkdir()
        attached = []
        try:
            result = plistlib.loads(_run([
                "hdiutil", "attach", "-readonly", "-nobrowse", "-owners", "off",
                "-mountpoint", str(mount), "-plist", str(image),
            ]).stdout)
            entities = result.get("system-entities", [])
            attached = [entry["dev-entry"] for entry in entities if entry.get("dev-entry")]
            mounted = [
                entry for entry in entities
                if entry.get("mount-point") and Path(entry["mount-point"]).resolve() == mount.resolve()
            ]
            if len(mounted) != 1:
                raise RuntimeError(f"expected one mounted APFS Data volume, found {len(mounted)}")
            info = plistlib.loads(_run(["diskutil", "info", "-plist", mounted[0]["dev-entry"]]).stdout)
            value = info.get("VolumeUUID")
            if not value:
                raise RuntimeError("mounted Data volume has no VolumeUUID")
            if info.get("FilesystemName") != "APFS":
                raise RuntimeError(f"owner Data volume is not APFS: {info.get('FilesystemName')!r}")
            value = str(uuid.UUID(value)).upper()
        finally:
            for device in reversed(attached):
                subprocess.run(["hdiutil", "detach", device], capture_output=True)
        metadata.update({"path": str(source), "volume_uuid": value})
        return metadata


def kernel_contains_uuid(kernel: Path, expected: str) -> dict:
    """Require the compiled kernel to contain exactly one NUL-terminated UUID literal."""
    try:
        expected = str(uuid.UUID(expected)).upper()
    except ValueError as error:
        raise RuntimeError(f"invalid expected Data UUID: {expected}") from error
    data = kernel.read_bytes()
    count = data.count(expected.encode("ascii") + b"\0")
    if count != 1:
        raise RuntimeError(
            f"kernel {kernel} contains {count} NUL-terminated {expected} literals; expected exactly one"
        )
    return {"kernel": str(kernel), "expected_uuid": expected, "literal_count": count}


def verify_payload_inputs(data_ramdisk: Path, kernel: Path) -> dict:
    metadata = volume_uuid(data_ramdisk)
    evidence = kernel_contains_uuid(kernel, metadata["volume_uuid"])
    metadata.update(evidence)
    return metadata
