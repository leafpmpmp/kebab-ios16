#!/usr/bin/env python3
"""The DDR vote at boot (kebab 0096, stage 3 step 5b, speed; on top of 0095).

The clears the GPU still does are bound by memory (run 156: the 2D engine writes about 19 GB/s at the woken lock
screen, near the 21.6 GB/s DDR gives at the 1,353 MHz it sits at with no vote). 0035's MC0MAX raises DDR to
2,092 MHz, but since 0069 the GPU's serving core holds the RPMh lock for good once GPUSERVE passes, so a vote from the
console is refused (run 153b). This sends one of 0035's votes from the gpu-boot thread instead, before the lock is
taken:

  /chosen/hios-ddr-boot  1: MC0MAX (2,092 MHz); 2: MC0BASE (1,555 MHz); 0, absent or any other value: nothing.

KGBServe() sends it once, after its own checks passed (the chain passed, Wi-Fi's boot votes are over, AGXAccelerator
was published) and before GPUMAP. Nothing else may use the RPMh channel then: the console's GPU and RPMh commands are
refused until the thread ends. The vote goes through 0035's kebab_rpmh_ddr_command(): the kebab_vrm_write gate, the
allow-list, its one-shot slot and its own lines. Its result never stops the serve steps. It is reported on a new line,
"KEBAB GPUBOOT: ddr vote ...", and at the end of "KEBAB GPUSERVE: boot; ... ddr=PROPERTY/RESULT".

Why the GPU's checks still pass: GPUPOWER's check of TCS1 cmd0 (0050) accepts "the last command this owner sent
(touch, Wi-Fi or DDR)", and in any case GPUPOWER has run by then; GPUSERVE and the recovery read only the GPU's own RSC.

usage: patch-kebab-ddr-boot.py GPU_BOOT_H
Edits KebabGpuBoot.h in place (the tree's iokit/Kernel/arm/KebabGpuBoot.h, or a copy for the host test).
"""
import sys
from pathlib import Path

EDITS = [
('''static struct {
    uint32_t metal, phase, passed, failed_step, wifi, agx;
    int32_t result;
    uint64_t start_us, elapsed_us;
} kgb_serve;
''', '''static struct {
    uint32_t metal, phase, passed, failed_step, wifi, agx;
    int32_t result;
    uint64_t start_us, elapsed_us;
    uint32_t ddr;                       /* kebab 0096: /chosen/hios-ddr-boot as read */
    int32_t ddr_result;                 /* kebab_rpmh_ddr_command()'s, where a vote was sent */
    uint64_t ddr_us;
} kgb_serve;
'''),
('''extern "C" void kebab_gpu_coherent_probe(void);    /* kebab 0092 */
''', '''extern "C" void kebab_gpu_coherent_probe(void);    /* kebab 0092 */
extern "C" int kebab_rpmh_ddr_command(uint32_t which);  /* kebab 0035: 0 MC0MAX, 1 MC0BASE */
'''),
('''#define KGB_SERVE_STEPS (sizeof(kgb_serve_steps) / sizeof(kgb_serve_steps[0]))
''', '''#define KGB_SERVE_STEPS (sizeof(kgb_serve_steps) / sizeof(kgb_serve_steps[0]))

/*
 * kebab 0096: the DDR vote at boot. Once GPUSERVE passes, the serving core holds the RPMh lock for good
 * (0069), and every later vote is refused (run 153b). /chosen/hios-ddr-boot asks for one of 0035's two
 * votes: 1 MC0MAX (2,092 MHz), 2 MC0BASE (1,555 MHz); 0, absent or any other value sends nothing.
 * KGBServe() sends it once, after its checks passed and before GPUMAP, while no one else may use the RPMh
 * channel. It goes through 0035's own path (the kebab_vrm_write gate, the allow-list, its one-shot slot),
 * which prints its lines. Its result is reported and never stops the serve steps.
 */
static inline int
KGBDdrWhich(uint32_t property)
{
    return property == 1 ? 0 : property == 2 ? 1 : -1;
}

static void
KGBDdrBoot(void)
{
    kgb_serve.ddr = KGBChosen("hios-ddr-boot");
    const int which = KGBDdrWhich(kgb_serve.ddr);
    if (which < 0) {
        return;
    }
    const uint64_t start = KGBNowUs();
    kgb_serve.ddr_result = kebab_rpmh_ddr_command((uint32_t)which);
    kgb_serve.ddr_us = KGBNowUs() - start;
    printf("KEBAB GPUBOOT: ddr vote %s; property=%u result=%d us=%llu\\n", which ? "MC0BASE" : "MC0MAX",
        kgb_serve.ddr, kgb_serve.ddr_result, (unsigned long long)kgb_serve.ddr_us);
}
'''),
('''    kgb_serve.phase = KGBV_RUNNING;
    kgb_serve.start_us = KGBNowUs();
    for (uint32_t i = 0; i < KGB_SERVE_STEPS; ++i) {
''', '''    kgb_serve.phase = KGBV_RUNNING;
    kgb_serve.start_us = KGBNowUs();
    KGBDdrBoot();                       /* kebab 0096: before GPUMAP, never a stop */
    for (uint32_t i = 0; i < KGB_SERVE_STEPS; ++i) {
'''),
('''    printf("KEBAB GPUSERVE: boot; metal=%u agx=%u phase=%u passed=%u failed_step=%u result=%d wifi=%u ms=%llu\\n",
        kgb_serve.metal, kgb_serve.agx, kgb_serve.phase, kgb_serve.passed, kgb_serve.failed_step, kgb_serve.result,
        kgb_serve.wifi, (unsigned long long)(kgb_serve.elapsed_us / 1000));
''', '''    printf("KEBAB GPUSERVE: boot; metal=%u agx=%u phase=%u passed=%u failed_step=%u result=%d wifi=%u ms=%llu "
        "ddr=%u/%d\\n", kgb_serve.metal, kgb_serve.agx, kgb_serve.phase, kgb_serve.passed, kgb_serve.failed_step,
        kgb_serve.result, kgb_serve.wifi, (unsigned long long)(kgb_serve.elapsed_us / 1000), kgb_serve.ddr,
        kgb_serve.ddr_result);              /* kebab 0096: ddr=hios-ddr-boot/the vote's result */
'''),
]


def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    p = Path(sys.argv[1])
    text = p.read_text()
    if 'kebab 0069' not in text or 'kebab 0092' not in text:
        raise SystemExit(f'{p}: 0069 and 0092 first')
    if 'kebab 0096' in text:
        raise SystemExit(f'{p}: already patched')
    for old, new in EDITS:
        if text.count(old) != 1:
            raise SystemExit(f'{p}: expected exactly one copy of:\n{old}')
        text = text.replace(old, new)
    p.write_text(text)
    print('patched', p)


if __name__ == '__main__':
    main()
