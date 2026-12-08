#!/usr/bin/env python3
"""SpringBoard may use the software scaler, for app snapshots (kebab 0031, on top of 0030).

The app switcher shows every app but the current one as a grey card. 0030's IOKit miss table, taken
while two apps were opened and the switcher shown (run 43), has SpringBoard (and the wallpaper
extension CollectionsPoster) opening KebabSoftwareScaler (the fork's CPU stand-in for
AppleM2ScalerCSCDriver, iOS 16's IOSurfaceAccelerator ABI) and being refused, kIOReturnNotPermitted:
its ksc_authorized() admits exactly one executable, backboardd of 20H392 (UUID 70B72340-737A-3973-
8B47-4E9970F4ECB9, uid 501). SpringBoard scales its app snapshots through IOSurfaceAccelerator.

The fork limited the scaler because it looks surfaces up by global id. But the fork's IOSurface
root already lets any client look any surface up by id (selector 4), so the limit keeps SpringBoard
out without protecting a surface. Now SpringBoard of 20H392 is admitted the same way: its exact
executable UUID (E1A4FE7D-29FF-3269-B3AB-50AED40C4495, read from the 20H392 root image) and uid 501.
Nothing else changes; the open log names the process.

usage: patch-kebab-scaler-springboard.py XNU_TREE
"""
import sys
from pathlib import Path

EDITS = [
    ("""static bool
ksc_authorized(task_t task)
{
    static const uint8_t uuid[16]={0x70,0xb7,0x23,0x40,0x73,0x7a,0x39,0x73,0x8b,0x47,0x4e,0x99,0x70,0xf4,0xec,0xb9};
    if(task==TASK_NULL || task!=current_task())return false;
    proc_t p=current_proc();uint8_t actual[16]={};
    if(p==NULL || proc_task(p)!=task || kauth_cred_getuid(proc_ucred(p))!=501)return false;
    proc_getexecutableuuid(p,actual,sizeof(actual));
    return !memcmp(actual,uuid,sizeof(uuid));
}""", """static bool
ksc_authorized(task_t task)
{
    /* 20H392's backboardd (the compositor) and, kebab 0031, SpringBoard (app snapshots). */
    static const uint8_t uuid[2][16]={
        {0x70,0xb7,0x23,0x40,0x73,0x7a,0x39,0x73,0x8b,0x47,0x4e,0x99,0x70,0xf4,0xec,0xb9},
        {0xe1,0xa4,0xfe,0x7d,0x29,0xff,0x32,0x69,0xb3,0xab,0x50,0xae,0xd4,0x0c,0x44,0x95},
    };
    if(task==TASK_NULL || task!=current_task())return false;
    proc_t p=current_proc();uint8_t actual[16]={};
    if(p==NULL || proc_task(p)!=task || kauth_cred_getuid(proc_ucred(p))!=501)return false;
    proc_getexecutableuuid(p,actual,sizeof(actual));
    return !memcmp(actual,uuid[0],sizeof(actual)) || !memcmp(actual,uuid[1],sizeof(actual));
}"""),
    ("""    *out=c;IOLog("KEBAB SCALER: original backboardd CPU client opened\\n");return kIOReturnSuccess;""",
     """    char name[32];proc_selfname(name,sizeof(name));
    *out=c;IOLog("KEBAB SCALER: original %s CPU client opened\\n",name);return kIOReturnSuccess;"""),
    # the transfer log also names both pixel formats (run 44: SpringBoard's requests fail validation 2)
    ("""        IOLog("KEBAB SCALER: transfer source=%u destination=%u flags=0x%llx src=%ux%u dst=%ux%u result=0x%x completed=%llu validation=%d alpha-code=%u reserved-first=%u src-layout=%u/%u/%u/%u/%u/%u dst-layout=%u/%u/%u/%u/%u/%u\\n",
            ksc_u32(q),ksc_u32(q+4),ksc_u64(q+0x20),s?s->width:0,s?s->height:0,d?d->width:0,d?d->height:0,ret,fCompleted,validation,alpha_rejected,reserved_first,""",
     """        IOLog("KEBAB SCALER: transfer source=%u destination=%u flags=0x%llx src=%ux%u fmt 0x%08x dst=%ux%u fmt 0x%08x result=0x%x completed=%llu validation=%d alpha-code=%u reserved-first=%u src-layout=%u/%u/%u/%u/%u/%u dst-layout=%u/%u/%u/%u/%u/%u\\n",
            ksc_u32(q),ksc_u32(q+4),ksc_u64(q+0x20),s?s->width:0,s?s->height:0,s?s->pixelFormat:0,d?d->width:0,d?d->height:0,d?d->pixelFormat:0,ret,fCompleted,validation,alpha_rejected,reserved_first,"""),
]


def main():
    path = Path(sys.argv[1]) / 'iokit/Kernel/arm/KebabSoftwareScaler.cpp'
    text = path.read_text()
    if 'kebab 0031' in text:
        raise SystemExit('already patched')
    for old, new in EDITS:
        if text.count(old) != 1:
            raise SystemExit(f'{path}: expected exactly one copy of:\n{old}')
        text = text.replace(old, new)
    path.write_text(text)
    print('patched', path)


if __name__ == '__main__':
    main()
