#!/usr/bin/env python3
"""Static gate for H903 bounded multi-slot UFS read-ahead."""

from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "drivers/NativeUfsProbe/NativeUfsProbe.cpp"


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def main() -> None:
    text = SOURCE.read_text(encoding="utf-8")
    require("#define UFS_READAHEAD_MAX 0x20000U" in text,
            "read-ahead block is not 128 KiB")
    require("enum : uint32_t { UFS_READAHEAD_SLOTS = 4 };" in text,
            "four explicit cache slots are not declared")
    require("#define UFS_READAHEAD_MAX 0x100000U" not in text,
            "old 1 MiB read-ahead block remains")
    require("blocks > UFS_READAHEAD_MAX / 4096" not in text,
            "generic bulk reads still restricted to one cache block")
    require("ReadAheadSlot readAhead[UFS_READAHEAD_SLOTS];" in text,
            "cache slot array missing")
    require("readAhead[index].lastUse < readAhead[cacheIndex].lastUse" in text,
            "LRU replacement missing")
    require("host->readWindowBulk (page / 4096, blocks, slot.data)" in text,
            "prefetch does not target its own slot")
    require(text.count("NATIVE_H903_UFS_CACHE_AGG:") == 1,
            "aggregate marker is not unique")
    require(text.count("NATIVE_H903_UFS_CACHE_SLOT:") == 1,
            "per-window slot marker is not unique")
    for field in ("window_req=", "window_bytes=", "cache_block=",
                  "cache_slots=", "hit=", "hit_bytes=", "miss=",
                  "miss_bytes=", "miss_avg_blocks_x100=", "evictions=",
                  "slot_peak=", "read_cmds=", "read_bytes=", "amp_x100="):
        require(field in text, f"aggregate field missing: {field}")
    require("gH903WindowReadRequests, 1" in text,
            "window request accounting missing")
    require("gH903WindowReadBytes, count * 512ULL" in text,
            "window byte accounting missing")
    require("gH886ReadCommands, 1" in text and "gH886ReadBytes, bytes" in text,
            "physical READ10 accounting missing")
    require("IOMalloc (readAheadCapacity)" in text,
            "bounded slot allocation missing")
    require("if (bounce) { IOFree (bounce, UFS_DATA_MAX); bounce = nullptr; }" in text
            and "IOFree (readAhead[index].data, readAheadCapacity)" in text,
            "cache slot lifetime cleanup missing")
    print("H903 UFS read-ahead static gate: PASS")
    print("block bytes: 131072")
    print("cache slots: 4")
    print("generic bulk reads: multi-block")
    print("aggregate output: NATIVE_H903_UFS_CACHE_AGG")


if __name__ == "__main__":
    try:
        main()
    except AssertionError as error:
        sys.exit(f"H903 UFS read-ahead static gate: FAIL: {error}")
