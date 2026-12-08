#!/usr/bin/env python3
"""Static gate for the H890 multi-slot bounded-poll/interrupt UFS path."""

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
    require(text, "armcpu_spi_query (intid, &handler, &context, &count, &gic)",
            "registered SPI owner query")
    require(text, "armcpu_spi_enable (intid, true, &readback)",
            "owned SPI registration re-enable")
    require(text, "handler != expected", "foreign SPI owner rejection")
    require(text, "gH888IrqOwnsRegistration", "owned registration retry state")
    require(text, "(readback & 2U) == 0U", "group-RAZ-tolerant enable check")
    require(text, "write32 (hc, UFS_REG_IE, oldIE | UFS_IS_UTRCS)",
            "UTP transfer completion enable")
    require(text, "write32 (hc, UFS_REG_IS, UFS_IS_UTRCS)",
            "write-one-to-clear completion status")
    require(text, "const uint32_t entries = (cap & 0x1fU) + 1U; /* UFSHCI CAP.NUTRS */",
            "CAP.NUTRS-derived request entries")
    require(text, "h889ConfigureSlots (&queue, list, cap)",
            "per-slot transport setup")
    require(text, "slot.entry = index * 2U; /* cached request list: one line per slot */",
            "cache-line-isolated request entries")
    require(text, "slot.ucd = base;", "independent UCD per slot")
    require(text, "slot.data = base + 4096U;", "independent staged DMA per slot")
    require(text, "__atomic_fetch_or (&gH889OutstandingMask, slot->doorbellBit",
            "per-command outstanding publication")
    require(text, "__atomic_add_fetch (&gH889SlotWake[slot].generation, 1, __ATOMIC_RELEASE)",
            "per-slot completion generation publish")
    require(text, "&gH889SlotWake[slot->index].generation",
            "per-slot bounded interrupt sleep")
    require(text, "after != before || after != irqSeen",
            "check-to-sleep wake race recheck")
    require(text, "IOSleep (1);", "legacy fallback retained")
    require(text, "if (timeoutTicks && mach_absolute_time () - start > timeoutTicks)",
            "command deadline retained")
    if "265 + 32" in text or "kUfsIrq = 265" in text:
        raise SystemExit("FAIL: sheng SM8550 SPI265 leaked into MSM8998")
    print("PASS: H890 UFS wait and owner-reuse source gates")
    return 0


if __name__ == "__main__":
    sys.exit(main())
