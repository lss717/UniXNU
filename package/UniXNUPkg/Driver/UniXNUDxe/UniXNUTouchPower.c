/** @file
  Vote the OnePlus 5 S3320 touch power resource active before UniXNU starts.

  This is the single board-level power action isolated by H821/H822. The
  resource name, client type and active state are the values observed in the
  already-working DinnerABC firmware. No PMIC register is written here.
**/

#include <Uefi.h>
#include <Library/DebugLib.h>
#include <Library/UefiBootServicesTableLib.h>
#include <Library/UefiLib.h>

#include "UniXNUTouchPower.h"

//
// NpaDxe protocol used by the working OnePlus 5 firmware. The table layout is
// the one exercised by that firmware's client path: revision at +0x00,
// CreateClient at +0x10 and Request at +0x28.
//
STATIC CONST EFI_GUID  mNpaProtocolGuid = {
  0x79D6C870, 0x725E, 0x489E,
  { 0xA0, 0xA1, 0x27, 0xE7, 0xA5, 0xD0, 0xCB, 0x35 }
};

typedef struct {
  UINT64  Revision;
  VOID    *Reserved08;
  EFI_STATUS (*CreateClient) (
    const char  *Resource,
    const char  *ClientName,
    UINT32      Type,
    UINT32      Param,
    VOID        *Extra,
    VOID        **Handle
    );
  VOID    *Reserved18;
  VOID    *Reserved20;
  EFI_STATUS (*Request) (
    VOID    *Handle,
    UINT32  State
    );
} UNIXNU_NPA_PROTOCOL;

STATIC CONST CHAR8  mTouchResource[] = "/pmic/client/touch_screen";

VOID
EFIAPI
UniXNUTouchPowerVote (
  VOID
  )
{
  UNIXNU_NPA_PROTOCOL  *Npa;
  VOID                 *Client;
  EFI_STATUS           LocateStatus;
  EFI_STATUS           CreateStatus;
  EFI_STATUS           RequestStatus;

  Npa           = NULL;
  Client        = NULL;
  LocateStatus  = EFI_NOT_FOUND;
  CreateStatus  = EFI_NOT_STARTED;
  RequestStatus = EFI_NOT_STARTED;

  LocateStatus = gBS->LocateProtocol ((EFI_GUID *)&mNpaProtocolGuid, NULL, (VOID **)&Npa);
  if (!EFI_ERROR (LocateStatus) && (Npa != NULL)) {
    CreateStatus = Npa->CreateClient (
                            (const char *)mTouchResource,
                            "UniXNU",
                            0x40,
                            0,
                            NULL,
                            &Client
                            );
    if (!EFI_ERROR (CreateStatus) && (Client != NULL)) {
      RequestStatus = Npa->Request (Client, 2);
    }
  }

  Print (
    L"UniXNU touch NPA: locate=%r create=%r request=%r handle=%p resource=%a\n",
    LocateStatus,
    CreateStatus,
    RequestStatus,
    Client,
    mTouchResource
    );
  DEBUG ((
    DEBUG_INFO,
    "UniXNU touch NPA: locate=%r create=%r request=%r handle=%p resource=%a\n",
    LocateStatus,
    CreateStatus,
    RequestStatus,
    Client,
    mTouchResource
    ));
}