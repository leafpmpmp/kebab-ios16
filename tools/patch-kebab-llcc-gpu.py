#!/usr/bin/env python3
"""The system cache for the GPU, at boot, behind /chosen/hios-llcc (kebab 0098, on top of 0097).

Adds osfmk/kern/kebab_llcc_boot.c (tools/kebab_llcc_boot.c): on the gpu-boot thread, before the GPU chain,
/chosen/hios-llcc 1 programs and activates the GPU's two system-cache slices (11, its page-table walks; 12, its
data) as Android's kernel for this phone does; 2 also the three Android activates at boot (1, 13, 31); 0 or
absent writes nothing. Only if that passed (kebab_llcc_gpu_level), the GPU's side, as Android's MMU-500 path:
  - GPUVM: SMMU bank 1's MAIR0 index 0 becomes 0xe4 (outer write-back without write-allocate, inner
    non-cacheable; every leaf but 0092's coherent imports uses index 0) and its TCR 0x00800c20 (walks
    non-shareable, outer write-back), where it was 0x44 and 0x00802020;
  - GPUCP: after its hardware table, before the SQE and ring: GBIF_SCACHE_CNTL1 (0x3c02) bits 24:0 to the GPU
    slice's ID in all five fields (0x00c6318c), a read-modify-write read back; the adapter's exact store
    sequence gains that one store (149 in all).
The coherent probe (0092) accepts MAIR0 0xffe4. The GPUSERVE boot line gains llcc=<property>/<gpu level>.
A GPU cycle or recovery does not write GBIF_SCACHE_CNTL1 again: after one, the GPU's data goes without its
slice ID until the next boot (the slices and the walks' ID stay).

usage: patch-kebab-llcc-gpu.py XNU_TREE TOOLS_DIR
"""
import sys
from pathlib import Path

EDITS = {
    'osfmk/conf/files': [
        ('osfmk/kern/kebab_llcc.c\t\t\tstandard\n',
         'osfmk/kern/kebab_llcc.c\t\t\tstandard\nosfmk/kern/kebab_llcc_boot.c\t\t\tstandard\n'),
    ],
    'iokit/Kernel/arm/KebabGpuBoot.h': [
        ('''    uint32_t ddr;                       /* kebab 0096: /chosen/hios-ddr-boot as read */
    int32_t ddr_result;                 /* kebab_rpmh_ddr_command()'s, where a vote was sent */
    uint64_t ddr_us;
} kgb_serve;
''', '''    uint32_t ddr;                       /* kebab 0096: /chosen/hios-ddr-boot as read */
    int32_t ddr_result;                 /* kebab_rpmh_ddr_command()'s, where a vote was sent */
    uint64_t ddr_us;
    uint32_t llcc;                      /* kebab 0098: /chosen/hios-llcc as read */
    int32_t llcc_result;                /* kebab_llcc_boot()'s, where it ran */
} kgb_serve;
'''),
        ('''extern "C" int kebab_rpmh_ddr_command(uint32_t which);  /* kebab 0035: 0 MC0MAX, 1 MC0BASE */
''', '''extern "C" int kebab_rpmh_ddr_command(uint32_t which);  /* kebab 0035: 0 MC0MAX, 1 MC0BASE */
extern "C" int kebab_llcc_boot(uint32_t level);         /* kebab 0098 */
extern "C" uint32_t kebab_llcc_gpu_level;               /* kebab 0098: set by kebab_llcc_boot() */
'''),
        ('''    printf("KEBAB GPUBOOT: ddr vote %s; property=%u result=%d us=%llu\\n", which ? "MC0BASE" : "MC0MAX",
        kgb_serve.ddr, kgb_serve.ddr_result, (unsigned long long)kgb_serve.ddr_us);
}
''', '''    printf("KEBAB GPUBOOT: ddr vote %s; property=%u result=%d us=%llu\\n", which ? "MC0BASE" : "MC0MAX",
        kgb_serve.ddr, kgb_serve.ddr_result, (unsigned long long)kgb_serve.ddr_us);
}

/*
 * kebab 0098: the system cache for the GPU. /chosen/hios-llcc 1 or 2: kebab_llcc_boot() programs and activates
 * the slices (it prints its lines) and, if that passed, sets kebab_llcc_gpu_level, which GPUVM (the page-table
 * attributes) and GPUCP (the slice IDs) read. On this thread before the chain, so before both. 0 or absent:
 * nothing written. Its result never stops the chain.
 */
static void
KGBLlccBoot(void)
{
    kgb_serve.llcc = KGBChosen("hios-llcc");
    if (kgb_serve.llcc) {
        kgb_serve.llcc_result = kebab_llcc_boot(kgb_serve.llcc);
    }
}
'''),
        ('''    printf("KEBAB GPUSERVE: boot; metal=%u agx=%u phase=%u passed=%u failed_step=%u result=%d wifi=%u ms=%llu "
        "ddr=%u/%d\\n", kgb_serve.metal, kgb_serve.agx, kgb_serve.phase, kgb_serve.passed, kgb_serve.failed_step,
        kgb_serve.result, kgb_serve.wifi, (unsigned long long)(kgb_serve.elapsed_us / 1000), kgb_serve.ddr,
        kgb_serve.ddr_result);              /* kebab 0096: ddr=hios-ddr-boot/the vote's result */
''', '''    printf("KEBAB GPUSERVE: boot; metal=%u agx=%u phase=%u passed=%u failed_step=%u result=%d wifi=%u ms=%llu "
        "ddr=%u/%d llcc=%u/%u\\n", kgb_serve.metal, kgb_serve.agx, kgb_serve.phase, kgb_serve.passed,
        kgb_serve.failed_step, kgb_serve.result, kgb_serve.wifi, (unsigned long long)(kgb_serve.elapsed_us / 1000),
        kgb_serve.ddr, kgb_serve.ddr_result,  /* kebab 0096: ddr=hios-ddr-boot/the vote's result */
        kgb_serve.llcc, __atomic_load_n(&kebab_llcc_gpu_level, __ATOMIC_ACQUIRE));  /* kebab 0098 */
'''),
        ('''    kebab_gpu_boot_record *r = &kgb_record;
    const int chain = KGBRun(r, kgb_steps, KEBAB_GPU_BOOT_STEPS);
''', '''    kebab_gpu_boot_record *r = &kgb_record;
    KGBLlccBoot();                      /* kebab 0098: before GPUVM and GPUCP */
    const int chain = KGBRun(r, kgb_steps, KEBAB_GPU_BOOT_STEPS);
'''),
    ],
    'iokit/Kernel/arm/KebabA650GpuVmCore.h': [
        ('''static uint32_t kvg_mair0=0x44;
static int KVGProgram(KVGEngine*a)
{
 if(kvg_mair0!=0x44 && kvg_mair0!=0xff44)return KG_INVALID;   /* kebab 0092 */
''', '''static uint32_t kvg_mair0=0x44;
/* kebab 0098: with the system cache on (kebab_llcc_gpu_level), MAIR0's index 0 is 0xe4 (outer write-back, no
 * write-allocate; inner non-cacheable) and TCR 0x00800c20 (walks non-shareable, outer write-back), as Android's
 * LLC_NWA on this MMU-500; otherwise 0x44 and 0x00802020 as before. Both or neither. */
static uint32_t kvg_tcr=0x00802020;
static int KVGProgram(KVGEngine*a)
{
 if(kvg_mair0!=0x44 && kvg_mair0!=0xff44 && kvg_mair0!=0xe4 && kvg_mair0!=0xffe4)return KG_INVALID;   /* kebab 0092, 0098 */
 if((kvg_tcr!=0x00802020 && kvg_tcr!=0x00800c20) || ((kvg_tcr==0x00800c20)!=((kvg_mair0&0xffu)==0xe4)))return KG_INVALID;
'''),
        ('KVG_TRY(KVGPut(a,0x9030,0x00802020,0x00c0ffbf));',
         'KVG_TRY(KVGPut(a,0x9030,kvg_tcr,0x00c0ffbf));   /* kebab 0098 */'),
    ],
    'iokit/Kernel/arm/KebabNativeA650GpuVm.h': [
        ('''#include <pexpert/device_tree.h>
static uint32_t KVGCoherentAsked(void)
''', '''#include <pexpert/device_tree.h>
extern "C" uint32_t kebab_llcc_gpu_level;   /* kebab 0098: kebab_llcc_boot()'s, before the chain */
static uint32_t KVGCoherentAsked(void)
'''),
        (''' kvg_mair0=KVGCoherentAsked()?0xff44u:0x44u;   /* kebab 0092 */
''', ''' {const uint32_t llcc=__atomic_load_n(&kebab_llcc_gpu_level,__ATOMIC_ACQUIRE);   /* kebab 0092, 0098 */
  kvg_mair0=(KVGCoherentAsked()?0xff00u:0u)|(llcc?0xe4u:0x44u);kvg_tcr=llcc?0x00800c20u:0x00802020u;}
'''),
    ],
    'iokit/Kernel/arm/KebabNativeA650Serve.h': [
        ('    p.asked = kvg_mair0 == 0xff44u ? 1 : 0;\n',
         '    p.asked = (kvg_mair0 & 0xff00u) == 0xff00u ? 1 : 0;   /* kebab 0098: index 0 may be 0xe4 */\n'),
        ('    KSV_CO(p.mair0 == 0xff44u, ENOTSUP, p.mair0);\n',
         '    KSV_CO(p.mair0 == kvg_mair0 && (p.mair0 & 0xff00u) == 0xff00u, ENOTSUP, p.mair0);   /* kebab 0098 */\n'),
    ],
    'osfmk/kern/KebabA650CpRegisters.h': [
        ('#define KCP_GBIF_HALT 0x3c45u\n',
         '#define KCP_GBIF_HALT 0x3c45u\n'
         '#define KCP_GBIF_SCACHE_CNTL1 0x3c02u   /* kebab 0098: five 5-bit slice IDs in bits 24:0 */\n'
         '#define KCP_SCACHE_MASK 0x01ffffffu\n'
         '#define KCP_GPU_SCIDS 0x00c6318cu      /* slice 12 in each field */\n'),
    ],
    'osfmk/kern/KebabA650CpCore.h': [
        (' uint32_t ring_init[16],ib[4],ring_second[11],padding;\n',
         ' uint32_t ring_init[16],ib[4],ring_second[11],scache_before;   /* kebab 0098: was padding */\n'),
        (''' uint64_t begin,wait_begin;uint32_t waiting;
} KebabA650CpContext;
''', ''' uint64_t begin,wait_begin;uint32_t waiting;
 uint32_t scache;   /* kebab 0098: 1 writes the GPU's system-cache slice IDs after the hardware table */
} KebabA650CpContext;
static inline uint32_t KCPScache(uint32_t before)   /* kebab 0098 */
{return (before&~KCP_SCACHE_MASK)|KCP_GPU_SCIDS;}
'''),
        (''' KCP_TRY(KCPProgram(c,KCPHwPostClock,sizeof KCPHwPostClock/sizeof KCPHwPostClock[0]));
''', ''' KCP_TRY(KCPProgram(c,KCPHwPostClock,sizeof KCPHwPostClock/sizeof KCPHwPostClock[0]));
 if(c->scache){   /* kebab 0098: as Android after a6xx_start, before the ring: the slice IDs, read back */
  KCP_TRY(KCPGpuRead(c,KCP_GBIF_SCACHE_CNTL1,&r->scache_before));
  KCP_TRY(KCPGpuWrite(c,KCP_GBIF_SCACHE_CNTL1,KCPScache(r->scache_before)));
  KCP_TRY(KCPGpuRead(c,KCP_GBIF_SCACHE_CNTL1,&v));
  if((v&KCP_SCACHE_MASK)!=KCP_GPU_SCIDS){r->failed_offset=KCP_GBIF_SCACHE_CNTL1*4;e=5;goto failed;}
 }
'''),
    ],
    'bsd/dev/KebabA650CpOwner.inc': [
        ('''static KebabA650CpOwnerToken *kebab_gpu_cp_identity;
''', '''extern uint32_t kebab_llcc_gpu_level;   /* kebab 0098: kebab_llcc_boot()'s, before the chain */
static KebabA650CpOwnerToken *kebab_gpu_cp_identity;
'''),
        (' if(!e){KebabA650CpContext context={&io->core,&kebab_gpu_cp_book,out,0,0,0};',
         ' if(!e){KebabA650CpContext context={&io->core,&kebab_gpu_cp_book,out,0,0,0,\n'
         '  __atomic_load_n(&kebab_llcc_gpu_level,__ATOMIC_ACQUIRE)?1u:0u};   /* kebab 0098 */\n'),
    ],
    'iokit/Kernel/arm/KebabNativeA650Cp.h': [
        (' uint32_t firmware_verified,cpu_ready,write_index,copy_index,publish_index;\n};\n',
         ' uint32_t firmware_verified,cpu_ready,write_index,copy_index,publish_index;\n'
         ' uint32_t scache;   /* kebab 0098: GBIF_SCACHE_CNTL1 joins the sequence */\n};\n'
         'extern "C" uint32_t kebab_llcc_gpu_level;   /* kebab 0098 */\n'),
        ('   KCP_RBBM_SECVID_TSB_TRUSTED_SIZE,KCP_RBBM_SECVID_TSB_TRUSTED_BASE,KCP_RBBM_SECVID_TSB_TRUSTED_BASE+1};\n',
         '   KCP_RBBM_SECVID_TSB_TRUSTED_SIZE,KCP_RBBM_SECVID_TSB_TRUSTED_BASE,KCP_RBBM_SECVID_TSB_TRUSTED_BASE+1,\n'
         '   KCP_GBIF_SCACHE_CNTL1};   /* kebab 0098 */\n'),
        (' if(i<74){*off=KCPHwPostClock[i].word*4;*value=KCPHwPostClock[i].value;return 0;}i-=74;\n',
         ' if(i<74){*off=KCPHwPostClock[i].word*4;*value=KCPHwPostClock[i].value;return 0;}i-=74;\n'
         ' if(n->scache){if(!i){*off=KCP_GBIF_SCACHE_CNTL1*4;*value=KCPScache(n->observation->receipt.scache_before);return 0;}--i;}   /* kebab 0098 */\n'),
        (' if(n->write_index==147 && (n->copy_index!=3',
         ' if(n->write_index==147+n->scache && (n->copy_index!=3'),
        (''' if(!KCPNativeBound()){e=95;goto done;}
 e=kebab_a650_gpu_cp_context_ready_locked(&kho_native.owner);if(e)goto done;
''', ''' if(!KCPNativeBound()){e=95;goto done;}
 n->scache=__atomic_load_n(&kebab_llcc_gpu_level,__ATOMIC_ACQUIRE)?1u:0u;   /* kebab 0098 */
 e=kebab_a650_gpu_cp_context_ready_locked(&kho_native.owner);if(e)goto done;
'''),
        (''' kcp_native_result=e;__atomic_store_n(&kcp_native_once,2,__ATOMIC_RELEASE);return e;
}
''', ''' if(n->scache&&n->observation)printf("KEBAB GPUCP: system cache; GBIF_SCACHE_CNTL1 0x%08x before, slice IDs 0x%08x; result=%d\\n",
  n->observation->receipt.scache_before,KCPScache(n->observation->receipt.scache_before),e);   /* kebab 0098 */
 kcp_native_result=e;__atomic_store_n(&kcp_native_once,2,__ATOMIC_RELEASE);return e;
}
'''),
    ],
}


def main():
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    tree, tools = Path(sys.argv[1]), Path(sys.argv[2])
    if (tree / 'osfmk/kern/kebab_llcc_boot.c').exists():
        raise SystemExit('already patched')
    if not (tree / 'osfmk/kern/kebab_llcc.c').exists():
        raise SystemExit('0097 first')
    texts = {}
    for name, edits in EDITS.items():
        text = (tree / name).read_text()
        for old, new in edits:
            if text.count(old) != 1:
                raise SystemExit(f'{name}: expected exactly one copy of:\n{old}')
            text = text.replace(old, new)
        texts[name] = text
    for name, text in texts.items():
        (tree / name).write_text(text)
        print('patched', tree / name)
    (tree / 'osfmk/kern/kebab_llcc_boot.c').write_text((tools / 'kebab_llcc_boot.c').read_text())
    print('added', tree / 'osfmk/kern/kebab_llcc_boot.c')


if __name__ == '__main__':
    main()
