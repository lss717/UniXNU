# H852 observer constructor offline analysis

> Superseded in part by the H851 persistent-log pull in
> `H851-persistent-log-retrieval-20261204.json`. The ring advanced past
> constructor completion to `H848S-00000401` by `634.340036 s` and later to
> `H848S-000004c7`. Constructor milestones are no longer the primary blocker;
> the remaining observable boundary is inside the application-did-finish phase.

## H851 evidence boundary

- H851 observed `SpringBoard` exec at device time `139.874771 s` and the observer path MACF deny at `139.937510 s`.
- Stage exporter missed SpringBoard at `149.056178/209.553150/270.049316/330.399530/392.377152 s`.
- The first positive stage record was `452.981759 s`: `pid=27 stage=H848S-00000001`.
- Capture continued to `490.865897 s`; the next nominal stage observation would have been approximately `513 s` and is outside the saved window.
- Therefore the only defensible timing statement is that bit 0 became visible in `(392.377152, 452.981759]`. Absence of the hook bits at the latter sample does not prove that construction is permanently blocked.
- The direct `h851_observer_image_enter` and `h513_constructor_enter` text was lost from the rotated console stream. This does not contradict the positive stage worker: bit 0 is set from inside `h481_observer_constructor` after its process filter.

## Actual call order after bit 0

Source: `drivers/NativeMetal/SpringBoardSceneObserver.mm`.

| Order | Call / condition | Line | Blocking or synchronization boundary |
|---:|---|---:|---|
| 0 | `h848_stage_mark(kH848ObserverLoaded)`; release atomic | 169-172, 199-205 | Publishes bit 0; worker reads the mask with acquire once per second |
| 1 | `pthread_create` + `pthread_detach` for the existing stage worker | 202-205 | Worker creation; H851 proves it succeeded |
| 2 | `line("event=h513_constructor_enter")` | 3552 | First call after bit 0; `line()` reaches `/dev/console` and `connect_accelerator()` |
| 3 | `line("event=h513_constructor_accepted")` | 3554 | Same logging path |
| 4 | `std::set_terminate(trace_cxx_terminate)` | 3556 | Not an explicit lock in observer code |
| 5 | `line_reserved("event=h572_observer_loaded")` | 3557 | Same `emit_internal()` path as ordinary `line()` |
| 6-13 | Eight `dlopen(..., RTLD_NOW)` calls | 3559-3573 | Dyld loader lock and dependent-library constructors; return values are intentionally ignored |
| 14 | `install_ca_event_hooks()` | 3574 | ObjC class realization, method-table mutation, and one synchronous `[CATransaction flush]` |
| 15 | `h672_install_ca_observer_anchor()` | 3575 | dyld image enumeration; no explicit lock in observer code |
| 16 | `install_h674_got_rebinding()` | 3576 | H717 feature switch returns immediately after one reserved log line |
| 17 | `install_h557_startup_hooks()` | 3577 | `pthread_key_create`, more ObjC class lookups and method mutations |
| 18 | Existing hook-installed bits | 3015-3016 | Set only if the `BKSSystemShellService` and `NSXPCConnection` method installs both succeed |
| 19 | `NSSetUncaughtExceptionHandler` and signal reporters | 3578-3579 | Additional runtime initialization after the two hook bits |
| 20 | Formal `observer load` line and later notification/probe setup | 3580-3590 | Full constructor completion |

`emit_internal()` opens `/dev/console`, then calls `connect_accelerator()` (`1497-1525`). When `gConnection` is zero, `connect_accelerator()` performs an IORegistry lookup/open and may probe up to 256 selectors synchronously (`1089-1106`). The priority-101 marker must already have completed that logging path before bit 0 can be set, but later calls can still block or take a different path.

`install_ca_event_hooks()` performs numerous `NSClassFromString` lookups, `class_getInstanceMethod`/`class_getClassMethod`, and `method_setImplementation` calls (`2821-2840`, `2843-3002`). It also sends `[CATransaction flush]` synchronously at `2878-2882`. These can enter ObjC runtime realization/initialization and runtime locks even though this source has no explicit `dispatch_once`, `NSLock`, or `os_unfair_lock`.

`install_h557_startup_hooks()` creates the pthread key and resolves/logs/hooks `BKSSystemShellService` and `NSXPCConnection` (`3004-3016`). The low stage bits `0x400/0x800` mean only that the corresponding installations returned true. Their absence therefore conflates: not reached, class/method lookup failed, and blocked inside the runtime operation.

## Stage visibility

- `h848_stage_mark()` uses `__atomic_fetch_or(..., __ATOMIC_RELEASE)` and the worker uses `__atomic_load_n(..., __ATOMIC_ACQUIRE)`; this part is coherent.
- The worker recomputes the thread name once per second. `native_h848_stage_collect()` copies that name under the task lock. The observed name can therefore lag the mask by at least the worker's one-second refresh cadence.
- The independent exporter calls `native_h848_stage_sample()` only every 60 seconds (`NativeUfsProbe.cpp:1063-1072`). A 15-second construction interval can complete entirely between two stage records.
- A console line is not a durable stage publication. H851 already demonstrates that mapping/constructor progress can exist while its direct text disappears from the ring.

## Historical successful constructor timing

The early SpringBoard pid27 lifecycle consistently reached hook installation in roughly 14-15 seconds:

| Round | Constructor | CA event hooks | Bit 10/11 hook equivalent | Observer load |
|---|---:|---:|---:|---:|
| H751 | `248.724133` | `259.654930` | `261.365138` | `262.881867` |
| H753 | `248.089400` | `257.358377` | `261.327380` | `263.097535` |
| H754 | `250.531738` | `262.141178` | `263.969950` | `265.934038` |
| H735l / initial pid27 | `245.452388` | `256.575747` | `258.343517` | `260.177330` |

These historical logs establish the expected duration but cannot identify the H851 blocking call because the existing mask records only bit 0 before the final hook bits.

## Minimal H852 design

- Keep `native_sb_pc_sample_instance()` disabled by default. Do not restore task/thread stack walking.
- Reuse the existing `H848S-` worker and its one-second refresh loop. Do not create another thread.
- Partition the existing 32-bit mask into the lower persistent bits and a 16-bit current milestone stored in the upper half. Update the milestone with an atomic compare/exchange that preserves the lower stage bits. The displayed name remains `H848S-%08x`.
- Mark every potentially blocking boundary before entering it, then immediately replace it with the next milestone only after return. This makes a blocked call visible rather than merely recording completed calls.
- Cover the first post-bit-0 `line()` calls, `set_terminate`, `line_reserved`, each of the eight `dlopen` calls, CA hook class lookup, CA hook installation/control flush, h672, h674, `pthread_key_create`, BKS/NSXPC class lookups, and the two startup hook attempts. Existing hook bits remain unchanged.
- Have the existing BKS exporter inspect the worker every 10 seconds but emit only when the observed milestone/bitmap changes, plus one 60-second heartbeat. This is bounded to the number of milestones and catches a 14-15-second construction path without flooding or adding a thread.
- Acceptance order: bit 0/worker seen, milestone advances through loader and CA phases, hook bits 10/11 emitted, then `event=h848_stage_hooks`. If the milestone stops changing, inspect that exact call's implementation and waiters next; never infer a permanent stall from one missing bit sample.

## Device boundary

At the last read-only check the local workstation still saw only CDC `COM8`; ADB and Fastboot were absent, no capture/decoder remained, and the one UXC1 write attempt had timed out without an ACK. No further serial write or boot was performed. A physical reset remains required before H852 can be tested.

## Persistent-log revision

The later H851 ring proves that constructor and startup-hook installation completed. The revised H852 should therefore keep the existing worker and bitmap but move its new bits from the constructor loaders to the application-did-finish wrapper:

- Keep the existing `kH848DidFinishEnter` bit at entry.
- Add one bit immediately after `h685_f_sync_calibration()` returns, before the original `applicationDidFinishLaunching:` call.
- Keep the existing `kH848DidFinishReturn` bit after the original call returns.
- Inspect the worker every 10 seconds and emit only on a mask/name change, with one 60-second heartbeat.

This single boundary distinguishes: blocked inside the calibration request, calibration returned but the original delegate call remains blocked, or both returned. No constructor milestones, new threads, or unsafe PC samples are needed.
