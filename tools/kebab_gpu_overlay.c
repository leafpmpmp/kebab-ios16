/*
 * bsd/dev/kebab_gpu_overlay.c -- kebab 0072 (stage 3 step 3): our Metal plug-in's bundle under
 * /System/Library/Extensions, from a checked, read-only directory on Preboot.
 *
 * Metal loads a GPU's plug-in from /System/Library/Extensions/<MetalPluginName>.bundle, on the sealed System
 * volume. The sealed volume stays unchanged: the kernel bind-mounts a directory of Preboot over that directory,
 * read-only, with MNT_UNION, so Apple's bundles still show beneath ours (the fork mounts /usr/lib the same way,
 * kebab_cryptex_libraries_prepare()). The owner decided the overlay (stage 3 decision 2) and, on 2026-12-11, that it
 * lives on Preboot, which every normal boot mounts read-only.
 *
 * Every boot (kebab_gpu_overlay_prepare(), from load_init_program() before launchd; never fatal): with
 * /chosen/hios-gpu-overlay, the manifest (kebab_gpu_overlay_format.h), the kernel checks
 * /private/preboot/.hios-gpu-<generation> against it. Preboot must be mounted read-only; every directory and file
 * the manifest names must be there, of its type, on Preboot, root:wheel, with its mode, one link per file, its size
 * and its SHA-256; and no directory may hold anything else. Then the directory is mounted over
 * /System/Library/Extensions (bindfs: read-only, union, nosuid, nodev) and the result checked: the mount's root is
 * that directory, every entry is seen through the mount as the very file that was checked, and Apple's
 * AGXMetalA11.bundle/Info.plist still comes from the System volume beneath. A failed check means no mount; a
 * failed check after the mount unmounts it, and an overlay that cannot be unmounted stops the boot here, before
 * launchd. Without the property nothing happens: the boot as before.
 *
 * The staging boot (kebab_gpu_overlay_stage(), in the Preboot maintenance mode 6 of kebab_apfs_probe.c: Preboot
 * read-write, no Data, no userland): with the manifest and /chosen/hios-gpu-overlay-stage, it reads the compressed
 * files from boot_b, where they follow our own boot image (kebab_ufs_boot_b_read(), read-only), checks their
 * SHA-256, inflates them, checks every entry against the manifest and every file against its SHA-256, and only then
 * writes the directory: directories made, files created exclusively, root:wheel, the manifest's modes. A file that
 * is there already with the same bytes is kept; with other bytes it is a refusal (a new build is a new generation,
 * in a new directory). Then it runs the every-boot check on what it wrote. The caller flushes Preboot and the UFS
 * device and ends the boot with a panic: the files are durable and nothing else has run.
 *
 * Console OVERLAY? (128, read-only, no GPU) prints the boot's record and looks every entry and the control up
 * through the mount again.
 */
#if defined(KEBAB)
#include <kern/clock.h>
#include <kern/kalloc.h>
#include <libkern/crypto/sha2.h>
#include <libkern/libkern.h>
#include <libkern/zlib.h>
#include <mach/mach_time.h>
#include <pexpert/device_tree.h>
#include <pexpert/pexpert.h>
#include <sys/dirent.h>
#include <sys/errno.h>
#include <sys/fcntl.h>
#include <sys/mount_internal.h>
#include <sys/namei.h>
#include <sys/param.h>
#include <sys/proc_internal.h>
#include <sys/systm.h>
#include <sys/uio.h>
#include <sys/vnode_internal.h>

#include "kebab_gpu_overlay_format.h"

#define KGO_PREBOOT     "/private/preboot"
#define KGO_TARGET      "/System/Library/Extensions"
#define KGO_CONTROL     KGO_TARGET "/AGXMetalA11.bundle/Info.plist"
#define KGO_FLAGS       (MNT_RDONLY | MNT_UNION | MNT_NOSUID | MNT_NODEV)
#define KGO_CHUNK       (1u << 20)
#define KGO_DIRBUF      8192u
#define KGO_PATH_BYTES  256u
#define KGO_ROOT_BYTES  48u
#define KGO_READDIRS    64

extern int bindfs_getbackingvnode(vnode_t, vnode_t *);
extern int kebab_ufs_boot_b_read(uint64_t offset, void *output, uint32_t length, uint64_t *partition_bytes);

enum kgo_state {
	KGO_NOT_RUN = 0,
	KGO_ABSENT,
	KGO_REFUSED,
	KGO_CHECK_FAILED,
	KGO_MOUNT_FAILED,
	KGO_UNMOUNTED,
	KGO_MOUNTED,
	KGO_STATES
};

static const char *const kgo_state_names[KGO_STATES] = {
	"not run", "no manifest in the device tree, nothing mounted", "manifest refused, nothing mounted",
	"check failed, nothing mounted", "mount failed", "check through the mount failed, unmounted", "mounted",
};

enum kgo_step {
	KGO_STEP_NONE = 0,
	KGO_STEP_PREBOOT,
	KGO_STEP_LOOKUP,
	KGO_STEP_VOLUME,
	KGO_STEP_TYPE,
	KGO_STEP_ATTRIBUTES,
	KGO_STEP_OWNER,
	KGO_STEP_MODE,
	KGO_STEP_LINKS,
	KGO_STEP_SIZE,
	KGO_STEP_HASH,
	KGO_STEP_LISTING,
	KGO_STEP_TARGET,
	KGO_STEP_MOUNT,
	KGO_STEP_THROUGH,
	KGO_STEP_CONTROL,
	KGO_STEP_MEMORY,
	KGO_STEPS
};

static const char *const kgo_step_names[KGO_STEPS] = {
	"-", "Preboot", "lookup", "volume", "type", "attributes", "owner", "mode", "links", "size", "SHA-256",
	"listing", "target", "mount", "seen through the mount", "control", "memory",
};

struct kgo_record {
	uint32_t state;
	uint32_t step;
	uint32_t reason;
	uint32_t generation;
	uint32_t count;
	uint32_t listed;
	int error;
	int entry;                      /* -1 the root, -2 none */
	int control_error;
	uint32_t control_lower;
	uint64_t file_bytes;
	uint64_t check_us;
	uint64_t mount_us;
	uint64_t fileid[KGO_ENTRIES_MOST + 1];  /* [0] the root, [i + 1] entry i */
};

struct kgo_check {
	const struct kgo_manifest *m;
	mount_t preboot;
	vfs_context_t ctx;
	uint8_t *buffer;                /* KGO_CHUNK */
	struct kgo_record *r;
	char root[KGO_ROOT_BYTES];
};

static struct kgo_record kgo_boot;
static uint32_t kgo_boot_done;
bool kebab_gpu_overlay_staged;

static uint64_t
kgo_now_us(void)
{
	uint64_t ns;

	absolutetime_to_nanoseconds(mach_absolute_time(), &ns);
	return ns / 1000;
}

static int
kgo_fail(struct kgo_record *r, uint32_t step, int entry, int error)
{
	if (r->error == 0) {
		r->step = step;
		r->entry = entry;
		r->error = error;
	}
	return error;
}

static bool
kgo_property(const char *name, const uint8_t **value, unsigned int *size)
{
	DTEntry entry;

	*value = NULL;
	*size = 0;
	return SecureDTLookupEntry(NULL, "/chosen", &entry) == kSuccess &&
	       SecureDTGetProperty(entry, name, (const void **)value, size) == kSuccess && *value != NULL;
}

static int
kgo_root_path(char *root, uint32_t generation)
{
	int length = snprintf(root, KGO_ROOT_BYTES, "%s/.hios-gpu-%u", KGO_PREBOOT, generation);

	return length > 0 && (unsigned int)length < KGO_ROOT_BYTES ? 0 : ENAMETOOLONG;
}

static int
kgo_entry_path(char *path, const char *root, const struct kgo_entry *e)
{
	int length = snprintf(path, KGO_PATH_BYTES, "%s/%.*s", root, (int)e->path_length, e->path);

	return length > 0 && (unsigned int)length < KGO_PATH_BYTES ? 0 : ENAMETOOLONG;
}

/* The Preboot mount: APFS, not the root volume, and read-only (every boot) or read-write (the staging boot). */
static int
kgo_preboot(vfs_context_t ctx, bool readonly, mount_t *out)
{
	vnode_t anchor = NULLVP;
	mount_t mp;
	int error = vnode_lookup(KGO_PREBOOT, VNODE_LOOKUP_NOFOLLOW, &anchor, ctx);

	*out = NULL;
	if (error) {
		return error;
	}
	mp = vnode_mount(anchor);
	if (!vnode_isvroot(anchor) || rootvnode == NULLVP || mp == vnode_mount(rootvnode) ||
	    strcmp(vfs_statfs(mp)->f_fstypename, "apfs") != 0 || ((vfs_flags(mp) & MNT_RDONLY) != 0) != readonly) {
		error = EPERM;
	}
	vnode_put(anchor);
	if (!error) {
		*out = mp;
	}
	return error;
}

/* Type, volume, owner, mode, links and size of one checked vnode; its file id is recorded. */
static int
kgo_identity(struct kgo_check *c, vnode_t vp, int index, uint32_t kind, uint32_t mode, uint64_t size)
{
	struct vnode_attr va;
	bool file = kind == KGO_KIND_FILE;
	int error;

	if (vnode_mount(vp) != c->preboot) {
		return kgo_fail(c->r, KGO_STEP_VOLUME, index, EXDEV);
	}
	if (file ? !vnode_isreg(vp) : !vnode_isdir(vp)) {
		return kgo_fail(c->r, KGO_STEP_TYPE, index, EFTYPE);
	}
	VATTR_INIT(&va);
	VATTR_WANTED(&va, va_uid);
	VATTR_WANTED(&va, va_gid);
	VATTR_WANTED(&va, va_mode);
	VATTR_WANTED(&va, va_fileid);
	if (file) {
		VATTR_WANTED(&va, va_nlink);
		VATTR_WANTED(&va, va_data_size);
	}
	error = vnode_getattr(vp, &va, c->ctx);
	if (!error && !(VATTR_IS_SUPPORTED(&va, va_uid) && VATTR_IS_SUPPORTED(&va, va_gid) &&
	    VATTR_IS_SUPPORTED(&va, va_mode) && VATTR_IS_SUPPORTED(&va, va_fileid) &&
	    (!file || (VATTR_IS_SUPPORTED(&va, va_nlink) && VATTR_IS_SUPPORTED(&va, va_data_size))))) {
		error = ENOTSUP;
	}
	if (error) {
		return kgo_fail(c->r, KGO_STEP_ATTRIBUTES, index, error);
	}
	if (va.va_uid != 0 || va.va_gid != 0) {
		return kgo_fail(c->r, KGO_STEP_OWNER, index, EPERM);
	}
	if ((va.va_mode & 07777) != mode) {
		return kgo_fail(c->r, KGO_STEP_MODE, index, EPERM);
	}
	if (file && va.va_nlink != 1) {
		return kgo_fail(c->r, KGO_STEP_LINKS, index, EMLINK);
	}
	if (file && va.va_data_size != size) {
		return kgo_fail(c->r, KGO_STEP_SIZE, index, EFBIG);
	}
	c->r->fileid[index + 1] = va.va_fileid;
	return 0;
}

static int
kgo_hash(struct kgo_check *c, vnode_t vp, uint64_t size, const uint8_t *expected, int index)
{
	SHA256_CTX sha;
	uint8_t digest[SHA256_DIGEST_LENGTH];
	uint64_t at = 0;

	SHA256_Init(&sha);
	while (at < size) {
		int count = size - at > KGO_CHUNK ? (int)KGO_CHUNK : (int)(size - at);
		int residual = 0;
		int error = vn_rdwr(UIO_READ, vp, (caddr_t)c->buffer, count, (off_t)at, UIO_SYSSPACE, IO_NOCACHE,
		    vfs_context_ucred(c->ctx), &residual, NULL);

		if (!error && residual) {
			error = EIO;
		}
		if (error) {
			return kgo_fail(c->r, KGO_STEP_HASH, index, error);
		}
		SHA256_Update(&sha, c->buffer, (size_t)count);
		at += (uint64_t)count;
	}
	SHA256_Final(digest, &sha);
	return memcmp(digest, expected, sizeof(digest)) != 0 ? kgo_fail(c->r, KGO_STEP_HASH, index, EBADMSG) : 0;
}

/* Every name in the directory is the manifest's, once, and every child the manifest gives it is there. */
static int
kgo_listing(struct kgo_check *c, vnode_t dvp, int parent)
{
	uio_t auio = uio_create(1, 0, UIO_SYSSPACE, UIO_READ);
	uint32_t seen = 0, seen_count = 0;
	int eof = 0, entries = 0, rounds = 0, error;

	if (auio == NULL) {
		return kgo_fail(c->r, KGO_STEP_MEMORY, parent, ENOMEM);
	}
	error = VNOP_OPEN(dvp, FREAD, c->ctx);
	if (error) {
		uio_free(auio);
		return kgo_fail(c->r, KGO_STEP_LISTING, parent, error);
	}
	while (!error && !eof && rounds++ < KGO_READDIRS) {
		size_t got, at = 0;

		uio_reset(auio, uio_offset(auio), UIO_SYSSPACE, UIO_READ);
		uio_addiov(auio, CAST_USER_ADDR_T(c->buffer), KGO_DIRBUF);
		error = VNOP_READDIR(dvp, auio, 0, &eof, &entries, c->ctx);
		if (error) {
			break;
		}
		got = KGO_DIRBUF - (size_t)uio_resid(auio);
		if (got == 0) {
			eof = 1;
		}
		while (!error && at < got) {
			struct dirent *d = (struct dirent *)(void *)(c->buffer + at);
			int i;

			if (got - at < __builtin_offsetof(struct dirent, d_name) ||
			    d->d_reclen < __builtin_offsetof(struct dirent, d_name) || d->d_reclen > got - at ||
			    d->d_namlen > d->d_reclen - __builtin_offsetof(struct dirent, d_name)) {
				error = EIO;
				break;
			}
			at += d->d_reclen;
			if (d->d_ino == 0 || (d->d_namlen == 1 && d->d_name[0] == '.') ||
			    (d->d_namlen == 2 && d->d_name[0] == '.' && d->d_name[1] == '.')) {
				continue;
			}
			c->r->listed++;
			i = kgo_child(c->m, parent, d->d_name, d->d_namlen);
			if (i < 0 || (seen & (1u << i)) != 0) {
				printf("KEBAB GPU OVERLAY: \"%.*s\" in directory %d is not in the manifest\n",
				    d->d_namlen > 64 ? 64 : (int)d->d_namlen, d->d_name, parent);
				error = EEXIST;
				break;
			}
			seen |= 1u << i;
			seen_count++;
		}
	}
	if (!error && !eof) {
		error = E2BIG;
	}
	(void)VNOP_CLOSE(dvp, FREAD, c->ctx);
	uio_free(auio);
	if (!error && seen_count != kgo_children(c->m, parent)) {
		error = ENOENT;
	}
	return error ? kgo_fail(c->r, KGO_STEP_LISTING, parent, error) : 0;
}

/*
 * The whole directory against the manifest. On success *root_out (if given) holds the root with an iocount.
 */
static int
kgo_check_directory(struct kgo_check *c, vnode_t *root_out)
{
	vnode_t root = NULLVP;
	char *path = kalloc_data(KGO_PATH_BYTES, Z_WAITOK | Z_ZERO);
	int error;

	if (path == NULL) {
		return kgo_fail(c->r, KGO_STEP_MEMORY, -1, ENOMEM);
	}
	error = vnode_lookup(c->root, VNODE_LOOKUP_NOFOLLOW, &root, c->ctx);
	if (error) {
		kfree_data(path, KGO_PATH_BYTES);
		return kgo_fail(c->r, KGO_STEP_LOOKUP, -1, error);
	}
	error = kgo_identity(c, root, -1, KGO_KIND_DIRECTORY, 0755, 0);
	if (!error) {
		error = kgo_listing(c, root, -1);
	}
	for (uint32_t i = 0; !error && i < c->m->count; i++) {
		const struct kgo_entry *e = &c->m->entry[i];
		vnode_t vp = NULLVP;
		int closed;

		if (kgo_entry_path(path, c->root, e) != 0) {
			error = kgo_fail(c->r, KGO_STEP_LOOKUP, (int)i, ENAMETOOLONG);
			break;
		}
		if (e->kind == KGO_KIND_DIRECTORY) {
			error = vnode_lookup(path, VNODE_LOOKUP_NOFOLLOW, &vp, c->ctx);
			if (error) {
				error = kgo_fail(c->r, KGO_STEP_LOOKUP, (int)i, error);
				break;
			}
			error = kgo_identity(c, vp, (int)i, KGO_KIND_DIRECTORY, e->mode, 0);
			if (!error) {
				error = kgo_listing(c, vp, (int)i);
			}
			vnode_put(vp);
		} else {
			error = vnode_open(path, FREAD | O_NOFOLLOW, 0, 0, &vp, c->ctx);
			if (error) {
				error = kgo_fail(c->r, KGO_STEP_LOOKUP, (int)i, error);
				break;
			}
			error = kgo_identity(c, vp, (int)i, KGO_KIND_FILE, e->mode, e->size);
			if (!error) {
				error = kgo_hash(c, vp, e->size, e->sha256, (int)i);
			}
			closed = vnode_close(vp, FREAD, c->ctx);
			if (!error && closed) {
				error = kgo_fail(c->r, KGO_STEP_HASH, (int)i, closed);
			}
		}
	}
	kfree_data(path, KGO_PATH_BYTES);
	if (error || root_out == NULL) {
		vnode_put(root);
	} else {
		*root_out = root;
	}
	return error;
}

/* Every entry, looked up through the mount, is served by the mount and is the file that was checked. */
static int
kgo_through(struct kgo_check *c, mount_t overlay, char *path)
{
	int error = 0;

	for (uint32_t i = 0; !error && i < c->m->count; i++) {
		const struct kgo_entry *e = &c->m->entry[i];
		vnode_t vp = NULLVP, backing = NULLVP;
		struct vnode_attr va;
		int length = snprintf(path, KGO_PATH_BYTES, "%s/%.*s", KGO_TARGET, (int)e->path_length, e->path);

		if (length <= 0 || (unsigned int)length >= KGO_PATH_BYTES) {
			return kgo_fail(c->r, KGO_STEP_THROUGH, (int)i, ENAMETOOLONG);
		}
		error = vnode_lookup(path, VNODE_LOOKUP_NOFOLLOW, &vp, c->ctx);
		if (!error && vnode_mount(vp) != overlay) {
			error = EXDEV;
		}
		if (!error) {
			error = bindfs_getbackingvnode(vp, &backing);
		}
		if (!error && (vnode_mount(backing) != c->preboot ||
		    (e->kind == KGO_KIND_FILE ? !vnode_isreg(backing) : !vnode_isdir(backing)))) {
			error = EXDEV;
		}
		if (!error) {
			VATTR_INIT(&va);
			VATTR_WANTED(&va, va_fileid);
			error = vnode_getattr(backing, &va, c->ctx);
			if (!error && (!VATTR_IS_SUPPORTED(&va, va_fileid) || va.va_fileid != c->r->fileid[i + 1])) {
				error = ESTALE;
			}
		}
		if (backing != NULLVP) {
			vnode_put(backing);
		}
		if (vp != NULLVP) {
			vnode_put(vp);
		}
		if (error) {
			return kgo_fail(c->r, KGO_STEP_THROUGH, (int)i, error);
		}
	}
	return 0;
}

/* Mount the checked root over the target, then check the result; unmount if that fails. */
static int
kgo_mount(struct kgo_check *c, vnode_t root, mount_t system)
{
	vnode_t target = NULLVP, top = NULLVP, backing = NULLVP, control = NULLVP;
	mount_t overlay;
	fsid_t fsid;
	char *path;
	int error = vnode_lookup(KGO_TARGET, VNODE_LOOKUP_NOFOLLOW, &target, c->ctx);

	if (error) {
		return kgo_fail(c->r, KGO_STEP_TARGET, -2, error);
	}
	if (!vnode_isdir(target) || vnode_mount(target) != system || !(vfs_flags(system) & MNT_RDONLY) ||
	    vnode_mountedhere(target) != NULL) {
		vnode_put(target);
		return kgo_fail(c->r, KGO_STEP_TARGET, -2, EBUSY);
	}
	path = kalloc_data(KGO_PATH_BYTES, Z_WAITOK | Z_ZERO);
	if (path == NULL) {
		vnode_put(target);
		return kgo_fail(c->r, KGO_STEP_MEMORY, -2, ENOMEM);
	}
	/* The /usr/lib union holds its target the same way across kernel_mount(). */
	error = kernel_mount("bindfs", NULLVP, NULLVP, KGO_TARGET, c->root, strlen(c->root) + 1, KGO_FLAGS, 0, c->ctx);
	if (error) {
		vnode_put(target);
		kfree_data(path, KGO_PATH_BYTES);
		return kgo_fail(c->r, KGO_STEP_MOUNT, -2, error);
	}
	overlay = vnode_mountedhere(target);
	vnode_put(target);
	if (overlay == NULL) {
		panic("KEBAB GPU OVERLAY: kernel_mount() returned 0 but nothing is mounted on " KGO_TARGET);
	}
	fsid = vfs_statfs(overlay)->f_fsid;
	if (strcmp(vfs_statfs(overlay)->f_fstypename, "bindfs") != 0 || (vfs_flags(overlay) & KGO_FLAGS) != KGO_FLAGS) {
		error = kgo_fail(c->r, KGO_STEP_THROUGH, -1, EPERM);
	}
	if (!error) {
		error = vnode_lookup(KGO_TARGET, VNODE_LOOKUP_NOFOLLOW, &top, c->ctx);
		if (!error && (vnode_mount(top) != overlay || !vnode_isvroot(top))) {
			error = EXDEV;
		}
		if (!error) {
			error = bindfs_getbackingvnode(top, &backing);
		}
		if (!error && backing != root) {
			error = ESTALE;
		}
		if (backing != NULLVP) {
			vnode_put(backing);
		}
		if (top != NULLVP) {
			vnode_put(top);
		}
		if (error) {
			kgo_fail(c->r, KGO_STEP_THROUGH, -1, error);
		}
	}
	if (!error) {
		error = kgo_through(c, overlay, path);
	}
	if (!error) {
		c->r->control_error = vnode_lookup(KGO_CONTROL, VNODE_LOOKUP_NOFOLLOW, &control, c->ctx);
		if (control != NULLVP) {
			c->r->control_lower = vnode_isreg(control) && vnode_mount(control) == system;
			vnode_put(control);
		}
		if (c->r->control_error || !c->r->control_lower) {
			error = kgo_fail(c->r, KGO_STEP_CONTROL, -2, c->r->control_error ? c->r->control_error : EXDEV);
		}
	}
	kfree_data(path, KGO_PATH_BYTES);
	if (error) {
		int unmounted = vfs_unmountbyfsid(&fsid, 0, c->ctx);

		if (unmounted) {
			panic("KEBAB GPU OVERLAY: the overlay failed its check through the mount (step %s, error %d) and "
			    "could not be unmounted (%d); stopping before launchd", kgo_step_names[c->r->step], error, unmounted);
		}
		c->r->state = KGO_UNMOUNTED;
		return error;
	}
	c->r->state = KGO_MOUNTED;
	return 0;
}

void kebab_gpu_overlay_prepare(void);   /* kern_exec.c, before launchd */
void
kebab_gpu_overlay_prepare(void)
{
	struct kgo_record *r = &kgo_boot;
	struct kgo_check c;
	struct kgo_manifest *m = NULL;
	const uint8_t *property;
	unsigned int size;
	vnode_t root = NULLVP;
	mount_t system;
	uint64_t start;
	int failed, error;
	enum kgo_reason reason;

	bzero(r, sizeof(*r));
	bzero(&c, sizeof(c));
	r->entry = -2;
	r->control_error = -1;
	if (!kgo_property("hios-gpu-overlay", &property, &size)) {
		r->state = KGO_ABSENT;
		goto done;
	}
	m = kalloc_type(struct kgo_manifest, Z_WAITOK | Z_ZERO);
	if (m == NULL) {
		r->state = KGO_REFUSED;
		kgo_fail(r, KGO_STEP_MEMORY, -2, ENOMEM);
		goto done;
	}
	reason = kgo_manifest_parse(property, size, m, &failed);
	r->reason = (uint32_t)reason;
	r->generation = m->generation;
	r->count = m->count;
	r->file_bytes = m->file_bytes;
	if (reason != KGO_OK) {
		r->state = KGO_REFUSED;
		kgo_fail(r, KGO_STEP_NONE, failed, EINVAL);
		goto done;
	}
	c.m = m;
	c.r = r;
	c.ctx = vfs_context_kernel();
	system = rootvnode != NULLVP ? vnode_mount(rootvnode) : NULL;
	error = kgo_root_path(c.root, m->generation);
	if (!error) {
		error = kgo_preboot(c.ctx, true, &c.preboot);
	}
	if (error || system == NULL) {
		r->state = KGO_CHECK_FAILED;
		kgo_fail(r, KGO_STEP_PREBOOT, -2, error ? error : ENXIO);
		goto done;
	}
	c.buffer = kalloc_data(KGO_CHUNK, Z_WAITOK);
	if (c.buffer == NULL) {
		r->state = KGO_CHECK_FAILED;
		kgo_fail(r, KGO_STEP_MEMORY, -2, ENOMEM);
		goto done;
	}
	start = kgo_now_us();
	error = kgo_check_directory(&c, &root);
	r->check_us = kgo_now_us() - start;
	if (error) {
		r->state = KGO_CHECK_FAILED;
		goto done;
	}
	start = kgo_now_us();
	error = kgo_mount(&c, root, system);
	r->mount_us = kgo_now_us() - start;
	vnode_put(root);
	if (error && r->state != KGO_UNMOUNTED) {
		r->state = KGO_MOUNT_FAILED;
	}
done:
	if (r->state == KGO_ABSENT) {
		printf("KEBAB GPU OVERLAY: %s\n", kgo_state_names[r->state]);
	} else {
		printf("KEBAB GPU OVERLAY: generation %u, %u entries, %llu bytes of files: %s; check %llu us, mount %llu us; "
		    "%u names listed", r->generation, r->count, r->file_bytes, kgo_state_names[r->state], r->check_us,
		    r->mount_us, r->listed);
		if (r->error) {
			printf("; failed at %s, entry %d, error %d (manifest: %s)", kgo_step_names[r->step], r->entry, r->error,
			    r->reason < KGO_REASONS ? kgo_reason_names[r->reason] : "?");
		}
		printf("\n");
	}
	if (c.buffer != NULL) {
		kfree_data(c.buffer, KGO_CHUNK);
	}
	if (m != NULL) {
		kfree_type(struct kgo_manifest, m);
	}
	__atomic_store_n(&kgo_boot_done, 1, __ATOMIC_RELEASE);
}

/* Console OVERLAY?: the boot's record, then every entry and the control looked up through the mount again. */
void kebab_gpu_overlay_report(void);    /* kebab_usb.c */
void
kebab_gpu_overlay_report(void)
{
	struct kgo_record *r = &kgo_boot;
	struct kgo_manifest *m;
	const uint8_t *property;
	unsigned int size;
	char *path;
	vfs_context_t ctx = vfs_context_kernel();
	vnode_t vp = NULLVP;
	int failed, error;

	if (!__atomic_load_n(&kgo_boot_done, __ATOMIC_ACQUIRE)) {
		printf("KEBAB OVERLAY: the boot has not reached the overlay yet\n");
		return;
	}
	printf("KEBAB OVERLAY: report; %s; generation %u, %u entries, %llu bytes of files, %u names listed; check %llu us, "
	    "mount %llu us\n", kgo_state_names[r->state < KGO_STATES ? r->state : 0], r->generation, r->count, r->file_bytes,
	    r->listed, r->check_us, r->mount_us);
	if (r->error) {
		printf("KEBAB OVERLAY: failed at %s, entry %d, error %d (manifest: %s)\n",
		    kgo_step_names[r->step < KGO_STEPS ? r->step : 0], r->entry, r->error,
		    r->reason < KGO_REASONS ? kgo_reason_names[r->reason] : "?");
	}
	if (r->state != KGO_MOUNTED || !kgo_property("hios-gpu-overlay", &property, &size)) {
		printf("KEBAB OVERLAY: end\n");
		return;
	}
	m = kalloc_type(struct kgo_manifest, Z_WAITOK | Z_ZERO);
	path = kalloc_data(KGO_PATH_BYTES, Z_WAITOK | Z_ZERO);
	if (m == NULL || path == NULL || kgo_manifest_parse(property, size, m, &failed) != KGO_OK) {
		printf("KEBAB OVERLAY: no memory, or the manifest no longer parses\n");
		goto out;
	}
	error = vnode_lookup(KGO_TARGET, VNODE_LOOKUP_NOFOLLOW, &vp, ctx);
	if (error) {
		printf("KEBAB OVERLAY: " KGO_TARGET ": error %d\n", error);
	} else {
		mount_t mp = vnode_mount(vp);

		printf("KEBAB OVERLAY: " KGO_TARGET ": %s, flags 0x%llx, mount root %d\n", vfs_statfs(mp)->f_fstypename,
		    vfs_flags(mp) & KGO_FLAGS, vnode_isvroot(vp));
		vnode_put(vp);
	}
	for (uint32_t i = 0; i < m->count; i++) {
		const struct kgo_entry *e = &m->entry[i];
		struct vnode_attr va;
		const char *served;

		vp = NULLVP;
		(void)snprintf(path, KGO_PATH_BYTES, "%s/%.*s", KGO_TARGET, (int)e->path_length, e->path);
		error = vnode_lookup(path, VNODE_LOOKUP_NOFOLLOW, &vp, ctx);
		if (error) {
			printf("KEBAB OVERLAY: %u %.*s: error %d\n", i, (int)e->path_length, e->path, error);
			continue;
		}
		VATTR_INIT(&va);
		VATTR_WANTED(&va, va_mode);
		VATTR_WANTED(&va, va_data_size);
		error = vnode_getattr(vp, &va, ctx);
		served = strcmp(vfs_statfs(vnode_mount(vp))->f_fstypename, "bindfs") == 0 ? "overlay" : "not the overlay";
		printf("KEBAB OVERLAY: %u %.*s: %s, mode %o, %llu bytes, from the %s (attributes %d)\n", i,
		    (int)e->path_length, e->path, vnode_isdir(vp) ? "directory" : vnode_isreg(vp) ? "file" : "other",
		    VATTR_IS_SUPPORTED(&va, va_mode) ? (unsigned int)(va.va_mode & 07777) : 0u,
		    VATTR_IS_SUPPORTED(&va, va_data_size) ? va.va_data_size : 0, served, error);
		vnode_put(vp);
	}
	vp = NULLVP;
	error = vnode_lookup(KGO_CONTROL, VNODE_LOOKUP_NOFOLLOW, &vp, ctx);
	if (error) {
		printf("KEBAB OVERLAY: control AGXMetalA11.bundle/Info.plist: error %d\n", error);
	} else {
		printf("KEBAB OVERLAY: control AGXMetalA11.bundle/Info.plist: %s, from the %s\n",
		    vnode_isreg(vp) ? "file" : "other",
		    rootvnode != NULLVP && vnode_mount(vp) == vnode_mount(rootvnode) ? "System volume" : "overlay or elsewhere");
		vnode_put(vp);
	}
out:
	if (path != NULL) {
		kfree_data(path, KGO_PATH_BYTES);
	}
	if (m != NULL) {
		kfree_type(struct kgo_manifest, m);
	}
	printf("KEBAB OVERLAY: end\n");
}

/* ---- The staging boot ---- */

/* One directory, root:wheel, mode as given; one already there on the same mount is accepted. */
static int
kgo_mkdir(const char *path, uint32_t mode, mount_t expected, vfs_context_t ctx, bool *made)
{
	vnode_t directory = NULLVP, parent;
	struct nameidata name;
	int error = vnode_lookup(path, VNODE_LOOKUP_NOFOLLOW, &directory, ctx);

	*made = false;
	if (!error) {
		error = vnode_isdir(directory) && vnode_mount(directory) == expected ? 0 : EEXIST;
		vnode_put(directory);
		return error;
	}
	if (error != ENOENT) {
		return error;
	}
	NDINIT(&name, CREATE, OP_MKDIR, LOCKPARENT, UIO_SYSSPACE, CAST_USER_ADDR_T(path), ctx);
	name.ni_cnd.cn_flags |= WILLBEDIR;
	error = namei(&name);
	if (error) {
		return error;
	}
	parent = name.ni_dvp;
	directory = name.ni_vp;
	if (parent == NULLVP || vnode_mount(parent) != expected || !vnode_isdir(parent)) {
		error = EINVAL;
	}
	if (!error && directory != NULLVP) {
		error = vnode_isdir(directory) && vnode_mount(directory) == expected ? 0 : EEXIST;
	} else if (!error) {
		struct vnode_attr attributes;

		VATTR_INIT(&attributes);
		VATTR_SET(&attributes, va_type, VDIR);
		VATTR_SET(&attributes, va_mode, mode & 07777);
		VATTR_SET(&attributes, va_uid, 0);
		VATTR_SET(&attributes, va_gid, 0);
		error = vn_create(parent, &directory, &name, &attributes, 0, 0, NULL, ctx);
		if (!error && directory != NULLVP) {
			error = vnode_isdir(directory) && vnode_mount(directory) == expected ? 0 : EIO;
			*made = !error;
		} else if (!error) {
			error = EIO;
		}
	}
	if (directory != NULLVP) {
		vnode_put(directory);
	}
	nameidone(&name);
	if (parent != NULLVP) {
		vnode_put(parent);
	}
	return error;
}

/* The same bytes there already: 0. Something else there: EEXIST. Nothing: ENOENT. */
static int
kgo_same(const char *path, const uint8_t *data, uint64_t size, mount_t expected, vfs_context_t ctx, uint8_t *buffer)
{
	vnode_t file = NULLVP;
	struct vnode_attr attributes;
	uint64_t at = 0;
	int error = vnode_open(path, FREAD | O_NOFOLLOW, 0, 0, &file, ctx), closed;

	if (error) {
		return error == ENOENT ? ENOENT : EEXIST;
	}
	VATTR_INIT(&attributes);
	VATTR_WANTED(&attributes, va_data_size);
	if (!vnode_isreg(file) || vnode_mount(file) != expected || vnode_getattr(file, &attributes, ctx) != 0 ||
	    !VATTR_IS_SUPPORTED(&attributes, va_data_size) || attributes.va_data_size != size) {
		error = EEXIST;
	}
	while (!error && at < size) {
		int count = size - at > KGO_CHUNK ? (int)KGO_CHUNK : (int)(size - at), residual = 0;

		error = vn_rdwr(UIO_READ, file, (caddr_t)buffer, count, (off_t)at, UIO_SYSSPACE, IO_NOCACHE,
		    vfs_context_ucred(ctx), &residual, NULL);
		if (!error && (residual || memcmp(buffer, data + at, (size_t)count) != 0)) {
			error = EEXIST;
		}
		at += (uint64_t)count;
	}
	closed = vnode_close(file, FREAD, ctx);
	return error ? error : closed;
}

static int
kgo_write(const char *path, uint32_t mode, const uint8_t *data, uint64_t size, mount_t expected, vfs_context_t ctx)
{
	vnode_t file = NULLVP;
	struct vnode_attr attributes;
	int error = vnode_open(path, FWRITE | O_CREAT | O_EXCL | O_NOFOLLOW, (int)(mode & 0777), 0, &file, ctx);
	int residual = 0, closed;

	if (error) {
		return error;
	}
	if (vnode_mount(file) != expected || !vnode_isreg(file) || size > KGO_FILE_MOST) {
		error = EINVAL;
	}
	if (!error && size != 0) {
		error = vn_rdwr(UIO_WRITE, file, (caddr_t)(uintptr_t)data, (int)size, 0, UIO_SYSSPACE, IO_SYNC,
		    vfs_context_ucred(ctx), &residual, NULL);
		if (!error && residual) {
			error = EIO;
		}
	}
	if (!error) {
		VATTR_INIT(&attributes);
		VATTR_SET(&attributes, va_mode, mode & 07777);
		VATTR_SET(&attributes, va_uid, 0);
		VATTR_SET(&attributes, va_gid, 0);
		error = vnode_setattr(file, &attributes, ctx);
	}
	if (!error) {
		error = VNOP_FSYNC(file, MNT_WAIT, ctx);
	}
	closed = vnode_close(file, FWRITE, ctx);
	return error ? error : closed;
}

/* zlib's allocators: this kernel's zlib is built with NO_ZCFUNCS (see kebab_app_cryptex.c). */
static voidpf
kgo_zalloc(__unused voidpf opaque, uInt items, uInt size)
{
	size_t bytes = (size_t)items * size + 16;
	uint8_t *block = kalloc_data(bytes, Z_WAITOK | Z_ZERO);

	if (block == NULL) {
		return Z_NULL;
	}
	memcpy(block, &bytes, sizeof(bytes));
	return block + 16;
}

static void
kgo_zfree(__unused voidpf opaque, voidpf address)
{
	uint8_t *block = (uint8_t *)address - 16;
	size_t bytes;

	memcpy(&bytes, block, sizeof(bytes));
	kfree_data(block, bytes);
}

static int
kgo_inflate(const uint8_t *in, uint32_t in_length, uint8_t *out, uint32_t length)
{
	z_stream stream;
	int result;

	bzero(&stream, sizeof(stream));
	stream.next_in = (Bytef *)(uintptr_t)in;
	stream.avail_in = in_length;
	stream.next_out = out;
	stream.avail_out = length;
	stream.zalloc = kgo_zalloc;
	stream.zfree = kgo_zfree;
	if (inflateInit(&stream) != Z_OK) {
		return EINVAL;
	}
	result = inflate(&stream, Z_FINISH);
	(void)inflateEnd(&stream);
	return result == Z_STREAM_END && stream.total_out == length && stream.avail_in == 0 ? 0 : EINVAL;
}

static void
kgo_sha256(const uint8_t *data, uint64_t length, uint8_t digest[SHA256_DIGEST_LENGTH])
{
	SHA256_CTX sha;

	SHA256_Init(&sha);
	SHA256_Update(&sha, data, (size_t)length);
	SHA256_Final(digest, &sha);
}

/* The compressed files from boot_b: its first block is a boot image, its size the stage record's. */
static int
kgo_read_blob(const struct kgo_stage *s, uint8_t *blob, uint64_t span)
{
	uint64_t partition = 0, at = 0;
	int error = kebab_ufs_boot_b_read(0, blob, KGO_BLOCK, &partition);

	if (!error && memcmp(blob, "ANDROID!", 8) != 0) {
		error = EFTYPE;
	}
	if (!error && partition != s->partition_bytes) {
		error = ERANGE;
	}
	printf("KEBAB GPU OVERLAY STAGE: boot_b %llu bytes (%llu expected), boot image header %s (%d)\n", partition,
	    s->partition_bytes, error == EFTYPE ? "missing" : "seen", error);
	while (!error && at < span) {
		uint32_t count = span - at > KGO_CHUNK ? KGO_CHUNK : (uint32_t)(span - at);

		error = kebab_ufs_boot_b_read(s->offset + at, blob + at, count, &partition);
		at += count;
	}
	return error;
}

int kebab_gpu_overlay_stage(mount_t preboot);   /* kebab_apfs_probe.c, maintenance mode 6 */
int
kebab_gpu_overlay_stage(mount_t preboot)
{
	const uint8_t *manifest_property, *stage_property, *data[KGO_ENTRIES_MOST];
	unsigned int manifest_size, stage_size;
	struct kgo_manifest *m = NULL;
	struct kgo_stage s;
	struct kgo_record record;
	struct kgo_check c;
	uint8_t digest[SHA256_DIGEST_LENGTH], *blob = NULL, *archive = NULL;
	uint64_t span = 0, bytes_written = 0;
	uint32_t dirs_made = 0, dirs_there = 0, files_written = 0, files_there = 0;
	char *path = NULL;
	mount_t found = NULL;
	int failed = -1, error = 0;
	enum kgo_reason reason;
	bool made;

	bzero(&record, sizeof(record));
	bzero(&c, sizeof(c));
	bzero(&s, sizeof(s));
	if (!kgo_property("hios-gpu-overlay-stage", &stage_property, &stage_size)) {
		return 0;               /* not a GPU overlay staging boot */
	}
	if (!kgo_property("hios-gpu-overlay", &manifest_property, &manifest_size)) {
		printf("KEBAB GPU OVERLAY STAGE: a stage record without a manifest: refused\n");
		return EINVAL;
	}
	m = kalloc_type(struct kgo_manifest, Z_WAITOK | Z_ZERO);
	path = kalloc_data(KGO_PATH_BYTES, Z_WAITOK | Z_ZERO);
	c.buffer = kalloc_data(KGO_CHUNK, Z_WAITOK);
	if (m == NULL || path == NULL || c.buffer == NULL) {
		error = ENOMEM;
		goto out;
	}
	reason = kgo_manifest_parse(manifest_property, manifest_size, m, &failed);
	if (reason == KGO_OK) {
		reason = kgo_stage_parse(stage_property, stage_size, m, &s);
	}
	if (reason != KGO_OK) {
		printf("KEBAB GPU OVERLAY STAGE: the device tree's records are refused: %s (entry %d)\n",
		    kgo_reason_names[reason], failed);
		error = EINVAL;
		goto out;
	}
	c.m = m;
	c.r = &record;
	c.ctx = vfs_context_current();
	c.preboot = preboot;
	error = kgo_root_path(c.root, m->generation);
	if (!error) {
		error = kgo_preboot(c.ctx, false, &found);
	}
	if (!error && found != preboot) {
		error = EXDEV;
	}
	if (error) {
		printf("KEBAB GPU OVERLAY STAGE: Preboot is not mounted read-write where expected: refused (%d)\n", error);
		goto out;
	}
	printf("KEBAB GPU OVERLAY STAGE: generation %u, %u entries, %llu bytes of files; reading %u compressed bytes from "
	    "boot_b at 0x%llx\n", m->generation, m->count, m->file_bytes, s.compressed, s.offset);
	span = ((uint64_t)s.compressed + KGO_BLOCK - 1) & ~(uint64_t)(KGO_BLOCK - 1);
	blob = kalloc_data(span, Z_WAITOK);
	archive = kalloc_data(s.length, Z_WAITOK);
	if (blob == NULL || archive == NULL) {
		error = ENOMEM;
		goto out;
	}
	error = kgo_read_blob(&s, blob, span);
	if (error) {
		printf("KEBAB GPU OVERLAY STAGE: reading boot_b failed (%d): refused\n", error);
		goto out;
	}
	kgo_sha256(blob, s.compressed, digest);
	if (memcmp(digest, s.sha256, sizeof(digest)) != 0) {
		printf("KEBAB GPU OVERLAY STAGE: the compressed bytes' SHA-256 differs (%02x%02x%02x%02x...): refused\n",
		    digest[0], digest[1], digest[2], digest[3]);
		error = EBADMSG;
		goto out;
	}
	error = kgo_inflate(blob, s.compressed, archive, s.length);
	kfree_data(blob, span);
	blob = NULL;
	if (!error) {
		reason = kgo_archive_check(archive, s.length, m, data, &failed);
		error = reason == KGO_OK ? 0 : EINVAL;
	}
	for (uint32_t i = 0; !error && i < m->count; i++) {
		if (m->entry[i].kind == KGO_KIND_FILE) {
			kgo_sha256(data[i], m->entry[i].size, digest);
			if (memcmp(digest, m->entry[i].sha256, sizeof(digest)) != 0) {
				failed = (int)i;
				error = EBADMSG;
			}
		}
	}
	printf("KEBAB GPU OVERLAY STAGE: compressed SHA-256 matches; archive of %u bytes %s (entry %d, error %d)\n",
	    s.length, error ? "refused" : "matches the manifest, every file's SHA-256 too", failed, error);
	if (error) {
		goto out;
	}
	error = kgo_mkdir(c.root, 0755, preboot, c.ctx, &made);
	if (made) {
		dirs_made++;
	} else if (!error) {
		dirs_there++;
	}
	for (uint32_t i = 0; !error && i < m->count; i++) {
		const struct kgo_entry *e = &m->entry[i];

		error = kgo_entry_path(path, c.root, e);
		if (!error && e->kind == KGO_KIND_DIRECTORY) {
			error = kgo_mkdir(path, e->mode, preboot, c.ctx, &made);
			if (made) {
				dirs_made++;
			} else if (!error) {
				dirs_there++;
			}
		} else if (!error) {
			error = kgo_same(path, data[i], e->size, preboot, c.ctx, c.buffer);
			if (error == 0) {
				files_there++;
			} else if (error == ENOENT) {
				error = kgo_write(path, e->mode, data[i], e->size, preboot, c.ctx);
				if (!error) {
					files_written++;
					bytes_written += e->size;
				}
			}
		}
		if (error) {
			printf("KEBAB GPU OVERLAY STAGE: %.*s: error %d\n", (int)e->path_length, e->path, error);
		}
	}
	printf("KEBAB GPU OVERLAY STAGE: %s (%d) under %s: directories %u made, %u there; files %u written (%llu bytes), "
	    "%u there already with the same bytes\n", error ? "STOPPED" : "WRITTEN", error, c.root, dirs_made, dirs_there,
	    files_written, bytes_written, files_there);
	if (!error) {
		error = kgo_check_directory(&c, NULL);
		printf("KEBAB GPU OVERLAY STAGE: the every-boot check of what is there: %s", error ? "FAILED" : "PASS");
		if (error) {
			printf(" at %s, entry %d, error %d", kgo_step_names[record.step < KGO_STEPS ? record.step : 0],
			    record.entry, record.error);
		}
		printf(" (%u names listed)\n", record.listed);
	}
	kebab_gpu_overlay_staged = !error;
out:
	if (blob != NULL) {
		kfree_data(blob, span);
	}
	if (archive != NULL) {
		kfree_data(archive, s.length);
	}
	if (c.buffer != NULL) {
		kfree_data(c.buffer, KGO_CHUNK);
	}
	if (path != NULL) {
		kfree_data(path, KGO_PATH_BYTES);
	}
	if (m != NULL) {
		kfree_type(struct kgo_manifest, m);
	}
	return error;
}
#endif /* KEBAB */
