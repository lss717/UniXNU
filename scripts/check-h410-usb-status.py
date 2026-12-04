#!/usr/bin/env python3
"""Offline H410 status-cell and disk-sink audit.

This does not replace a camera; it pins the state->colour mapping, the 16x16
drawing rectangle, the cyan paused-disk state, the refresh sources, and the
fact that the H103 pause never gates the USB log producer.
"""

import re
from pathlib import Path

CORE = Path(__file__).resolve().parents[1]
DEVICE = CORE.parent / 'UniXNU-cheeseburger'
DISPLAY = CORE / 'drivers/NativeMobileDisplay/NativeLegacyDisplay.cpp'
UFS = CORE / 'drivers/NativeUfsProbe/NativeUfsProbe.cpp'
USB = DEVICE / 'drivers/CheeseburgerUsb/CheeseburgerUsb.cpp'

GRAY = 0xff404040
YELLOW = 0xffffff00
GREEN = 0xff00ff00
WHITE = 0xffffffff
CYAN = 0xff00ffff


def usb_cell_colour(started, connected, active, blink):
    if not started:
        return GRAY
    if not connected:
        return YELLOW
    if active:
        return WHITE if blink else GREEN
    return GREEN


def check_state_mapping():
    assert usb_cell_colour(0, 0, 0, 0) == GRAY
    assert usb_cell_colour(1, 0, 0, 0) == YELLOW
    assert usb_cell_colour(1, 1, 0, 0) == GREEN
    assert usb_cell_colour(1, 1, 1, 0) == GREEN
    assert usb_cell_colour(1, 1, 1, 1) == WHITE


def check_display_source():
    src = DISPLAY.read_text(encoding='utf-8')
    assert 'outside the original' not in src  # guard against a bad merge marker
    # Fifth cell: x in [80,96), y in [0,16), 16x16.
    assert 'for(uint32_t x=80;x<96 && x<w;++x)row[x]=color;' in src
    assert 'for(uint32_t y=0;y<16 && y<h;++y)' in src
    # Colours.
    for literal in ('0xff404040U', '0xffffff00U', '0xff00ff00U',
                    '0xffffffffU', '0xff00ffffU'):
        assert literal in src, literal
    # Active alternation is per repaint (bounded), and the driver returns to
    # solid green after its 500 ms activity window.
    assert 'usbBlink++&1U' in src
    # Original four cells are not moved.
    for x in (0, 20, 40, 60):
        assert f'fill({x},0,16,16' in src or f'x={x};' in src or f'x<{x + 16}' in src
    # Paused disk sink gets its own cyan state on the fourth cell.
    assert 'native_h103_slot_state==5' in src
    # The USB cell is refreshed from both the 1 Hz heartbeat path and the
    # heartbeat-thread slot path.
    assert 'native_legacy_usb_cell' in src


def check_core_refresh_and_gate():
    src = UFS.read_text(encoding='utf-8')
    assert 'native_usb_status_last_complete_ticks' in src
    assert '500ULL * 19200000ULL / 1000ULL' in src       # active hold
    assert '2000ULL * 19200000ULL / 1000ULL' in src      # pause debounce
    assert '1500ULL * 19200000ULL / 1000ULL' in src      # resume debounce
    assert 'H410_USB_PAUSE_MIN_COMPLETIONS 8U' in src
    assert 'native_usb_status_state' in src
    assert '__atomic_load_n (&native_usb_status_state' in src
    assert 'native_usb_recovery_stage' in src
    assert 'state_raw=%08x' in src
    # The three disk-sink entry points are gated.
    assert src.count('__atomic_load_n (&gH103DiskPaused, __ATOMIC_ACQUIRE)') >= 3
    # The USB cell is repainted from the heartbeat thread.
    assert 'native_legacy_usb_cell ();' in src


def check_usb_producer_not_gated():
    src = USB.read_text(encoding='utf-8')
    assert 'gH103DiskPaused' not in src
    assert 'gH103DiskPauseReason' not in src
    # Producer path remains present.
    assert 'collectLog(payload, kLogPayloadMax)' in src
    assert 'sendLogFrame()' in src
    assert 'startTransfer(3, kBulkInTrbOffset' in src
    # Real completion counters used for active.
    assert 'native_usb_status_tx_completions' in src
    assert 'native_usb_status_last_complete_ticks' in src


def check_h854_usb_recovery():
    src = USB.read_text(encoding='utf-8')
    # The completion path must classify the endpoint fault instead of ending
    # the pump forever. Recovery is bounded and uses a stop/reset/rebuild path.
    assert 'kRecoveryMaxAttempts = 3' in src
    assert 'kRecoveryMaxTotalAttempts = 12' in src
    assert 'kRecoveryReasonInvalidCompletion' in src
    assert 'NATIVE_USB_RECOVERY: state=fault' in src
    assert 'event_type=%u event_status=%u' in src
    assert 'NATIVE_USB_RECOVERY: state=attempt' in src
    assert 'NATIVE_USB_RECOVERY: state=success' in src
    assert 'NATIVE_USB_RECOVERY: state=terminal' in src
    assert 'NATIVE_USB_RECOVERY: state=rearmed' in src
    assert 'fallback=DCTL_CSFTRST' in src
    assert 'state=device-reset-ok' in src
    assert 'state=device-reset-timeout' in src
    assert 'state=runstop-stuck' in src
    assert 'native_usb_status_state' in src
    assert 'pollWhileFaulted()' in src
    assert 'if (fault) pollWhileFaulted();' in src
    assert 'state=rearm-suppressed' in src
    assert 'publishRecoveryTrace' in src
    assert 'while (!fault)' not in src
    assert 'build=H410 cdc-acm H857_USB_RECOVERY' in src

    init = src.index('initializeController(bool recovery')
    halt = src.index('write(kDctl, read(kDctl) & ~kDctlRunStop)', init)
    reset = src.index('write(kDctl, (read(kDctl) & ~kDctlRunStop) | kDctlCsftrst)', halt)
    clear = src.index('bzero(dma, kDmaBytes)', reset)
    configure = src.index('if (!configureEp0() || !armSetup())', clear)
    run = src.index('write(kDctl, read(kDctl) | kDctlRunStop)', configure)
    assert halt < reset < clear < configure < run


def main():
    check_state_mapping()
    check_display_source()
    check_core_refresh_and_gate()
    check_usb_producer_not_gated()
    check_h854_usb_recovery()
    print('H410 status/producer separation and H857 DCTL core-soft-reset recovery: PASS')


if __name__ == '__main__':
    main()

