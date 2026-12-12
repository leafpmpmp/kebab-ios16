/* Host test of kebab 0087: see build.sh */
#include <cassert>
#include <cerrno>
#include <cstdarg>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <algorithm>
#include <random>
#include <string>
#include <vector>

typedef int32_t IOReturn;
#define kIOReturnSuccess        ((IOReturn)0)
#define kIOReturnError          ((IOReturn)0xe00002bc)
#define kIOReturnNoMemory       ((IOReturn)0xe00002bd)
#define kIOReturnNoResources    ((IOReturn)0xe00002be)
#define kIOReturnBadArgument    ((IOReturn)0xe00002c2)
#define kIOReturnUnsupported    ((IOReturn)0xe00002c7)
#define kIOReturnIOError        ((IOReturn)0xe00002ca)
#define kIOReturnNotOpen        ((IOReturn)0xe00002cd)
#define kIOReturnBusy           ((IOReturn)0xe00002d5)
#define kIOReturnTimeout        ((IOReturn)0xe00002d6)
#define kIOReturnNotReady       ((IOReturn)0xe00002d8)
#define kIOReturnNoSpace        ((IOReturn)0xe00002db)
#define kIOReturnNotPermitted   ((IOReturn)0xe00002e2)
#define kIOReturnAborted        ((IOReturn)0xe00002eb)

#define KGD_HOST 1
#include "KebabGpuAbiDecoder.h"

/* The census's printf, kept */
static std::vector<std::string> logged;
static int kgt_printf(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
static int
kgt_printf(const char *fmt, ...)
{
    char buf[1024];
    va_list ap;
    va_start(ap, fmt);
    const int n = vsnprintf(buf, sizeof(buf), fmt, ap);
    va_end(ap);
    assert(n > 0 && (size_t)n < sizeof(buf));
    logged.push_back(buf);
    return n;
}
#define printf kgt_printf
#include "KebabGpuCensus.h"
#undef printf

#include "runtime_file.inc"

#define CHECK(x) do { if (!(x)) { fprintf(stderr, "%s:%d: CHECK failed: %s\n", __FILE__, __LINE__, #x); abort(); } } while (0)

/* ---- the model core ---- */
struct Model {
    int fail_alloc = 0, fail_import = 0;
    size_t zalloc_limit = SIZE_MAX;
    int bos = 0;
    uint64_t fence = 0;
};
static Model M;
struct Bo { uint64_t bytes; };
static int m_open(void *, void *, void **space, uint64_t *va_start, uint64_t *va_size)
{
    *space = (void *)0x1000;
    *va_start = 1ull << 20;
    *va_size = 2032ull << 20;
    return 0;
}
static void m_close(void *, void *, uint64_t) {}
static int m_alloc(void *, void *, uint64_t bytes, uint32_t, uint32_t, void **bo, uint64_t *cpu)
{
    if (M.fail_alloc) {
        return M.fail_alloc;
    }
    *bo = new Bo{bytes};
    *cpu = (bytes + 16383) & ~16383ull;
    ++M.bos;
    return 0;
}
static int m_import(void *, void *, uint64_t, uint64_t bytes, void **bo)
{
    if (M.fail_import) {
        return M.fail_import;
    }
    *bo = new Bo{bytes};
    ++M.bos;
    return 0;
}
static int m_map(void *, void *, void *, uint64_t, uint32_t) { return 0; }
static void m_release(void *, void *, void *bo, uint64_t)
{
    delete (Bo *)bo;
    --M.bos;
}
static int m_submit(void *, void *, const uint64_t *, const uint32_t *, uint32_t, uint64_t *fence)
{
    *fence = ++M.fence;
    return 0;
}
static int m_wait(void *, void *, uint64_t, uint64_t) { return 0; }
static uint64_t m_now(void *) { return 0; }
static void m_status(void *, void *, uint64_t *f, uint64_t *s) { *f = *s = 0; }
static void *m_memory(void *, void *) { return nullptr; }
static void *m_zalloc(size_t b) { return b > M.zalloc_limit ? nullptr : calloc(1, b); }
static void m_free(void *p, size_t) { free(p); }
static void *m_lock_new(void) { return new int(0); }
static void m_lock_free(void *l) { delete (int *)l; }
static void m_lock(void *l) { int *x = (int *)l; CHECK(*x == 0); *x = 1; }
static void m_unlock(void *l) { int *x = (int *)l; CHECK(*x == 1); *x = 0; }
static const KGDCore core = {nullptr, m_open, m_close, m_alloc, m_import, m_map, m_release, m_submit, m_wait, m_now,
    m_status, m_memory, m_zalloc, m_free, m_lock_new, m_lock_free, m_lock, m_unlock, nullptr};

static IOReturn
Alloc(KGDConnection *c, uint64_t bytes, uint64_t *h = nullptr)
{
    kga_bo_alloc a = {bytes, 12, 0};
    kga_handle out = {};
    const IOReturn r = KGDCall(c, KGA_BO_ALLOC, &a, sizeof(a), &out, sizeof(out));
    if (h) {
        *h = out.handle;
    }
    return r;
}
static IOReturn
Import(KGDConnection *c, uint64_t address, uint64_t bytes, uint64_t *h = nullptr)
{
    kga_bo_import a = {address, bytes};
    kga_handle out = {};
    const IOReturn r = KGDCall(c, KGA_BO_IMPORT, &a, sizeof(a), &out, sizeof(out));
    if (h) {
        *h = out.handle;
    }
    return r;
}
static IOReturn
Free(KGDConnection *c, uint64_t h)
{
    kga_handle in = {h};
    return KGDCall(c, KGA_BO_FREE, &in, sizeof(in), nullptr, 0);
}
static IOReturn
Map(KGDConnection *c, uint64_t h, uint64_t iova)
{
    kga_bo_map m = {h, iova, 3, 0, 2, 0};
    kga_bo_map_reply r = {};
    return KGDCall(c, KGA_BO_MAP, &m, sizeof(m), &r, sizeof(r));
}
static IOReturn
CpuMap(KGDConnection *c, uint64_t h)
{
    kga_cpu_map m = {};
    m.handle = h;
    kga_cpu_map_reply r = {};
    return KGDCall(c, KGA_BO_CPU_MAP, &m, sizeof(m), &r, sizeof(r));
}

static uint64_t sizes[KGD_HANDLES_MAX];

static std::string
Line(size_t i)
{
    CHECK(i < logged.size());
    std::string s = logged[i];
    CHECK(!s.empty() && s.back() == '\n');
    s.pop_back();
    return s;
}

/* Allocations and imports of several sizes, some mapped, some freed: the counts and the census */
static void
test_counts(void)
{
    KGDConnection c;
    CHECK(KGDOpen(&c, &core, (void *)1) == kIOReturnSuccess);
    std::vector<uint64_t> h16, h64, h1m, imp8;
    uint64_t h = 0, h256 = 0, i4a = 0, i4b = 0;
    for (int i = 0; i < 10; ++i) { CHECK(Alloc(&c, 16384, &h) == kIOReturnSuccess); h16.push_back(h); }
    for (int i = 0; i < 5; ++i) { CHECK(Alloc(&c, 65536, &h) == kIOReturnSuccess); h64.push_back(h); }
    for (int i = 0; i < 3; ++i) { CHECK(Alloc(&c, 1 << 20, &h) == kIOReturnSuccess); h1m.push_back(h); }
    CHECK(Alloc(&c, 256ull << 20, &h256) == kIOReturnSuccess);
    for (int i = 0; i < 4; ++i) {
        CHECK(Import(&c, 0x100000000ull + i * (16ull << 20), 8ull << 20, &h) == kIOReturnSuccess);
        imp8.push_back(h);
    }
    CHECK(Import(&c, 0x200000000ull, 4096, &i4a) == kIOReturnSuccess);
    CHECK(Import(&c, 0x200004000ull, 4096, &i4b) == kIOReturnSuccess);
    CHECK(c.count.peak == 25 && c.live == 25);
    CHECK(Map(&c, h1m[0], 1ull << 24) == kIOReturnSuccess);
    CHECK(Map(&c, h1m[1], 2ull << 24) == kIOReturnSuccess);
    CHECK(Map(&c, h64[0], 3ull << 24) == kIOReturnSuccess);
    CHECK(Map(&c, imp8[1], 4ull << 24) == kIOReturnSuccess);
    CHECK(CpuMap(&c, h16[9]) == kIOReturnSuccess);
    CHECK(CpuMap(&c, imp8[0]) == kIOReturnBadArgument);        /* an import: refused, counted as such */
    CHECK(Free(&c, h16[0]) == kIOReturnSuccess);
    CHECK(Free(&c, h16[1]) == kIOReturnSuccess);
    CHECK(Free(&c, imp8[3]) == kIOReturnSuccess);
    CHECK(Free(&c, imp8[3]) == kIOReturnBadArgument);          /* freed already: not counted again */
    const KGDCount &n = c.count;
    CHECK(n.allocs == 19 && n.imports == 6 && n.live_alloc == 17 && n.live_import == 5 && n.frees == 3);
    CHECK(n.peak == 25 && n.full == 0 && n.grow_failed == 0 && n.alloc_refused == 0 && n.import_refused == 0);
    const uint64_t all_alloc = 10 * 16384ull + 5 * 65536ull + 3 * (1ull << 20) + (256ull << 20);
    CHECK(n.alloc_made == all_alloc && n.alloc_bytes_peak == all_alloc && n.alloc_bytes == all_alloc - 2 * 16384);
    const uint64_t all_import = 4 * (8ull << 20) + 2 * 4096;
    CHECK(n.import_made == all_import && n.import_bytes_peak == all_import && n.import_bytes == all_import - (8ull << 20));
    CHECK(c.released == 3 && M.bos == 22);

    KGCCensus z;
    KGCTake(&c, &z, sizes);
    CHECK(z.state == KGDC_OPEN && z.capacity == 64 && z.live == 22 && z.scanned == 22 && z.released == 3);
    CHECK(z.kind[0].live == n.live_alloc && z.kind[1].live == n.live_import);
    const uint32_t want_a[KGC_SIZES] = {8, 5, 0, 3, 0, 0, 0, 1}, want_i[KGC_SIZES] = {2, 0, 0, 0, 0, 3, 0, 0};
    CHECK(!memcmp(z.kind[0].size, want_a, sizeof(want_a)) && !memcmp(z.kind[1].size, want_i, sizeof(want_i)));
    CHECK(z.kind[0].mapped == 3 && z.kind[1].mapped == 1 && z.kind[0].cpu == 1 && z.kind[1].cpu == 0);
    CHECK(z.kind[0].distinct == 4 && z.kind[1].distinct == 2);
    CHECK(z.kind[0].top_bytes[0] == 16384 && z.kind[0].top_count[0] == 8);
    CHECK(z.kind[0].top_bytes[1] == 65536 && z.kind[0].top_count[1] == 5);
    CHECK(z.kind[0].top_bytes[2] == (1 << 20) && z.kind[0].top_count[2] == 3);
    CHECK(z.kind[1].top_bytes[0] == (8ull << 20) && z.kind[1].top_count[0] == 3);
    CHECK(z.kind[1].top_bytes[1] == 4096 && z.kind[1].top_count[1] == 2);
    CHECK(z.kind[1].top_count[2] == 0 && z.kind[1].top_bytes[2] == 0);
    CHECK(z.calls == c.calls && z.refused == 2 && c.refused == 2);

    logged.clear();
    KGCPrint(2, "peak", 57, "backboardd", 123456, &z);
    CHECK(logged.size() == 5);
    CHECK(Line(0) == "KEBAB GPUSERVE: conn 2 peak; pid=57 name=backboardd age_s=123 state=1 live=22 peak=25 cap=64 "
        "full=0 grow_failed=0 calls=" + std::to_string(c.calls) + " refused=2");
    CHECK(Line(1) == "KEBAB GPUSERVE: conn 2 objects; allocs=19 live=17 refused=0 imports=6 live=5 refused=0 frees=3 "
        "released=3 mapped=3,1 cpu=1");
    CHECK(Line(2) == "KEBAB GPUSERVE: conn 2 kib; alloc=" + std::to_string((all_alloc - 32768) >> 10) + " peak=" +
        std::to_string(all_alloc >> 10) + " made=" + std::to_string(all_alloc >> 10) + " import=24584 peak=32776 "
        "made=32776");
    CHECK(Line(3) == "KEBAB GPUSERVE: conn 2 sizes; a=8,5,0,3,0,0,0,1 i=2,0,0,0,0,3,0,0");
    CHECK(Line(4) == "KEBAB GPUSERVE: conn 2 top; a=16kx8,64kx5,1024kx3 of 4 i=8192kx3,4kx2,0kx0 of 2");

    /* The close: everything goes back, the counts with it; a closed connection's census holds nothing */
    CHECK(KGDClose(&c) == kIOReturnSuccess);
    CHECK(c.state == KGDC_CLOSED && c.live == 0 && M.bos == 0);
    CHECK(n.live_alloc == 0 && n.live_import == 0 && n.alloc_bytes == 0 && n.import_bytes == 0);
    CHECK(n.frees == 3 && c.released == 25 && n.peak == 25 && n.allocs == 19);
    KGCTake(&c, &z, sizes);
    CHECK(z.state == KGDC_CLOSED && z.scanned == 0 && z.kind[0].live == 0 && z.kind[1].live == 0 && z.live == 0);
    CHECK(z.count.alloc_made == all_alloc);
    KGDDestroy(&c);
    printf("counts: ok\n");
}

/* A full table: refusals counted as such, not as the core's; one freed makes room again */
static void
test_full(void)
{
    KGDConnection c;
    CHECK(KGDOpen(&c, &core, (void *)1) == kIOReturnSuccess);
    uint64_t first = 0, h = 0;
    for (uint32_t i = 0; i < KGD_HANDLES_MAX; ++i) {
        CHECK(Alloc(&c, 4096, &h) == kIOReturnSuccess);
        if (!i) {
            first = h;
        }
    }
    CHECK(c.capacity == KGD_HANDLES_MAX && c.live == KGD_HANDLES_MAX && c.count.peak == KGD_HANDLES_MAX);
    CHECK(c.count.full == 0);
    CHECK(Alloc(&c, 4096) == kIOReturnNoResources);
    CHECK(Alloc(&c, 4096) == kIOReturnNoResources);
    CHECK(Import(&c, 0x300000000ull, 4096) == kIOReturnNoResources);
    CHECK(c.count.full == 3 && c.count.alloc_refused == 0 && c.count.import_refused == 0);
    CHECK(c.count.allocs == KGD_HANDLES_MAX && c.count.imports == 0);
    CHECK(Free(&c, first) == kIOReturnSuccess);
    CHECK(Alloc(&c, 8192) == kIOReturnSuccess);
    CHECK(c.live == KGD_HANDLES_MAX && c.count.peak == KGD_HANDLES_MAX && c.count.full == 3);

    KGCCensus z;
    KGCTake(&c, &z, sizes);
    CHECK(z.scanned == KGD_HANDLES_MAX && z.kind[0].live == KGD_HANDLES_MAX && z.kind[0].size[0] == KGD_HANDLES_MAX);
    CHECK(z.kind[0].distinct == 2 && z.kind[0].top_bytes[0] == 4096 && z.kind[0].top_count[0] == KGD_HANDLES_MAX - 1);
    CHECK(z.kind[0].top_bytes[1] == 8192 && z.kind[0].top_count[1] == 1);
    logged.clear();
    KGCPrint(0, "full", 57, "backboardd", 600000, &z);
    CHECK(Line(0).find(" live=4096 peak=4096 cap=4096 full=3 grow_failed=0 ") != std::string::npos);
    CHECK(Line(4) == "KEBAB GPUSERVE: conn 0 top; a=4kx4095,8kx1,0kx0 of 2 i=0kx0,0kx0,0kx0 of 0");

    CHECK(KGDClose(&c) == kIOReturnSuccess);
    CHECK(M.bos == 0 && c.count.live_alloc == 0 && c.count.alloc_bytes == 0 && c.count.frees == 1);
    KGDDestroy(&c);
    printf("full: ok\n");
}

/* The core's refusals, and a table that could not grow */
static void
test_refusals(void)
{
    KGDConnection c;
    CHECK(KGDOpen(&c, &core, (void *)1) == kIOReturnSuccess);
    M.fail_alloc = ENOMEM;
    CHECK(Alloc(&c, 4096) == kIOReturnNoMemory);
    M.fail_alloc = 0;
    M.fail_import = ENOSPC;
    CHECK(Import(&c, 0x400000000ull, 4096) == kIOReturnNoResources);   /* the core's: not a full table */
    M.fail_import = 0;
    CHECK(c.count.alloc_refused == 1 && c.count.import_refused == 1 && c.count.full == 0 && c.live == 0);
    CHECK(c.count.allocs == 0 && c.count.imports == 0 && c.count.peak == 0);
    for (uint32_t i = 0; i < KGD_HANDLES_FIRST; ++i) {
        CHECK(Alloc(&c, 4096) == kIOReturnSuccess);
    }
    M.zalloc_limit = KGD_HANDLES_FIRST * sizeof(KGDEntry);
    CHECK(Alloc(&c, 4096) == kIOReturnNoResources);
    M.zalloc_limit = SIZE_MAX;
    CHECK(c.count.grow_failed == 1 && c.count.full == 0 && c.capacity == KGD_HANDLES_FIRST);
    CHECK(Alloc(&c, 4096) == kIOReturnSuccess && c.capacity == 2 * KGD_HANDLES_FIRST);
    CHECK(c.count.allocs == KGD_HANDLES_FIRST + 1 && c.count.live_alloc == KGD_HANDLES_FIRST + 1);
    KGDDestroy(&c);                     /* closes it */
    CHECK(M.bos == 0);
    printf("refusals: ok\n");
}

/* The sort against std::sort; the commonest sizes, the smaller first on a tie */
static void
test_sort(void)
{
    std::mt19937_64 rng(87);
    static uint64_t v[KGD_HANDLES_MAX];
    for (uint32_t round = 0; round < 400; ++round) {
        const uint32_t n = round < 5 ? round : (uint32_t)(rng() % (KGD_HANDLES_MAX + 1));
        const uint32_t spread = 1 + (uint32_t)(rng() % 40);
        std::vector<uint64_t> w(n);
        for (uint32_t i = 0; i < n; ++i) {
            w[i] = ((rng() & 1) << 63) | ((1 + rng() % spread) << 12);
            v[i] = w[i];
        }
        KGCSort(v, n);
        std::sort(w.begin(), w.end());
        CHECK(std::equal(w.begin(), w.end(), v));
        KGCCensus z = {};
        KGCTop(&z, v, n);
        for (uint32_t k = 0; k < 2; ++k) {
            std::vector<std::pair<uint32_t, uint64_t>> runs;        /* count, bytes */
            for (uint32_t i = 0; i < n;) {
                uint32_t j = i;
                while (j < n && v[j] == v[i]) {
                    ++j;
                }
                if ((v[i] >> 63) == k) {
                    runs.push_back({j - i, v[i] & ~(1ull << 63)});
                }
                i = j;
            }
            CHECK(z.kind[k].distinct == runs.size());
            std::stable_sort(runs.begin(), runs.end(), [](auto a, auto b) { return a.first > b.first; });
            for (uint32_t t = 0; t < KGC_TOP; ++t) {
                const uint32_t want_n = t < runs.size() ? runs[t].first : 0;
                const uint64_t want_b = t < runs.size() ? runs[t].second : 0;
                CHECK(z.kind[k].top_count[t] == want_n && z.kind[k].top_bytes[t] == want_b);
            }
        }
    }
    printf("sort: ok\n");
}

/* The five lines with the largest numbers they can carry: each under the kernel printf's 255 bytes */
static void
test_lengths(void)
{
    KGCCensus z;
    memset(&z, 0xff, sizeof(z));
    z.count.alloc_bytes = z.count.alloc_bytes_peak = z.count.import_bytes = z.count.import_bytes_peak =
        (uint64_t)KGD_HANDLES_MAX << KGA_MAX_BO_SHIFT;
    z.count.alloc_made = z.count.import_made = 1ull << 62;      /* 4 EiB made over a life */
    for (uint32_t k = 0; k < 2; ++k) {
        for (uint32_t t = 0; t < KGC_TOP; ++t) {
            z.kind[k].top_bytes[t] = 1ull << KGA_MAX_BO_SHIFT;
        }
    }
    logged.clear();
    KGCPrint(7, "closed", -2147483647 - 1, "installcoordinatXYZ", UINT64_MAX, &z);
    size_t longest = 0;
    for (const auto &s : logged) {
        longest = std::max(longest, s.size());
    }
    printf("lengths: longest %zu bytes with the newline\n", longest);
    CHECK(logged.size() == 5 && longest <= 250);
    CHECK(Line(0).find(" name=installcoordinat age_s=") != std::string::npos);  /* the name cut at 16 */
}

static std::string
File(const char *path, size_t size = 40)
{
    char out[64];
    memset(out, 'Z', sizeof(out));
    kebab_runtime_file(path, out, size);
    CHECK(strlen(out) < size || !size);
    CHECK(out[size] == 'Z');            /* nothing written past it */
    return out;
}

static void
test_file(void)
{
    CHECK(File("/System/Library/PrivateFrameworks/Foo.framework/Foo") == "Foo");
    CHECK(File("/private/preboot/0123456789ABCDEF0123456789ABCDEF/System/Library/Extensions/AGX.bundle/AGXMetal") ==
        "AGXMetal");
    CHECK(File("dyld_shared_cache_arm64e") == "dyld_shared_cache_arm64e");
    CHECK(File("/x/12345678-1234-1234-1234-123456789abc.cache") == "*.cache");
    CHECK(File("/x/lib-0123456789abcdef0.dylib") == "li*.dylib");             /* b and the dash join the run */
    CHECK(File("/x/abcdef12345") == "abcdef12345");                          /* 11: kept */
    CHECK(File("/x/abcdef123456") == "*");                                   /* 12: masked */
    CHECK(File("/x/libvulkan_freedreno.dylib") == "libvulkan_freedreno.dylib");
    CHECK(File("/x/a b\x01\xff.so") == "a?b??.so");
    CHECK(File("/a/b/") == "");
    CHECK(File("") == "");
    const std::string longname(60, 'x');
    CHECK(File(("/y/" + longname).c_str()) == std::string(39, 'x'));
    CHECK(File("/y/abc", 1) == "");
    CHECK(File("/y/abcdef", 4) == "abc");                                    /* a short run cut at the end */
    char untouched = 'Q';
    kebab_runtime_file("/y/abc", &untouched, 0);
    CHECK(untouched == 'Q');
    printf("file: ok\n");
}

int
main(void)
{
    test_counts();
    test_full();
    test_refusals();
    test_sort();
    test_lengths();
    test_file();
    printf("all passed\n");
    return 0;
}
