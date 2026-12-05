# H863: Dizi, H762 and H862 display-dispatch comparison

Date: 2026-12-05

## Fixed references

| Reference | Revision | Role |
| --- | --- | --- |
| `vildangil/UniXNU-Dizi-Ruan` | `a7a5c282b6bd721411626bb0bf02b52f2162d7b7` | Current Dizi device configuration and board-side display probe. The local snapshot and remote `main` match. |
| `UniXNU/UniXNU` | `f383c9fad229bee0e9b2161fd05c6eaf78bc858e` | Current official core main used for this comparison. Dizi's CI does not pin this checkout itself. |
| `UniXNU/GopFramebuffer` | `2bb3503f0d6206a14011abe5104448e82700f19d` | Submodule selected by core `f383c9f`; this is the actual backend for Dizi's `GopFramebuffer` component, not `drivers/NativeMobileDisplay`. |
| Dizi board half | Ruan `72cc448` | Provenance recorded by Dizi `package/LegacyDisplayProbe.cpp`; Dizi's local copy has only hardware-specific adjustments. |
| H762 `NativeMobileDisplay` | `8fcf6089c58b7ae21e3a1b7095a30eecaac7c42b` | Known successful selector 4 -> validate -> copy -> retirement path. |
| H862 `NativeMobileDisplay` | `13cffec4636c3e926463ffe97494cc30eedbd93f` | Current OP5 submodule. Its delta from H762 is diagnostics, observed-CPU/overlay handoff and touch-hook movement; it does not alter the selector wrapper, `validateSwap`, `kickSwapQueue` or retirement logic. |

## Display implementations

| Aspect | Dizi | H762 | H862 |
| --- | --- | --- | --- |
| Component selected by board | Core `GopFramebuffer`, staged by `scripts/build-gop-legacy-display.py` | OP5 `NativeMobileDisplay` | Same OP5 component as H762 |
| Original family | 21H461 `IOMobileFramebufferLegacy` | 21H461 `IOMobileFramebufferLegacy` | 21H461 `IOMobileFramebufferLegacy` |
| Vtable contract | 358 generated entries; `validateSwap` is slot 296; pre-dispatch provider gate is slot 182 | Generated OP5 binding for the same family | Same as H762 |
| Client path | Original client; no OP5 per-client vtable interposer | Interposes client slots 168/175 and logs selector calls | Same interposer |
| Validation gate | `offline-legacy-validate=1` | `offline-legacy-validate=1` | `offline-legacy-validate=1` |
| CPU presentation/retirement | `offline-legacy-cpu-present=1` | `offline-legacy-retire=1` | `offline-legacy-retire=1`; source uses the equivalent OR branch |
| 8-bit BGRA policy | Dizi text fixups 5-12, including cache `.31` offset `0x40c448` | Same policy present | Same policy present; observed applied at `3359.100358 s` |
| sRGB identity | `artwork-display-gamut=sRGB` | Present | Present in `make-cheeseburger-adt.py` |
| VSync | Dizi `vsync=60` | OP5 fork name `sheng-vsync=60`, backend parser proven equivalent | Same as H762 |
| GPU service | Deliberately absent | Deliberately absent | Deliberately absent |

## Observed selector transaction

| Observation | H762 | H862 |
| --- | --- | --- |
| backboardd | pid 56, display tid 608 | pid 57, display tid 2383 |
| Sequence | `n17 selector68 -> n18 selector4 -> n19 selector68 -> validation -> selector5` | `n17 selector68 -> n18 selector4 -> n19 selector68 -> selector5` |
| selector4 result | success, `out=1` | success, `out=1..4` across four calls |
| selector4 to selector68 | 7.037 ms | 154.909 ms |
| Validation | accepted at selector4 + 7.211 ms | zero calls through final `3696.305265 s` |
| Transfer/frame | 8,294,400 B copy, `retirement presented=1`, then stable frame loop | transfer/frame counters remain zero |

The matching call ordinals and outputs make a generic client-creation failure unlikely. Existing logs do not record the `target`, dispatch table, or `ref` received by `wrappedExternal`, so they cannot prove whether selector 4 was dispatched to `NativeLegacyDisplay` or to another provider object. The original userclient's provider field is +0xd8 and its pre-dispatch virtual slot is 182, as qualified by `scripts/audit-mobile-graphics-userclient.py`.

## H863 decision

H863 is observation-only. Extend the existing selector 4/5 row with pointer-only snapshots of client, target, dispatch, ref, provider and `native_legacy_object`, plus pid/tid/CPU, equality bits, output token and current validation/transfer/frame counters. Do not dereference the target/provider, add a thread, add a timer, or alter the call. This distinguishes these cases at the first selector event:

1. provider/target does not identify `NativeLegacyDisplay`: the family dispatched to the wrong object.
2. provider/target matches but validation remains zero: the family-side swap request path did not call the owned virtual slot.
3. validation/copy appear: the prior gap was transient and the next branch is immediately post-copy/retirement.
