// kebab hj-0029 host test: NativeSourceTrace.h's plain C++ (the masking, the ring of encoders, the dumps and their caps, the
// line formats), built with the address, undefined-behaviour or thread sanitizer by ring-test.sh. Prints `PASS name` or
// `FAIL name: why` per check and a last line; exits 1 on any failure.
#include "NativeSourceTrace.h"
#include <atomic>
#include <thread>

using namespace source_trace;

static unsigned gPassed, gFailed;
static void check(const char *name, bool ok, const std::string &why = std::string()) {
  if (ok) {
    gPassed++;
    printf("PASS %s\n", name);
  } else {
    gFailed++;
    printf("FAIL %s: %s\n", name, why.c_str());
  }
}

static Tex tex(uint32_t object, uint32_t w, uint32_t h, uint32_t format = 80, uint32_t kind = 0, uint32_t surface = 0) {
  Tex t = {object, w, h, format, kind, surface};
  return t;
}
static size_t count(const std::string &s, const std::string &what) {
  size_t n = 0;
  for (size_t at = s.find(what); at != std::string::npos; at = s.find(what, at + 1)) n++;
  return n;
}
static std::vector<std::string> split(const std::string &s) {
  std::vector<std::string> out;
  size_t at = 0;
  for (;;) {
    const size_t nl = s.find('\n', at);
    out.push_back(s.substr(at, nl == std::string::npos ? std::string::npos : nl - at));
    if (nl == std::string::npos) return out;
    at = nl + 1;
  }
}

int main() {
  // ---- masking ----
  {
    const std::string a = maskPath("/private/var/mobile/Containers/Data/Application/0A1B2C3D-0000-1111-2222-333344445555/Library/Caches/x.ktx");
    check("mask: an app's container", a == "<app>/Library/Caches/x.ktx", a);
    const std::string g = maskPath("/var/mobile/Containers/Shared/AppGroup/AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE/snap.bin");
    check("mask: a group's container", g == "<group>/snap.bin", g);
    const std::string u = maskPath("/var/mobile/Library/SplashBoard/Snapshots/sceneID:com.apple.mobilesafari-default/0a1b2c3d-0000-1111-2222-333344445555@3x.ktx");
    check("mask: a UUID elsewhere", u == "/var/mobile/Library/SplashBoard/Snapshots/sceneID:com.apple.mobilesafari-default/UUID@3x.ktx", u);
    const std::string h = maskPath("/tmp/0123456789abcdef0123/x and 0123456789abcde/y");
    check("mask: 16 hex digits or more, not 15", h == "/tmp/HEX/x?and?0123456789abcde/y", h);
    const std::string d = maskPath("/tmp/01234567-89ab-cdef-0123/z");
    check("mask: a hex run with dashes", d == "/tmp/HEX/z", d);
    const std::string n = maskPath("/tmp/\x01\xc3\xa9x");
    check("mask: bytes outside printable ASCII", n == "/tmp/???x", n);
    const std::string l = maskPath(std::string(300, 'z').c_str());
    check("mask: at most 240 characters", l.size() == 240 && l.compare(237, 3, "...") == 0, std::to_string(l.size()));
    check("mask: none", maskPath(nullptr).empty() && maskPath("").empty());
    const std::string c = maskPath("/var/mobile/Containers/Data/Application/");
    check("mask: a container's root", c == "<app>/", c);
  }

  check("watched: 846 x 1827 only", watched(846, 1827) && !watched(1827, 846) && !watched(846, 1828) && !watched(847, 1827));

  // ---- the ring ----
  {
    Ring r(8);
    const Tex colors[2] = {tex(7, 846, 1827, 80, 0x21), tex(8, 16, 8, 81, 1, 99)};
    const uint8_t slots[2] = {0, 3}, loads[2] = {2, 1}, stores[2] = {1, 0};
    const uint64_t s1 = r.begin('R', 1000000, 42, colors, slots, loads, stores, 2);
    const uint64_t s2 = r.begin('B', 1000500, 42, nullptr, nullptr, nullptr, nullptr, 0);
    const uint64_t s3 = r.begin('C', 1001000, 43, nullptr, nullptr, nullptr, nullptr, 0);
    check("ring: numbers from 1", s1 == 1 && s2 == 2 && s3 == 3 && r.begun() == 3);
    r.sampled(s1, tex(100, 4, 4));
    r.sampled(s1, tex(100, 4, 4));   // again: once
    for (uint32_t i = 1; i < 10; i++) r.sampled(s1, tex(100 + i, 4, 4));
    r.traced(s1);
    r.copy(s2, tex(7, 846, 1827), tex(9, 846, 1827, 186));
    r.copy(s2, tex(1, 0, 0, 0, kBuffer), tex(9, 846, 1827, 186));
    r.copy(s2, tex(2, 0, 0, 0, kBuffer), tex(3, 0, 0, 0, kBuffer));
    r.sampled(0, tex(5, 1, 1));
    r.sampled(99, tex(5, 1, 1));
    uint64_t before, cut, oldest;
    const std::vector<std::string> lines = r.take(0, 2000000, 1, 0, 100, &before, &cut, &oldest);
    const std::string want1 = "G 1 #1 R t1000 cb42 traced c0=o7:846x1827:f80:k21:L2S1 c3=o8:16x8:f81:k1:s99:L1S0 "
                              "ft=o100:4x4:f80:k0,o101:4x4:f80:k0,o102:4x4:f80:k0,o103:4x4:f80:k0,o104:4x4:f80:k0,o105:4x4:f80:k0,"
                              "o106:4x4:f80:k0,o107:4x4:f80:k0,+";
    const std::string want2 = "G 1 #2 B t1000 cb42 cp=o7:846x1827:f80:k0>o9:846x1827:f186:k0,b1>o9:846x1827:f186:k0,+";
    const std::string want3 = "G 1 #3 C t1001 cb43";
    check("ring: the lines as stated", lines.size() == 3 && lines[0] == want1 && lines[1] == want2 && lines[2] == want3,
          lines.empty() ? "none" : lines[0] + " | " + (lines.size() > 1 ? lines[1] : "") + " | " + (lines.size() > 2 ? lines[2] : ""));
    check("ring: counts on the first take", before == 0 && cut == 0 && oldest == 1000000,
          std::to_string(before) + " " + std::to_string(cut) + " " + std::to_string(oldest));
    const std::vector<std::string> again = r.take(0, 2000000, 2, 0, 100, &before, &cut, &oldest);
    check("ring: each entry written once", again.empty() && before == 3, std::to_string(again.size()) + " " + std::to_string(before));
    // Wrapping: 8 entries kept; an overwritten one takes no texture.
    for (int i = 0; i < 9; i++) r.begin('C', 3000000 + i * 1000, 50, nullptr, nullptr, nullptr, nullptr, 0);
    r.sampled(4, tex(200, 1, 1));   // overwritten
    r.sampled(12, tex(201, 1, 1));  // live
    const std::vector<std::string> w = r.take(0, 9000000, 3, 0, 100, &before, &cut, &oldest);
    check("ring: the last 8 entries only, overwritten ones untouched", w.size() == 8 && w[0].compare(0, 9, "G 3 #5 C ") == 0 &&
          w[7].compare(0, 10, "G 3 #12 C ") == 0 && count(w[7], "ft=o201:") == 1 && oldest == 3001000 && before == 0,
          w.empty() ? "none" : w[0] + " ... " + w.back() + " oldest " + std::to_string(oldest));
    // A span: only entries begun within [from, to]; a limit cuts.
    Ring s(16);
    for (int i = 0; i < 10; i++) s.begin('B', 1000000 * (i + 1), 1, nullptr, nullptr, nullptr, nullptr, 0);
    const std::vector<std::string> span = s.take(3000000, 6000000, 4, 1000000, 3, &before, &cut, &oldest);
    check("ring: a span's entries, a limit's cut", span.size() == 3 && cut == 1 && span[0] == "G 4 #3 B t2000 cb1" && span[2] == "G 4 #5 B t4000 cb1",
          span.empty() ? "none" : span[0] + " | " + span.back() + " cut " + std::to_string(cut));
  }

  // ---- the dumps: header, span, caps ----
  {
    Ring r(kRingEntries);
    Dumps d;
    for (int i = 0; i < 100; i++) r.begin('R', 10000000 + i * 100000, 1, nullptr, nullptr, nullptr, nullptr, 0);   // 10 s to 19.9 s
    unsigned number = 0;
    const std::string t = d.dump(r, "size", 20000000, 0, &number);
    const std::vector<std::string> l = split(t);
    check("dump: its header and the 5 s before", number == 1 && l.size() == 51 &&
          l[0] == "G dump 1 why=size from t15000 to t20000 entries 50 written-before 0 cut 0 ring-from t10000" &&
          l[1] == "G 1 #51 R t15000 cb1" && l[50] == "G 1 #100 R t19900 cb1", l.empty() ? "none" : l[0] + " | " + l[1] + " n " + std::to_string(l.size()));
    const std::string t2 = d.dump(r, "purple", 20000000, 0);
    check("dump: a second dump writes nothing again", split(t2).size() == 1 && count(t2, "entries 0 written-before 50 ") == 1, split(t2)[0]);
    const std::string t3 = d.dump(r, "size", 1000, 0);
    check("dump: near the start, from 0", count(t3, "from t0 to t1 entries 0 ") == 1 && count(t3, "ring-from t10000") == 1, split(t3)[0]);
    // The lines cap: 40,000 entry lines in all, then dumps refused.
    Ring big(kRingEntries);
    Dumps c;
    size_t lines = 0;
    unsigned written = 0;
    uint64_t now = 100000000;
    for (int k = 0; k < 12; k++) {
      for (size_t i = 0; i < kRingEntries; i++) big.begin('B', now + i, 1, nullptr, nullptr, nullptr, nullptr, 0);
      now += kRingEntries + 1;
      const std::string x = c.dump(big, "size", now, 0);
      if (!x.empty()) {
        written++;
        lines += split(x).size() - 1;
      }
    }
    check("dump: the lines cap", lines == kMaxLines && c.lines() == kMaxLines && written == 10 && c.refused() == 2 && c.dumps() == 10,
          std::to_string(lines) + " " + std::to_string(written) + " " + std::to_string(c.refused()));
    // The dumps cap: 32.
    Dumps e;
    Ring small(4);
    unsigned made = 0;
    for (int k = 0; k < 40; k++) made += !e.dump(small, "size", 1000000 * k, 0).empty();
    check("dump: at most 32", made == kMaxDumps && e.dumps() == kMaxDumps && e.refused() == 8, std::to_string(made));
  }

  // ---- threads: encoders begun and fed on four threads while dumps are taken ----
  {
    Ring r(kRingEntries);
    Dumps d;
    std::atomic<bool> stop{false};
    std::atomic<uint64_t> clock{1};
    std::vector<std::thread> threads;
    for (int t = 0; t < 4; t++)
      threads.emplace_back([&, t] {
        for (int i = 0; i < 20000; i++) {
          const Tex c = tex(t, 846, 1827);
          const uint64_t seq = r.begin('R', clock.fetch_add(1), t, &c, nullptr, nullptr, nullptr, 1);
          r.sampled(seq, tex(i, 2, 2));
          r.copy(seq, tex(i, 2, 2), c);
          if (i % 7 == 0) r.traced(seq);
        }
      });
    size_t got = 0;
    std::thread dumper([&] {
      while (!stop) got += split(d.dump(r, "size", clock.load(), 0)).size() - 1;
    });
    for (auto &t : threads) t.join();
    stop = true;
    dumper.join();
    check("threads: every encoder numbered once", r.begun() == 80000, std::to_string(r.begun()));
    check("threads: dumps within their caps", d.dumps() <= kMaxDumps && got == d.lines() && got <= kMaxLines,
          std::to_string(d.dumps()) + " " + std::to_string(got));
  }

  if (gFailed) {
    printf("source trace ring: %u of %u checks FAILED\n", gFailed, gPassed + gFailed);
    return 1;
  }
  printf("source trace ring: %u checks passed\n", gPassed);
  return 0;
}
