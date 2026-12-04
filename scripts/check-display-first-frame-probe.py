#!/usr/bin/env python3
"""Validate the read-only first-frame gate instrumentation."""

from pathlib import Path
import re
import sys


ROOT = Path(__file__).resolve().parents[1]
DRIVER = ROOT / "drivers/NativeUfsProbe/NativeUfsProbe.cpp"
BUILD_SCRIPT = ROOT / "scripts/macos-build-kernel.sh"
PATCH = ROOT / "patches/xnu/log-process-state.patch"
H848_PATCH = ROOT / "patches/xnu/h848-springboard-stage.patch"
H851_PATCH = ROOT / "patches/xnu/h851-sbpc-gate.patch"
H853_PATCH = ROOT / "patches/xnu/h853-receiver-transition.patch"
H853_MARKER_PATCH = ROOT / "patches/xnu/h853-stage-markers.patch"
TARGET_PATCH = ROOT / "patches/xnu/springboard-lsd-target-port.patch"
SIGNAL_PATCH = ROOT / "patches/xnu/sigbus-ring.patch"
EXIT_REASON_PATCH = ROOT / "patches/xnu/exit-reason-signal-source.patch"
THREADSIGNAL_PATCH = ROOT / "patches/xnu/threadsignal-exception-source.patch"
UTHREAD_PATCH = ROOT / "patches/xnu/psignal-uthread-probe.patch"


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def main():
    driver = DRIVER.read_text()
    build_script = BUILD_SCRIPT.read_text()
    patch = PATCH.read_text()
    h848_patch = H848_PATCH.read_text()
    h851_patch = H851_PATCH.read_text()
    h853_patch = H853_PATCH.read_text()
    h853_marker_patch = H853_MARKER_PATCH.read_text()
    target_patch = TARGET_PATCH.read_text()
    signal_patch = SIGNAL_PATCH.read_text()
    exit_reason_patch = EXIT_REASON_PATCH.read_text()
    threadsignal_patch = THREADSIGNAL_PATCH.read_text()
    uthread_patch = UTHREAD_PATCH.read_text()

    build = re.search(r'#define H103_BUILD "(H[0-9]+)"', driver)
    require(build and int(build.group(1)[1:]) >= 420,
            "expected a post-H420 build tag")
    require("NATIVE_DISPLAY_GATE:" in driver, "display gate record missing")
    require("native_legacy_client_stats (" in driver, "display client counters not consumed")
    require("val=%u xf=%u fr=%u" in driver, "validation/transfer/frame fields missing")
    require("s345=%u/%u/%u" in driver, "selector 3/4/5 fields missing")
    require("a540DisplayGate (6000 + sample * 30);" in driver,
            "late sampler does not bind display state to SpringBoard sample")
    require("a540DisplayGate (sample);" in driver,
            "general sampler does not bind display state to SpringBoard sample")

    require("NATIVE_SBCHAIN:" in patch, "SpringBoard chain record missing")
    require("NATIVE_SBPC_GATE: build=H852" in h851_patch,
            "H851/H852 PC sampler safety gate missing")
    require('PE_parse_boot_argn("native-sbpc"' in h851_patch,
            "H851 PC sampler boot switch missing")
    require("reason=lifecycle-unproven" in h851_patch,
            "H851 PC sampler disable reason missing")
    require("HID_ARCHIVE=\"$TREE/build/native-hid-input/libNativeHidInput.late.a\"" in build_script,
            "H853 repeatable HID archive gate missing")
    require("NATIVE_H853_STAGE: passive_export=1 period=10s" in driver,
            "H853 stage exporter cadence marker missing")
    require("native_h848_stage_sample (14000 + (sample - 16000) * 3)" in driver,
            "H853 stage exporter is not sampled on every ten-second beat")
    require("static char native_h848_stage_name[32];" in h848_patch,
            "H858 stage exporter does not preserve the appended constructor field")
    require("NATIVE_BKS_PORT_RECEIVER:" in h853_patch,
            "H853 receiver-transition record missing")
    require("native_bks_port_receiver_changed(port" in h853_patch,
            "H853 receiver transition is not connected to IPC copyout")
    require("build=H853_STAGE10_EXPORT" in h853_marker_patch,
            "H853 stage exporter marker missing")
    require('(sample % 30) == 0' in patch, "SpringBoard gate is not rate-limited")
    require("msg=0x%x hdr=%d" in patch, "message id/header validity missing")
    require("svc=%s rcv=%u/%d/%s q=%d sr=%u so=%u" in patch,
            "service/receiver/port state missing")
    require("req=%u/%d/%s q=%d sr=%u so=%u" in patch,
            "request port queue/send-once state missing")
    require("ld_out=%llu ld_in=%llu ld_reply=%llu ld_other=%llu" in patch,
            "launchd request/reply counters missing")
    require("NATIVE_TARGETPORT:" in target_patch,
            "target receive-port record missing")
    require("NATIVE_TARGETWAIT:" in target_patch,
            "target receive-waiter record missing")
    require("target.port == native_sb_target_port" in target_patch,
            "target send/receive port identity comparison missing")
    require('strncmp(p->p_comm, "SpringBoard", 11) != 0' in signal_patch,
            "SpringBoard signal filter still excludes signals other than SIGABRT")
    signal_sites = (
        "native_sigbus_probe(p, signum, OS_REASON_NULL",
        "native_sigbus_probe(p, signum, signal_reason",
        "native_sigbus_probe(p, SIGKILL, signal_reason",
    )
    for marker in signal_sites:
        require(marker in signal_patch,
                f"signal wrapper coverage missing: {marker}")
    require("KCDATA_TYPE_PID" in exit_reason_patch,
            "exit reason PID is not decoded")
    require("KCDATA_TYPE_PROCNAME" in exit_reason_patch,
            "exit reason sender name is not decoded")
    require("flags=0x%x sender=%d/%s" in exit_reason_patch,
            "exit reason flags/source are not printed")
    require("NATIVE_THREADSIG:" in threadsignal_patch,
            "threadsignal exception source record missing")
    require("native_threadsignal_probe(p, sig_actthread, signum, code" in threadsignal_patch,
            "threadsignal caller arguments are not captured")
    require("get_threadtask(thread)" in uthread_patch,
            "uthread signal target task is not resolved")
    require("native_sigbus_probe(target, signum, OS_REASON_NULL" in uthread_patch,
            "uthread signal probe is missing")

    # The probe must remain observation-only: these files are the behavioral
    # boundary and are deliberately untouched from H420 onward.
    display = ROOT / "drivers/NativeMobileDisplay"
    require(display.is_dir(), "display submodule missing")
    print(f"{build.group(1)} display first-frame gate: PASS")


if __name__ == "__main__":
    try:
        main()
    except AssertionError as error:
        sys.exit(f"check-display-first-frame-probe: {error}")
