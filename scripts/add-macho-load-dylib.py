#!/usr/bin/env python3
"""Add one LC_LOAD_DYLIB to a 64-bit little-endian Mach-O image.

This is used for an iOS system framework that is present in the dyld shared
cache but has no standalone linkable dylib in the offline SDK. The install
name must be the exact path used in the target OS.
"""

import argparse
import struct
from pathlib import Path


LC_LOAD_DYLIB = 0xC
MACH_HEADER_64 = struct.Struct('<IIIIIIII')
LOAD_DYLIB = struct.Struct('<IIIIII')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('install_name')
    args = parser.parse_args()

    if args.output.exists():
        raise SystemExit(f'refusing to overwrite {args.output}')
    data = bytearray(args.input.read_bytes())
    if len(data) < MACH_HEADER_64.size:
        raise SystemExit('truncated Mach-O header')
    magic, _, _, _, ncmds, sizeofcmds, _, _ = MACH_HEADER_64.unpack_from(data)
    if magic != 0xFEEDFACF:
        raise SystemExit('expected a little-endian 64-bit Mach-O')
    command_start = MACH_HEADER_64.size
    insert_at = command_start + sizeofcmds
    if insert_at > len(data):
        raise SystemExit('load-command table extends past the file')

    encoded = args.install_name.encode('utf-8') + b'\0'
    command_size = (LOAD_DYLIB.size + len(encoded) + 7) & ~7
    if command_size < LOAD_DYLIB.size + len(encoded):
        raise SystemExit('integer overflow')
    if insert_at + command_size > len(data):
        raise SystemExit('not enough Mach-O header padding')
    if any(data[insert_at:insert_at + command_size]):
        raise SystemExit('Mach-O header padding is not empty')

    command = LOAD_DYLIB.pack(
        LC_LOAD_DYLIB, command_size, LOAD_DYLIB.size, 2, 0x10000, 0x10000
    ) + encoded
    data[insert_at:insert_at + command_size] = command.ljust(command_size, b'\0')
    struct.pack_into('<II', data, 16, ncmds + 1, sizeofcmds + command_size)
    args.output.write_bytes(data)
    print(f'added LC_LOAD_DYLIB {args.install_name!r} '
          f'({command_size} bytes) to {args.output}')


if __name__ == '__main__':
    main()
