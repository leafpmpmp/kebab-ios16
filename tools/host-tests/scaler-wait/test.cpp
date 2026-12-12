// Host test for kebab 0086 (KebabScalerWait.h): what the scaler hands the GPU core's wait, what it keeps of the
// answer, and its log line. The kernel's calls are stand-ins.
#define KSC_HOST 1
#include <cassert>
#include <cerrno>
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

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

// The GPU core's count: each read returns the next value
static uint32_t dirty_seq[2];
static int dirty_reads;
static uint32_t kebab_gpu_dirty_now(void) { return dirty_seq[dirty_reads++ % 2]; }

#include "KebabGpuSurfaceNote.h"

// The GPU core's wait: arguments kept, answer given
static struct {
    int calls;
    void *memory;
    uintptr_t kernel;
    uint64_t bytes, budget;
    int dirty_reads_before;
} seen;
static int answer;
static bool fill_note = true;
static kebab_gpu_surface_note given;
extern "C" int kebab_gpu_surface_ready(void *memory, uintptr_t kernel, uint64_t bytes, uint64_t budget_ns,
    struct kebab_gpu_surface_note *note)
{
    ++seen.calls;
    seen.memory = memory;
    seen.kernel = kernel;
    seen.bytes = bytes;
    seen.budget = budget_ns;
    seen.dirty_reads_before = dirty_reads;
    if (note && fill_note) {
        *note = given;
    }
    return answer;
}

#include "KebabScalerWait.h"

int main()
{
    // A wait that waited: arguments, the note kept, dirty read once before and once after
    int memory_object = 0;
    dirty_seq[0] = 41;
    dirty_seq[1] = 3;
    answer = 0;
    given = {};
    given.looked = 1;
    given.dirty = 41;
    given.apart = 38;
    given.waited = 1;
    given.flushed = 1;
    given.marked = 2;
    given.fence = 123456;
    given.wait_us = 8123;
    given.flush_us = 911;
    struct ksc_wait w;
    memset(&w, 0xa5, sizeof(w));
    ksc_source_wait(&memory_object, 0xfffffe0012340000ull, 11239424, &w);
    assert(seen.calls == 1 && seen.memory == &memory_object && seen.kernel == 0xfffffe0012340000ull);
    assert(seen.bytes == 11239424 && seen.budget == 200ull * 1000 * 1000);
    assert(seen.dirty_reads_before == 1 && dirty_reads == 2);
    assert(w.result == 0 && w.dirty_before == 41 && w.dirty_after == 3);
    assert(w.note.fence == 123456 && w.note.waited == 1 && w.note.marked == 2 && w.note.apart == 38);
    ksc_wait_report(8, 977, &w);
    assert(logged.size() == 1);
    assert(logged[0] == "KEBAB SCALER WAIT: n=8 src=977 result=0 dirty=41,3 looked=1 busy=0 imports=41 apart=38 "
        "fence=123456 waited=1,8123us stuck=0 flushed=1,911us marked=2 all=0\n");

    // A wait that ran out: the error kept as a number
    answer = ETIMEDOUT;
    given.wait_us = 200004;
    given.marked = 0;
    ksc_source_wait(&memory_object, 0x4000, 16384, &w);
    assert(w.result == ETIMEDOUT && seen.calls == 2);
    ksc_wait_report(9, 1, &w);
    assert(logged.back().find(" result=" + std::to_string(ETIMEDOUT) + " ") != std::string::npos);
    assert(logged.back().find(" waited=1,200004us ") != std::string::npos);

    // An answer that leaves the note alone: nothing of the last transfer's note is kept
    fill_note = false;
    answer = 0;
    memset(&w, 0xa5, sizeof(w));
    ksc_source_wait(&memory_object, 0x4000, 16384, &w);
    assert(w.note.fence == 0 && w.note.waited == 0 && w.note.looked == 0 && w.result == 0);

    // The longest line fits under the kernel printf's 255 bytes, with every count at 10 digits and the flags 0 or 1
    given = {};
    given.looked = given.waited = given.flushed = given.all = given.stuck = given.busy = 1;
    given.dirty = given.apart = given.marked = 4294967295u;
    given.fence = given.wait_us = given.flush_us = 4294967295u;
    fill_note = true;
    answer = -2147483647 - 1;
    dirty_seq[0] = dirty_seq[1] = 4294967295u;
    ksc_source_wait(&memory_object, 1, 1, &w);
    ksc_wait_report(4294967295u, 4294967295u, &w);
    printf("longest line: %zu bytes\n", logged.back().size());
    assert(logged.back().size() <= 240);
    puts("ok");
    return 0;
}
