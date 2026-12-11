#!/usr/bin/env python3
"""The accelerator Metal and the stock sandbox look for, behind a device-tree switch (kebab 0068,
stage 3 step 4a; on top of 0067).

/chosen/hios-gpu-metal (u32) picks the IOAcceleratorES service the platform expert publishes:
  0 or absent  0048's KebabNoAccelerator, unchanged: the kill switch, today's CPU renderer;
  1            AGXAccelerator : IOGPU : IOAcceleratorES, with no Metal plug-in names;
  2            the same with MetalPluginName = NativeAdrenoMetal and
               MetalPluginClassName = NativeAdrenoMetalDevice.
Any other value is taken as 0; if AGXAccelerator fails to start, 0048's service is published.

The class named IOGPU is for backboardd's stock sandbox profile, whose iokit-open-user-client rule
admits a client with a service-plane ancestor that has a class named exactly IOGPU in its chain
(stage 3 step 0; owner: "Yes, use IOGPU"). No Apple code, profile or entitlement changes.

Opens: type 0x4147 (the user client's) is refused with kIOReturnNotReady until the core serves user
clients (step 4b); every other type, Apple's type 1 and houji's 0x4147xxxx markers included, with
kIOReturnUnsupported. Every open is counted without allocating (new KebabGpuAccelOpens.h, host
tested); AGXAccelerator prints its first 16 opens and the first of each other type. Console ACCEL?
(read-only) prints the record: what was published, the client's opens, each other type with its
first opener, the marker codes, and the first and last 64 markers.

usage: patch-kebab-gpu-accel.py XNU_TREE
"""
import hashlib
import sys
from pathlib import Path

ACCEL = 'iokit/Kernel/arm/KebabNoAccelerator.cpp'
ACCEL_0048_SHA256 = '661fd66936ccd42291cdbaa8cbcbad72ca9e92931a97a2ca57a200fa028d6ca3'
OPENS = 'iokit/Kernel/arm/KebabGpuAccelOpens.h'
USB = 'bsd/dev/kebab_usb.c'

ACCEL_SOURCE = r'''/* kebab 0048: an IOAcceleratorES service with no driver behind it.
 *
 * QuartzCore 20H392's CAMetalContextCreate waits, once per process, for an IOAcceleratorES
 * service to exist (300 polls 100 ms apart) before it asks Metal for a device. With no GPU
 * driver that is a 30 s stall for backboardd at boot and for each WebKit GPU process before
 * its first frame. This service ends the wait at the first poll. It names no Metal plug-in,
 * so Metal still finds no device, and it opens no user client, so OpenGL ES still fails to
 * start. The class name is the matching key, not a claim about the hardware. */
/* kebab 0068 (stage 3 step 4a): the accelerator Metal and the stock sandbox look for, behind a switch.
 *
 * /chosen/hios-gpu-metal picks the service published here:
 *   0 or absent: 0048's KebabNoAccelerator, unchanged (the kill switch: today's CPU renderer);
 *   1: AGXAccelerator, a subclass of a class named IOGPU, itself a subclass of IOAcceleratorES, with
 *      no plug-in names;
 *   2: the same with MetalPluginName = NativeAdrenoMetal and MetalPluginClassName =
 *      NativeAdrenoMetalDevice, so Metal loads /System/Library/Extensions/NativeAdrenoMetal.bundle
 *      (a missing bundle means no device).
 * Any other value is taken as 0. If AGXAccelerator does not start, 0048's service is published
 * instead, so CoreAnimation's wait still ends.
 *
 * The class named IOGPU is there for backboardd's stock sandbox profile: its iokit-open-user-client
 * rule admits a client with a service-plane ancestor that has a class named exactly IOGPU in its
 * chain (stage 3 step 0; owner: "Yes, use IOGPU"). No other class of that name exists in the
 * kernel, and no prelinked personality matches IOGPU, AGXAccelerator or IOAcceleratorES.
 *
 * Opens: type 0x4147 is the user client's (KebabGpuUserClient.h); until the core serves user
 * clients (step 4b) it is refused with kIOReturnNotReady. Every other type is refused with
 * kIOReturnUnsupported: type 1 from QuartzCore and RunningBoard (Apple's IOGPU interface), and
 * houji's 0x4147xxxx markers. Every open of either service is counted (KebabGpuAccelOpens.h)
 * under a spin lock, without allocating; AGXAccelerator prints only its first 16 opens and the
 * first open of each other type, and console ACCEL? prints the record. Nothing can be set on
 * AGXAccelerator's properties (setProperties is refused). */
#include <pexpert/arm64/board_config.h>
#if defined(KEBAB)
#include <IOKit/IOService.h>
#include <IOKit/IOLib.h>
#include <IOKit/IOLocks.h>
#include <libkern/OSAtomic.h>
#include <sys/proc.h>
#include <sys/errno.h>
#include <kern/clock.h>
#include <pexpert/device_tree.h>
#include "KebabGpuAccelOpens.h"

extern "C" int kebab_no_accelerator_start(IOService *provider);
extern "C" void kebab_gpu_accel_report(void);

/* kebab 0068: the open record, its lock, and what was published */
static IOSimpleLock *kga_lock;
static struct kga_opens kga_record;
static uint32_t kga_switch, kga_names;
static const char *kga_service = "none";
static SInt32 kga_printed;

static uint64_t
KGANowUs(void)
{
    uint64_t ns = 0;
    absolutetime_to_nanoseconds(mach_absolute_time(), &ns);
    return ns / 1000;
}

/* kebab 0068: every open counted; with `print`, the first 16 and the first of each other type printed */
static uint32_t
KGAOpen(UInt32 type, const char *service, bool print)
{
    char name[KGA_NAME];
    proc_selfname(name, sizeof(name));
    const int32_t pid = proc_selfpid();
    const uint64_t now = KGANowUs();
    uint32_t new_kind = 0, kind = KGAClassify(type);
    if (kga_lock) {
        IOSimpleLockLock(kga_lock);
        kind = KGARecord(&kga_record, type, pid, name, now, &new_kind);
        IOSimpleLockUnlock(kga_lock);
    }
    if (print && ((kga_printed < 16 && OSIncrementAtomic(&kga_printed) < 16) || new_kind)) {
        printf("KEBAB ACCEL: open by %s[%d] type %#x on %s\n", name, pid, (unsigned)type, service);
    }
    return kind;
}

static void
KGAClient(int32_t error)
{
    if (kga_lock) {
        IOSimpleLockLock(kga_lock);
        KGAClientResult(&kga_record, error);
        IOSimpleLockUnlock(kga_lock);
    }
}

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
    KGAOpen(type, "KebabNoAccelerator", false);     /* kebab 0068: counted only */
    if (OSIncrementAtomic(&logged) < 16) {
        char name[MAXCOMLEN + 1];
        proc_selfname(name, sizeof(name));
        IOLog("KEBAB NOACCEL: open by %s type %u refused\n", name, (unsigned)type);
    }
    return kIOReturnUnsupported;
}

/* kebab 0068: the class name backboardd's sandbox profile admits clients under */
class IOGPU : public IOAcceleratorES {
    OSDeclareDefaultStructors(IOGPU);
};
OSDefineMetaClassAndStructors(IOGPU, IOAcceleratorES);

class AGXAccelerator : public IOGPU {
    OSDeclareDefaultStructors(AGXAccelerator);
public:
    IOReturn newUserClient(task_t, void *, UInt32, OSDictionary *, IOUserClient **) APPLE_KEXT_OVERRIDE;
    IOReturn setProperties(OSObject *) APPLE_KEXT_OVERRIDE;
};
OSDefineMetaClassAndStructors(AGXAccelerator, IOGPU);

IOReturn
AGXAccelerator::newUserClient(task_t, void *, UInt32 type, OSDictionary *, IOUserClient **handler)
{
    if (handler) *handler = NULL;
    if (KGAOpen(type, "AGXAccelerator", true) != KGA_OPEN_CLIENT) {
        return kIOReturnUnsupported;
    }
    KGAClient(ENODEV);                  /* step 4b: the core does not serve user clients yet */
    return kIOReturnNotReady;
}

IOReturn
AGXAccelerator::setProperties(OSObject *)
{
    return kIOReturnUnsupported;
}

static uint32_t
KGASwitch(void)
{
    DTEntry entry;
    const void *data = NULL;
    unsigned int size = 0;
    uint32_t value = 0;
    if (SecureDTLookupEntry(NULL, "/chosen", &entry) == kSuccess &&
        SecureDTGetProperty(entry, "hios-gpu-metal", &data, &size) == kSuccess && data && size >= sizeof(value)) {
        memcpy(&value, data, sizeof(value));
    }
    return value;
}

/* init() done by the caller; attached, started and registered, or detached and released */
static int
KGAPublish(IOService *service, IOService *provider)
{
    if (!service->attach(provider)) { service->release(); return 0; }
    if (!service->start(provider)) { service->detach(provider); service->release(); return 0; }
    service->registerService();
    service->release();
    return 1;
}

static int
KGANoAccelerator(IOService *provider)
{
    KebabNoAccelerator *service = new KebabNoAccelerator;
    if (!service) return 0;
    if (!service->init()) { service->release(); return 0; }
    if (!KGAPublish(service, provider)) return 0;
    kga_service = "KebabNoAccelerator";
    IOLog("KEBAB NOACCEL: IOAcceleratorES service published (no Metal plug-in, no user client)\n");
    return 1;
}

static int
KGAAccelerator(IOService *provider, bool names)
{
    AGXAccelerator *service = new AGXAccelerator;
    if (!service) return 0;
    if (!service->init()) { service->release(); return 0; }
    if (names && (!service->setProperty("MetalPluginName", "NativeAdrenoMetal") ||
        !service->setProperty("MetalPluginClassName", "NativeAdrenoMetalDevice"))) {
        service->release();
        return 0;
    }
    if (!KGAPublish(service, provider)) return 0;
    kga_service = "AGXAccelerator";
    kga_names = names ? 1 : 0;
    printf("KEBAB ACCEL: AGXAccelerator (IOGPU, IOAcceleratorES) published; switch=%u names=%u\n", kga_switch,
        kga_names);
    return 1;
}

extern "C" int
kebab_no_accelerator_start(IOService *provider)
{
    if (!kga_lock) {
        kga_lock = IOSimpleLockAlloc();
    }
    kga_switch = KGASwitch();
    if (kga_switch == 1 || kga_switch == 2) {
        if (KGAAccelerator(provider, kga_switch == 2)) {
            return 1;
        }
        printf("KEBAB ACCEL: AGXAccelerator did not start; 0048's service instead\n");
    } else if (kga_switch) {
        printf("KEBAB ACCEL: hios-gpu-metal=%u unknown, taken as 0\n", kga_switch);
    }
    return KGANoAccelerator(provider);
}

/* Console ACCEL? (read-only): what was published and every open since boot */
extern "C" void
kebab_gpu_accel_report(void)
{
    auto *o = (struct kga_opens *)IOMalloc(sizeof(struct kga_opens));
    if (!o) {
        printf("KEBAB ACCEL: report; no memory\n");
        return;
    }
    memset(o, 0, sizeof(*o));
    if (kga_lock) {
        IOSimpleLockLock(kga_lock);
        memcpy(o, &kga_record, sizeof(*o));
        IOSimpleLockUnlock(kga_lock);
    }
    printf("KEBAB ACCEL: report; switch=%u service=%s names=%u opens=%llu client=%llu created=%llu refused=%llu "
        "last_error=%d markers=%llu others=%llu types=%u,%llu codes=%u,%llu\n", kga_switch, kga_service, kga_names,
        o->opens, o->clients, o->client_created, o->client_refused, o->client_last_error, o->markers, o->others,
        o->kinds, o->kinds_full, o->codes, o->codes_full);
    for (uint32_t i = 0; i < o->kinds; ++i) {
        const struct kga_kind *k = &o->kind[i];
        printf("KEBAB ACCEL: type %#x; count=%u first=%s[%d] first_ms=%llu last_ms=%llu\n", k->type, k->count,
            k->first_name, k->first_pid, k->first_us / 1000, k->last_us / 1000);
    }
    for (uint32_t i = 0; i < o->codes; i += 4) {
        char line[240];
        int n = 0;
        for (uint32_t j = i; j < o->codes && j < i + 4 && n >= 0 && n < (int)sizeof(line); ++j) {
            const struct kga_code *c = &o->code[j];
            n += snprintf(line + n, sizeof(line) - n, " %#06x*%u@%llu-%llu", c->code, c->count, c->first_us / 1000,
                c->last_us / 1000);
        }
        printf("KEBAB ACCEL: codes;%s\n", line);
    }
    for (uint32_t pass = 0; pass < 2; ++pass) {
        const uint32_t count = pass ? o->last_count : o->first_count;
        const uint32_t oldest = pass && o->last_count == KGA_TRAIL ? o->last_next : 0;
        for (uint32_t i = 0; i < count; i += 8) {
            char line[360];
            int n = 0;
            for (uint32_t j = i; j < count && j < i + 8 && n >= 0 && n < (int)sizeof(line); ++j) {
                const struct kga_mark *m = pass ? &o->last[(oldest + j) % KGA_TRAIL] : &o->first[j];
                n += snprintf(line + n, sizeof(line) - n, " %d:%#06x@%llu", m->pid, m->code, m->us / 1000);
            }
            printf("KEBAB ACCEL: markers %s;%s\n", pass ? "last" : "first", line);
        }
    }
    printf("KEBAB ACCEL: end\n");
    IOFree(o, sizeof(*o));
}
#endif
'''

OPENS_SOURCE = r'''/* SPDX-License-Identifier: MIT */
#ifndef KEBAB_GPU_ACCEL_OPENS_H
#define KEBAB_GPU_ACCEL_OPENS_H
/*
 * kebab 0068 (stage 3 step 4a): what the accelerator was asked to open. Every IOServiceOpen of the
 * IOAcceleratorES service reaches its newUserClient(); this records it without printing each one.
 * houji's AdrenoMetal reports its progress as opens of type 0x4147xxxx (about 2,200 every ~6 s once
 * it publishes), and Apple's QuartzCore and RunningBoard open AGXAccelerator with type 1.
 *
 *   - type 0x4147, the user client's: counted, and whether a client was created or why not;
 *   - type 0x4147xxxx (any other with 0x4147 in the high half), a marker: counted per code (the low
 *     16 bits; the first 64 codes kept), and the first 64 and the last 64 kept in order with the
 *     opener's pid and time;
 *   - any other type: counted per type (the first 16 types kept), with the first opener's name.
 *
 * Plain data and inline functions only: no allocation, no lock (the caller holds its own), no
 * printing. Included by KebabNoAccelerator.cpp and by the host test.
 */
#include <stdint.h>

enum {
    KGA_CLIENT_TYPE = 0x4147u,
    KGA_MARKER_HIGH = 0x4147u,
    KGA_KINDS = 16,
    KGA_CODES = 64,
    KGA_TRAIL = 64,
    KGA_NAME = 17,                      /* MAXCOMLEN + 1 */
};
enum { KGA_OPEN_CLIENT = 0, KGA_OPEN_MARKER = 1, KGA_OPEN_OTHER = 2 };

struct kga_kind {
    uint32_t type, count;
    int32_t first_pid;
    char first_name[KGA_NAME];
    uint64_t first_us, last_us;
};
struct kga_code {
    uint32_t code, count;
    uint64_t first_us, last_us;
};
struct kga_mark {
    uint64_t us;
    int32_t pid;
    uint32_t code;
};
struct kga_opens {
    uint64_t opens, clients, client_created, client_refused, markers, others, kinds_full, codes_full;
    int32_t client_last_error;
    uint32_t kinds, codes, first_count, last_next, last_count;
    struct kga_kind kind[KGA_KINDS];
    struct kga_code code[KGA_CODES];
    struct kga_mark first[KGA_TRAIL];
    struct kga_mark last[KGA_TRAIL];   /* a ring: last_next is the oldest once last_count is full */
};

static inline uint32_t
KGAClassify(uint32_t type)
{
    if (type == KGA_CLIENT_TYPE) {
        return KGA_OPEN_CLIENT;
    }
    return (type >> 16) == KGA_MARKER_HIGH ? KGA_OPEN_MARKER : KGA_OPEN_OTHER;
}

static inline void
KGAMarker(struct kga_opens *o, uint32_t code, int32_t pid, uint64_t us)
{
    const struct kga_mark m = { us, pid, code };
    ++o->markers;
    if (o->first_count < KGA_TRAIL) {
        o->first[o->first_count++] = m;
    }
    o->last[o->last_next] = m;
    o->last_next = (o->last_next + 1) % KGA_TRAIL;
    if (o->last_count < KGA_TRAIL) {
        ++o->last_count;
    }
    uint32_t i = 0;
    while (i < o->codes && o->code[i].code != code) {
        ++i;
    }
    if (i < o->codes) {
        ++o->code[i].count;
        o->code[i].last_us = us;
    } else if (o->codes < KGA_CODES) {
        struct kga_code *c = &o->code[o->codes++];
        c->code = code;
        c->count = 1;
        c->first_us = c->last_us = us;
    } else {
        ++o->codes_full;
    }
}

/* Returns 1 when `type` was seen for the first time and kept (the caller may print it) */
static inline uint32_t
KGAOther(struct kga_opens *o, uint32_t type, int32_t pid, const char *name, uint64_t us)
{
    ++o->others;
    uint32_t i = 0;
    while (i < o->kinds && o->kind[i].type != type) {
        ++i;
    }
    if (i < o->kinds) {
        ++o->kind[i].count;
        o->kind[i].last_us = us;
        return 0;
    }
    if (o->kinds >= KGA_KINDS) {
        ++o->kinds_full;
        return 0;
    }
    struct kga_kind *k = &o->kind[o->kinds++];
    k->type = type;
    k->count = 1;
    k->first_pid = pid;
    uint32_t n = 0;
    while (name && n + 1 < KGA_NAME && name[n]) {
        k->first_name[n] = name[n];
        ++n;
    }
    k->first_name[n] = 0;
    k->first_us = k->last_us = us;
    return 1;
}

/* One open, recorded; returns its class. *new_kind is 1 for an other type seen the first time. */
static inline uint32_t
KGARecord(struct kga_opens *o, uint32_t type, int32_t pid, const char *name, uint64_t us, uint32_t *new_kind)
{
    const uint32_t kind = KGAClassify(type);
    *new_kind = 0;
    ++o->opens;
    if (kind == KGA_OPEN_CLIENT) {
        ++o->clients;
    } else if (kind == KGA_OPEN_MARKER) {
        KGAMarker(o, type & 0xffffu, pid, us);
    } else {
        *new_kind = KGAOther(o, type, pid, name, us);
    }
    return kind;
}

/* The user client's open: created (0) or refused with this error */
static inline void
KGAClientResult(struct kga_opens *o, int32_t error)
{
    if (error) {
        ++o->client_refused;
        o->client_last_error = error;
    } else {
        ++o->client_created;
    }
}
#endif /* KEBAB_GPU_ACCEL_OPENS_H */
'''

USB_EDITS = [
    ('extern void kebab_battery_report(void);   /* kebab 0022 */\n',
     'extern void kebab_battery_report(void);   /* kebab 0022 */\n'
     '#define UD_GPU_ACCEL_REPORT 124u   /* kebab 0068 */\n'
     'extern void kebab_gpu_accel_report(void);   /* kebab 0068 */\n'),
    ('\t\tif (ud_command_seen(buf, received, "BATT?\\n", sizeof("BATT?\\n") - 1)) {\n'
     '\t\t\treturn UD_BATTERY_REPORT;     /* kebab 0022 */\n'
     '\t\t}\n',
     '\t\tif (ud_command_seen(buf, received, "BATT?\\n", sizeof("BATT?\\n") - 1)) {\n'
     '\t\t\treturn UD_BATTERY_REPORT;     /* kebab 0022 */\n'
     '\t\t}\n'
     '\t\tif (ud_command_seen(buf, received, "ACCEL?\\n", sizeof("ACCEL?\\n") - 1)) {\n'
     '\t\t\treturn UD_GPU_ACCEL_REPORT;   /* kebab 0068 */\n'
     '\t\t}\n'),
    ('\t} else if (command == UD_BATTERY_REPORT) {      /* kebab 0022 */\n'
     '\t\tkebab_battery_report();\n',
     '\t} else if (command == UD_BATTERY_REPORT) {      /* kebab 0022 */\n'
     '\t\tkebab_battery_report();\n'
     '\t} else if (command == UD_GPU_ACCEL_REPORT) {    /* kebab 0068: read-only, no GPU access */\n'
     '\t\tkebab_gpu_accel_report();\n'),
]


def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    tree = Path(sys.argv[1])
    accel = tree / ACCEL
    if hashlib.sha256(accel.read_bytes()).hexdigest() != ACCEL_0048_SHA256:
        raise SystemExit(f'{accel}: not 0048\'s file (already patched, or changed)')
    opens = tree / OPENS
    if opens.exists():
        raise SystemExit(f'{opens}: already exists')
    usb = tree / USB
    text = usb.read_text()
    if 'kebab 0068' in text or 'UD_GPU_ACCEL_REPORT' in text:
        raise SystemExit(f'{usb}: already patched')
    if 'kebab 0067' not in text:
        raise SystemExit(f'{usb}: 0067 is missing')
    if ' 124u' in text:
        raise SystemExit(f'{usb}: command number 124 is taken')
    for old, new in USB_EDITS:
        if text.count(old) != 1:
            raise SystemExit(f'{usb}: expected exactly one copy of:\n{old}')
        text = text.replace(old, new)
    usb.write_text(text)
    print('patched', usb)
    accel.write_text(ACCEL_SOURCE)
    print('replaced', accel)
    opens.write_text(OPENS_SOURCE)
    print('created', opens)


if __name__ == '__main__':
    main()
