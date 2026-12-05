# H866: restore the H762 logical PM baseline with bounded aliases

Date: 2026-12-05

## Offline finding

The H865 `NATIVE_H863_DISPATCH` record is not a view of the method that the
original user-client dispatches. `IOUserClient::callExternalMethod()` calls
`externalMethod(selector, args)` with the optional `dispatch`, `target`, and
`reference` parameters omitted (`IOUserClient.cpp:6695-6705`). The original
`IOUserClient::externalMethod()` then performs
`getTargetAndMethodForIndex(&object, selector)` internally
(`IOUserClient.cpp:6877-6883`). Therefore zero values in the outer wrapper are
expected and do not mean that the real dispatch target is null.

The compatibility wrapper only changes `kIOReturnUnsupported` into success and
zeros the output (`LegacyDisplayProbe.cpp:612-633`). H762 and H865 both emit the
same selector-4/5 sequence, return status zero, and produce the same nonzero
selector-4 output 1..4. Neither selector 4 nor 5 emits `client fixup` in those
windows, so H865's status is the original method's success rather than the
compatibility conversion. H762 called `NativeLegacyDisplay::validateSwap` about
7 ms after selector 4; H865 reached the same selector four times without a
validation record.

The effective NativeMobileDisplay source (H762 `8fcf608` through H865
`e39165f`) has no semantic change to `newUserClient`, the client interpose, or
the `validateSwap` callback. Its 124-line delta is the H863 marker plus the
H776 CPU/retirement observers. The relevant board regression is later:
H762's board has `offline-legacy-pm=1`, while H830 removed it to make room for
the eight-core self-IPI argument. In the current provider `logicalPM` is set
only when that argument is enabled (`NativeLegacyDisplay.cpp:652-669`), and
both `kickOnce()` and `validateSwap()` require it
(`NativeLegacyDisplay.cpp:757-760,1029-1074`). Dizi also ships
`offline-legacy-pm=1`, uses the same inherited user client, and satisfies the
same provider callback.

## H866 change

H866 keeps all verified eight-core, USB, HID, Data, boot-image, observer, and
selection behavior. It restores the H762 logical-PM baseline with the short
license plate `-lpm`, and replaces the phase spelling with equivalent `-lp=4`
so the complete command line plus DarwinBoot's `zap-base` remains within the
1024-byte buffer. The long names remain accepted for existing configurations.

No generic probe is added. The existing `NATIVE_H863_DISPATCH` records identify
the selector call, and the pre-existing `NATIVE_LEGACY: swap validate` record
will identify the provider callback. A successful H866 run must show validation
after the next selector 4; if it does not, the remaining downstream question is
the actual `getTargetAndMethodForIndex()` method/object tuple, not the outer
wrapper arguments.
