#!/usr/bin/env python3
"""The ZAP buffers come from one fixed low-memory hole instead of a DarwinBoot claim (kebab 0052).

The fork's LOWDMA chain wants a DarwinBoot loader to allocate 516 pages of EFI loader data below
4 GiB and hand XNU a claim (boot-args page + 0x380), an ADT policy and an owner-manifest
measurement. That loader is not available, and on our boots the capture reports ABSENT: the
boot-args page and the ADT walk pass, the ADT has no policy and the claim is all zero.

0052 replaces only that producer. Where the capture used to stop at ABSENT (no policy, empty
claim), it now describes one fixed region: 516 pages at 0x99000000, the 1 MiB image at 0x99000000
and the 16 KiB metadata at 0x99100000, inside the hole [0x98700000, 0x9bc00000) that no entry of
Mu-Silicium's memory map, no Android reservation and nothing XNU maps uses (PLAN, Phase 10). The
capture refuses the region if it overlaps XNU's RAM, a loader-owned bank, the framebuffer or the
bootstrap NC block, or, when a loader memory map is handed over, any record of it. The receipt is
KLDC_FIXED_RETAINED with flags CAPTURED|RANGE|RETAINED|FIXED_REGION; it claims no loader binding
and no measurement.

LOWDMANC, ZAPAUTH's preflight and the PAS13 resource probe accept exactly that receipt (state,
result, flags and the three fixed addresses) where they accepted the loader's measured one; all
their other bounds, alignment, mapping and ownership checks stay. LOWDMANC, LOWDMARW and ZAPSTAGE
are otherwise unchanged.

ZAPSTAGE's metadata pin becomes this phone's a650_zap.mdt (6,860 B, SHA-256 dc4cd6a3...); the
load segment pin (a415e545..., this phone's .b02) is unchanged.

Nothing here runs at boot beyond the capture's arithmetic: no memory in the region is touched
until LOWDMANC maps it and LOWDMARW tests it, each its own console command.

usage: patch-kebab-zap-fixed-region.py XNU_TREE
"""
import sys
from pathlib import Path

OLD_METADATA_SHA = '0xe2,0xde,0xf9,0xeb,0x44,0x84,0x66,0xbd,0xc3,0x45,0x57,0x3d,0x53,0x11,0x2e,0xcf,0x1f,0x22,0xca,0x24,0x5e,0xb8,0xd2,0xa2,0x90,0x3e,0xcd,0xa7,0x8e,0x43,0x1b,0x85'
NEW_METADATA_HEX = 'dc4cd6a39bd75d3f032310573bbf3b7ea484cdeac40aae9eec707a86d595fd90'
NEW_METADATA_SHA = ','.join('0x' + NEW_METADATA_HEX[i:i + 2] for i in range(0, 64, 2))

EDITS = {
    'osfmk/kern/kebab_low_dma.h': [
        (''' KLDC_RANGE_UNMEASURED, KLDC_CRYPTO_NOT_READY, KLDC_CAPTURE_NOT_RUN, KLDC_MEASUREMENT_NOT_READY };
''', ''' KLDC_RANGE_UNMEASURED, KLDC_CRYPTO_NOT_READY, KLDC_CAPTURE_NOT_RUN, KLDC_MEASUREMENT_NOT_READY,
 KLDC_FIXED_RETAINED /* kebab 0052 */ };
'''),
        (''' KLDC_F_NC_MAPPED=64u, KLDC_F_PAS_READY=128u, KLDC_F_CURRENT_TREE=256u, KLDC_F_KERNEL_SEED_WIPE=512u };
''', ''' KLDC_F_NC_MAPPED=64u, KLDC_F_PAS_READY=128u, KLDC_F_CURRENT_TREE=256u, KLDC_F_KERNEL_SEED_WIPE=512u,
 KLDC_F_FIXED_REGION=1024u /* kebab 0052 */ };
'''),
        ('''#ifdef __cplusplus
extern "C" {
#endif
struct boot_args;
''', '''/* kebab 0052: no DarwinBoot loader claim on this port. With no ADT policy and an empty claim the
 * capture describes this one fixed region instead: 516 pages at 0x99000000 inside the hole
 * [0x98700000, 0x9bc00000) that no Mu-Silicium memory-map entry, Android reservation or XNU
 * mapping uses. The receipt carries no loader binding and no measurement flags. */
#define KEBAB_LOW_DMA_FIXED_RAW 0x99000000ULL
#define KEBAB_LOW_DMA_FIXED_RAW_BYTES 0x204000ULL
#define KEBAB_LOW_DMA_FIXED_IMAGE 0x99000000ULL
#define KEBAB_LOW_DMA_FIXED_METADATA 0x99100000ULL
#define KEBAB_LOW_DMA_FIXED_HOLE_START 0x98700000ULL
#define KEBAB_LOW_DMA_FIXED_HOLE_END 0x9bc00000ULL
#define KEBAB_LOW_DMA_FIXED_FLAGS (KLDC_F_CAPTURED|KLDC_F_RANGE|KLDC_F_RETAINED|KLDC_F_FIXED_REGION)
/* What LOWDMANC, ZAPAUTH and the PAS13 probe accept in place of the loader's measured receipt. */
#define KEBAB_LOW_DMA_FIXED_RECEIPT(o) ((o).state==KLDC_DONE && (o).result==KLDC_FIXED_RETAINED && \\
 (o).flags==KEBAB_LOW_DMA_FIXED_FLAGS && (o).raw==KEBAB_LOW_DMA_FIXED_RAW && \\
 (o).raw_bytes==KEBAB_LOW_DMA_FIXED_RAW_BYTES && (o).image==KEBAB_LOW_DMA_FIXED_IMAGE && \\
 (o).image_bytes==0x100000ULL && (o).metadata==KEBAB_LOW_DMA_FIXED_METADATA && (o).metadata_bytes==0x4000ULL)
#ifdef __cplusplus
extern "C" {
#endif
struct boot_args;
'''),
    ],
    'osfmk/kern/KebabLowDmaConsumerCore.h': [
        ('''static inline unsigned KldcCapture(KldcCaptured *c,const KldcBootView *b,const void *args_page,
''', '''/* kebab 0052: the fixed region, checked against everything the boot hands XNU. */
typedef char kldc_fixed_layout[(KEBAB_LOW_DMA_FIXED_RAW==KEBAB_LOW_DMA_FIXED_IMAGE &&
 !(KEBAB_LOW_DMA_FIXED_IMAGE&0xfffffULL) && KEBAB_LOW_DMA_FIXED_METADATA==KEBAB_LOW_DMA_FIXED_IMAGE+KLD_IMAGE_BYTES &&
 KEBAB_LOW_DMA_FIXED_RAW_BYTES==KLD_RAW_BYTES &&
 KEBAB_LOW_DMA_FIXED_METADATA+KLD_METADATA_BYTES<=KEBAB_LOW_DMA_FIXED_RAW+KLD_RAW_BYTES &&
 KEBAB_LOW_DMA_FIXED_RAW>=KEBAB_LOW_DMA_FIXED_HOLE_START &&
 KEBAB_LOW_DMA_FIXED_RAW+KLD_RAW_BYTES<=KEBAB_LOW_DMA_FIXED_HOLE_END &&
 KEBAB_LOW_DMA_FIXED_HOLE_END<=0x100000000ULL)?1:-1];
static inline unsigned KldcCaptureFixed(KldcCaptured *c,const KldcBootView *b,
 const KebabLowDmaMap *map,uint32_t count,const KebabLowDmaRange *owned,uint32_t owned_count)
{
 struct kebab_low_dma_observation *o=&c->observation;
 const uint64_t raw=KEBAB_LOW_DMA_FIXED_RAW,raw_bytes=KEBAB_LOW_DMA_FIXED_RAW_BYTES;
 __builtin_memset(o->loader_sha256,0,32); /* no loader is bound */
 o->flags|=KLDC_F_FIXED_REGION;
 o->raw=raw;o->raw_bytes=raw_bytes;o->image=KEBAB_LOW_DMA_FIXED_IMAGE;o->image_bytes=KLD_IMAGE_BYTES;
 o->metadata=KEBAB_LOW_DMA_FIXED_METADATA;o->metadata_bytes=KLD_METADATA_BYTES;
 /* A loader memory map exists only with a valid KEBMMAP1 handoff (status 3). */
 if(owned_count>16 || (owned_count && !owned) || (b->kbm_status!=3 && (count || owned_count)) ||
    (b->kbm_status==3 && (!map || !count || count>512 || !kld_map_valid(map,count)))) {
  o->result=KLDC_BAD_MAP;return o->result;
 }
 o->efi_records=count;o->managed_banks=owned_count;
 /* Any loader record over the region means the firmware knows that RAM and may hand it out. */
 for(uint32_t i=0;i<count;i++)
  if(raw<map[i].physical+map[i].bytes && map[i].physical<raw+raw_bytes){o->result=KLDC_OVERLAP;return o->result;}
 c->managed_count=0;
 c->managed[c->managed_count++]=(KebabLowDmaRange){b->physical_base,b->memory_bytes};
 for(uint32_t i=0;i<owned_count;i++)c->managed[c->managed_count++]=owned[i];
 if(b->video_height && b->video_row_bytes) {
  if(b->video_height>UINT64_MAX/b->video_row_bytes){o->result=KLDC_OVERLAP;return o->result;}
  c->managed[c->managed_count++]=(KebabLowDmaRange){b->video_base,b->video_height*b->video_row_bytes};
 }
 if(b->bootstrap_nc_bytes)c->managed[c->managed_count++]=(KebabLowDmaRange){b->bootstrap_nc_base,b->bootstrap_nc_bytes};
 if(kld_forbidden(raw,raw_bytes,c->managed,c->managed_count)){o->result=KLDC_OVERLAP;return o->result;}
 o->flags|=KLDC_F_RANGE|KLDC_F_RETAINED;o->result=KLDC_FIXED_RETAINED;return o->result;
}
static inline unsigned KldcCapture(KldcCaptured *c,const KldcBootView *b,const void *args_page,
'''),
        (''' if(!policies){o->result=kldc_equal(&c->claim,zero_claim,sizeof(zero_claim))?KLDC_ABSENT:KLDC_BAD_POLICY;return o->result;}
''', ''' /* kebab 0052: no loader policy and an empty claim (was ABSENT): the fixed region. */
 if(!policies) {
  if(!kldc_equal(&c->claim,zero_claim,sizeof(zero_claim))){o->result=KLDC_BAD_POLICY;return o->result;}
  return KldcCaptureFixed(c,b,map,count,owned,owned_count);
 }
'''),
    ],
    'iokit/Kernel/arm/KebabGpuFirstAttachNative.cpp': [
        (''' if(kebab_low_dma_snapshot(&parent,sizeof parent) || parent.state!=KLDC_DONE || parent.result!=KLDC_MEASURED_RETAINED || parent.flags!=831 ||
''', ''' if(kebab_low_dma_snapshot(&parent,sizeof parent) || !KEBAB_LOW_DMA_FIXED_RECEIPT(parent) || /* kebab 0052 */
'''),
        ('''  low.state!=KLDC_DONE || low.result!=KLDC_MEASURED_RETAINED || low.flags!=831){e=11;goto done;}
''', '''  !KEBAB_LOW_DMA_FIXED_RECEIPT(low)){e=11;goto done;} /* kebab 0052 */
'''),
    ],
    'iokit/Kernel/arm/KebabNativeA650ZapAuth.h': [
        ('''  low.bytes!=sizeof low || low.state!=KLDC_DONE || low.result!=KLDC_MEASURED_RETAINED || low.flags!=831 ||
''', '''  low.bytes!=sizeof low || !KEBAB_LOW_DMA_FIXED_RECEIPT(low) || /* kebab 0052 */
'''),
    ],
    'iokit/Kernel/arm/KebabNativeA650ZapStage.h': [
        ('''    static const uint8_t metadata_sha[32] = {%s};
''' % OLD_METADATA_SHA, '''    /* kebab 0052: this phone's a650_zap.mdt (6,860 B), not the fork's differently signed build. */
    static const uint8_t metadata_sha[32] = {%s};
''' % NEW_METADATA_SHA),
    ],
}


def main():
    tree = Path(sys.argv[1])
    texts = {}
    for name, edits in EDITS.items():
        text = (tree / name).read_text()
        if 'kebab 0052' in text:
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
