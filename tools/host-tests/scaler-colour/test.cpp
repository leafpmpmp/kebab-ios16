// Host test for kebab 0085 (KebabScalerColour.h): the scaler's colour of an image, its log line, and the later
// looks (queue, thread call, references, dropping). The kernel's calls are stand-ins.
#define KSC_HOST 1
#include <cassert>
#include <cstdarg>
#include <string>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>
#include "KebabScalerCore.h"

// IOLog: printed and kept, so the lines can be checked
static std::vector<std::string> logged;
static void IOLog(const char *f, ...) __attribute__((format(printf, 1, 2)));
static void IOLog(const char *f, ...)
{
    char line[512];
    va_list ap;
    va_start(ap, f);
    vsnprintf(line, sizeof(line), f, ap);
    va_end(ap);
    fputs(line, stdout);
    logged.push_back(line);
}
// Clock: ticks are nanoseconds
static uint64_t fake_now = 1000000;
static uint64_t mach_absolute_time() { return fake_now; }
static const uint32_t kMillisecondScale = 1000000;
static void clock_interval_to_deadline(uint32_t interval, uint32_t scale, uint64_t *d) { *d = fake_now + (uint64_t)interval * scale; }
// Lock
struct IOLock { bool held; };
static IOLock the_lock;
static IOLock *IOLockAlloc() { return &the_lock; }
static void IOLockLock(IOLock *l) { assert(!l->held); l->held = true; }
static void IOLockUnlock(IOLock *l) { assert(l->held); l->held = false; }
// Thread call: armed deadline kept; fired by hand
typedef void *thread_call_param_t;
struct thread_call { uint64_t deadline; int armed; void (*fn)(thread_call_param_t, thread_call_param_t); };
typedef thread_call *thread_call_t;
static thread_call the_call;
static thread_call_t thread_call_allocate(void (*fn)(thread_call_param_t, thread_call_param_t), thread_call_param_t)
{
    the_call.fn = fn;
    return &the_call;
}
static bool thread_call_enter_delayed(thread_call_t c, uint64_t deadline)
{
    assert(the_lock.held);
    c->deadline = deadline;
    c->armed = 1;
    return true;
}
// The GPU core's count
static uint32_t dirty_now = 3;
static uint32_t kebab_gpu_dirty_now(void) { return dirty_now; }
// A surface: references counted, pixels in memory
struct KebabSurface {
    int refs;
    std::vector<uint8_t> pixels;
    bool unmappable;
    void retain() { ++refs; }
    void release() { assert(refs > 0); --refs; }
};

#include "KebabScalerColour.h"

static uint32_t looks;
static uint32_t ksc_later_look(KebabSurface *s, const struct ksc_image *im, struct ksc_colour *c)
{
    ++looks;
    memset(c, 0, sizeof(*c));
    if (s->unmappable) {
        return 0;
    }
    assert(s->pixels.size() >= im->memory_length);
    ksc_colour_of(im, s->pixels.data(), c);
    return 1;
}

static ksc_image image(uint32_t w, uint32_t h, uint32_t stride, uint32_t offset)
{
    ksc_image im = {};
    im.width = w;
    im.height = h;
    im.stride = stride;
    im.format = KSC_BGRA;
    im.offset = offset;
    im.planes = 0;
    im.bpe = 4;
    im.element_width = im.element_height = 1;
    im.allocation = offset + stride * h;
    im.memory_length = im.allocation;
    assert(ksc_extent(&im) == KSC_OK);
    return im;
}
static void fill(std::vector<uint8_t> &px, const ksc_image &im, uint8_t b, uint8_t g, uint8_t r, uint8_t a)
{
    for (uint32_t y = 0; y < im.height; y++) {
        for (uint32_t x = 0; x < im.width; x++) {
            uint8_t *p = &px[im.offset + (size_t)y * im.stride + (size_t)x * 4];
            p[0] = b; p[1] = g; p[2] = r; p[3] = a;
        }
    }
}
static void fire()
{
    assert(the_call.armed);
    fake_now = the_call.deadline > fake_now ? the_call.deadline : fake_now;
    the_call.armed = 0;
    the_call.fn(nullptr, nullptr);
}

int main()
{
    // The full-screen picture: 1125 x 2436, rows of 4608 bytes, the padding past each row 0x55 (never sampled)
    ksc_image big = image(1125, 2436, 4608, 0);
    std::vector<uint8_t> px(big.memory_length, 0x55);
    ksc_colour c;
    fill(px, big, 0, 0, 0, 0);
    ksc_colour_of(&big, px.data(), &c);
    assert(c.n == 4096 && c.b == 0 && c.a == 0 && c.zero == 1000 && c.black == 0);
    fill(px, big, 0, 0, 0, 255);
    ksc_colour_of(&big, px.data(), &c);
    assert(c.n == 4096 && c.a == 255 && c.zero == 0 && c.black == 1000);
    fill(px, big, 222, 130, 3, 255);             // the wallpaper's blue (B, G, R)
    ksc_colour_of(&big, px.data(), &c);
    assert(c.b == 222 && c.g == 130 && c.r == 3 && c.a == 255 && c.zero == 0 && c.black == 0);
    // Top half empty, bottom half blue: half the samples zero, the means halved
    for (uint32_t y = 0; y < big.height / 2; y++) {
        memset(&px[(size_t)y * big.stride], 0, big.width * 4);
    }
    ksc_colour_of(&big, px.data(), &c);
    assert(c.zero == 500 && c.b == 111 && c.g == 65 && c.a == 127);
    // Small images: at most 64 x 64 samples (94 x 203: 64 x 64); an offset is honoured; the last pixel sampled
    ksc_image small = image(94, 203, 384, 64);
    std::vector<uint8_t> spx(small.memory_length, 0);
    fill(spx, small, 10, 20, 30, 255);
    ksc_colour_of(&small, spx.data(), &c);
    assert(c.n == 64 * 64 && c.b == 10 && c.g == 20 && c.r == 30 && c.a == 255);
    ksc_image tiny = image(40, 30, 160, 0);      // smaller than the grid: every pixel once
    std::vector<uint8_t> tpx(tiny.memory_length, 0);
    fill(tpx, tiny, 0, 0, 0, 255);
    tpx[(size_t)29 * 160 + 39 * 4 + 3] = 0;      // the last pixel empty: 1 of 1200
    ksc_colour_of(&tiny, tpx.data(), &c);
    assert(c.n == 1200 && c.zero == 0 && c.black == 999);
    ksc_image one = image(1, 1, 4, 0);
    std::vector<uint8_t> opx = {1, 2, 3, 4};
    ksc_colour_of(&one, opx.data(), &c);
    assert(c.n == 1 && c.b == 1 && c.g == 2 && c.r == 3 && c.a == 4);
    // Not BGRA: not looked at
    ksc_image wide = big;
    wide.format = KPF_W30R;
    ksc_colour_of(&wide, px.data(), &c);
    assert(c.n == 0);

    // The log line, with the largest values: under the console's 255 bytes
    ksc_colour most = {4096, 255, 255, 255, 255, 1000, 1000};
    ksc_image four = big;
    four.width = four.height = 4096;
    ksc_colour_report(UINT64_MAX, UINT32_MAX, &four, &most, UINT32_MAX, &four, &most, UINT32_MAX);
    printf("longest COLOUR line: %zu bytes\n", logged.back().size());
    assert(logged.back().size() < 255);

    // Later looks: none before init
    KebabSurface s1 = {1, px, false};
    ksc_later_add(&s1, &big, 14, 1);
    assert(s1.refs == 1 && !the_call.armed);
    ksc_later_init();
    assert(ksc_later_lock && ksc_later_call == &the_call);
    // A transfer: two looks, the surface referenced twice more, the call armed for 100 ms
    const uint64_t t0 = fake_now;
    ksc_later_add(&s1, &big, 14, 1);
    assert(s1.refs == 3 && the_call.armed && the_call.deadline == t0 + 100 * 1000000ull && !the_lock.held);
    // The GPU's drawing arrives in the CPU's view after the copy
    fill(px, big, 222, 130, 3, 255);
    s1.pixels = px;
    fire();
    assert(looks == 1 && s1.refs == 2 && the_call.armed && the_call.deadline == t0 + 1000 * 1000000ull);
    assert(logged.back().find("n=1 src=14 after_ms=100 mapped=1 bgra=222,130,3,255 zero=0 black=0 samples=4096") !=
        std::string::npos);
    // Fired early (another deadline): nothing due, armed again for the same one
    fake_now = t0 + 500 * 1000000ull;
    the_call.fn(nullptr, nullptr);
    assert(looks == 1 && s1.refs == 2 && the_call.armed && the_call.deadline == t0 + 1000 * 1000000ull);
    // A second transfer while one look is pending, its surface not mappable
    KebabSurface s2 = {1, spx, true};
    ksc_later_add(&s2, &small, 16, 2);
    assert(s2.refs == 3 && the_call.deadline == t0 + 600 * 1000000ull);   // armed for the earliest: s2's 100 ms
    fire();
    assert(looks == 2 && s1.refs == 2 && s2.refs == 2 && the_call.deadline == t0 + 1000 * 1000000ull);
    assert(logged.back().find("n=2 src=16 after_ms=100 mapped=0") != std::string::npos);
    fire();                                      // s1's 1 s look
    assert(looks == 3 && s1.refs == 1 && the_call.deadline == t0 + 1500 * 1000000ull);
    assert(logged.back().find("n=1 src=14 after_ms=1000 mapped=1") != std::string::npos);
    fire();                                      // s2's 1 s look: nothing left
    assert(looks == 4 && s2.refs == 1 && !the_call.armed);
    // More than 16 pending: the rest dropped and counted, nothing referenced for them
    KebabSurface s3 = {1, px, false};
    for (uint64_t k = 0; k < 10; k++) {
        ksc_later_add(&s3, &big, 60, 10 + k);
    }
    assert(s3.refs == 1 + KSC_LATER_SLOTS && ksc_later_dropped == 4);
    while (the_call.armed) {
        fire();
    }
    assert(s3.refs == 1 && looks == 4 + KSC_LATER_SLOTS && logged.back().find("dropped=4") != std::string::npos);
    for (unsigned i = 0; i < KSC_LATER_SLOTS; i++) {
        assert(!ksc_later_slot[i].surface);
    }
    printf("PASS 0085 host test\n");
    return 0;
}
