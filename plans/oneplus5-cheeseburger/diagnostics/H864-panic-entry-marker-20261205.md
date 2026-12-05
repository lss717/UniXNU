# H864: bounded debugger-entry identity marker

Date: 2026-12-05

## Problem

H863 reached SpringBoard `H848S-000374d7-C202`, delivered `0x9d0a`, then reset at device time `2984.638713 s` before the display selector window. The final sequence contained seven `cpu_signal failed in DebuggerXCallEnter` lines followed by `ArmDTPlatform: restart type=4 via PSCI SYSTEM_RESET`. Type 4 is `kPEPanicRestartCPU`.

The serial stream did not contain `NATIVE_PANIC`, `NATIVE_PANIC_STR`, a panic caller or a faulting PC. `panic_trap_to_debugger()` only runs the H117/H151 panic flush when `get_preemption_level() == 0`; therefore the existing on-disk panic marker cannot explain a debugger path that enters with preemption disabled. Calling it unconditionally would deadlock or recursively panic.

## Change

Add one `kprintf` at the start of `handle_debugger_trap()`, before `DebuggerLock()` and `DebuggerHaltOtherCores()`. It records only scalar state already stored for the debugger operation:

- debugger op, panic flag, entry count and sync-failure flag;
- panic caller address, current thread tid, CPU and exception/code/subcode;
- saved-state PC from the trap context;
- saved-state pointer and the non-dereferenced message/panic-format pointers.

The marker performs no allocation, lock, storage write, stack walk or format-argument dereference. Address pointers can be mapped with the exact H864 kernel. It introduces no new thread/timer and does not alter the panic decision.

## Acceptance

If the H863-style reset recurs, the stream must contain `NATIVE_H864_DEBUGGER` before the CPU signal failures. Offline map `caller`, `pc`, `msg` and `panic_fmt` against the matching kernel to identify the first failing caller. If this marker is absent, the CPU-stop output path itself is not reachable early enough and the next step must use a lock-free RAM/console channel. Do not infer the panic cause from the final reset line alone.
