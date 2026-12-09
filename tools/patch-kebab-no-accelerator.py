#!/usr/bin/env python3
"""An IOAcceleratorES service with no driver behind it (kebab 0048, on top of 0047).

CoreAnimation waits for the GPU driver before it asks Metal for a device. In QuartzCore 20H392,
CAMetalContextCreate runs a dispatch_once block that polls
IOServiceGetMatchingServices(IOServiceMatching("IOAcceleratorES")) every 100 ms (usleep 0x186a0),
at most 300 times, and only then calls MTLCreateSystemDefaultDevice. This phone has no GPU driver,
so every process that draws through CoreAnimation's accelerated path loses 30 s the first time:
backboardd at boot, and each new WebKit GPU process before Safari's first frame (the black page,
run 66 and run 69). The IOMISS table showed both: `find-all ProviderClass:IOAcceleratorES x302`.

This patch publishes one registered service of class KebabNoAccelerator, a subclass of a class
named IOAcceleratorES, attached to the platform expert next to the CPU scaler. The class name is
the matching key, not a claim about the hardware. It has:
  - no MetalPluginName, so Metal's MTLRegisterDevices skips it (getMetalPluginClassForService
    returns nil when the property is missing) and MTLCreateSystemDefaultDevice still returns nil;
  - no user client: every open is refused with kIOReturnUnsupported, so OpenGL ES's eagl_init,
    which hands the service to GLEngine, still ends in "no GL".
The first 16 opens are logged with the process name.

usage: patch-kebab-no-accelerator.py XNU_TREE
"""
import sys
from pathlib import Path

SOURCE = r'''/* kebab 0048: an IOAcceleratorES service with no driver behind it.
 *
 * QuartzCore 20H392's CAMetalContextCreate waits, once per process, for an IOAcceleratorES
 * service to exist (300 polls 100 ms apart) before it asks Metal for a device. With no GPU
 * driver that is a 30 s stall for backboardd at boot and for each WebKit GPU process before
 * its first frame. This service ends the wait at the first poll. It names no Metal plug-in,
 * so Metal still finds no device, and it opens no user client, so OpenGL ES still fails to
 * start. The class name is the matching key, not a claim about the hardware. */
#include <pexpert/arm64/board_config.h>
#if defined(KEBAB)
#include <IOKit/IOService.h>
#include <IOKit/IOLib.h>
#include <libkern/OSAtomic.h>
#include <sys/proc.h>

extern "C" int kebab_no_accelerator_start(IOService *provider);

class IOAcceleratorES : public IOService {
    OSDeclareDefaultStructors(IOAcceleratorES);
};
OSDefineMetaClassAndStructors(IOAcceleratorES, IOService);

class KebabNoAccelerator : public IOAcceleratorES {
    OSDeclareDefaultStructors(KebabNoAccelerator);
public:
    IOReturn newUserClient(task_t, void *, UInt32, OSDictionary *, IOUserClient **) APPLE_KEXT_OVERRIDE;
};
OSDefineMetaClassAndStructors(KebabNoAccelerator, IOAcceleratorES);

IOReturn
KebabNoAccelerator::newUserClient(task_t, void *, UInt32 type, OSDictionary *, IOUserClient **handler)
{
    static SInt32 logged;
    if (handler) *handler = NULL;
    if (OSIncrementAtomic(&logged) < 16) {
        char name[MAXCOMLEN + 1];
        proc_selfname(name, sizeof(name));
        IOLog("KEBAB NOACCEL: open by %s type %u refused\n", name, (unsigned)type);
    }
    return kIOReturnUnsupported;
}

extern "C" int
kebab_no_accelerator_start(IOService *provider)
{
    KebabNoAccelerator *service = new KebabNoAccelerator;
    if (!service) return 0;
    if (!service->init() || !service->attach(provider)) { service->release(); return 0; }
    if (!service->start(provider)) { service->detach(provider); service->release(); return 0; }
    service->registerService();
    IOLog("KEBAB NOACCEL: IOAcceleratorES service published (no Metal plug-in, no user client)\n");
    service->release();
    return 1;
}
#endif
'''

EDITS = {
    'iokit/conf/files.arm64': [
        ('iokit/Kernel/arm/KebabSoftwareScaler.cpp                       optional iokitcpp\n',
         'iokit/Kernel/arm/KebabSoftwareScaler.cpp                       optional iokitcpp\n'
         'iokit/Kernel/arm/KebabNoAccelerator.cpp                        optional iokitcpp\n'),
    ],
    'iokit/Kernel/arm/KebabPlatformExpert.cpp': [
        ('extern "C" int kebab_scaler_start(IOService *provider);\n',
         'extern "C" int kebab_scaler_start(IOService *provider);\n'
         'extern "C" int kebab_no_accelerator_start(IOService *provider);   /* kebab 0048 */\n'),
        ('\tif (!kebab_scaler_start(this)) IOLog("KEBAB SCALER: CPU service start failed\\n");\n',
         '\tif (!kebab_scaler_start(this)) IOLog("KEBAB SCALER: CPU service start failed\\n");\n'
         '\t/* kebab 0048: end CoreAnimation\'s 30 s wait for a GPU driver (there is none) at once. */\n'
         '\tif (!kebab_no_accelerator_start(this)) IOLog("KEBAB NOACCEL: start failed\\n");\n'),
    ],
}

NEW_FILE = 'iokit/Kernel/arm/KebabNoAccelerator.cpp'


def main():
    tree = Path(sys.argv[1])
    new = tree / NEW_FILE
    if new.exists():
        raise SystemExit(f'{new}: already exists')
    texts = {}
    for name, edits in EDITS.items():
        text = (tree / name).read_text()
        if 'kebab_no_accelerator' in text or 'KebabNoAccelerator' in text:
            raise SystemExit(f'{name}: already patched')
        for old, repl in edits:
            if text.count(old) != 1:
                raise SystemExit(f'{name}: expected exactly one copy of:\n{old}')
            text = text.replace(old, repl)
        texts[name] = text
    for name, text in texts.items():
        (tree / name).write_text(text)
        print('patched', tree / name)
    new.write_text(SOURCE)
    print('created', new)


if __name__ == '__main__':
    main()
