#!/usr/bin/env python3
"""Static gate for returning from H916 to the verified H915 touch driver."""

from pathlib import Path
import sys


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: H917-revert-fingerprint-gpio-check.py <UniXNU-root>")
    root = Path(sys.argv[1])
    text = (root / "drivers/NativeTouchSyna/NativeTouchSyna.cpp").read_text()
    for forbidden in (
        "pinMap[9]",
        "NATIVE_H916_FP_ID",
        "NATIVE_H916_FP_RAW_EDGE",
        "pollFingerprint",
        "{87,88,89,125,25,39,41,63,121}",
    ):
        if forbidden in text:
            raise SystemExit(f"H917_FAIL: H916 residue {forbidden}")
    for required in (
        "pinMap[4]",
        "const unsigned gp[]={87,88,89,125};",
        "for(unsigned i=0;i<4;++i)",
    ):
        if required not in text:
            raise SystemExit(f"H917_FAIL: missing H915 pattern {required}")
    print("H917_PASS: fingerprint GPIO access removed from NativeTouchSyna")


if __name__ == "__main__":
    main()
