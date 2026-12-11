#!/usr/bin/env python3
"""Validate the H436 SpringBoard app-bundle wrapper packaging plan."""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "scripts/build-h436-springboard-bundle.py"
OBSERVER_SOURCE = ROOT / "drivers/NativeMetal/SpringBoardSceneObserver.mm"
BACKBOARD_OBSERVER_SOURCE = ROOT / "drivers/NativeMetal/BackBoardServiceObserver.cpp"
ADDON_MOUNT_PATCH = ROOT / "patches/xnu/native-gpu-addon-mount.patch"
NATIVE_UFS_PROBE = ROOT / "drivers/NativeUfsProbe/NativeUfsProbe.cpp"


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def main():
    text = BUILD.read_text(encoding="utf-8")
    for marker in (
        "cache.get(\"LaunchDaemons\")",
        '"/System/Library/LaunchDaemons/com.apple.SpringBoard.plist"',
        '"/System/Library/LaunchDaemons/com.apple.backboardd.plist"',
        '"/System/Library/LaunchDaemons/com.apple.lsd.plist"',
        '"/System/Library/CoreServices/SpringBoard.app/SpringBoard"',
        'environment["DYLD_INSERT_LIBRARIES"]',
        '"/private/var/ngpu/lib/SpringBoardSceneObserver.dylib"',
        '"/private/var/ngpu/lib/BackBoardServiceObserver.dylib"',
        '"/usr/libexec/backboardd"',
        'is inside the builder output tree',
        '--backboard-observer-source',
        '--springboard-observer-source',
        'expected_sha256 = "f873a533655d5399796c90dc636a52bb091918e6e20eace7c950e2711beeb614"',
        'expected_sha256 = "c6510ef565d128b29eb5fee49fce0c658cdcc66cb173b412a2980ed2585e4ce9"',
        'prebuilt H859 SpringBoard observer CDHash changed',
        'prebuilt H877 backboard observer CDHash changed',
        'environment["DYLD_FORCE_FLAT_NAMESPACE"] = "1"',
        "plistlib.FMT_BINARY",
        '("xpc/launchd.plist"',
        "launchd cache changed unrelated job",
        '("springboard/SpringBoard"',
        '("springboard/SpringBoard.real"',
        "springboard_source.read_bytes()",
        '("xpc/lsdwrap"',
        '("xpc/lsd.real"',
        '("lib/LsdRecoveryAsync.dylib"',
        '("lib/BackBoardServiceObserver.dylib"',
        'BACKBOARD_ADDON_DIR = "backboardd-h860"',
        'f"{BACKBOARD_ADDON_DIR}/backboardd"',
        '"/System/Library/xpc/lsdwrap"',
        'b"build=H858"',
        'b"event=h858_constructor_stage"',
        'b"H848S-%08x-P%xN%x-S%x-C%x-E%x"',
        'b"event=h962_setup_hook"',
        'b"event=h962_activation_hook"',
        'b"event=h962_setup_reason"',
        'b"event=h962_setup_sentinel"',
        'b"event=h962_lockdown_activation"',
        'b"purplebuddy.sentinel"',
        'b"event=h964_software_ui_policy"',
        'b"BSUIVibrancyEffectViewDisabled"',
        'b"CTLineGetGlyphCount"',
        'b"H884_TEXT_SNAPSHOT"',
        'b"H885_TEXT_SUBSTATE"',
        'b"event=h853_observer_image_enter"',
        'b"event=h853_did_finish_sampler_start"',
        'b"event=h853_did_finish_sample"',
        'b"event=h947_complete_startup_sampler_start"',
        'b"event=h947_complete_startup_sample"',
        'b"event=h947_complete_startup_sampler_stop"',
        'b"h587_activity_center_service_skip"',
        'b"h588_folder_name_localization_bypass"',
        'b"h589_default_widget_intent_skip"',
        'b"h590_icon_state_save_skip"',
        'b"h591_today_layout_prepare_skip"',
        'b"h593_signal_hooks"',
        'b"h593_fatal_signal"',
        'b"h593_fatal_frame"',
        'b"H540_LS"',
        'b"h541_did_finish_enter"',
        'b"h541_application_state"',
        'b"h542_status_server_bypass_enter"',
        'b"h542_after_did_finish"',
        'b"h543_mc_wait_bypass_enter"',
        'b"h545_cloud_config_ui_bypass"',
        'b"h546_setup_manager_init_enter"',
        'b"h547_by_setup_assistant_needs_to_run_bypass"',
        'b"h548_by_setup_prepare_launch_sentinel_bypass"',
        'b"h549_setup_return_sampler_start"',
        'b"h549_setup_return_main_sample"',
        'b"h550_setup_hud_enter"',
        'b"h550_sound_shared_enter"',
        'b"h550_sound_init_enter"',
        'b"h550_ringer_init_enter"',
        'b"h550_uncaught_exception"',
        'b"h551_status_data_log_empty_init_enter"',
        'b"h551_status_hooks"',
        'b"h552_telephony_shared_enter"',
        'b"h552_telephony_shared_creating_enter"',
        'b"h552_telephony_init_enter"',
        'b"h552_telephony_hooks"',
        'b"h553_application_controller_init_enter"',
        'b"h553_application_library_installed_application_enter"',
        'b"h553_application_library_installed_applications_enter"',
        'b"h553_application_library_all_installed_enter"',
        'b"h553_application_hooks"',
        'b"h554_mutable_set_remove_nil_ignored"',
        'b"h554_mutable_set_remove_guard"',
        'b"h555_concrete_set_remove_guard"',
        'b"h556_post_did_finish_snapshot_enter"',
        'b"h556_post_transaction_flush"',
        'b"h557_startup_hooks"',
        'b"h557_complete_startup_enter"',
        'b"h557_ui_run_enter"',
        'b"h557_post_run_snapshot"',
        'b"h572_observer_loaded"',
        'b"h572_observer_alive"',
        'b"h572_cxx_terminate"',
        'b"h575_cxx_throw"',
        'b"h577_chrono_subscribe_skip"',
        'b"h578_exception_reporters_rearmed"',
        'b"h578_abort_signal"',
        'b"h578_abort_frame"',
        'b"h579_chrono_assertion_stub"',
        'b"h579_chrono_assertion_stub_installed"',
        'b"h580_objc_exception"',
        'b"h581_nsexception"',
        'b"h582_icon_init_exception_caught"',
        'b"h583_complete_startup_exception_caught"',
        'b"h584_chrono_subscribe_skip_return_nil"',
        'b"h585_activity_hooks"',
        'b"h585_bs_proxy_create"',
        'b"h585_bs_message_send_sync_enter"',
        'b"h585_bs_message_send_sync_return"',
        'b"h585_activity_center_init_enter"',
        'b"h585_activity_center_init_return"',
        'b"h585_activity_center_observe_descriptors_enter"',
        'b"h585_activity_center_observe_content_updates_enter"',
        'b"h585_activity_center_observe_reduced_push_budget_enter"',
        'b"h585_activity_authorization_init_enter"',
        'b"methods installed add=independent state="',
        'b"application enumeration skipped"',
        'b"current process proxy skipped"',
        'b"application proxy identifier skipped"',
        'b"application proxy URL skipped"',
        'b"h572_observer_alive sample="',
        'b"event=h877_input_hooks"',
        'require_undefined_symbol(',
        'b"bkhid-user-event"',
        '"scripts/add-macho-load-dylib.py"',
        '"/private/var/ngpu/lib/LsdRecoveryAsync.dylib"',
        '"lsd_source_sha256"',
        '"observer_cdhash"',
        '"cdhashes"',
        '"backboard_observer_cdhash"',
        '"backboardd"',
        '"bootstrap_cdhash"',
        '"springboard_cdhash"',
        '"springboard_observer_load_command"',
        '"lsd_bootstrap_cdhash"',
        '"lsd_recovery_cdhash"',
    ):
        require(marker in text, f"H436 addon builder missing: {marker}")
    require('("daemons/' not in text,
            "H436 must not install LaunchDaemons source files")
    require("fastboot" not in text, "build script must not touch the device")
    require("partition" not in text, "build script must not touch a partition")
    require('"/bin/sh"' not in text, "H436 must not use a shell trampoline")
    require('"/private/var/ngpu/bin/backboardd"' not in text,
            "H860 must retain the launchd job's original executable path")
    require('backboardd_job["ProgramArguments"] =' not in text,
            "H860 must not rewrite the backboardd launchd job")

    backboard = BACKBOARD_OBSERVER_SOURCE.read_text(encoding="utf-8")
    for marker in (
        'constexpr const char kService[] = "com.apple.backboard.display.services"',
        'constexpr uint32_t kTargetMessageId = 0x5b9173',
        'section("__DATA,__interpose")',
        'GSRegisterPurpleNamedPort(service)',
        'dispatch_mach_connect(channel, receive, send, checkin)',
        'header->msgh_id == kTargetMessageId',
        'dispatch_mach_mig_demux(context, subsystems, count, message)',
        'kEventRegisterEnter',
        'kEventRegisterReturn',
        'kEventConnectEnter',
        'kEventConnectReturn',
        'kEventDemuxEnter',
        'kEventDemuxReturn',
        'pthread_create(&thread, nullptr, reporter_thread, nullptr)',
        'extern "C" void _BKHIDNoteUserEventOccurredOnDisplay(void *display)',
        'record_event(kEventUserEvent, "bkhid-user-event", 0,',
    ):
        require(marker in backboard, f"H877 backboardd observer missing: {marker}")
    require('(const void *)h877_bkhid_note_user_event,' not in backboard,
            "H877 must not interpose the native BKHID user-event function")
    require('(const void *)_BKHIDNoteUserEventOccurredOnDisplay},' not in backboard,
            "H877 must not interpose the native BKHID user-event function")
    require("mach_port_kobject" not in backboard,
            "H859 must not treat mach_port_kobject as the queue association")
    require("__thread" not in backboard,
            "H859 must not reintroduce a TLS/TLV dependency")
    require("#include <dispatch/private/mach_private.h>" not in backboard,
            "H859 should not depend on mutable private dispatch headers")

    mount_patch = ADDON_MOUNT_PATCH.read_text(encoding="utf-8")
    for marker in (
        'backboardd_source[] = "/private/var/ngpu/backboardd-h860"',
        'backboardd_point[] = "/usr/libexec"',
        'MNT_RDONLY | MNT_UNION',
        '"/usr/libexec/runningboardd"',
        '"/usr/libexec/backboardd"',
        'vnode_vtype(probe) != VDIR',
        'NATIVE_H860_BACKBOARD_OVERLAY',
        'PE_parse_boot_argn("-ov"',
        'NATIVE_H861_BACKBOARD_OVERLAY',
        '*stage = 7',
        '&native_gpu_addon4_stage, &native_gpu_addon4_status',
        'lookup_traverse_union',
        'lower_mount == overlay_mount || own_mount != overlay_mount',
    ):
        require(marker in mount_patch, f"H860 overlay patch missing: {marker}")
    require("/private/var/ngpu/bin/backboardd" not in mount_patch,
            "H860 must not use the rejected owner Data launchd path")

    native_ufs = NATIVE_UFS_PROBE.read_text(encoding="utf-8")
    require("native_gpu_addon4_stage" in native_ufs and
            "native_gpu_addon4_status" in native_ufs,
            "H860 overlay state is not exported by NativeUfsProbe")
    demux_call = backboard.index(
        "const bool result = dispatch_mach_mig_demux(context, subsystems, count, message);")
    demux_call_text = "const bool result = dispatch_mach_mig_demux(context, subsystems, count, message);"
    demux_tail = backboard[demux_call + len(demux_call_text):]
    require("header->" not in demux_tail,
            "H859 must snapshot the mach header before handing it to the original demux")
    require("/dev/console" not in backboard,
            "H880 backboardd observer must not write /dev/console")
    require("STDERR_FILENO" not in backboard,
            "H880 backboardd observer must not write stderr")
    require("pipe(" not in backboard and "poll(" not in backboard,
            "H880 backboardd observer must not use pipe/poll reporting")
    require("kH877ReporterFailed" in backboard and "failure_name" in backboard,
            "H880 reporter creation failure must remain observable by thread name")

    observer = OBSERVER_SOURCE.read_text(encoding="utf-8")
    start = observer.index("static void trace_springboard_application_did_finish")
    end = observer.index("static id trace_springboard_complete_startup", start)
    did_finish = observer[start:end]
    sequence = (
        "h848_stage_mark(kH848DidFinishEnter)",
        "h848_stage_mark(kH852CalibrationEnter)",
        "h685_f_sync_calibration();",
        "h848_stage_mark(kH852CalibrationReturn)",
        "h848_stage_mark(kH852OriginalDidFinishEnter)",
        "h853_start_did_finish_sampler();",
        "gSpringBoardApplicationDidFinishLaunching",
        "h848_stage_mark(kH852OriginalDidFinishReturn)",
        "h848_stage_mark(kH848DidFinishReturn)",
    )
    positions = [did_finish.index(item) for item in sequence]
    require(positions == sorted(positions),
            "H852/H853 didFinish stage markers are not in the required order")

    constructor_start = observer.index(
        "__attribute__((constructor)) static void h481_observer_constructor")
    constructor_end = len(observer)
    constructor = observer[constructor_start:constructor_end]
    ordered_steps = (
        ("ConstructorEnterLine", 'line("event=h513_constructor_enter'),
        ("ConstructorAcceptedLine", 'line("event=h513_constructor_accepted'),
        ("SetTerminate", "std::set_terminate(trace_cxx_terminate)"),
        ("ObserverLoadedReservedLine", 'line_reserved("event=h572_observer_loaded'),
        ("FrontBoardServices", 'dlopen("/System/Library/PrivateFrameworks/FrontBoardServices.framework/FrontBoardServices"'),
        ("ManagedConfiguration", 'dlopen("/System/Library/PrivateFrameworks/ManagedConfiguration.framework/ManagedConfiguration"'),
        ("SystemStatus", 'dlopen("/System/Library/PrivateFrameworks/SystemStatus.framework/SystemStatus"'),
        ("SystemStatusServer", 'dlopen("/System/Library/PrivateFrameworks/SystemStatusServer.framework/SystemStatusServer"'),
        ("ChronoServices", 'dlopen("/System/Library/PrivateFrameworks/ChronoServices.framework/ChronoServices"'),
        ("BoardServices", 'dlopen("/System/Library/PrivateFrameworks/BoardServices.framework/BoardServices"'),
        ("ActivityKit", 'dlopen("/System/Library/Frameworks/ActivityKit.framework/ActivityKit"'),
        ("QuartzCore", 'dlopen("/System/Library/Frameworks/QuartzCore.framework/QuartzCore"'),
        ("CAEventHooks", "install_ca_event_hooks();"),
        ("CAObserverAnchor", "h672_install_ca_observer_anchor();"),
        ("GOTRebind", "install_h674_got_rebinding();"),
        ("StartupHooks", "install_h557_startup_hooks();"),
        ("NSSetUncaughtHandler", "NSSetUncaughtExceptionHandler(trace_uncaught_exception);"),
        ("FatalSignalReporters", "install_fatal_signal_reporters();"),
        ("ObserverLoadLine", 'line("observer load process=%s pid=%d build=H858'),
        ("ApplicationNotifications", "install_application_notifications();"),
        ("SceneProbe", "schedule_application_scene_probe(0);"),
        ("ReporterThread", "pthread_create(&reporter"),
    )
    sequence = []
    for step, call in ordered_steps:
        enter = f"h858_constructor_trace(kH858Step{step}, 1)"
        returned = f"h858_constructor_trace(kH858Step{step}, 2)"
        call_at = constructor.index(call)
        enter_at = constructor.index(enter)
        return_at = constructor.index(returned)
        require(enter_at < call_at < return_at,
                f"H858 constructor trace does not bracket {step}")
        sequence.extend((enter_at, call_at, return_at))
    require(sequence == sorted(sequence),
            "H858 constructor trace steps are out of execution order")
    require("h858_constructor_trace(kH858StepComplete, 2);" in constructor,
            "H858 constructor-complete marker missing")
    print("H436 SpringBoard bundle wrapper packaging gate: PASS")


if __name__ == "__main__":
    main()
