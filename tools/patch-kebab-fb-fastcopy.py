#!/usr/bin/env python3
"""Make the CPU framebuffer copy cheaper and report its cost (on top of 0007).

Phase 6, touch boot (2026-12-07): swipes on the Setup screen were laggy. The
DRV? report showed 2598 frames queued by backboardd but only 1888 presented,
so about a quarter were replaced in the one-deep queue before the kernel got
to them: the copy did not keep up during animations.

AppleCLCD::present() scales the 1125x2436 logical frame to the 1080x2400
panel with nearest sampling. For every one of the ~2.6 million panel pixels
it called kebab_fb_sample() (64-bit multiplies and a 64-bit division) and
assembled the source pixel from four byte loads.

Changes (iokit/Kernel/arm/KebabFramebuffer.cpp):
  1. The horizontal mapping is computed once per layer into a table of source
     byte offsets (kebab_fb_xoff, work-loop owned: both present() callers run
     on fWorkLoop). The BGRA path loads each source pixel with one 32-bit
     load. The result is bit-identical: on little-endian arm64 the 32-bit
     load equals pixel[0] | pixel[1] << 8 | pixel[2] << 16 | pixel[3] << 24.
     The stores stay individual aligned 32-bit volatile stores. Wider panels
     than the table fall back to the original per-pixel loop.
  2. Every 2 s of continuous presenting (a gap over 500 ms starts a new
     window), one line:
       KEBAB FB PERF: <ms>: <n> presents, <q> queued, copy avg/max, cpu ...
  3. That line also reads the CPU clocks, read-only: the SM8250 EPSS
     frequency domains (kebab.dts qcom,cpufreq-hw-epss, 0x18591000 /
     0x18592000 / 0x18593000 = cpus 0-3 / 4-6 / 7). Like Linux
     qcom-cpufreq-hw (epss data): domain_state 0x20 bits 7:0 times the
     19.2 MHz XO is the running (limits-applied) clock; perf_state 0x320 is
     the requested LUT row; LUT rows at 0x100, 4 bytes each, bits 31:30
     source (0 = 300 MHz GPLL0/2), bits 7:0 L value. The LUT is printed once.
     Nothing is written to these registers.

usage: patch-kebab-fb-fastcopy.py path/to/KebabFramebuffer.cpp
"""
import sys
from pathlib import Path

INCLUDE_ANCHOR = "#include <IOKit/IOTimerEventSource.h>\n"
INCLUDE = "#include <IOKit/IODeviceMemory.h>\n"

PRESENT_ANCHOR = "/* Copy each enabled layer's surface into the panel memory (CPU backend). */\nvoid\nAppleCLCD::present(const uint8_t *rec, uint32_t swapID)\n{\n"
HELPERS = r'''/*
 * kebab 0008: horizontal source offsets for present(), computed once per
 * layer. Work-loop owned: vsyncFired and powerChangeAction both run on
 * fWorkLoop, so present() never runs twice at once.
 */
#define KEBAB_FB_XOFF_MAX 4096
static uint32_t kebab_fb_xoff[KEBAB_FB_XOFF_MAX];

/*
 * kebab 0008: CPU clocks, read-only, from the SM8250 EPSS frequency domains
 * (kebab.dts qcom,cpufreq-hw-epss; register layout as Linux qcom-cpufreq-hw
 * epss_soc_data). Nothing here writes a register.
 */
static const uint64_t kebab_cpu_epss_base[3] = { 0x18591000, 0x18592000, 0x18593000 };
static const char *const kebab_cpu_epss_cpus[3] = { "0-3", "4-6", "7" };
static IOMemoryMap *kebab_cpu_epss_map[3];
static volatile uint32_t *kebab_cpu_epss[3];
static bool kebab_cpu_epss_tried;

static uint32_t
kebab_cpu_lut_mhz(uint32_t row)
{
    return (row >> 30) ? (row & 0xff) * 192 / 10 : 300;
}

static void
kebab_cpu_clock_text(char *buf, size_t len)
{
    if (!kebab_cpu_epss_tried) {
        kebab_cpu_epss_tried = true;
        for (unsigned i = 0; i < 3; i++) {
            IODeviceMemory *memory = IODeviceMemory::withRange(kebab_cpu_epss_base[i], 0x1000);
            kebab_cpu_epss_map[i] = memory ? memory->map(kIOMapAnywhere | kIOMapInhibitCache) : NULL;
            if (memory) memory->release();
            if (kebab_cpu_epss_map[i] == NULL) {
                IOLog("KEBAB CPU CLOCK: domain %u (cpus %s) not mapped\n", i, kebab_cpu_epss_cpus[i]);
                continue;
            }
            volatile uint32_t *r = (volatile uint32_t *)kebab_cpu_epss_map[i]->getVirtualAddress();
            kebab_cpu_epss[i] = r;
            uint32_t rows = 0, top = 0, prev = 0;
            for (unsigned j = 0; j < 40; j++) {
                uint32_t mhz = kebab_cpu_lut_mhz(r[(0x100 + 4 * j) / 4]);
                if (j > 0 && mhz == prev) break;
                rows = j + 1;
                prev = mhz;
                if (mhz > top) top = mhz;
            }
            uint32_t state = r[0x20 / 4], perf = r[0x320 / 4];
            IOLog("KEBAB CPU CLOCK: domain %u (cpus %s) enable 0x%x state 0x%x = %u MHz, "
                "perf_state %u = %u MHz, LUT %u rows %u..%u MHz; read-only\n",
                i, kebab_cpu_epss_cpus[i], r[0], state, (state & 0xff) * 192 / 10,
                perf, perf < 40 ? kebab_cpu_lut_mhz(r[(0x100 + 4 * perf) / 4]) : 0,
                rows, kebab_cpu_lut_mhz(r[0x100 / 4]), top);
        }
    }
    uint32_t mhz[3] = { 0, 0, 0 }, perf[3] = { 0, 0, 0 };
    for (unsigned i = 0; i < 3; i++) {
        if (kebab_cpu_epss[i] != NULL) {
            mhz[i] = (kebab_cpu_epss[i][0x20 / 4] & 0xff) * 192 / 10;
            perf[i] = kebab_cpu_epss[i][0x320 / 4];
        }
    }
    snprintf(buf, len, "cpu %u/%u/%u MHz (perf_state %u/%u/%u)",
        mhz[0], mhz[1], mhz[2], perf[0], perf[1], perf[2]);
}

/*
 * kebab 0008: present() cost. A window covers continuous presenting (a gap
 * over 500 ms starts a new one) and is printed once it spans 2 s.
 */
static uint64_t kebab_fb_perf_start, kebab_fb_perf_last, kebab_fb_perf_n;
static uint64_t kebab_fb_perf_sum, kebab_fb_perf_max, kebab_fb_perf_queued0;

static void
kebab_fb_perf(uint64_t t0, uint64_t queued)
{
    uint64_t now = mach_absolute_time(), gap, window;
    nanoseconds_to_absolutetime(500000000ULL, &gap);
    nanoseconds_to_absolutetime(2000000000ULL, &window);
    if (kebab_fb_perf_n == 0 || now - kebab_fb_perf_last > gap) {
        kebab_fb_perf_start = t0;
        kebab_fb_perf_n = kebab_fb_perf_sum = kebab_fb_perf_max = 0;
        kebab_fb_perf_queued0 = queued;
    }
    uint64_t dt = now - t0;
    kebab_fb_perf_n++;
    kebab_fb_perf_sum += dt;
    if (dt > kebab_fb_perf_max) kebab_fb_perf_max = dt;
    kebab_fb_perf_last = now;
    if (now - kebab_fb_perf_start < window) return;

    uint64_t span_ns, avg_ns, max_ns;
    absolutetime_to_nanoseconds(now - kebab_fb_perf_start, &span_ns);
    absolutetime_to_nanoseconds(kebab_fb_perf_sum / kebab_fb_perf_n, &avg_ns);
    absolutetime_to_nanoseconds(kebab_fb_perf_max, &max_ns);
    uint64_t span_ms = span_ns / 1000000ULL;
    uint64_t rate10 = span_ms ? kebab_fb_perf_n * 10000ULL / span_ms : 0;
    char cpu[96];
    kebab_cpu_clock_text(cpu, sizeof(cpu));
    IOLog("KEBAB FB PERF: %llu ms: %llu presents (%llu.%llu/s), %llu new frames queued, "
        "copy avg %llu.%02llu ms max %llu.%02llu ms; %s\n",
        span_ms, kebab_fb_perf_n, rate10 / 10, rate10 % 10, queued - kebab_fb_perf_queued0,
        avg_ns / 1000000ULL, (avg_ns / 10000ULL) % 100, max_ns / 1000000ULL, (max_ns / 10000ULL) % 100, cpu);
    kebab_fb_perf_n = 0;
}

'''

OLD_START = """	/* Never overwrite the panic screen with a subsequent queued GUI frame. */
	if (panic_active()) return;
"""
NEW_START = """	/* Never overwrite the panic screen with a subsequent queued GUI frame. */
	if (panic_active()) return;
	uint64_t perf_t0 = mach_absolute_time();
"""

OLD_LOOP = """            for (int32_t y = top; y < bottom; y++) {
                if (panic_active()) { s->release(); return; }
                uint32_t iy = sy + kebab_fb_sample(y, fHeight, fLogicalH, dy, h, sh);
                volatile uint32_t *to = (volatile uint32_t *)(fPixels + (uint64_t)y * fRowBytes);
                const uint8_t *row = (const uint8_t *)(src + s->offset + (uint64_t)iy * s->bytesPerRow);
                for (int32_t x = left; x < right; x++) {
"""
NEW_LOOP = """            /* kebab 0008: the horizontal mapping once per layer, then one
             * 32-bit load and one 32-bit volatile store per BGRA pixel. */
            bool table = right <= KEBAB_FB_XOFF_MAX;
            if (table) {
                for (int32_t x = left; x < right; x++) {
                    kebab_fb_xoff[x] = (sx + kebab_fb_sample(x, fWidth, fLogicalW, dx, w, sw)) * bpe;
                }
            }
            for (int32_t y = top; y < bottom && table; y++) {
                if (panic_active()) { s->release(); return; }
                uint32_t iy = sy + kebab_fb_sample(y, fHeight, fLogicalH, dy, h, sh);
                volatile uint32_t *to = (volatile uint32_t *)(fPixels + (uint64_t)y * fRowBytes);
                const uint8_t *row = (const uint8_t *)(src + s->offset + (uint64_t)iy * s->bytesPerRow);
                if (wide) {
                    for (int32_t x = left; x < right; x++) {
                        to[x] = kpf_gop_pixel(row + kebab_fb_xoff[x]);
                    }
                } else {
                    for (int32_t x = left; x < right; x++) {
                        uint32_t v;
                        memcpy(&v, row + kebab_fb_xoff[x], 4);
                        to[x] = v;
                    }
                }
                trace.bytes += (uint64_t)(right - left) * 4;
            }
            for (int32_t y = top; y < bottom && !table; y++) {
                if (panic_active()) { s->release(); return; }
                uint32_t iy = sy + kebab_fb_sample(y, fHeight, fLogicalH, dy, h, sh);
                volatile uint32_t *to = (volatile uint32_t *)(fPixels + (uint64_t)y * fRowBytes);
                const uint8_t *row = (const uint8_t *)(src + s->offset + (uint64_t)iy * s->bytesPerRow);
                for (int32_t x = left; x < right; x++) {
"""

OLD_END = """	IOLockLock(fLock);
	fTracePresented++;fTraceLast = trace;
	if (fTracePresented == 1) fTraceFirst = trace;
	for (uint32_t layer = 0; layer < KEBAB_FB_LAYERS; layer++) {
		fLayerSurface[layer] = displayed[layer];
	}
	IOLockUnlock(fLock);
}
"""
NEW_END = """	IOLockLock(fLock);
	fTracePresented++;fTraceLast = trace;
	if (fTracePresented == 1) fTraceFirst = trace;
	for (uint32_t layer = 0; layer < KEBAB_FB_LAYERS; layer++) {
		fLayerSurface[layer] = displayed[layer];
	}
	uint64_t perf_queued = fTraceQueued;
	IOLockUnlock(fLock);
	kebab_fb_perf(perf_t0, perf_queued);
}
"""


def main():
    path = Path(sys.argv[1])
    text = path.read_text()
    if 'kebab_fb_xoff' in text:
        raise SystemExit('already patched')
    for old in (INCLUDE_ANCHOR, PRESENT_ANCHOR, OLD_START, OLD_LOOP, OLD_END):
        if text.count(old) != 1:
            raise SystemExit(f'expected exactly one copy of:\n{old}')
    text = text.replace(INCLUDE_ANCHOR, INCLUDE_ANCHOR + INCLUDE)
    text = text.replace(PRESENT_ANCHOR, HELPERS + PRESENT_ANCHOR)
    text = text.replace(OLD_START, NEW_START).replace(OLD_LOOP, NEW_LOOP).replace(OLD_END, NEW_END)
    path.write_text(text)
    print('patched', path)


if __name__ == '__main__':
    main()
