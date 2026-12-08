/*
 * bsd/dev/kebab_appos_media.c -- kebab 0020: the App cryptex (Cryptex1,AppOS) mounted as the fork mounts SystemOS.
 *
 * Run 23 (2026-12-08): with the App cryptex's files staged loose under /private/preboot/Cryptexes/App
 * (kebab 0019), AMFI refuses Safari's daemons: their launch constraint (category 1) wants them on the
 * System volume or on an authorized authapfs volume. The fork's SystemOS is a plain read-only APFS mount
 * of Apple's sealed cryptex image through KebabBlockStorageDevice, and WebKit's constrained XPC services
 * run from it. So the App cryptex is mounted the same way:
 *
 *   /private/preboot/.hios-appos-v1.apfs  Apple's unchanged 087-86715-047.dmg (a raw, sealed APFS
 *                                         container), staged by kebab 0020's maintenance boot: root:wheel,
 *                                         0600, one link, 10,485,760 bytes, SHA-256 391f2df3... checked in
 *                                         full at every boot before anything reads it
 *   KebabBlockStorageDevice slot 1        read-only, worker-backed, "Verified AppOS"
 *   /private/preboot/Cryptexes/App        the volume 9E10DDA7-... ("AppCryptex"), read-only, nosuid, nodev,
 *                                         with the fork's own APFS mount payload, right after SystemOS
 *
 * Without the staged image nothing happens. A failure is logged and the boot goes on (Safari's daemons
 * are then refused, as before): it is never fatal.
 */
#if defined(KEBAB)
#include <pexpert/pexpert.h>
#include <sys/param.h>
#include <sys/errno.h>
#include <sys/mount_internal.h>
#include <sys/vnode_internal.h>
#include <sys/fcntl.h>
#include <sys/uio.h>
#include <sys/ubc.h>
#include <sys/proc_internal.h>
#include <sys/sysproto.h>
#include <kern/kalloc.h>
#include <kern/locks.h>
#include <libkern/libkern.h>
#include <libkern/crypto/sha2.h>

#define APPOS_PATH              "/private/preboot/.hios-appos-v1.apfs"
#define APPOS_BYTES             10485760ULL
#define APPOS_VOLUME_UUID       "9E10DDA7-90D9-4677-844A-E984BB1CCD0A"
#define APPOS_MOUNT_PATH        "/private/preboot/Cryptexes/App"
#define APPOS_CHUNK             (1u << 20)

static const uint8_t appos_sha256[32] = {
	0x39, 0x1f, 0x2d, 0xf3, 0x22, 0xc3, 0x17, 0x2b, 0x02, 0x1b, 0x28, 0x74, 0xf6, 0xda, 0x5c, 0x3e,
	0x78, 0xb7, 0x0b, 0x3d, 0xf8, 0xf5, 0x02, 0xe1, 0xa4, 0xaf, 0x2b, 0x1d, 0x71, 0x5c, 0x46, 0x08,
};

extern int kebab_appos_blockstorage_start(void);
extern int kebab_appos_blockstorage_volume(dev_t *device, char *name, size_t capacity, const char *uuid);

static vnode_t appos_file;
static uint32_t appos_vid;
static mount_t appos_backing, appos_system;
static uint32_t appos_ready;
static LCK_GRP_DECLARE(appos_group, "kebab_appos");
static LCK_MTX_DECLARE(appos_lock, &appos_group);

static bool
appos_ro_apfs(mount_t mounted)
{
	return mounted && (vfs_flags(mounted) & MNT_RDONLY) && !strcmp(vfs_statfs(mounted)->f_fstypename, "apfs");
}

static dev_t
appos_device(mount_t mounted)
{
	vnode_t device = vfs_devvp(mounted);
	dev_t number = device ? vnode_specrdev(device) : NODEV;

	if (device) {
		vnode_put(device);
	}
	return number;
}

static int
appos_open_verify(void)
{
	vfs_context_t context = vfs_context_current();
	vnode_t anchor = NULLVP, file = NULLVP;
	mount_t system, backing;
	uint8_t *buffer = NULL, digest[32];
	struct vnode_attr attributes;
	SHA256_CTX hash;
	int error;

	if (rootvnode == NULLVP || !appos_ro_apfs(system = vnode_mount(rootvnode))) {
		return EROFS;
	}
	error = vnode_lookup("/private/preboot", VNODE_LOOKUP_NOFOLLOW, &anchor, context);
	if (error) {
		return error;
	}
	backing = vnode_mount(anchor);
	if (!vnode_isdir(anchor) || !appos_ro_apfs(backing) || backing == system) {
		error = EINVAL;
	}
	if (!error) {
		error = vnode_open(APPOS_PATH, O_NOFOLLOW | FREAD, 0, 0, &file, context);
	}
	if (!error) {
		VATTR_INIT(&attributes);
		VATTR_WANTED(&attributes, va_data_size);
		VATTR_WANTED(&attributes, va_uid);
		VATTR_WANTED(&attributes, va_gid);
		VATTR_WANTED(&attributes, va_nlink);
		VATTR_WANTED(&attributes, va_mode);
		error = vnode_getattr(file, &attributes, context);
		if (!error && (!vnode_isreg(file) || vnode_mount(file) != backing ||
		    !VATTR_IS_SUPPORTED(&attributes, va_data_size) || !VATTR_IS_SUPPORTED(&attributes, va_uid) ||
		    !VATTR_IS_SUPPORTED(&attributes, va_gid) || !VATTR_IS_SUPPORTED(&attributes, va_nlink) ||
		    !VATTR_IS_SUPPORTED(&attributes, va_mode) || attributes.va_uid || attributes.va_gid ||
		    attributes.va_nlink != 1 || (attributes.va_mode & 07777) != 0600 || attributes.va_data_size != APPOS_BYTES)) {
			error = EINVAL;
		}
	}
	if (!error && (buffer = kalloc_data(APPOS_CHUNK, Z_WAITOK)) == NULL) {
		error = ENOMEM;
	}
	if (!error) {
		SHA256_Init(&hash);
		for (uint64_t offset = 0; !error && offset < APPOS_BYTES; offset += APPOS_CHUNK) {
			int residual = 0;

			error = vn_rdwr(UIO_READ, file, (caddr_t)buffer, (int)APPOS_CHUNK, (off_t)offset, UIO_SYSSPACE, IO_NOCACHE,
			    vfs_context_ucred(context), &residual, NULL);
			if (!error && residual) {
				error = EIO;
			}
			if (!error && offset == 0 && (*(const uint32_t *)(const void *)(buffer + 32) != 0x4253584e ||
			    *(const uint32_t *)(const void *)(buffer + 36) != 4096 ||
			    *(const uint64_t *)(const void *)(buffer + 40) != APPOS_BYTES / 4096)) {
				error = EINVAL;
			}
			if (!error) {
				SHA256_Update(&hash, buffer, APPOS_CHUNK);
			}
		}
		SHA256_Final(digest, &hash);
		if (!error && memcmp(digest, appos_sha256, sizeof(digest)) != 0) {
			error = EAUTH;
		}
	}
	if (!error && (vnode_mount(file) != backing || vnode_mount(rootvnode) != system || !appos_ro_apfs(backing) ||
	    ubc_getsize(file) != (off_t)APPOS_BYTES)) {
		error = EINVAL;
	}
	if (!error) {
		/* (the FREAD open and its iocount are kept for the boot's lifetime, as SystemOS's) */
		appos_file = file;
		appos_vid = vnode_vid(file);
		appos_backing = backing;
		appos_system = system;
		file = NULLVP;
		__atomic_store_n(&appos_ready, 1, __ATOMIC_RELEASE);
	}
	if (buffer) {
		kfree_data(buffer, APPOS_CHUNK);
	}
	if (file != NULLVP) {
		(void)vnode_close(file, FREAD, context);
	}
	vnode_put(anchor);
	return error;
}

int kebab_appos_media_prepare(void);
int
kebab_appos_media_prepare(void)
{
	int error;

	lck_mtx_lock(&appos_lock);
	error = __atomic_load_n(&appos_ready, __ATOMIC_ACQUIRE) ? 0 : appos_open_verify();
	lck_mtx_unlock(&appos_lock);
	if (error != ENOENT) {
		printf("KEBAB APPOS MEDIA: original AppOS full SHA/RO identity %s (%d)\n", error ? "FAIL" : "PASS", error);
	}
	return error;
}

uint64_t kebab_appos_media_bytes(void);
uint64_t
kebab_appos_media_bytes(void)
{
	return __atomic_load_n(&appos_ready, __ATOMIC_ACQUIRE) ? APPOS_BYTES : 0;
}

int kebab_appos_media_read(uint64_t offset, void *buffer, uint32_t length);
int
kebab_appos_media_read(uint64_t offset, void *buffer, uint32_t length)
{
	vfs_context_t context;
	int error, residual = 0;

	if (!buffer || !length || length > APPOS_CHUNK || offset > APPOS_BYTES || length > APPOS_BYTES - offset) {
		return EINVAL;
	}
	if (!__atomic_load_n(&appos_ready, __ATOMIC_ACQUIRE)) {
		return ENXIO;
	}
	error = vnode_getwithvid(appos_file, appos_vid);
	if (error) {
		return error;
	}
	if (rootvnode == NULLVP || vnode_mount(rootvnode) != appos_system || vnode_mount(appos_file) != appos_backing ||
	    !appos_ro_apfs(appos_backing) || !appos_ro_apfs(appos_system) || ubc_getsize(appos_file) != (off_t)APPOS_BYTES) {
		error = EROFS;
	}
	if (!error) {
		context = vfs_context_current();
		error = vn_rdwr(UIO_READ, appos_file, (caddr_t)buffer, (int)length, (off_t)offset, UIO_SYSSPACE, IO_NOCACHE,
		    vfs_context_ucred(context), &residual, NULL);
		if (!error && residual) {
			error = EIO;
		}
	}
	vnode_put(appos_file);
	return error;
}

/* After SystemOS's mount, in the same init context with its scratch page: 0 unless something went wrong. */
int kebab_appos_mount_prepare(proc_t process, user_addr_t scratch);
int
kebab_appos_mount_prepare(proc_t process, user_addr_t scratch)
{
	uint32_t enabled = 0;
	dev_t selected = NODEV;
	char name[32] = {0}, device_path[64] = {0};
	vnode_t destination = NULLVP;
	vfs_context_t context = vfs_context_current();
	uint8_t payload[0x150] = {0};
	user64_addr_t spec = scratch + 0x180;
	uint16_t normal_mount = 1;
	uint64_t readonly = MNT_RDONLY;
	uint32_t anonymous_owner = UINT32_MAX;
	int32_t result = 0;
	int error;

	PE_parse_boot_argn("kebab_cryptex_media", &enabled, sizeof(enabled));
	if (enabled != 1 || !scratch || rootvnode == NULLVP) {
		return 0;
	}
	error = kebab_appos_blockstorage_start();
	if (error == ENOENT) {
		printf("KEBAB APPOS: no staged App cryptex image (%s): not mounted\n", APPOS_PATH);
		return 0;
	}
	if (!error) {
		error = kebab_appos_blockstorage_volume(&selected, name, sizeof(name), APPOS_VOLUME_UUID);
	}
	if (!error && selected == NODEV) {
		error = ENXIO;
	}
	if (!error) {
		snprintf(device_path, sizeof(device_path), "/dev/%s", name);
		error = vnode_lookup(APPOS_MOUNT_PATH, VNODE_LOOKUP_NOFOLLOW, &destination, context);
	}
	if (!error) {
		if (!vnode_isdir(destination) || vnode_mount(destination) != appos_backing) {
			error = EINVAL;
		}
		vnode_put(destination);
		destination = NULLVP;
	}
	if (!error) {
		/* the fork's payload for the unchanged 20H392 APFS mount syscall (kebab_cryptex_mount_prepare) */
		struct mount_args request = { .type = scratch + 0x100, .path = scratch + 0x120,
			                      .flags = MNT_RDONLY | MNT_NOSUID | MNT_NODEV, .data = scratch + 0x200 };

		memcpy(payload, &spec, sizeof(spec));
		memcpy(payload + 8, &readonly, sizeof(readonly));
		memcpy(payload + 16, &normal_mount, sizeof(normal_mount));
		memcpy(payload + 0x144, &anonymous_owner, sizeof(anonymous_owner));
		memcpy(payload + 0x148, &anonymous_owner, sizeof(anonymous_owner));
		if ((error = copyout("apfs", request.type, 5)) ||
		    (error = copyout(APPOS_MOUNT_PATH, request.path, sizeof(APPOS_MOUNT_PATH))) ||
		    (error = copyout(device_path, spec, strlen(device_path) + 1)) ||
		    (error = copyout(payload, request.data, sizeof(payload)))) {
			goto out;
		}
		error = mount(process, &request, &result);
		printf("KEBAB APPOS: APFS mount uuid=%s dev=%s status=%d\n", APPOS_VOLUME_UUID, device_path, error);
	}
	if (!error) {
		error = vnode_lookup(APPOS_MOUNT_PATH, VNODE_LOOKUP_NOFOLLOW, &destination, context);
		if (!error) {
			mount_t actual = vnode_mount(destination);

			if (!appos_ro_apfs(actual) || actual == appos_backing || appos_device(actual) != selected ||
			    vnode_mount(rootvnode) != appos_system) {
				error = EAUTH;
			}
			vnode_put(destination);
		}
	}
out:
	printf("KEBAB APPOS: original AppOS mounted at %s read-only %s (%d)\n", APPOS_MOUNT_PATH, error ? "FAIL" : "PASS", error);
	return error;
}
#endif /* KEBAB */
