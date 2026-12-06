#!/usr/bin/env python3
"""Add the UFS HALIOMMU domain setup to DarwinBoot.c (UniXNU-fw DarwinBootPkg).

The XNU UFS driver (bsd/dev/kebab_ufs.c) reuses the UFS link the bootloader left
up, but its first DMA faults (SError, then a Qualcomm crash dump, Phase 5 boot 0b)
unless the vendor HALIOMMU has given the UFS streams a domain. GFander's
kebab-UEFI does this in BootManagerLib XnuUfsIommuSetup; yecw's uefi-kebab, which
this build follows, does not. This adds the same calls just before DarwinBoot's
ExitBootServices and prints their results as a HANDOFF line on the panel.

usage: patch-darwinboot-ufs-iommu.py path/to/DarwinBoot.c
"""
import sys
from pathlib import Path

HELPER = r'''//
// kebab: the XNU UFS driver (bsd/dev/kebab_ufs.c) reuses the link the bootloader
// left up, but its first DMA faults (SError, then a Qualcomm crash dump) unless the
// vendor HALIOMMU has given the UFS streams a domain: otherwise S2CR stays at
// TRANSLATE with a context bank whose stage 1 is disabled. These are the calls of
// GFander's kebab-UEFI XnuUfsIommuSetup (SiliciumPkg BootManagerLib/BootManager.c):
// create a domain, configure mode 0, attach \_SB_.UFS0 ARIDs 0x00 and 0x10.
// Results stay in mKebabIommu (0xDEAD = step not reached) for the HANDOFF lines.
//
STATIC EFI_GUID  mKebabHalIommuGuid = { 0x54B6D3B4, 0x5D33, 0x4F91, { 0x86, 0x00, 0x6C, 0x41, 0xD5, 0xDE, 0xB1, 0x9A } };

typedef EFI_STATUS (EFIAPI *KEBAB_HAL_GET_OPS)(VOID ***Ops);
typedef EFI_STATUS (EFIAPI *KEBAB_HAL_CREATE)(VOID **Dom);
typedef EFI_STATUS (EFIAPI *KEBAB_HAL_CONFIG)(VOID *Dom, UINT32 Mode);
typedef EFI_STATUS (EFIAPI *KEBAB_HAL_ATTACH)(VOID *Dom, CHAR8 *Name, UINT32 Arid, UINT32 Arg);

STATIC EFI_STATUS  mKebabIommu[6] = { 0xDEAD, 0xDEAD, 0xDEAD, 0xDEAD, 0xDEAD, 0xDEAD };

STATIC
VOID
KebabUfsIommuSetup (
  VOID
  )
{
  VOID  *Iface = NULL;
  VOID  **Ops  = NULL;
  VOID  *Dom   = NULL;

  mKebabIommu[0] = gBS->LocateProtocol (&mKebabHalIommuGuid, NULL, &Iface);
  if (EFI_ERROR (mKebabIommu[0]) || (Iface == NULL)) {
    return;
  }
  mKebabIommu[1] = ((KEBAB_HAL_GET_OPS)((VOID **)Iface)[1])(&Ops);
  if (EFI_ERROR (mKebabIommu[1]) || (Ops == NULL)) {
    return;
  }
  mKebabIommu[2] = ((KEBAB_HAL_CREATE)Ops[0])(&Dom);
  if (EFI_ERROR (mKebabIommu[2]) || (Dom == NULL)) {
    return;
  }
  mKebabIommu[3] = ((KEBAB_HAL_CONFIG)Ops[8])(Dom, 0);
  mKebabIommu[4] = ((KEBAB_HAL_ATTACH)Ops[2])(Dom, "\\_SB_.UFS0", 0x00, 0);
  mKebabIommu[5] = ((KEBAB_HAL_ATTACH)Ops[2])(Dom, "\\_SB_.UFS0", 0x10, 0);
}

'''

FORM_FEED = '  DEBUG ((DEBUG_ERROR, "\\f\\n\\n\\n\\n\\n\\n\\n\\n\\n\\n"));\n'
VIDEO = '  DEBUG ((DEBUG_ERROR, "HANDOFF video 0x%lx row %lu %lux%lu\\n", Video[0], Video[2], Video[3], Video[4]));\n'
RESULT = ('  DEBUG ((DEBUG_ERROR, "HANDOFF ufs-iommu locate %lx ops %lx create %lx mode0 %lx arid00 %lx arid10 %lx\\n",\n'
          '          (UINT64)mKebabIommu[0], (UINT64)mKebabIommu[1], (UINT64)mKebabIommu[2],\n'
          '          (UINT64)mKebabIommu[3], (UINT64)mKebabIommu[4], (UINT64)mKebabIommu[5]));\n')


def main():
    path = Path(sys.argv[1])
    text = path.read_text()
    if 'KebabUfsIommuSetup' in text:
        raise SystemExit('already patched')
    exit_call = text.index('gBS->ExitBootServices (mImage, Key)')
    start = text.rfind('\nSTATIC\nEFI_STATUS\n', 0, exit_call) + 1
    if start <= 0:
        raise SystemExit('cannot find the function that calls ExitBootServices')
    for needle in (FORM_FEED, VIDEO):
        if text.count(needle) != 1:
            raise SystemExit(f'expected exactly one {needle.strip()!r}')
    text = text[:start] + HELPER + text[start:]
    text = text.replace(FORM_FEED, '  KebabUfsIommuSetup ();\n' + FORM_FEED, 1)
    text = text.replace(VIDEO, VIDEO + RESULT, 1)
    path.write_text(text)
    print('patched', path)


if __name__ == '__main__':
    main()
