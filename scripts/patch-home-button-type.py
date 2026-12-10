#!/usr/bin/env python3
"""Change one Apple FDT /buttons/home-button-type value without rebuilding the tree.

  patch-home-button-type.py INPUT OUTPUT --from 2 --to 1
"""

import argparse
import hashlib
import struct
from pathlib import Path


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def find_value(data: bytes) -> tuple[int, bytes]:
    matches: list[tuple[int, bytes]] = []

    def parse_node(offset: int, parent: str, depth: int) -> int:
        if depth > 128 or offset + 8 > len(data):
            raise SystemExit(f"invalid Apple-ADT node boundary at {offset:#x}")
        count, children = struct.unpack_from("<II", data, offset)
        offset += 8
        if count > 4096 or children > 4096:
            raise SystemExit(f"implausible Apple-ADT node counts at {offset - 8:#x}")
        props: dict[str, tuple[int, bytes]] = {}
        for _ in range(count):
            if offset + 36 > len(data):
                raise SystemExit("truncated Apple-ADT property header")
            raw_name = data[offset:offset + 32]
            nul = raw_name.find(b"\0")
            if nul < 0:
                raise SystemExit("unterminated Apple-ADT property name")
            try:
                name = raw_name[:nul].decode("ascii")
            except UnicodeDecodeError as error:
                raise SystemExit(f"non-ASCII Apple-ADT property name: {error}") from error
            length = struct.unpack_from("<I", data, offset + 32)[0]
            value_offset = offset + 36
            offset = value_offset + length
            offset += (-offset) & 3
            if offset > len(data):
                raise SystemExit(f"truncated Apple-ADT property {name!r}")
            if name in props:
                raise SystemExit(f"duplicate Apple-ADT property {name!r}")
            props[name] = (value_offset, data[value_offset:value_offset + length])
        node_name_raw = props.get("name", (0, b""))[1]
        node_name = node_name_raw.split(b"\0", 1)[0].decode("ascii", "strict")
        path = parent + "/" + node_name if parent else "/" + node_name
        if path == "/device-tree/buttons" and "home-button-type" in props:
            value_offset, raw = props["home-button-type"]
            if len(raw) != 4:
                raise SystemExit(f"home-button-type length is {len(raw)}, expected 4")
            matches.append((value_offset, raw))
        for _ in range(children):
            offset = parse_node(offset, path, depth + 1)
        return offset

    end = parse_node(0, "", 0)
    if end != len(data):
        raise SystemExit(f"Apple-ADT parser stopped at {end:#x}, file is {len(data):#x}")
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
