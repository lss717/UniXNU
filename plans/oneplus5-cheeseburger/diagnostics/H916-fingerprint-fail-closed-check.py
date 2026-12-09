#!/usr/bin/env python3
"""Static gate for the H916 fingerprint model/IRQ fail-closed observer."""

from pathlib import Path
import sys


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: H916-fingerprint-fail-closed-check.py <UniXNU-root>")
    root = Path(sys.argv[1])
    text = (root / "drivers/NativeTouchSyna/NativeTouchSyna.cpp").read_text()
    required = [
        "pinMap[9]", "pin[9]",
        "const unsigned gp[]={87,88,89,125,25,39,41,63,121};",
        "NATIVE_H916_FP_ID:",
        "NATIVE_H916_FP_RAW_EDGE:",
        "accepted_home=0 reason=protocol_unverified",
    ]
    for item in required:
        if item not in text:
            raise SystemExit(f"H916_FAIL: missing {item}")
    if "input_report_key" in text:
        raise SystemExit("H916_FAIL: touch driver must not synthesize a key")
    print("H916_PASS: model straps and raw IRQ are bounded; Home remains fail-closed")


if __name__ == "__main__":
    main()
