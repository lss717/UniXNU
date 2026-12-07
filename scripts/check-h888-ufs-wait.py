#!/usr/bin/env python3
"""Static gate for the H888 bounded-poll/interrupt completion wait."""

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "drivers/NativeUfsProbe/NativeUfsProbe.cpp"


def require(text: str, needle: str, description: str) -> None:
    if needle not in text:
        raise SystemExit(f"FAIL: {description}: missing {needle!r}")


def main() -> int:
    text = SOURCE.read_text(encoding="utf-8")
    require(text, 'PE_parse_boot_argn ("native-ufs-wait"', "wait mode switch")
    require(text, 'PE_parse_boot_argn ("native-ufs-spin-us"', "spin budget switch")
    require(text, 'provider->getProperty ("p8,spi-intid")', "DT-provided GIC INTID")
    require(text, "armcpu_spi_attach (intid, false, h888_completion_interrupt",
            "level-triggered completion handler registration")
    require(text, "write32 (hc, UFS_REG_IE, oldIE | UFS_IS_UTRCS)",
            "UTP transfer completion enable")
    require(text, "write32 (hc, UFS_REG_IS, UFS_IS_UTRCS)",
            "write-one-to-clear completion status")
    require(text, "__atomic_add_fetch (&gH888IrqGeneration, 1, __ATOMIC_RELEASE)",
            "completion generation publish")
    require(text, "assert_wait_timeout ((event_t) (uintptr_t) &gH888IrqWaitChannel",
            "bounded interrupt sleep")
    require(text, "after != before || after != irqSeen",
            "check-to-sleep wake race recheck")
    require(text, "IOSleep (1);", "legacy fallback retained")
    require(text, "if (timeoutTicks && mach_absolute_time () - start > timeoutTicks)",
            "command deadline retained")
    if "265 + 32" in text or "kUfsIrq = 265" in text:
        raise SystemExit("FAIL: sheng SM8550 SPI265 leaked into MSM8998")
    print("PASS: H888 UFS wait policy source gates")
    return 0


if __name__ == "__main__":
    sys.exit(main())
