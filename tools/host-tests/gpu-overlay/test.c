/* Host test of kebab 0072: the format header with the real records of the generation build.sh names, malformed records, and the kernel
 * file's every-boot check, mount, report and staging over a scratch tree (kshim.c). */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>
#include <zlib.h>
#include <openssl/sha.h>
#include "kebab_gpu_overlay_format.h"

/* The generation under test and its files' total bytes (its gpu-overlay-N.json's file_bytes): build.sh sets both. */
#ifndef KGO_TEST_GENERATION
#error build with -DKGO_TEST_GENERATION=N -DKGO_TEST_FILE_BYTES=B (build.sh N B)
#endif
#define KGO_STR2(x) #x
#define KGO_STR(x) KGO_STR2(x)

struct kmount;
void kebab_gpu_overlay_prepare(void);
void kebab_gpu_overlay_report(void);
int kebab_gpu_overlay_stage(struct kmount *preboot);
extern bool kebab_gpu_overlay_staged;
void kshim_setup(const char *scratch, const void *blob, size_t blob_size, uint64_t offset, uint64_t partition);
const char *kshim_root(void);
void kshim_preboot_readonly(int ro);
void kshim_foreign(const char *rel);
void kshim_properties(const void *m, unsigned int ms, const void *s, unsigned int ss);
long kshim_alloc_outstanding(void);
int kshim_overlay_mounted(void);
void kshim_reset_overlay(void);
struct kmount *kshim_preboot_mount(void);
void kshim_bootb_poke(uint64_t at, uint8_t value);
void kshim_bootb_size(uint64_t bytes);
int kshim_live_vnodes(void);
extern int kshim_fail_mount, kshim_fail_unmount, kshim_mount_wrong_flags;

static int fails, passes;
#define CHECK(cond, ...) do { if (!(cond)) { printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); \
	printf("\n"); fails++; } else { passes++; } } while (0)

static uint8_t *slurp(const char *path, size_t *size)
{
	FILE *f = fopen(path, "rb");
	uint8_t *b;
	long n;
	if (!f) { perror(path); exit(2); }
	fseek(f, 0, SEEK_END); n = ftell(f); fseek(f, 0, SEEK_SET);
	b = malloc((size_t)n + 1);
	if (fread(b, 1, (size_t)n, f) != (size_t)n) { perror(path); exit(2); }
	fclose(f);
	*size = (size_t)n;
	return b;
}

/* ---- a small manifest builder for malformed cases ---- */
struct mb { uint8_t b[8192]; size_t n; uint32_t count; };

static void mb_start(struct mb *m) { memset(m, 0, sizeof(*m)); memcpy(m->b, "KGPUOV01", 8); m->n = 24; }
static void put32(uint8_t *p, uint32_t v) { memcpy(p, &v, 4); }
static void put64(uint8_t *p, uint64_t v) { memcpy(p, &v, 8); }
static void mb_add(struct mb *m, uint8_t kind, uint32_t mode, uint64_t size, int hash, const char *path)
{
	uint8_t *e = m->b + m->n;
	size_t len = strlen(path), padded = (len + 3) & ~(size_t)3;
	e[0] = kind;
	e[2] = (uint8_t)len; e[3] = (uint8_t)(len >> 8);
	put32(e + 4, mode);
	put64(e + 8, size);
	if (hash) memset(e + 16, 0xab, 32);
	memcpy(e + 48, path, len);
	m->n += 48 + padded;
	m->count++;
}
static enum kgo_reason mb_parse(struct mb *m, uint32_t generation, int *failed)
{
	static struct kgo_manifest out;
	put32(m->b + 8, generation);
	put32(m->b + 12, m->count);
	put32(m->b + 16, (uint32_t)m->n);
	return kgo_manifest_parse(m->b, m->n, &out, failed);
}

static void format_tests(const uint8_t *man, size_t man_size, const uint8_t *stage, size_t stage_size,
    const uint8_t *blob, size_t blob_size, struct kgo_manifest *m, uint8_t **archive_out)
{
	struct kgo_stage s;
	const uint8_t *data[KGO_ENTRIES_MOST];
	uint8_t *copy, *archive;
	uLongf length;
	int failed;
	enum kgo_reason r;

	r = kgo_manifest_parse(man, man_size, m, &failed);
	CHECK(r == KGO_OK, "real manifest: %s at %d", kgo_reason_names[r], failed);
	CHECK(m->generation == KGO_TEST_GENERATION && m->count == 8 && m->file_bytes == KGO_TEST_FILE_BYTES, "real manifest fields %u %u %llu",
	    m->generation, m->count, (unsigned long long)m->file_bytes);
	r = kgo_stage_parse(stage, stage_size, m, &s);
	CHECK(r == KGO_OK, "real stage: %s", kgo_reason_names[r]);
	CHECK(s.offset == 0x4800000 && s.partition_bytes == 0x6000000 && s.compressed == blob_size, "stage fields");
	archive = malloc(s.length);
	length = s.length;
	CHECK(uncompress(archive, &length, blob, blob_size) == Z_OK && length == s.length, "inflate");
	r = kgo_archive_check(archive, s.length, m, data, &failed);
	CHECK(r == KGO_OK, "real archive: %s at %d", kgo_reason_names[r], failed);
	for (uint32_t i = 0; i < m->count; i++) {
		uint8_t d[32];
		if (m->entry[i].kind != KGO_KIND_FILE) { CHECK(data[i] == NULL, "dir data"); continue; }
		SHA256(data[i], m->entry[i].size, d);
		CHECK(!memcmp(d, m->entry[i].sha256, 32), "file %u sha", i);
	}
	CHECK(kgo_child(m, -1, "NativeAdrenoMetal.bundle", 24) == 0, "child bundle");
	CHECK(kgo_child(m, -1, "NativeAdrenoMetal.clients", 25) == 6, "child clients");
	CHECK(kgo_child(m, -1, "NativeAdrenoMetal.publish", 25) == 7 && m->entry[7].kind == KGO_KIND_FILE && m->entry[7].size == 0,
	    "child publish, an empty file");
	CHECK(kgo_child(m, -1, "Info.plist", 10) == -1, "no Info.plist at the root");
	CHECK(kgo_child(m, 0, "Info.plist", 10) == 1, "Info.plist in the bundle");
	CHECK(kgo_child(m, 0, "Info.plis", 9) == -1, "prefix is not a child");
	CHECK(kgo_children(m, -1) == 3 && kgo_children(m, 0) == 4 && kgo_children(m, 3) == 1, "children counts");

	/* Mutations of the real manifest. */
	copy = malloc(man_size + 8);
#define MUT(off, val, want) do { struct kgo_manifest t; memcpy(copy, man, man_size); copy[off] = (uint8_t)(val); \
	r = kgo_manifest_parse(copy, man_size, &t, &failed); \
	CHECK(r == (want), "mutation at %d: %s, wanted %s", (int)(off), kgo_reason_names[r], kgo_reason_names[want]); } while (0)
	MUT(0, 'X', KGO_R_HEADER);
	MUT(20, 1, KGO_R_HEADER);
	MUT(16, man[16] + 4, KGO_R_HEADER);
	MUT(8, 0, KGO_R_GENERATION);
	MUT(12, 0, KGO_R_ENTRIES);
	MUT(12, 33, KGO_R_ENTRIES);
	MUT(12, 9, KGO_R_TRUNCATED);
	MUT(24, 3, KGO_R_KIND);
	MUT(25, 1, KGO_R_KIND);
	MUT(28, 0xff, KGO_R_MODE);
	MUT(32, 1, KGO_R_SIZE);
	MUT(40, 1, KGO_R_SIZE);
	MUT(72, '/', KGO_R_PATH);
	MUT(72, ' ', KGO_R_PATH);
	MUT(144, 'X', KGO_R_PARENT);
	MUT(96 + 4, 0xff, KGO_R_MODE);   /* Info.plist 0644 -> 0777 low byte */
	{
		struct kgo_manifest t;
		memcpy(copy, man, man_size);
		memset(copy + man_size, 0, 4);
		put32(copy + 16, (uint32_t)man_size + 4);
		r = kgo_manifest_parse(copy, man_size + 4, &t, &failed);
		CHECK(r == KGO_R_TRAILING, "trailing: %s", kgo_reason_names[r]);
		memcpy(copy, man, man_size);
		put64(copy + 96 + 8, 65ull << 20);
		r = kgo_manifest_parse(copy, man_size, &t, &failed);
		CHECK(r == KGO_R_SIZE, "file > 64 MiB: %s", kgo_reason_names[r]);
		for (size_t cut = 0; cut < man_size; cut += 7) {
			memcpy(copy, man, man_size);
			put32(copy + 16, (uint32_t)cut);
			r = kgo_manifest_parse(copy, cut, &t, &failed);
			CHECK(r != KGO_OK, "truncated at %zu parsed", cut);
		}
	}
	free(copy);

	/* Synthetic manifests. */
	{
		struct mb b;
		char longpath[260];
#define SYN(want, ...) do { mb_start(&b); __VA_ARGS__; r = mb_parse(&b, 1, &failed); \
	CHECK(r == (want), "synthetic line %d: %s, wanted %s", __LINE__, kgo_reason_names[r], kgo_reason_names[want]); } while (0)
		SYN(KGO_OK, mb_add(&b, 1, 0755, 0, 0, "a"); mb_add(&b, 2, 0644, 3, 1, "a/b"); mb_add(&b, 2, 0755, 0, 1, "c"));
		SYN(KGO_R_DUPLICATE, mb_add(&b, 1, 0755, 0, 0, "a"); mb_add(&b, 1, 0755, 0, 0, "a"));
		SYN(KGO_R_DUPLICATE, mb_add(&b, 1, 0755, 0, 0, "a"); mb_add(&b, 2, 0644, 1, 1, "a/b"); mb_add(&b, 2, 0644, 1, 1, "a/b"));
		SYN(KGO_R_PARENT, mb_add(&b, 2, 0644, 1, 1, "a/b"); mb_add(&b, 1, 0755, 0, 0, "a"));
		SYN(KGO_R_PARENT, mb_add(&b, 2, 0644, 1, 1, "a"); mb_add(&b, 2, 0644, 1, 1, "a/b"));
		SYN(KGO_R_PARENT, mb_add(&b, 1, 0755, 0, 0, "a"); mb_add(&b, 2, 0644, 1, 1, "a/x/b"));
		SYN(KGO_R_PATH, mb_add(&b, 1, 0755, 0, 0, ".."));
		SYN(KGO_R_PATH, mb_add(&b, 1, 0755, 0, 0, "."));
		SYN(KGO_R_PATH, mb_add(&b, 1, 0755, 0, 0, "a"); mb_add(&b, 2, 0644, 1, 1, "a/../b"));
		SYN(KGO_R_PATH, mb_add(&b, 1, 0755, 0, 0, "a"); mb_add(&b, 2, 0644, 1, 1, "a//b"));
		SYN(KGO_R_PATH, mb_add(&b, 1, 0755, 0, 0, "a/"));
		SYN(KGO_R_PATH, mb_add(&b, 1, 0755, 0, 0, "a\\b"));
		SYN(KGO_OK, mb_add(&b, 1, 0755, 0, 0, "..a"); mb_add(&b, 2, 0644, 1, 1, "..a/b.c+d_e-f"));
		SYN(KGO_R_MODE, mb_add(&b, 1, 0750, 0, 0, "a"));
		SYN(KGO_R_MODE, mb_add(&b, 2, 04755, 1, 1, "a"));
		SYN(KGO_R_SIZE, mb_add(&b, 1, 0755, 0, 1, "a"));
		SYN(KGO_R_SIZE, mb_add(&b, 2, 0644, 60u << 20, 1, "a"); mb_add(&b, 2, 0644, 60u << 20, 1, "b");
		    mb_add(&b, 2, 0644, 60u << 20, 1, "c"));
		memset(longpath, 'x', sizeof(longpath)); longpath[200] = 0;
		SYN(KGO_OK, mb_add(&b, 2, 0644, 1, 1, longpath));
		longpath[200] = 'x'; longpath[201] = 0;
		SYN(KGO_R_PATH, mb_add(&b, 2, 0644, 1, 1, longpath));
		SYN(KGO_R_PADDING, mb_add(&b, 2, 0644, 1, 1, "a"); b.b[24 + 48 + 2] = 1);
		mb_start(&b);
		mb_add(&b, 2, 0644, 1, 1, "a");
		r = mb_parse(&b, 10000, &failed);
		CHECK(r == KGO_R_GENERATION, "generation 10000: %s", kgo_reason_names[r]);
		r = mb_parse(&b, 9999, &failed);
		CHECK(r == KGO_OK, "generation 9999: %s", kgo_reason_names[r]);
		mb_start(&b);
		for (int i = 0; i < 33; i++) { char n[8]; snprintf(n, sizeof(n), "f%d", i); mb_add(&b, 2, 0644, 1, 1, n); }
		r = mb_parse(&b, 1, &failed);
		CHECK(r == KGO_R_ENTRIES, "33 entries: %s", kgo_reason_names[r]);
	}

	/* Stage record mutations. */
	{
		uint8_t st[64];
		struct kgo_stage t;
#define STG(edit, want) do { memcpy(st, stage, 64); edit; r = kgo_stage_parse(st, 64, m, &t); \
	CHECK(r == (want), "stage line %d: %s", __LINE__, kgo_reason_names[r]); } while (0)
		STG((void)0, KGO_OK);
		STG(st[0] = 'X', KGO_R_STAGE);
		STG(put64(st + 8, 0), KGO_R_STAGE);
		STG(put64(st + 8, 0x4800001), KGO_R_STAGE);
		STG(put64(st + 16, 0x6000001), KGO_R_STAGE);
		STG(put32(st + 24, 0), KGO_R_STAGE);
		STG(put32(st + 28, s.length + 1), KGO_R_STAGE);
		STG(put64(st + 8, 0x6000000), KGO_R_STAGE);
		STG(put64(st + 8, 0x6000000 - 0x1000), KGO_R_STAGE);
		STG(put64(st + 8, 0xfffffffffffff000ull), KGO_R_STAGE);
		r = kgo_stage_parse(stage, 63, m, &t);
		CHECK(r == KGO_R_STAGE, "stage 63 bytes");
	}

	/* Archive mutations. */
	{
		uint8_t *a = malloc(s.length);
		struct { size_t at; int delta; } cases[] = { {0, 1}, {8, 1}, {12, 1}, {16, 1}, {17, 1}, {18, 1}, {20, 1},
		    {24, 1}, {28, 1}, {28 + 24, 1} };
		for (size_t k = 0; k < sizeof(cases) / sizeof(cases[0]); k++) {
			memcpy(a, archive, s.length);
			a[cases[k].at] = (uint8_t)(a[cases[k].at] + cases[k].delta);
			r = kgo_archive_check(a, s.length, m, data, &failed);
			CHECK(r != KGO_OK, "archive mutation at %zu passed", cases[k].at);
		}
		r = kgo_archive_check(archive, s.length - 1, m, data, &failed);
		CHECK(r != KGO_OK, "short archive passed");
		for (uint64_t cut = 0; cut < 4096; cut += 13) {
			r = kgo_archive_check(archive, cut, m, data, &failed);
			CHECK(r != KGO_OK, "archive cut at %llu passed", (unsigned long long)cut);
		}
		free(a);
	}
	*archive_out = archive;
}

/* ---- kernel paths ---- */
static char overlay_dir[4096];

static void run(const char *what)
{
	printf("---- %s\n", what);
	fflush(stdout);
}

static int in_child(void (*fn)(void))
{
	pid_t pid;
	int status;
	fflush(stdout);
	pid = fork();
	if (pid == 0) { fn(); fflush(stdout); _exit(0); }
	waitpid(pid, &status, 0);
	return WIFEXITED(status) ? WEXITSTATUS(status) : 100 + WTERMSIG(status);
}

static void prepare_unmount_fails(void)
{
	kshim_mount_wrong_flags = 1;
	kshim_fail_unmount = 1;
	kebab_gpu_overlay_prepare();
}

static void clean(void)
{
	CHECK(kshim_alloc_outstanding() == 0, "allocations outstanding: %ld", kshim_alloc_outstanding());
	CHECK(kshim_live_vnodes() == 0, "vnodes held: %d", kshim_live_vnodes());
}

static void set_path(char *out, size_t n, const char *rel)
{
	snprintf(out, n, "%s/%s", overlay_dir, rel);
}

static void with_change(const char *what, void (*change)(int undo), const char *want_failure)
{
	run(what);
	change(0);
	kshim_reset_overlay();
	kshim_preboot_readonly(1);
	kebab_gpu_overlay_prepare();
	CHECK(!kshim_overlay_mounted(), "%s: mounted anyway", what);
	(void)want_failure;
	clean();
	change(1);
}

static void flip_byte(int undo)
{
	char p[4200];
	int fd;
	uint8_t v;
	set_path(p, sizeof(p), "NativeAdrenoMetal.bundle/Info.plist");
	chmod(p, 0644);
	fd = open(p, O_RDWR);
	pread(fd, &v, 1, 100);
	v ^= 1;
	pwrite(fd, &v, 1, 100);
	close(fd);
	(void)undo;
}

static void extra_file(int undo)
{
	char p[4200];
	set_path(p, sizeof(p), "NativeAdrenoMetal.bundle/_CodeSignature/extra");
	if (undo) { unlink(p); return; }
	close(open(p, O_WRONLY | O_CREAT, 0644));
}

static void extra_root_file(int undo)
{
	char p[4200];
	set_path(p, sizeof(p), "NativeAdrenoMetal.extra");
	if (undo) { unlink(p); return; }
	close(open(p, O_WRONLY | O_CREAT, 0644));
}

static void missing_file(int undo)
{
	char p[4200], q[4200];
	set_path(p, sizeof(p), "NativeAdrenoMetal.clients");
	snprintf(q, sizeof(q), "%s/../moved-clients", overlay_dir);
	if (undo) rename(q, p); else rename(p, q);
}

static void wrong_mode(int undo)
{
	char p[4200];
	set_path(p, sizeof(p), "NativeAdrenoMetal.bundle/libvulkan_freedreno.dylib");
	chmod(p, undo ? 0755 : 0775);
}

static void wrong_dir_mode(int undo)
{
	char p[4200];
	set_path(p, sizeof(p), "NativeAdrenoMetal.bundle/_CodeSignature");
	chmod(p, undo ? 0755 : 0777);
}

static void foreign_owner(int undo)
{
	kshim_foreign(undo ? NULL : ".hios-gpu-" KGO_STR(KGO_TEST_GENERATION) "/NativeAdrenoMetal.bundle/NativeAdrenoMetal");
}

static void hard_link(int undo)
{
	char p[4200], q[4200];
	set_path(p, sizeof(p), "NativeAdrenoMetal.clients");
	snprintf(q, sizeof(q), "%s/../clients-link", overlay_dir);
	if (undo) unlink(q); else link(p, q);
}

static void symlink_file(int undo)
{
	char p[4200], q[4200];
	set_path(p, sizeof(p), "NativeAdrenoMetal.clients");
	snprintf(q, sizeof(q), "%s/../real-clients", overlay_dir);
	if (undo) { unlink(p); rename(q, p); }
	else { rename(p, q); symlink(q, p); }
}

static void dir_is_file(int undo)
{
	char p[4200], q[4200];
	set_path(p, sizeof(p), "NativeAdrenoMetal.bundle/_CodeSignature");
	snprintf(q, sizeof(q), "%s/../real-cs", overlay_dir);
	if (undo) { unlink(p); rename(q, p); }
	else { rename(p, q); close(open(p, O_WRONLY | O_CREAT, 0755)); }
}

static void same_size_other_bytes(int undo)
{
	flip_byte(undo);
}

int main(int argc, char **argv)
{
	size_t man_size, stage_size, blob_size;
	uint8_t *man, *stage, *blob, *archive = NULL;
	struct kgo_manifest m;
	int error, code;
	char scratch[4096];

	if (argc != 5) { fprintf(stderr, "usage: test MANIFEST STAGE BLOB SCRATCH\n"); return 2; }
	man = slurp(argv[1], &man_size);
	stage = slurp(argv[2], &stage_size);
	blob = slurp(argv[3], &blob_size);
	snprintf(scratch, sizeof(scratch), "%s", argv[4]);
	format_tests(man, man_size, stage, stage_size, blob, blob_size, &m, &archive);
	free(archive);
	printf("format: %d passed, %d failed\n", passes, fails);

	kshim_setup(scratch, blob, blob_size, 0x4800000, 0x6000000);
	snprintf(overlay_dir, sizeof(overlay_dir), "%s/preboot/.hios-gpu-" KGO_STR(KGO_TEST_GENERATION), kshim_root());

	run("absent: no manifest");
	kshim_properties(NULL, 0, NULL, 0);
	kebab_gpu_overlay_prepare();
	CHECK(!kshim_overlay_mounted(), "absent mounted");
	error = kebab_gpu_overlay_stage(kshim_preboot_mount());
	CHECK(error == 0 && !kebab_gpu_overlay_staged, "stage without a stage record: %d", error);
	clean();

	run("every boot before staging: nothing there");
	kshim_properties(man, (unsigned int)man_size, NULL, 0);
	kshim_preboot_readonly(1);
	kebab_gpu_overlay_prepare();
	CHECK(!kshim_overlay_mounted(), "mounted with nothing there");
	clean();

	run("stage record without a manifest");
	kshim_properties(NULL, 0, stage, (unsigned int)stage_size);
	error = kebab_gpu_overlay_stage(kshim_preboot_mount());
	CHECK(error == EINVAL, "stage without manifest: %d", error);
	clean();

	run("staging with Preboot read-only: refused");
	kshim_properties(man, (unsigned int)man_size, stage, (unsigned int)stage_size);
	kshim_preboot_readonly(1);
	error = kebab_gpu_overlay_stage(kshim_preboot_mount());
	CHECK(error == EPERM && !kebab_gpu_overlay_staged, "read-only stage: %d", error);
	clean();

	run("staging with a corrupted blob: refused");
	kshim_preboot_readonly(0);
	kshim_bootb_poke(0x4800000 + 1000, 0x5a);
	error = kebab_gpu_overlay_stage(kshim_preboot_mount());
	CHECK(error == EBADMSG && !kebab_gpu_overlay_staged, "corrupt blob: %d", error);
	kshim_bootb_poke(0x4800000 + 1000, blob[1000]);
	clean();

	run("staging with a different boot_b size: refused");
	kshim_bootb_size(0x4000000 * 2);
	error = kebab_gpu_overlay_stage(kshim_preboot_mount());
	CHECK(error == ERANGE && !kebab_gpu_overlay_staged, "other boot_b size: %d", error);
	kshim_bootb_size(0x6000000);
	clean();

	run("staging with no boot image header: refused");
	kshim_bootb_poke(0, 'X');
	error = kebab_gpu_overlay_stage(kshim_preboot_mount());
	CHECK(error == EFTYPE && !kebab_gpu_overlay_staged, "no header: %d", error);
	kshim_bootb_poke(0, 'A');
	clean();

	run("staging");
	error = kebab_gpu_overlay_stage(kshim_preboot_mount());
	CHECK(error == 0 && kebab_gpu_overlay_staged, "stage: %d", error);
	clean();

	run("staging again: everything there already");
	kebab_gpu_overlay_staged = false;
	error = kebab_gpu_overlay_stage(kshim_preboot_mount());
	CHECK(error == 0 && kebab_gpu_overlay_staged, "stage again: %d", error);
	clean();

	run("every boot with Preboot read-write: refused");
	kshim_properties(man, (unsigned int)man_size, NULL, 0);
	kshim_preboot_readonly(0);
	kebab_gpu_overlay_prepare();
	CHECK(!kshim_overlay_mounted(), "mounted with Preboot read-write");
	clean();

	run("every boot: mounted");
	kshim_preboot_readonly(1);
	kebab_gpu_overlay_prepare();
	CHECK(kshim_overlay_mounted(), "not mounted");
	clean();
	run("OVERLAY? report");
	kebab_gpu_overlay_report();
	clean();

	run("every boot again with the overlay already mounted: target busy");
	kebab_gpu_overlay_prepare();
	CHECK(kshim_overlay_mounted(), "the first mount is gone");
	clean();
	kshim_reset_overlay();

	run("mount fails");
	kshim_fail_mount = 1;
	kebab_gpu_overlay_prepare();
	CHECK(!kshim_overlay_mounted(), "mounted when mount fails");
	kshim_fail_mount = 0;
	clean();

	run("mounted without MNT_UNION: unmounted");
	kshim_mount_wrong_flags = 1;
	kebab_gpu_overlay_prepare();
	CHECK(!kshim_overlay_mounted(), "still mounted with wrong flags");
	kshim_mount_wrong_flags = 0;
	clean();

	run("mounted without MNT_UNION and the unmount fails: panic before launchd");
	code = in_child(prepare_unmount_fails);
	CHECK(code == 3, "unmount failure exit %d, wanted the panic (3)", code);

	with_change("a file's bytes differ (same size)", flip_byte, "SHA-256");
	with_change("an extra file in a subdirectory", extra_file, "listing");
	with_change("an extra file in the root", extra_root_file, "listing");
	with_change("a file missing", missing_file, "listing");
	with_change("a file's mode", wrong_mode, "mode");
	with_change("a directory's mode", wrong_dir_mode, "mode");
	with_change("a file not root's", foreign_owner, "owner");
	with_change("a second link to a file", hard_link, "links");
	with_change("a symbolic link in place of a file", symlink_file, "lookup");
	with_change("a file in place of a directory", dir_is_file, "type");

	run("after the changes are undone: mounted again");
	kshim_reset_overlay();
	kebab_gpu_overlay_prepare();
	CHECK(kshim_overlay_mounted(), "not mounted after undoing the changes");
	clean();
	kshim_reset_overlay();

	run("staging over a file with other bytes: refused");
	same_size_other_bytes(0);
	kshim_properties(man, (unsigned int)man_size, stage, (unsigned int)stage_size);
	kshim_preboot_readonly(0);
	kebab_gpu_overlay_staged = false;
	error = kebab_gpu_overlay_stage(kshim_preboot_mount());
	CHECK(error == EEXIST && !kebab_gpu_overlay_staged, "stage over other bytes: %d", error);
	clean();
	same_size_other_bytes(1);

	run("a manifest of another generation: nothing there");
	{
		uint8_t *other = malloc(man_size);
		memcpy(other, man, man_size);
		put32(other + 8, KGO_TEST_GENERATION + 1);
		kshim_properties(other, (unsigned int)man_size, NULL, 0);
		kshim_preboot_readonly(1);
		kebab_gpu_overlay_prepare();
		CHECK(!kshim_overlay_mounted(), "the next generation mounted this one's directory");
		clean();
		other[0] = 'X';
		kebab_gpu_overlay_prepare();
		CHECK(!kshim_overlay_mounted(), "a refused manifest mounted");
		clean();
		free(other);
	}

	printf("total: %d passed, %d failed\n", passes, fails);
	free(man); free(stage); free(blob);
	return fails ? 1 : 0;
}
