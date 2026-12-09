#!/usr/bin/env python3
"""Static gate for H919 skip-setup, bounded Home and GREY lock-screen work."""

from pathlib import Path
import sys


def require(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(f"H919_FAIL: {message}")


def main() -> None:
    if len(sys.argv) != 3:
        raise SystemExit("usage: H919-skip-setup-home-check.py <UniXNU-root> <device-root>")
    root, device = Path(sys.argv[1]), Path(sys.argv[2])
    hid = (root / "drivers/NativeHidInput/NativeHidInput.cpp").read_text()
    touch = (root / "drivers/NativeTouchSyna/NativeTouchSyna.cpp").read_text()
    buttons = (root / "drivers/NativeTouchSyna/NativeCheeseburgerButtons.inc").read_text()
    observer = (root / "drivers/NativeMetal/SpringBoardSceneObserver.mm").read_text()
    board = (device / "board.toml").read_text()
    require("volatile uint32_t native_hid_input_command=0" in hid,
            "HID Home command mailbox is absent")
    require("autoSent<2" in hid and "source=auto" in hid,
            "automatic Home must be capped at two requests")
    require("NATIVE_H919_HOME_REQUEST" in hid,
            "Home request marker is absent")
    require('#include "NativeCheeseburgerButtons.inc"' in touch,
            "button observer is not compiled with touch")
    require("bothPressed" in buttons and "h919_keys[9]<32" in buttons,
            "volume chord gate is missing or unbounded")
    require("bothReleased" in buttons and "armed=false" in buttons,
            "volume chord is not re-armed by a verified release")
    require("NATIVE_H919_HOME_CHORD" in buttons,
            "volume chord marker is absent")
    require("NATIVE_H919_TIMING" in observer and
            "__atomic_fetch_or(&gH919TimingMask" in observer,
            "bounded SpringBoard startup timing is absent")
    require("GPIO121" not in buttons and "25,39,41,63,121" not in touch,
            "fingerprint GPIO probing returned")
    require('"offline-hid-home=1"' in board,
            "Home command gate is absent from boot arguments")
    require('skip_setup_tool = "scripts/seed-data-skip-setup.py"' in board,
            "skip-setup tool is absent from board")
    print("H919_PASS: skip-setup Home gate plus bounded startup timing")


if __name__ == "__main__":
    main()
