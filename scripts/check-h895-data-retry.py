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

    require(ram, "int native_ufs_store_ready(void) __attribute__((weak));",
            "weak readiness query")
    require(ram, "sStoreRetryTarget", "retained NativeRamBlock instance")
    require(ram, "mode == 2 && &native_ufs_store_ready && !native_ufs_store_ready()",
            "mode-2 early-attach gate")
    require(ram, "persistent store deferred: UFS root not ready",
            "explicit deferred state marker")
    deferred = ram.index("persistent store deferred: UFS root not ready")
    attach = ram.index("storeAttached = true;", deferred)
    if attach < deferred:
        raise SystemExit("FAIL: storeAttached is finalized before readiness")
    require(ram, "static void onUfsStoreReady()", "single readiness callback")
    require(ram, 'extern "C" void native_ram_block_store_ready(void)',
            "callback ABI")
    require(ufs, "extern \"C\" int native_ufs_store_ready (void)",
            "provider readiness implementation")
    require(ufs, "NATIVE_H895_STORE_READY", "provider readiness marker")
    publish = ufs.index("gH103RootFirst = rootFirst;")
    callback = ufs.index("native_ram_block_store_ready ();", publish)
    if callback <= publish:
        raise SystemExit("FAIL: callback runs before geometry publication")
    if "native_ufs_store_reset" in ram or "native_ufs_store_reset" in ufs:
        raise SystemExit("FAIL: H895 must not introduce a Data reset path")
    if "while" in ram[deferred:deferred + 600]:
        raise SystemExit("FAIL: readiness bridge introduced an unbounded retry loop")

    print("PASS: H895 early Data attach defers and one provider-ready retry follows geometry publication")
    return 0


if __name__ == "__main__":
    sys.exit(main())
