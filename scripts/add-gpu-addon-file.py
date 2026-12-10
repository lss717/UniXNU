#!/usr/bin/env python3
"""Add or replace one file in an NGPUADD2 addon without touching other entries.

  add-gpu-addon-file.py SOURCE ADDON_PATH LOCAL_FILE OUTPUT
"""

import argparse
import struct
import zlib
from pathlib import Path


MAGIC = b"NGPUADD2"
HEADER = struct.Struct("<8sIIQ")
ENTRY = struct.Struct("<IIQQII")


def padded(value: bytes) -> bytes:
    return value + bytes(-len(value) % 8)


def read_entries(blob: bytes):
    magic, count, repair_offset, total_size = HEADER.unpack_from(blob)
    if magic != MAGIC or total_size != len(blob):
        raise ValueError("invalid NGPUADD2 header")
    body_end = repair_offset or total_size
    offset = HEADER.size
    entries = {}
    order = []
    for _ in range(count):
        path_len, mode, size, packed_size, crc, stored = ENTRY.unpack_from(blob, offset)
        start = offset
        offset += ENTRY.size
        encoded = blob[offset:offset + path_len]
        if path_len == 0 or path_len > 160 or not encoded.endswith(b"\0"):
            raise ValueError("invalid addon path")
        offset += len(padded(encoded))
        offset += len(padded(blob[offset:offset + packed_size]))
        path = encoded[:-1].decode("utf-8")
        entries[path] = blob[start:offset]
        order.append(path)
    if offset != body_end:
        raise ValueError("addon entry boundaries do not reach the declared body")
    return entries, order, blob[body_end:]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("addon_path")
    parser.add_argument("local_file", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--mode", type=lambda value: int(value, 0), default=0o755)
    args = parser.parse_args()
    if args.output.exists():
        raise SystemExit("Refuse to overwrite " + str(args.output))
    if not args.local_file.is_file():
        raise SystemExit("Missing local file: " + str(args.local_file))

    entries, order, tail = read_entries(args.source.read_bytes())
    data = args.local_file.read_bytes()
    encoded = args.addon_path.encode() + b"\0"
    if len(encoded) > 160 or args.addon_path.startswith("/") or ".." in args.addon_path.split("/"):
        raise SystemExit("invalid addon path")
    packed = zlib.compress(data, 9)
    entry = ENTRY.pack(len(encoded), args.mode, len(data), len(packed), zlib.crc32(packed), 0) + padded(encoded) + padded(packed)
    if args.addon_path in entries:
        entries[args.addon_path] = entry
    else:
        entries[args.addon_path] = entry
        order.append(args.addon_path)
    body = b"".join(entries[path] for path in order)
    total_size = HEADER.size + len(body) + len(tail)
    blob = MAGIC + struct.pack("<IIQ", len(order), len(body) + HEADER.size if tail else 0, total_size) + body + tail
    args.output.write_bytes(blob)
    print(f"{args.output}: {len(order)} files, {len(blob)} bytes, added {args.addon_path}")


if __name__ == "__main__":
    main()
