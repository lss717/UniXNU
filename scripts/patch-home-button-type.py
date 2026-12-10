#!/usr/bin/env python3
"""Change one Apple FDT /buttons/home-button-type value without rebuilding the tree.

  patch-home-button-type.py INPUT OUTPUT --from 2 --to 1
"""

import argparse
import hashlib
import struct
from pathlib import Path


FDT_BEGIN_NODE = 1
FDT_END_NODE = 2
FDT_PROP = 3
FDT_NOP = 4
FDT_END = 9


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def find_value(data: bytes) -> tuple[int, bytes]:
    if len(data) < 40:
        raise SystemExit("FDT is shorter than its header")
    (magic, total, off_struct, off_strings, off_rsv, version,
     _last_comp, _boot_cpuid, size_strings, size_struct) = struct.unpack_from(">10I", data)
    if magic != 0xD00DFEED or version < 16 or total != len(data):
        raise SystemExit("not a complete FDT blob")
    if off_struct + size_struct > total or off_strings + size_strings > total or off_rsv >= total:
        raise SystemExit("FDT offsets exceed the blob")

    cursor = off_struct
    end = off_struct + size_struct
    stack: list[str] = []
    matches: list[tuple[int, bytes]] = []
    while cursor < end:
        token = struct.unpack_from(">I", data, cursor)[0]
        cursor += 4
        if token == FDT_BEGIN_NODE:
            nul = data.find(b"\0", cursor, end)
            if nul < 0:
                raise SystemExit("unterminated FDT node name")
            name = data[cursor:nul].decode("ascii")
            stack.append(name)
            cursor = nul + 1
            cursor += (-cursor) & 3
        elif token == FDT_END_NODE:
            if not stack:
                raise SystemExit("unbalanced FDT end-node")
            stack.pop()
        elif token == FDT_PROP:
            length, nameoff = struct.unpack_from(">II", data, cursor)
            cursor += 8
            value_offset = cursor
            cursor += length
            cursor += (-cursor) & 3
            if cursor > end or off_strings + nameoff >= off_strings + size_strings:
                raise SystemExit("malformed FDT property")
            name_end = data.find(b"\0", off_strings + nameoff, off_strings + size_strings)
            if name_end < 0:
                raise SystemExit("unterminated FDT property name")
            name = data[off_strings + nameoff:name_end].decode("ascii")
            if stack == ["buttons"] and name == "home-button-type":
                if length != 4:
                    raise SystemExit(f"home-button-type length is {length}, expected 4")
                matches.append((value_offset, data[value_offset:value_offset + 4]))
        elif token == FDT_NOP:
            pass
        elif token == FDT_END:
            break
        else:
            raise SystemExit(f"unknown FDT token {token:#x} at {cursor - 4:#x}")
    if not stack:
        pass
    else:
        raise SystemExit("unterminated FDT node stack")
    if len(matches) != 1:
        raise SystemExit(f"found {len(matches)} /buttons/home-button-type properties, expected 1")
    return matches[0]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--from", dest="before", type=int, default=2)
    parser.add_argument("--to", dest="after", type=int, default=1)
    args = parser.parse_args()
    if args.output.exists():
        raise SystemExit("Refuse to overwrite " + str(args.output))

    original = args.input.read_bytes()
    offset, raw = find_value(original)
    expected = struct.pack("<I", args.before)
    if raw != expected:
        raise SystemExit(f"existing home-button-type is {raw.hex()}, expected {expected.hex()}")
    changed = bytearray(original)
    struct.pack_into("<I", changed, offset, args.after)
    result = bytes(changed)
    if len(result) != len(original):
        raise SystemExit("property patch changed the FDT size")
    differences = [index for index, (a, b) in enumerate(zip(original, result)) if a != b]
    if differences != [offset]:
        raise SystemExit(f"property patch changed unexpected bytes: {differences}")
    args.output.write_bytes(result)
    print(f"{args.input}: /buttons/home-button-type {args.before} -> {args.after} at file offset {offset:#x}")
    print(f"{args.input}: sha256 {sha256(original)}")
    print(f"{args.output}: sha256 {sha256(result)}")


if __name__ == "__main__":
    main()
