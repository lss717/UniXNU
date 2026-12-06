#!/usr/bin/env python3
"""Pull and reconstruct the H871 bounded client-frame snapshot from TWRP.

The image lives in 65 reserved 4 KiB blocks before the existing 32 MiB
userdata_ios log window, separated from that window by a 16-block guard. Only
raw diagnostic blocks are read; no partition is modified.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import shutil
import struct
import subprocess
import zlib

BLOCK = 4096
LOG_BLOCKS = 8192
FRAME_BLOCKS = 65
GUARD_BLOCKS = 16
PULL_BLOCKS = FRAME_BLOCKS + GUARD_BLOCKS
MAGIC = b"H871FRM1"
HEADER_BYTES = 128
EXPECTED_VERSION = 1
PARTITIONS = (
    "/dev/block/by-name/userdata_ios",
    "/dev/block/bootdevice/by-name/userdata_ios",
)


def adb(adb_path: str, serial: str | None, *args: str, timeout: int = 300) -> str:
    command = [adb_path]
    if serial:
        command.extend(["-s", serial])
    command.extend(args)
    result = subprocess.run(command, text=True, capture_output=True, timeout=timeout)
    if result.returncode:
        raise RuntimeError(f"{' '.join(command)} failed: {result.stderr or result.stdout}")
    return result.stdout


def resolve_adb(path: str | None) -> str:
    candidate = path or shutil.which("adb")
    if not candidate:
        raise SystemExit("adb is not available")
    return candidate


def pick_partition(adb_path: str, serial: str | None) -> str:
    for part in PARTITIONS:
        try:
            adb(adb_path, serial, "shell", f"test -b {part}", timeout=20)
            return part
        except (RuntimeError, subprocess.TimeoutExpired):
            pass
    raise SystemExit("userdata_ios block device not found; enter TWRP")


def pull_region(adb_path: str, serial: str | None, part: str, output: pathlib.Path) -> int:
    size = int(adb(adb_path, serial, "shell", f"blockdev --getsize64 {part}", timeout=30).strip())
    total_blocks = size // BLOCK
    required = LOG_BLOCKS + PULL_BLOCKS
    if total_blocks < required:
        raise SystemExit(f"partition is too small: {total_blocks} blocks")
    skip = total_blocks - required
    remote = "/tmp/h871-frame-tail.bin"
    try:
        adb(adb_path, serial, "shell", f"blockdev --flushbufs {part}", timeout=30)
    except (RuntimeError, subprocess.TimeoutExpired):
        pass
    command = f"dd if={part} of={remote} bs={BLOCK} skip={skip} count={PULL_BLOCKS}"
    try:
        adb(adb_path, serial, "shell", command + " iflag=direct", timeout=300)
    except RuntimeError:
        adb(adb_path, serial, "shell", command, timeout=300)
    adb(adb_path, serial, "pull", remote, str(output), timeout=300)
    adb(adb_path, serial, "shell", f"rm -f {remote}", timeout=30)
    return size


def png_chunk(kind: bytes, payload: bytes) -> bytes:
    return (struct.pack(">I", len(payload)) + kind + payload +
            struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF))


def write_png(path: pathlib.Path, width: int, height: int, rows: bytearray) -> None:
    signature = b"\x89PNG\r\n\x1a\n"
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    compressed = zlib.compress(bytes(rows), 9)
    path.write_bytes(signature + png_chunk(b"IHDR", ihdr) +
                     png_chunk(b"IDAT", compressed) + png_chunk(b"IEND", b""))


def decode(blob: bytes, output_dir: pathlib.Path) -> dict:
    if len(blob) < HEADER_BYTES:
        raise SystemExit("snapshot region is shorter than the header")
    offset = blob.find(MAGIC)
    if offset < 0:
        raise SystemExit("H871FRM1 snapshot not found in reserved diagnostic region")
    header = blob[offset:offset + HEADER_BYTES]
    version, header_bytes = struct.unpack_from("<II", header, 8)
    if version != EXPECTED_VERSION or header_bytes != HEADER_BYTES:
        raise SystemExit(f"unexpected H871 header version={version} bytes={header_bytes}")
    boot_token, time_us, swap_seq, request, surface = struct.unpack_from("<QQQQQ", header, 16)
    (surface_id, width, height, source_format, source_stride, nonblack,
     stored, record_bytes, flags, payload_crc, payload_bytes) = struct.unpack_from("<11I", header, 56)
    if flags & 1 or stored != nonblack or record_bytes != 8 or payload_bytes != stored * 8:
        raise SystemExit(f"incomplete snapshot flags={flags} nonblack={nonblack} stored={stored}")
    payload = blob[offset + HEADER_BYTES:offset + HEADER_BYTES + payload_bytes]
    if len(payload) != payload_bytes:
        raise SystemExit("snapshot payload is truncated")
    actual_crc = zlib.crc32(payload) & 0xFFFFFFFF
    if actual_crc != payload_crc:
        raise SystemExit(f"snapshot CRC mismatch: {actual_crc:08x} != {payload_crc:08x}")

    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "frame.records.bin").write_bytes(blob[offset:offset + HEADER_BYTES + payload_bytes])
    stride = width * 3
    pixels = bytearray(b"\x00\x00\x00") * (width * height)
    min_x = width; min_y = height; max_x = -1; max_y = -1; nonblack_rgb = 0
    for index in range(stored):
        x, y, value = struct.unpack_from("<HHI", payload, index * 8)
        if x >= width or y >= height:
            raise SystemExit(f"record {index} is outside {width}x{height}")
        b, g, r, _a = value.to_bytes(4, "little")
        if not (r | g | b):
            continue
        pos = (y * width + x) * 3
        pixels[pos:pos + 3] = bytes((r, g, b))
        nonblack_rgb += 1
        min_x = min(min_x, x); min_y = min(min_y, y)
        max_x = max(max_x, x); max_y = max(max_y, y)
    rows = bytearray()
    for y in range(height):
        rows.append(0)
        rows.extend(pixels[y * stride:(y + 1) * stride])
    png = output_dir / "frame.png"
    write_png(png, width, height, rows)
    metadata = {
        "status": "ok",
        "magic": MAGIC.decode("ascii"),
        "boot_token": boot_token,
        "time_us": time_us,
        "swap_seq": swap_seq,
        "request_token": request,
        "surface_token": surface,
        "surface_id": surface_id,
        "width": width,
        "height": height,
        "source_format": f"0x{source_format:08x}",
        "source_stride_bytes": source_stride,
        "nonblack_payload_count": stored,
        "nonblack_rgb_count": nonblack_rgb,
        "bbox": [min_x, min_y, max_x, max_y],
        "payload_bytes": payload_bytes,
        "payload_crc32": f"{payload_crc:08x}",
        "literal_region_offset": offset,
        "region_sha256": hashlib.sha256(blob).hexdigest(),
        "png_sha256": hashlib.sha256(png.read_bytes()).hexdigest(),
        "interpretation": "RGB pixels reconstructed from source pixels whose R/G/B channels were nonzero; omitted pixels were RGB black.",
    }
    (output_dir / "frame.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    return metadata


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adb")
    parser.add_argument("-s", "--serial")
    parser.add_argument("--input", type=pathlib.Path,
                        help="parse an existing pulled diagnostic-tail region")
    parser.add_argument("--output", type=pathlib.Path, required=True)
    args = parser.parse_args()
    if args.input:
        blob = args.input.read_bytes()
    else:
        adb_path = resolve_adb(args.adb)
        part = pick_partition(adb_path, args.serial)
        tail = args.output / "diagnostic-tail.bin"
        args.output.mkdir(parents=True, exist_ok=True)
        pull_region(adb_path, args.serial, part, tail)
        blob = tail.read_bytes()
    print(json.dumps(decode(blob, args.output), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
