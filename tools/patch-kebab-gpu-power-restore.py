#!/usr/bin/env python3
"""GPUPOWER may write our own last RPMh command back into TCS1 (kebab 0051, on top of 0050).

Run 73: with 0050 the gate passed and both CX/MX votes completed (ack_mask 3), but GPUPOWER then
restores TCS1 cmd0's message, address and data to what they were before, and the native MMIO
writer (iokit/Kernel/arm/KebabNativeGpuCxMx.h) only accepts the fork's addresses (0x30000,
0x30010, 0x42f04) and data (5, 1). Writing back our SN12 address 0x50088 was refused (EINVAL at
0xfd4), so the run was quarantined and the shared RPMh lock went dead for that boot.

Now, before the run, the native adapter reads TCS1 cmd0's message, address and data and asks the
RPMh owner (kebab_rpmh_gpu_own_command(), the same check as 0050's gate: exactly a table command,
its used_mask bit set, never ARC) whether they are its own last command. If so the writer also
accepts exactly that address and that data value; nothing else is added. The write-back never
triggers a command: CONTROL stays limited to 0/0x10000/0x1010000 and the restore writes the
before value 0x10000 (no trigger), with ENABLE 0.

usage: patch-kebab-gpu-power-restore.py XNU_TREE
"""
import sys
from pathlib import Path

EDITS = {
    'bsd/dev/KebabGpuCxMxOwner.inc': [
        ('''int kebab_rpmh_gpu_cxmx(unsigned action,const KebabGpuCxMxIo *io,const KebabGpuCxMxBinding *binding,KebabGpuCxMxRecord *out)
''', '''/* kebab 0051: the same check for the native MMIO writer, which must be able to put exactly that
 * command's address and data back when GPUPOWER restores TCS1 cmd0 after the CX/MX votes. */
int kebab_rpmh_gpu_own_command(uint32_t msgid,uint32_t addr,uint32_t data);
int kebab_rpmh_gpu_own_command(uint32_t msgid,uint32_t addr,uint32_t data)
{
 return kebab_gpu_cxmx_own_command(msgid,addr,data,__atomic_load_n(&kebab_rpmh_global_lock.used_mask,__ATOMIC_ACQUIRE));
}
int kebab_rpmh_gpu_cxmx(unsigned action,const KebabGpuCxMxIo *io,const KebabGpuCxMxBinding *binding,KebabGpuCxMxRecord *out)
'''),
    ],
    'iokit/Kernel/arm/KebabNativeGpuCxMx.h': [
        ('''struct KebabNativeCxMxAccess {uintptr_t rsc;void *cookie;int (*check)(void *);};
''', '''/* kebab 0051: own/own_addr/own_data = TCS1 cmd0's address and data before the run, when the RPMh
 * owner confirms they are its own last command; the writer may restore exactly those. */
struct KebabNativeCxMxAccess {uintptr_t rsc;void *cookie;int (*check)(void *);uint32_t own,own_addr,own_data;};
extern "C" int kebab_rpmh_gpu_own_command(uint32_t msgid,uint32_t addr,uint32_t data);
'''),
        (''' if(offset==KebabCxMxAddress && value!=0x30010 && value!=0x30000 && value!=0x42f04)return 22;
 if(offset==KebabCxMxData && value!=5 && value!=1)return 22;
''', ''' if(offset==KebabCxMxAddress && value!=0x30010 && value!=0x30000 && value!=0x42f04 && !(a->own && value==a->own_addr))return 22;
 if(offset==KebabCxMxData && value!=5 && value!=1 && !(a->own && value==a->own_data))return 22;
'''),
        (''' KebabNativeCxMxAccess access={0,cookie,check};
''', ''' KebabNativeCxMxAccess access={0,cookie,check,0,0,0};
'''),
        (''' access.rsc=rsc_map->getVirtualAddress();if(!access.rsc)goto no_memory;
 {
''', ''' access.rsc=rsc_map->getVirtualAddress();if(!access.rsc)goto no_memory;
 {
  uint32_t message=0,address=0,data=0;
  if(!kebab_native_cxmx_read(&access,KebabCxMxMsg,&message) && !kebab_native_cxmx_read(&access,KebabCxMxAddress,&address) &&
     !kebab_native_cxmx_read(&access,KebabCxMxData,&data) && kebab_rpmh_gpu_own_command(message,address,data))
   {access.own=1;access.own_addr=address;access.own_data=data;}
 }
 {
'''),
    ],
}


def main():
    tree = Path(sys.argv[1])
    texts = {}
    for name, edits in EDITS.items():
        text = (tree / name).read_text()
        if 'kebab 0051' in text:
            raise SystemExit(f'{name}: already patched')
        for old, repl in edits:
            if text.count(old) != 1:
                raise SystemExit(f'{name}: expected exactly one copy of:\n{old}')
            text = text.replace(old, repl)
        texts[name] = text
    for name, text in texts.items():
        (tree / name).write_text(text)
        print('patched', tree / name)


if __name__ == '__main__':
    main()
