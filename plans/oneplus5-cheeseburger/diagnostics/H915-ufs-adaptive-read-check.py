#!/usr/bin/env python3
"""Static gate for H915's bounded read-ahead and exit diagnostics."""

from pathlib import Path
import sys


def require(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(f"H915_FAIL: {message}")


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: H915-ufs-adaptive-read-check.py <UniXNU-root>")
    root = Path(sys.argv[1])
    ufs = (root / "drivers/NativeUfsProbe/NativeUfsProbe.cpp").read_text()
    exit_patch = (root / "patches/xnu/process-exit-description.patch").read_text()

    require("#define UFS_READAHEAD_32K 0x8000U" in ufs, "missing 32 KiB tier")
    require("#define UFS_READAHEAD_64K 0x10000U" in ufs, "missing 64 KiB tier")
    require("#define UFS_READAHEAD_MAX 0x20000U" in ufs, "missing 128 KiB cap")
    require("requestBytes <= 8192ULL ? UFS_READAHEAD_32K" in ufs,
            "small request does not select 32 KiB")
    require("requestBytes <= 32768ULL ? UFS_READAHEAD_64K" in ufs,
            "medium request does not select 64 KiB")
    require("blocks > prefetchLimit / 4096" in ufs,
            "adaptive prefetch bound missing")
    require("H915_PROC_READ_BUCKETS = 8" in ufs,
            "process aggregation must remain bounded to eight buckets")
    require("NATIVE_H915_UFS_ADAPT:" in ufs, "aggregate marker missing")
    require("strcmp(comm, \"fairplayd.A2\") != 0" in exit_patch,
            "fairplayd.A2 exit source is not enabled")
    print("H915_PASS: adaptive UFS tiers, bounded process aggregation, fairplayd exit diagnostics")


if __name__ == "__main__":
    main()
