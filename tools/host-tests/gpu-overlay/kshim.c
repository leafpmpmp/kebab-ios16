/* Host stand-in for the kernel interfaces of bsd/dev/kebab_gpu_overlay.c (kebab 0072 host test).
 * Kernel paths map onto a scratch tree: /private/preboot -> R/preboot, /System/Library/Extensions -> R/system/SLE,
 * with a bindfs union over the latter once kernel_mount() is called. Live vnodes are unique per (mount, file), as
 * in the kernel's vnode cache, so identity comparisons mean something; leaks of vnodes and allocations are counted. */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
#include "kshim_iface.h"

#define K_MNT_RDONLY 0x1
#define K_O_CREAT 0x0200
#define K_O_EXCL 0x0800
#define K_O_NOFOLLOW 0x0100
#define K_NOFOLLOW 0x1

struct vfsstatfs { char f_fstypename[16]; struct { int32_t val[2]; } f_fsid; };
struct kmount { struct vfsstatfs st; uint64_t flags; };
struct kvnode {
	char host[PATH_MAX];
	int type;               /* 1 file, 2 directory, 5 link */
	struct kmount *mp;
	int vroot;
	int iocount;
	struct kvnode *next;
};
struct kuio { int64_t offset; uint64_t base; uint64_t resid; };

static struct kmount m_system = {{"apfs", {{1, 0}}}, K_MNT_RDONLY};
static struct kmount m_preboot = {{"apfs", {{2, 0}}}, K_MNT_RDONLY};
static struct kmount m_overlay = {{"bindfs", {{3, 0}}}, 0};
static bool overlay_mounted;
static char overlay_upper[PATH_MAX];
static char R[PATH_MAX];
static struct kvnode *live;
static struct kvnode root_vnode = {"/", 2, &m_system, 1, 1, NULL};
struct kvnode *rootvnode = &root_vnode;
int kshim_fail_mount, kshim_fail_unmount, kshim_mount_wrong_flags;
static char foreign[PATH_MAX];
static const void *prop_manifest, *prop_stage;
static unsigned int prop_manifest_size, prop_stage_size;
static char bootb[PATH_MAX];
static uint64_t bootb_bytes;
static long alloc_bytes, alloc_count;
int kshim_live_vnodes(void);

/* ---- set-up for the test driver ---- */
const char *kshim_root(void) { return R; }
void kshim_preboot_readonly(int ro) { m_preboot.flags = ro ? K_MNT_RDONLY : 0; }
void kshim_foreign(const char *rel) { if (rel) snprintf(foreign, sizeof(foreign), "%s/preboot/%s", R, rel); else foreign[0] = 0; }
void kshim_properties(const void *m, unsigned int ms, const void *s, unsigned int ss)
{ prop_manifest = m; prop_manifest_size = ms; prop_stage = s; prop_stage_size = ss; }
long kshim_alloc_outstanding(void) { return alloc_count; }
int kshim_overlay_mounted(void) { return overlay_mounted; }
void kshim_reset_overlay(void) { overlay_mounted = false; overlay_upper[0] = 0; }
struct kmount *kshim_preboot_mount(void) { return &m_preboot; }

static void must(int ok, const char *what) { if (!ok) { perror(what); exit(2); } }

static void write_file(const char *path, const void *data, size_t size)
{
	int fd = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0644);
	must(fd >= 0, path);
	must(write(fd, data, size) == (ssize_t)size, path);
	close(fd);
}

void kshim_setup(const char *scratch, const void *blob, size_t blob_size, uint64_t offset, uint64_t partition)
{
	char p[PATH_MAX];
	snprintf(R, sizeof(R), "%s/rootXXXXXX", scratch);
	must(mkdtemp(R) != NULL, "mkdtemp");
	snprintf(p, sizeof(p), "%s/preboot", R); must(mkdir(p, 0755) == 0, p);
	snprintf(p, sizeof(p), "%s/system", R); must(mkdir(p, 0755) == 0, p);
	snprintf(p, sizeof(p), "%s/system/SLE", R); must(mkdir(p, 0755) == 0, p);
	snprintf(p, sizeof(p), "%s/system/SLE/AGXMetalA11.bundle", R); must(mkdir(p, 0755) == 0, p);
	snprintf(p, sizeof(p), "%s/system/SLE/AGXMetalA11.bundle/Info.plist", R); write_file(p, "<plist/>", 8);
	snprintf(p, sizeof(p), "%s/system/SLE/IOHIDFamily.kext", R); must(mkdir(p, 0755) == 0, p);
	snprintf(bootb, sizeof(bootb), "%s/boot_b", R);
	int fd = open(bootb, O_RDWR | O_CREAT | O_TRUNC, 0644);
	must(fd >= 0, bootb);
	must(ftruncate(fd, (off_t)partition) == 0, "ftruncate");
	must(pwrite(fd, "ANDROID!", 8, 0) == 8, "header");
	must(pwrite(fd, blob, blob_size, (off_t)offset) == (ssize_t)blob_size, "blob");
	close(fd);
	bootb_bytes = partition;
}

void kshim_bootb_poke(uint64_t at, uint8_t value)
{
	int fd = open(bootb, O_RDWR);
	must(fd >= 0 && pwrite(fd, &value, 1, (off_t)at) == 1, "poke");
	close(fd);
}

void kshim_bootb_size(uint64_t bytes) { bootb_bytes = bytes; }

/* ---- paths ---- */
static int vtype(const struct stat *st)
{
	return S_ISREG(st->st_mode) ? 1 : S_ISDIR(st->st_mode) ? 2 : S_ISLNK(st->st_mode) ? 5 : 9;
}

static struct kvnode *get_vnode(const char *host, struct kmount *mp, int vroot)
{
	struct stat st;
	if (lstat(host, &st) != 0) return NULL;
	for (struct kvnode *v = live; v; v = v->next) {
		if (v->mp == mp && !strcmp(v->host, host)) { v->iocount++; return v; }
	}
	struct kvnode *v = calloc(1, sizeof(*v));
	snprintf(v->host, sizeof(v->host), "%s", host);
	v->type = vtype(&st);
	v->mp = mp;
	v->vroot = vroot;
	v->iocount = 1;
	v->next = live;
	live = v;
	return v;
}

static int resolve(const char *kpath, struct kvnode **out)
{
	char host[PATH_MAX * 2];
	struct kmount *mp;
	int vroot = 0;
	const char *sle = "/System/Library/Extensions";
	size_t n = strlen(sle);

	*out = NULL;
	if (!strcmp(kpath, "/private/preboot")) {
		snprintf(host, sizeof(host), "%s/preboot", R); mp = &m_preboot; vroot = 1;
	} else if (!strncmp(kpath, "/private/preboot/", 17)) {
		snprintf(host, sizeof(host), "%s/preboot/%s", R, kpath + 17); mp = &m_preboot;
	} else if (!strcmp(kpath, sle)) {
		if (overlay_mounted) { snprintf(host, sizeof(host), "%s", overlay_upper); mp = &m_overlay; vroot = 1; }
		else { snprintf(host, sizeof(host), "%s/system/SLE", R); mp = &m_system; }
	} else if (!strncmp(kpath, sle, n) && kpath[n] == '/') {
		const char *rest = kpath + n + 1;
		char first[PATH_MAX], upper[PATH_MAX * 2];
		struct stat st;
		size_t k = strcspn(rest, "/");
		snprintf(first, sizeof(first), "%.*s", (int)k, rest);
		snprintf(upper, sizeof(upper), "%s/%s", overlay_upper, first);
		if (overlay_mounted && lstat(upper, &st) == 0) {
			snprintf(host, sizeof(host), "%s/%s", overlay_upper, rest); mp = &m_overlay;
		} else {
			snprintf(host, sizeof(host), "%s/system/SLE/%s", R, rest); mp = &m_system;
		}
	} else {
		return ENOENT;
	}
	*out = get_vnode(host, mp, vroot);
	return *out ? 0 : errno;
}

/* ---- the kernel interfaces ---- */
int vnode_lookup(const char *path, int flags, struct kvnode **vpp, void *ctx)
{
	(void)flags; (void)ctx;
	return resolve(path, vpp);
}

int vnode_put(struct kvnode *v)
{
	if (v == &root_vnode) return 0;
	if (v->iocount <= 0) { fprintf(stderr, "vnode_put without an iocount: %s\n", v->host); exit(4); }
	if (--v->iocount == 0) {
		for (struct kvnode **p = &live; *p; p = &(*p)->next) {
			if (*p == v) { *p = v->next; break; }
		}
		free(v);
	}
	return 0;
}

int kshim_live_vnodes(void) { int n = 0; for (struct kvnode *v = live; v; v = v->next) n++; return n; }

int vnode_open(const char *path, int fmode, int cmode, int flags, struct kvnode **vpp, void *ctx)
{
	struct kvnode *v;
	int error;
	(void)flags; (void)ctx;
	*vpp = NULL;
	if (fmode & K_O_CREAT) {
		char host[PATH_MAX * 2];
		if (strncmp(path, "/private/preboot/", 17)) return EPERM;
		if (m_preboot.flags & K_MNT_RDONLY) return EROFS;
		snprintf(host, sizeof(host), "%s/preboot/%s", R, path + 17);
		int fd = open(host, O_WRONLY | O_CREAT | ((fmode & K_O_EXCL) ? O_EXCL : 0) |
		    ((fmode & K_O_NOFOLLOW) ? O_NOFOLLOW : 0), cmode);
		if (fd < 0) return errno;
		close(fd);
	}
	error = resolve(path, &v);
	if (error) return error;
	if ((fmode & K_O_NOFOLLOW) && v->type == 5) { vnode_put(v); return ELOOP; }
	*vpp = v;
	return 0;
}

int vnode_close(struct kvnode *v, int flags, void *ctx) { (void)flags; (void)ctx; return vnode_put(v); }
struct kmount *vnode_mount(struct kvnode *v) { return v->mp; }
int vnode_isdir(struct kvnode *v) { return v->type == 2; }
int vnode_isreg(struct kvnode *v) { return v->type == 1; }
int vnode_isvroot(struct kvnode *v) { return v->vroot; }

struct kmount *vnode_mountedhere(struct kvnode *v)
{
	char sle[PATH_MAX * 2];
	snprintf(sle, sizeof(sle), "%s/system/SLE", R);
	return v->mp == &m_system && !strcmp(v->host, sle) && overlay_mounted ? &m_overlay : NULL;
}

int vnode_getattr(struct kvnode *v, struct kshim_vattr *va, void *ctx)
{
	struct stat st;
	(void)ctx;
	if (lstat(v->host, &st) != 0) return errno;
	va->va_supported = va->va_active;
	va->va_uid = (st.st_uid == getuid() && strcmp(v->host, foreign) != 0) ? 0 : 501;
	va->va_gid = st.st_gid == getgid() ? 0 : 20;
	va->va_mode = (uint16_t)(st.st_mode & 07777);
	va->va_nlink = st.st_nlink;
	va->va_data_size = (uint64_t)st.st_size;
	va->va_fileid = st.st_ino;
	return 0;
}

int vnode_setattr(struct kvnode *v, struct kshim_vattr *va, void *ctx)
{
	(void)ctx;
	if (v->mp != &m_preboot || (m_preboot.flags & K_MNT_RDONLY)) return EROFS;
	if ((va->va_active & KSHIM_BIT_va_mode) && chmod(v->host, va->va_mode) != 0) return errno;
	return 0;
}

int vn_rdwr(int rw, struct kvnode *v, char *base, int len, int64_t offset, int seg, int ioflg, void *cred,
    int *aresid, void *p)
{
	int fd;
	ssize_t done;
	(void)seg; (void)ioflg; (void)cred; (void)p;
	if (rw == 1 && (v->mp != &m_preboot || (m_preboot.flags & K_MNT_RDONLY))) return EROFS;
	fd = open(v->host, rw == 1 ? O_WRONLY : O_RDONLY);
	if (fd < 0) return errno;
	done = rw == 1 ? pwrite(fd, base, (size_t)len, offset) : pread(fd, base, (size_t)len, offset);
	close(fd);
	if (done < 0) return errno;
	*aresid = len - (int)done;
	return 0;
}

int VNOP_FSYNC(struct kvnode *v, int w, void *ctx) { (void)v; (void)w; (void)ctx; return 0; }
int VNOP_OPEN(struct kvnode *v, int m, void *ctx) { (void)m; (void)ctx; return v->type == 2 ? 0 : ENOTDIR; }
int VNOP_CLOSE(struct kvnode *v, int m, void *ctx) { (void)v; (void)m; (void)ctx; return 0; }

static int by_name(const void *a, const void *b) { return strcmp(*(char *const *)a, *(char *const *)b); }

int VNOP_READDIR(struct kvnode *v, struct kuio *uio, int flags, int *eof, int *num, void *ctx)
{
	DIR *d = opendir(v->host);
	struct dirent *e;
	char *names[4096];
	int n = 0, i;
	(void)flags; (void)ctx;
	if (!d) return errno;
	while ((e = readdir(d)) && n < 4096) names[n++] = strdup(e->d_name);
	closedir(d);
	qsort(names, (size_t)n, sizeof(*names), by_name);
	*num = 0;
	for (i = (int)uio->offset; i < n; i++) {
		size_t len = strlen(names[i]);
		size_t reclen = (__builtin_offsetof(struct kshim_dirent, d_name) + len + 1 + 7) & ~(size_t)7;
		struct kshim_dirent rec;
		if (reclen > uio->resid) break;
		memset(&rec, 0, sizeof(rec));
		rec.d_ino = 1000 + (uint64_t)i;
		rec.d_reclen = (uint16_t)reclen;
		rec.d_namlen = (uint8_t)len;
		memcpy(rec.d_name, names[i], len);
		memcpy((void *)(uintptr_t)uio->base, &rec, reclen);
		uio->base += reclen;
		uio->resid -= reclen;
		(*num)++;
	}
	uio->offset = i;
	*eof = i >= n;
	for (int j = 0; j < n; j++) free(names[j]);
	return 0;
}

struct kuio *uio_create(int c, int64_t off, int s, int d) { struct kuio *u = calloc(1, sizeof(*u)); (void)c; (void)s; (void)d; u->offset = off; return u; }
void uio_free(struct kuio *u) { free(u); }
void uio_reset(struct kuio *u, int64_t off, int s, int d) { (void)s; (void)d; u->offset = off; u->base = 0; u->resid = 0; }
int uio_addiov(struct kuio *u, uint64_t base, uint64_t len) { u->base = base; u->resid = len; return 0; }
int64_t uio_offset(struct kuio *u) { return u->offset; }
int64_t uio_resid(struct kuio *u) { return (int64_t)u->resid; }
struct vfsstatfs *vfs_statfs(struct kmount *mp) { return &mp->st; }
uint64_t vfs_flags(struct kmount *mp) { return mp->flags; }

int vfs_unmountbyfsid(int32_t *fsid, int flags, void *ctx)
{
	(void)flags; (void)ctx;
	if (fsid[0] != 3 || !overlay_mounted) return ENOENT;
	if (kshim_fail_unmount) return EBUSY;
	for (struct kvnode *v = live; v; v = v->next) if (v->mp == &m_overlay) return EBUSY;
	overlay_mounted = false;
	return 0;
}

int kernel_mount(const char *fstype, struct kvnode *pvp, struct kvnode *vp, const char *path, void *data,
    size_t datalen, int flags, uint32_t kflags, void *ctx)
{
	struct kvnode *source;
	int error;
	(void)pvp; (void)vp; (void)kflags; (void)ctx;
	if (strcmp(fstype, "bindfs") || strcmp(path, "/System/Library/Extensions") || strlen(data) + 1 != datalen)
		return EINVAL;
	if (kshim_fail_mount) return EPERM;
	if (overlay_mounted) return EBUSY;
	error = resolve(data, &source);
	if (error) return error;
	snprintf(overlay_upper, sizeof(overlay_upper), "%s", source->host);
	vnode_put(source);
	m_overlay.flags = (uint64_t)(kshim_mount_wrong_flags ? (flags & ~0x20) : flags);
	overlay_mounted = true;
	return 0;
}

int bindfs_getbackingvnode(struct kvnode *v, struct kvnode **out)
{
	char root[PATH_MAX * 2];
	*out = NULL;
	if (v->mp != &m_overlay) return ENOENT;
	snprintf(root, sizeof(root), "%s/preboot", R);
	*out = get_vnode(v->host, &m_preboot, !strcmp(v->host, root));
	return *out ? 0 : ENOENT;
}

static int k_ctx;
void *vfs_context_kernel(void) { return &k_ctx; }
void *vfs_context_current(void) { return &k_ctx; }
void *vfs_context_ucred(void *ctx) { (void)ctx; return NULL; }

void kshim_ndinit(struct kshim_nameidata *nd, uint64_t path)
{
	memset(nd, 0, sizeof(*nd));
	snprintf(nd->path, sizeof(nd->path), "%s", (const char *)(uintptr_t)path);
}

int namei(struct kshim_nameidata *nd)
{
	char parent[1024];
	char *slash;
	int error;
	snprintf(parent, sizeof(parent), "%s", nd->path);
	slash = strrchr(parent, '/');
	if (!slash) return EINVAL;
	*slash = 0;
	error = resolve(parent, &nd->ni_dvp);
	if (error) return error;
	error = resolve(nd->path, &nd->ni_vp);
	if (error == ENOENT) { nd->ni_vp = NULL; error = 0; }
	if (error) { vnode_put(nd->ni_dvp); nd->ni_dvp = NULL; }
	return error;
}

void nameidone(struct kshim_nameidata *nd) { (void)nd; }

int vn_create(struct kvnode *dvp, struct kvnode **vpp, struct kshim_nameidata *nd, struct kshim_vattr *va,
    uint32_t flags, int fmode, uint32_t *status, void *ctx)
{
	char host[PATH_MAX * 2];
	(void)dvp; (void)flags; (void)fmode; (void)status; (void)ctx;
	if (strncmp(nd->path, "/private/preboot/", 17) || (m_preboot.flags & K_MNT_RDONLY)) return EROFS;
	snprintf(host, sizeof(host), "%s/preboot/%s", R, nd->path + 17);
	if (va->va_type != 2 || mkdir(host, va->va_mode) != 0) return errno ? errno : EINVAL;
	if (chmod(host, va->va_mode) != 0) return errno;
	return resolve(nd->path, vpp);
}

int SecureDTLookupEntry(const void *parent, const char *path, const void **entry)
{
	(void)parent;
	*entry = !strcmp(path, "/chosen") ? (const void *)R : NULL;
	return *entry ? 0 : 1;
}

int SecureDTGetProperty(const void *entry, const char *name, const void **value, unsigned int *size)
{
	(void)entry;
	if (!strcmp(name, "hios-gpu-overlay") && prop_manifest) { *value = prop_manifest; *size = prop_manifest_size; return 0; }
	if (!strcmp(name, "hios-gpu-overlay-stage") && prop_stage) { *value = prop_stage; *size = prop_stage_size; return 0; }
	return 1;
}

void *kalloc_data(size_t size, int flags)
{
	size_t *block = (flags & 1) ? calloc(1, size + 16) : malloc(size + 16);
	if (!block) return NULL;
	block[0] = size;
	alloc_bytes += (long)size;
	alloc_count++;
	return (char *)block + 16;
}

void kfree_data(void *p, size_t size)
{
	size_t *block;
	if (!p) return;
	block = (size_t *)(void *)((char *)p - 16);
	if (block[0] != size) { fprintf(stderr, "kfree_data: %zu freed as %zu\n", block[0], size); exit(5); }
	alloc_bytes -= (long)size;
	alloc_count--;
	free(block);
}

uint64_t mach_absolute_time(void)
{
	struct timespec t;
	clock_gettime(CLOCK_MONOTONIC, &t);
	return (uint64_t)t.tv_sec * 1000000000u + (uint64_t)t.tv_nsec;
}

void absolutetime_to_nanoseconds(uint64_t a, uint64_t *r) { *r = a; }

void panic(const char *format, ...)
{
	va_list ap;
	va_start(ap, format);
	printf("PANIC: ");
	vprintf(format, ap);
	printf("\n");
	va_end(ap);
	fflush(stdout);
	_exit(3);   /* no leak check: a panic stops with everything held */
}

int kebab_ufs_boot_b_read(uint64_t offset, void *output, uint32_t length, uint64_t *partition_bytes)
{
	int fd;
	if (!output || !partition_bytes || !length || length > (1u << 20) || offset % 4096 || length % 4096) return EINVAL;
	*partition_bytes = bootb_bytes;
	if (offset >= bootb_bytes || length > bootb_bytes - offset) return ERANGE;
	fd = open(bootb, O_RDONLY);
	if (fd < 0) return errno;
	if (pread(fd, output, length, (off_t)offset) != (ssize_t)length) { close(fd); return EIO; }
	close(fd);
	return 0;
}
