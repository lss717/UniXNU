// SPDX-License-Identifier: BSD-2-Clause-Patent
/* H773: minimal link-layout probe. One function + one tag string + one counter.
 * No IOService subclass, no metaclass, no timers, no boot hooks. Nothing calls this;
 * it exists to measure whether ANY new translation unit inside the base kernel
 * (linkedit growth and possible +page shift) is sufficient to reproduce the
 * 20-35s fatal family seen with the NativeTouchSyna build (STATUS 601-603). */
#include <stdint.h>

extern "C" const char native_probe_min_tag[] = "NATIVE_PROBE_MIN_H773";
extern "C" volatile uint64_t native_probe_min_counter = 0;

extern "C" uint64_t native_probe_min_probe(void) {
    native_probe_min_counter += 1;
    return native_probe_min_counter;
}
