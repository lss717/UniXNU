#!/usr/bin/env python3
"""Shorten the unique 21H461 IOMobileGraphicsFamily 5000 ms swap wait.

The source is not modified. Exactly one instruction sequence must match; a
changed or ambiguous kernel is rejected.
"""
import argparse
import struct
from pathlib import Path


MOV_W8_5000 = 0x52827108
FOLLOW = (
    0xB816C3A8, 0xD10283A2, 0xB201F3E8, 0xF81603A8,
    0xF81603BF, 0xB856C3A0, 0x52884801, 0x72A001E1,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--ms", type=int, default=33)
    args = parser.parse_args()
    if not 1 <= args.ms <= 5000:
        raise SystemExit("--ms must be 1..5000")

    data = bytearray(args.input.read_bytes())
    needle = struct.pack("<I", MOV_W8_5000)
    sites = []
    start = 0
    while (at := data.find(needle, start)) >= 0:
        start = at + 1
        if at % 4 == 0 and struct.unpack_from(f"<{len(FOLLOW)}I", data, at + 4) == FOLLOW:
            sites.append(at)
    if len(sites) != 1:
        raise SystemExit(
            f"{args.input}: expected one swap_wait_gated sequence, found {len(sites)}"
        )
    at = sites[0]
    data[at:at + 4] = struct.pack("<I", 0x52800008 | (args.ms << 5))
    args.output.write_bytes(data)
    print(f"{args.output}: swap wait {args.ms} ms at file offset {at:#x}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
