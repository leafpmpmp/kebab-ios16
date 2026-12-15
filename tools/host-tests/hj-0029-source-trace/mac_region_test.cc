// kebab hj-0029 host test, on the Mac: NativeSourceTrace.h's region and stack readers (vm_region_recurse_64,
// proc_regionfilename, backtrace, dladdr), the calls the plug-in makes in backboardd. argv[1]: a file to map, in a folder
// named by a UUID. Prints `PASS name` or `FAIL name: why` per check and a last line; exits 1 on any failure.
#include "NativeSourceTrace.h"
#include <algorithm>
#include <fcntl.h>
#include <mach/vm_statistics.h>
#include <stdlib.h>
#include <sys/mman.h>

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
static bool has(const std::string &s, const std::string &what) {return s.find(what) != std::string::npos;}
static std::string hex(uint64_t v) {char t[32];snprintf(t, sizeof t, "%llx", (unsigned long long)v);return t;}

// Not a tail call (its frame stays on the stack, as the plug-in's callers' do).
__attribute__((noinline)) static std::string caller() {
  std::string s = stackText();
  s += "";
  return s;
}

int main(int argc, char **argv) {
  if (argc != 2) return 2;
  const size_t page = (size_t)getpagesize();
  // Anonymous private memory, touched.
  char *anon = (char *)mmap(nullptr, 4 * page, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
  memset(anon, 1, 4 * page);
  const std::string a = regionText(anon + page + 0x123);
  const Region ra = region(anon + page + 0x123);
  check("anonymous: found, the offset into its region, private, no file", ra.found && ra.start <= (uint64_t)(uintptr_t)anon &&
        has(a, " off0x" + hex((uintptr_t)anon + page + 0x123 - ra.start) + " ") &&
        ra.share == SM_PRIVATE && ra.external == 0 && has(a, " file=-") && ra.protection == (VM_PROT_READ | VM_PROT_WRITE), a);
  check("anonymous: no file to read", fileText(anon + page + 0x123).empty(), fileText(anon + page + 0x123));
  // A tagged allocation, as ImageIO marks its memory.
  vm_address_t tagged = 0;
  vm_allocate(mach_task_self(), &tagged, 2 * page, VM_FLAGS_ANYWHERE | VM_MAKE_TAG(VM_MEMORY_IMAGEIO));
  ((char *)tagged)[0] = 1;
  const std::string t = regionText((const void *)(tagged + 8));
  check("tagged: the allocator's tag (ImageIO's)", region((const void *)(tagged + 8)).tag == VM_MEMORY_IMAGEIO && has(t, " tag70 "), t);
  // One memory entry mapped twice, as a buffer shared with another process arrives: shared, two references.
  vm_address_t shared = 0, again = 0;
  vm_allocate(mach_task_self(), &shared, 2 * page, VM_FLAGS_ANYWHERE);
  memset((void *)shared, 2, 2 * page);
  memory_object_size_t entrySize = 2 * page;
  mach_port_t entry = MACH_PORT_NULL;
  mach_make_memory_entry_64(mach_task_self(), &entrySize, shared, VM_PROT_READ | VM_PROT_WRITE, &entry, MACH_PORT_NULL);
  vm_map(mach_task_self(), &again, 2 * page, 0, VM_FLAGS_ANYWHERE, entry, 0, FALSE, VM_PROT_READ, VM_PROT_READ, VM_INHERIT_NONE);
  const Region r1 = region((const void *)shared), r2 = region((const void *)again);
  check("mapped twice: shared, its object referenced twice", again && r1.found && r2.found && r2.refs >= 2 &&
        (r2.share == SM_TRUESHARED || r2.share == SM_SHARED || r2.share == SM_SHARED_ALIASED) && has(regionText((const void *)again), " rc"),
        "sm " + std::to_string(r1.share) + "/" + std::to_string(r2.share) + " rc " + std::to_string(r1.refs) + "/" + std::to_string(r2.refs));
  // A copy-on-write copy, as a copied buffer reads until written.
  vm_address_t copy = 0;
  vm_prot_t cur = 0, max = 0;
  vm_remap(mach_task_self(), &copy, 2 * page, 0, VM_FLAGS_ANYWHERE, mach_task_self(), (vm_address_t)anon, TRUE, &cur, &max, VM_INHERIT_DEFAULT);
  const Region rc = region((const void *)copy);
  check("a copy: copy-on-write", copy && rc.found && rc.share == SM_COW && has(regionText((const void *)copy), " sm1 "),
        "sm " + std::to_string(rc.share) + " " + regionText((const void *)copy));
  // A file mapped shared: external (file=+), and its path, read apart, masked (the folder's UUID).
  const int fd = open(argv[1], O_RDWR);
  char *file = fd >= 0 ? (char *)mmap(nullptr, 2 * page, PROT_READ, MAP_SHARED, fd, 0) : (char *)MAP_FAILED;
  if (file == MAP_FAILED) {
    check("file: mapped", false, "not mapped");
  } else {
    volatile char c = file[page];
    (void)c;
    const std::string f = regionText(file + page + 16);
    const Region rf = region(file + page + 16);
    const std::string path = fileText(file + page + 16);
    const std::string name = path.compare(0, 5, "file=") == 0 ? path.substr(5) : std::string();
    std::string uuid = argv[1];
    uuid = uuid.substr(0, uuid.rfind('/'));
    uuid = uuid.substr(uuid.rfind('/') + 1);
    check("file: external, its offset, file=+ in the region's text", rf.found && rf.external == 1 && rf.start == (uint64_t)(uintptr_t)file &&
          has(f, " off0x" + hex(page + 16) + " ") && has(f, " file=+") && !has(f, "region.bin"), f);
    check("file: its path read apart, the UUID masked", name.size() >= 16 && name.compare(name.size() - 16, 16, "/UUID/region.bin") == 0 &&
          !has(path, uuid) && uuid.size() == 36,
          "ext " + std::to_string(rf.external) + " sm " + std::to_string(rf.share) + " name ends " + (name.size() > 16 ? name.substr(name.size() - 16) : name));
  }
  // Nothing mapped there.
  check("unmapped: none", regionText((const void *)0x1000) == "region=none" && !region((const void *)0x1000).found, regionText((const void *)0x1000));
  // A submap: the shared cache's text, read through it.
  const std::string sc = regionText((const void *)&getpid);
  const Region rs = region((const void *)&getpid);
  check("shared cache: found through its submap, executable", rs.found && (rs.protection & VM_PROT_EXECUTE) && has(sc, " pr5/"), sc);
  // The stack: this binary's caller first, then main, as image+offset.
  const std::string st = caller();
  const char *me = strrchr(getprogname(), '/');
  me = me ? me + 1 : getprogname();
  const std::string first = std::string("st=") + me + "+0x";
  // The first frame is the return address in caller(): past its start, within its few instructions; then main, then dyld's start.
  const std::string mine = frameText((uintptr_t)&caller);
  const unsigned long long at = strtoull(st.c_str() + first.size(), nullptr, 16), start = strtoull(mine.c_str() + mine.find("+0x") + 3, nullptr, 16);
  Dl_info self = {};
  dladdr((const void *)&caller, &self);
  check("stack: the caller first, as image+offset, then main, then dyld", st.compare(0, first.size(), first) == 0 &&
        std::count(st.begin(), st.end(), ';') == 2 && at > start && at < start + 0x100 && !has(st, "?0x") &&
        start == (uintptr_t)&caller - (uintptr_t)self.dli_fbase,
        st.substr(0, 120) + " caller at " + mine);
  // A library's address, with the top bits set as a signed pointer's would be.
  const std::string fm = frameText((uintptr_t)&getpid), fs = frameText((uintptr_t)&getpid | (0xa5ULL << 56));
  check("frame: a library's address by its name; the top bits masked", fm.compare(0, 25, "libsystem_kernel.dylib+0x") == 0 && fm == fs, fm + " " + fs);
  check("frame: no image", frameText(0x1000) == "?0x1000", frameText(0x1000));
  if (gFailed) {
    printf("source trace region: %u of %u checks FAILED\n", gFailed, gPassed + gFailed);
    return 1;
  }
  printf("source trace region: %u checks passed\n", gPassed);
  return 0;
}
