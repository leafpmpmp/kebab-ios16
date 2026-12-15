// kebab hj-0027: our MTLTextureLayout block copy against Apple's answers (apple-answers.txt, from apple-probe.m on an Apple
// GPU). The same sizes, cases and source blocks as apple-probe.m; the memory starts as 0xa5 bytes as there, so the counts of
// blocks expected / zero / other must match Apple's "mem=" exactly. Also: the verdict the journal gives for the old rules
// (blockRefusal(..., true)) must match what the old header did, case by case.
// usage: layout_check APPLE_ANSWERS   (prints one line a case, then "PASS" or "FAIL n")
#include "BlockTextureMemory.h"
#include <stdio.h>
#include <stdlib.h>
#include <string>
#include <map>
#include <vector>
bool oldBlockCopy(uint64_t W, uint64_t H, void *texture, void *linear, uint64_t offset, uint64_t row, uint64_t image,
                  const uint64_t region[6], bool toTexture);
using namespace native_linear;

static void colourOf(uint64_t bx, uint64_t by, uint8_t c[4]) {
    c[0] = (uint8_t)(bx * 7 + by * 3); c[1] = (uint8_t)(bx * 5 + by * 11); c[2] = 0x80; c[3] = 0xff;
}
static void blockOf(uint64_t bx, uint64_t by, uint8_t out[16]) {
    static const uint8_t head[8] = {0xfc, 0xfd, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff};
    uint8_t c[4]; colourOf(bx, by, c); memcpy(out, head, 8);
    for (int i = 0; i < 4; i++) { uint16_t v = (uint16_t)(c[i] * 257); out[8 + 2 * i] = (uint8_t)v; out[9 + 2 * i] = (uint8_t)(v >> 8); }
}
static bool isZero(const uint8_t *b) { for (int i = 0; i < 16; i++) if (b[i]) return false; return true; }

struct Case { uint64_t row, offset, image; std::vector<Region> regions; };
static bool caseOf(const std::string &n, uint64_t W, uint64_t H, Case &c) {
    const uint64_t across = (W + 3) / 4, down = (H + 3) / 4, tight = across * 16;
    c = {tight, 0, tight * down, {{0, 0, 0, W, H, 1}}};
    if (n == "exact") {
    } else if (n == "image-floor") c.image = tight * (H / 4);
    else if (n == "image-minus-row") c.image = tight * (down - 1);
    else if (n == "image-zero") c.image = 0;
    else if (n == "region-blocks-up") c.regions[0] = {0, 0, 0, across * 4, down * 4, 1};
    else if (n == "region-past") c.regions[0] = {0, 0, 0, across * 4 + 4, down * 4 + 4, 1};
    else if (n == "region-short") c.regions[0] = {0, 0, 0, W - 2, H, 1};
    else if (n == "origin-odd") c.regions[0] = {2, 0, 0, W - 2, H, 1};
    else if (n == "region-in-blocks") c.regions[0] = {0, 0, 0, across, down, 1};
    else if (n == "row-padded") { c.row = tight + 64; c.image = c.row * down; }
    else if (n == "offset") c.offset = 4096;
    else if (n == "halves") {
        const uint64_t top = down / 2 * 4;
        c.regions = {{0, 0, 0, W, top, 1}, {0, top, 0, W, H - top, 1}};
    } else return false;
    return true;
}

int main(int argc, char **argv) {
    if (argc != 2) { fprintf(stderr, "usage: layout_check APPLE_ANSWERS\n"); return 2; }
    FILE *f = fopen(argv[1], "r");
    if (!f) { perror(argv[1]); return 2; }
    char line[512];
    int failures = 0, cases = 0;
    while (fgets(line, sizeof line, f)) {
        unsigned long long W, H, e, z, o;
        char name[64], copied[64];
        if (sscanf(line, "%llu %llu %63s copy=%63s mem=%llu/%llu/%llu", &W, &H, name, copied, &e, &z, &o) != 7) {
            printf("unreadable answer: %s", line); failures++; continue;
        }
        Case c;
        if (!caseOf(name, W, H, c)) { printf("unknown case %s\n", name); failures++; continue; }
        cases++;
        BlockLayout l;
        if (!blockPlan(W, H, 4, 4, 16, 4096, l)) { printf("%llu %llu %s: no plan\n", W, H, name); failures++; continue; }
        const uint64_t across = l.blocks.width, down = l.blocks.height, tight = across * 16;
        std::vector<uint8_t> linear(c.offset + c.row * down + 64), memory(l.blocks.bytes, 0xa5), oldMemory(l.blocks.bytes, 0xa5);
        for (uint64_t by = 0; by < down; by++)
            for (uint64_t bx = 0; bx < across; bx++) blockOf(bx, by, linear.data() + c.offset + by * c.row + bx * 16);
        std::string verdicts, oldVerdicts;
        bool beforeAgrees = true;
        for (const Region &r : c.regions) {
            const uint64_t at = c.offset + r.y / 4 * c.row + r.x / 4 * 16;
            const char *why = nullptr;
            blockCopy(l, memory.data(), linear.data(), at, c.row, c.image, 0, 0, r, true, &why);
            verdicts += std::string(verdicts.empty() ? "" : ",") + (why ? why : "ok");
            const uint64_t region[6] = {r.x, r.y, r.z, r.width, r.height, r.depth};
            const bool oldTook = oldBlockCopy(W, H, oldMemory.data(), linear.data(), at, c.row, c.image, region, true);
            const char *before = blockRefusal(l, c.row, c.image, r, true);
            oldVerdicts += std::string(oldVerdicts.empty() ? "" : ",") + (oldTook ? "ok" : before ? before : "span");
            if (oldTook != !before) beforeAgrees = false;
        }
        // Read back through the layout, exact region, tight rows, as apple-probe.m's copyFromTextureMemory.
        std::vector<uint8_t> back(tight * down, 0);
        const char *why = nullptr;
        const bool read = blockCopy(l, memory.data(), back.data(), 0, tight, tight * down, 0, 0, {0, 0, 0, W, H, 1}, false, &why);
        uint64_t counts[3] = {0, 0, 0};
        for (uint64_t by = 0; by < down; by++)
            for (uint64_t bx = 0; bx < across; bx++) {
                uint8_t want[16]; blockOf(bx, by, want);
                const uint8_t *got = back.data() + (by * across + bx) * 16;
                counts[!memcmp(got, want, 16) ? 0 : isZero(got) ? 1 : 2]++;
            }
        const bool agrees = read && counts[0] == e && counts[1] == z && counts[2] == o && beforeAgrees;
        printf("%llu %llu %-16s apple=%llu/%llu/%llu ours=%llu/%llu/%llu now=%s before=%s%s\n", W, H, name, e, z, o,
               (unsigned long long)counts[0], (unsigned long long)counts[1], (unsigned long long)counts[2], verdicts.c_str(), oldVerdicts.c_str(),
               agrees ? "" : !read ? "  FAIL (read back refused)" : !beforeAgrees ? "  FAIL (old verdict)" : "  FAIL");
        if (!agrees) failures++;
    }
    fclose(f);
    if (cases < 36) { printf("only %d cases\n", cases); failures++; }
    if (failures) printf("FAIL %d\n", failures); else printf("PASS %d cases\n", cases);
    return failures != 0;
}
