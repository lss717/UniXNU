# H865: bounded wait-while-equals32 timeout detail

Date: 2026-12-05

## Evidence from H864

The actual debugger marker was recorded at `2973.293062 s` with
`op=3` (`DBOP_PANIC`), tid 9637 on CPU 1. Exact-kernel mapping made the
panic-format pointer resolve to `wait_while_equals32[%p] timeout ... current
value: 0x%08x` at `osfmk/kern/locks.c:604-607`. The H864 marker deliberately
did not dereference panic varargs, so the address, expected/current values and
the external caller remain unknown.

The earlier `op=1` record at `2173.134611 s` is a normal
`DBOP_STACKSHOT`, not a panic.

## Change

H865 stores only two scalars in per-CPU storage when
`hw_wait_while_equals32()` begins waiting: the return address of its caller and
the expected 32-bit value. If the existing policy reaches
`hw_wait_while_equals32_panic()`, it emits one
`NATIVE_H865_LOCK_TIMEOUT` record immediately before the existing `panic()`.

The record contains:

- watched lock address and expected value;
- value observed at the timeout;
- elapsed, start, current and configured timeout ticks;
- external caller and timeout-callback return address;
- current thread pointer, tid and CPU.

This covers the missing scalar evidence without TLS, allocation, stack walking,
the disabled PC sampler, persistent I/O, or a new thread/timer. It does not
change the lock decision or panic path. The H864 marker remains enabled so the
same transaction records both the lock timeout snapshot and debugger entry.

## Acceptance

If the H864-style reset recurs, the final `NATIVE_H865_LOCK_TIMEOUT` must precede
the H864 `DBOP_PANIC` marker. Map `lock`, `caller` and `callback_lr` against the
exact H865 kernel and inspect the waiting value against its owner/bit layout.
If the timeout log is absent while H864 panic recurs, the terminal path did not
reach this callback and the next step must instrument one earlier stage.

No selector or first-frame conclusion follows from a pre-selector panic.
