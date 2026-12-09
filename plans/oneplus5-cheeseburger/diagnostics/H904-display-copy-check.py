#!/usr/bin/env python3
"""Static gate for H904 bounded parallel framebuffer copy and diagnostic pacing."""

from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "drivers/NativeMobileDisplay/NativeLegacyDisplay.cpp"
REQUEST = ROOT / "drivers/NativeMobileDisplay/NativeLegacyRequest.h"


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def main() -> None:
    text = SOURCE.read_text(encoding="utf-8")
    request = REQUEST.read_text(encoding="utf-8")
    require("kH904CopyWorkers = 7" in text and "kH904CopyChunks = 8" in text,
            "fixed 8-way copy topology missing")
    require("kernel_thread_start(h904CopyWorker" in text,
            "copy workers are not persistent kernel threads")
    require("semaphore_create(kernel_task" in text and "semaphore_signal(gH904CopyDone)" in text,
            "worker barrier/completion semaphore missing")
    require("mach_timespec_t timeout = {0, 50000000}" in text,
            "bounded 50 ms copy barrier missing")
    require("gH904CopyCancelGeneration" in text,
            "timeout cancellation path missing")
    require(text.count("native_legacy_copy_rows(") >= 3,
            "row-range parallel copy and serial fallback are not both wired")
    require("native_legacy_copy_rows(reinterpret_cast<volatile void *>(job.destination)" in text,
            "worker does not copy its disjoint row range")
    require("source, sourceBytes, sourceStride, width, height, 0, height" in text,
            "full-frame serial fallback missing")
    require("diagnosticFrame<=4 || (diagnosticFrame%300)==0" in text,
            "first-frame/per-frame diagnostics are not bounded")
    require("if(detailedDiagnostics)IOLog(\"NATIVE_LEGACY_COPY:" in text,
            "per-frame copy log is not gated")
    require("if(detailedDiagnostics){const volatile unsigned char *sva" in text,
            "FGRID diagnostics are not gated")
    require("NATIVE_H904_FBCOPY_AGG:" in text,
            "aggregate copy output missing")
    require("NATIVE_H904_FBCOPY_WORKERS: workers=" in text,
            "worker startup marker missing")
    require("if (!native_legacy_copy_layout(destination" in request and
            "firstRow>lastRow || lastRow>height" in request,
            "row-range bounds validation missing")
    print("H904 display copy static gate: PASS")
    print("workers: 7 + submitting thread")
    print("barrier timeout: 50 ms")
    print("fallback: validated full-frame serial copy")
    print("diagnostics: first 4 and every 300 frames")


if __name__ == "__main__":
    try:
        main()
    except AssertionError as error:
        sys.exit(f"H904 display copy static gate: FAIL: {error}")
