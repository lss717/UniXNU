#!/usr/bin/env python3
"""Static gate for the H895 NativeRamBlock/UFS readiness handoff."""

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
RAM = ROOT / "drivers/NativeRamBlock/NativeRamBlock.cpp"
UFS = ROOT / "drivers/NativeUfsProbe/NativeUfsProbe.cpp"


def require(text: str, needle: str, description: str) -> None:
    if needle not in text:
        raise SystemExit(f"FAIL: {description}: missing {needle!r}")


def main() -> int:
    ram = RAM.read_text(encoding="utf-8")
    ufs = UFS.read_text(encoding="utf-8")

    require(ram, "storeAttachAttempts >= 3", "bounded store attach attempts")
    require(ram, "persistent store attempts exhausted", "attempt limit marker")
    require(ram, "persistent store refused attempt=", "per-attempt refusal marker")
    require(ram, "persistent store attached mode=", "successful attach marker")
    open_call = ram.index("native_ufs_store_open(persist::windowBlocks(pages)")
    attach = ram.index("storeAttached = true;", open_call)
    if attach < open_call:
        raise SystemExit("FAIL: storeAttached is finalized before the open result")
    require(ufs, "extern \"C\" int native_ufs_store_ready (void)",
            "provider readiness implementation")
    require(ufs, "NATIVE_H895_STORE_READY", "provider readiness marker")
    publish = ufs.index("gH103RootFirst = rootFirst;")
    marker = ufs.index("NATIVE_H895_STORE_READY", publish)
    if marker <= publish:
        raise SystemExit("FAIL: provider readiness marker is before geometry publication")
    if "native_ufs_store_reset" in ram or "native_ufs_store_reset" in ufs:
        raise SystemExit("FAIL: H895 must not introduce a Data reset path")
    if "while" in ram[open_call:open_call + 900]:
        raise SystemExit("FAIL: volume-selection bridge introduced an unbounded retry loop")
    require(ram, "h895PublishWhenStoreReady", "deferred publish thread")
    require(ram, "waitForMatchingService", "IOBSD readiness wait")
    require(ram, "waited < 600", "bounded 60-second UFS wait")
    require(ram, "ram->attachStore();", "store attach before publication")
    require(ram, "ram->registerService();", "deferred disk publication")
    if "} else {\n      storeAttached = true;" in ram:
        raise SystemExit("FAIL: unsupported mode permanently finalizes storeAttached")

    print("PASS: H895 Data store attaches on start when ready and remains retryable on volume selection")
    return 0


if __name__ == "__main__":
    sys.exit(main())
