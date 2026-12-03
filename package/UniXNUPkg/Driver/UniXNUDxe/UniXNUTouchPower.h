/** @file
  One-shot board touch power vote before the UniXNU payload starts.

  Copyright (c) 2026, UniXNU contributors. All rights reserved.
  SPDX-License-Identifier: BSD-2-Clause-Patent
**/

#ifndef UNI_XNU_TOUCH_POWER_H_
#define UNI_XNU_TOUCH_POWER_H_

#include <Uefi.h>

VOID
EFIAPI
UniXNUTouchPowerVote (
  VOID
  );

#endif