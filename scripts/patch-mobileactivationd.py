#!/usr/bin/env python3
"""Patch the 21H461 mobileactivationd migration-failure branch.

  patch-mobileactivationd.py INPUT OUTPUT

The daemon's main path calls _performMigration and branches to
_main.cold.5 when it returns false.  On this Data configuration that path
fails before the activation service can stay alive.  Replace only the
conditional branch at file offset 0x56168 with a NOP so execution continues
with the normal service setup.  The patch requires the exact 21H461 bytes
and never changes the Mach-O layout.
"""

import argparse
import hashlib
import json
import os
import struct
from pathlib import Path


TARGET_VMADDR = 0x100056168
ORIGINAL = bytes.fromhex("75120036")  # tbz w21, #0, _main.cold.5
PATCHED = bytes.fromhex("1f2003d5")   # nop


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def segment_file_offset(data: bytes, vmaddr: int) -> int:
    if len(data) < 32 or struct.unpack_from("<I", data, 0)[0] != 0xFEEDFACF:
        raise ValueError("input is not a little-endian 64-bit Mach-O")
    ncmds = struct.unpack_from("<I", data, 16)[0]
    cursor = 32
    for _ in range(ncmds):
        command, size = struct.unpack_from("<II", data, cursor)
        if command == 0x19 and size >= 72:
            address, vmsize, offset, filesize = struct.unpack_from("<QQQQ", data, cursor + 24)
            if address <= vmaddr < address + vmsize:
                relative = vmaddr - address
                if relative >= filesize:
                    raise ValueError("target address is not backed by a file range")
                return offset + relative
        cursor += size
    raise ValueError("target virtual address is not in a segment")


def main_entry_offset(data: bytes) -> int:
    """Return LC_MAIN.entryoff for a PIE Mach-O executable."""
    ncmds = struct.unpack_from("<I", data, 16)[0]
    cursor = 32
    for _ in range(ncmds):
        command, size = struct.unpack_from("<II", data, cursor)
        if command == 0x80000028:  # LC_MAIN
            return struct.unpack_from("<Q", data, cursor + 8)[0]
        cursor += size
    raise ValueError("input has no LC_MAIN")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--mode", choices=("migration-skip", "entry-probe"),
                        default="migration-skip")
    args = parser.parse_args()
    if args.output.exists():
        raise SystemExit("Refuse to overwrite " + str(args.output))

    source = args.input.read_bytes()
    patched = bytearray(source)
    if args.mode == "migration-skip":
        offset = segment_file_offset(source, TARGET_VMADDR)
        if source[offset:offset + len(ORIGINAL)] != ORIGINAL:
            raise SystemExit(f"unexpected mobileactivationd bytes at {offset:#x}")
        before, after = ORIGINAL, PATCHED
    else:
        offset = main_entry_offset(source)
        before = source[offset:offset + 4]
        after = bytes.fromhex("400000d4")  # brk #2, unique entry marker
    patched[offset:offset + len(after)] = after
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(patched)
    os.chmod(args.output, 0o755)
    report = {
        "input": str(args.input),
        "input_sha256": sha256(source),
        "output": str(args.output),
        "output_sha256": sha256(patched),
        "target_vmaddr": hex(TARGET_VMADDR),
        "file_offset": hex(offset),
        "mode": args.mode,
        "original": before.hex(),
        "patched": after.hex(),
        "purpose": ("continue mobileactivationd after migration failure" if args.mode == "migration-skip"
                    else "prove addon executable overlay reaches the replacement entry point"),
        "code_signature_invalidated": True,
    }
    args.output.with_suffix(".json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
