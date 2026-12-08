/*
 * bsd/dev/kebab_app_cryptex.c -- kebab 0019: iOS 16's App cryptex (Cryptex1,AppOS), staged on Preboot.
 *
 * Safari's daemons (com.apple.Safari.History, webbookmarksd, safarifetcherd, ...), its settings
 * bundle and the rest of the App cryptex live under /System/Cryptexes/App, which on the sealed System
 * volume is a symlink to ../../private/preboot/Cryptexes/App. This install staged only the SystemOS
 * cryptex, so launchd reports "Missing executable detected" and Safari waits for ever on its History
 * service (run 21, 2026-12-08). The App cryptex is 884 small files: they are written there as files.
 *
 * Only in the Preboot maintenance mode the fork already has (kebab_apfs_probe=6 kebab_cryptex_dirs=1
 * ufsrw=1, Preboot mounted read-write, no Data, no userland) and only when the ADT carries the
 * archive: /chosen/hios-app-cryptex, made by tools/kebab-app-cryptex.py from Apple's unchanged
 * 087-86715-047.dmg:
 *
 *   "KAPPZ001", u32 compressed length, u32 archive length, SHA-256 of the archive, zlib stream
 *   archive: "KAPPCX01", u32 entry count, u32 reserved, then per entry:
 *            u8 kind (1 directory, 2 file), u8 0, u16 path length, u32 mode, u32 size, path, data
 *
 * kebab 0020 adds a second property, /chosen/hios-app-cryptex-image: Apple's unchanged App cryptex disk
 * image (087-86715-047.dmg), "KAPPI001", u32 compressed length, u32 image length, SHA-256, zlib stream,
 * written to /private/preboot/.hios-appos-v1.apfs (root:wheel, 0600) for kebab_appos_media.c to mount:
 * the loose files do not satisfy the daemons' launch constraints (run 23).
 *
 * Directories come before what is in them. Nothing is overwritten: a file that is there already with
 * the same bytes is counted and skipped; with other bytes it is a refusal. Everything is root:wheel
 * on the Preboot mount and nowhere else. The caller (kebab_apfs_probe.c) flushes Preboot and the UFS
 * device, then ends the boot with a panic: the files are durable and nothing else has run. The code
 * signatures are Apple's; the cdhashes are in Cryptex1,AppTrustCache, the third module of the trust
 * cache bundle (tools/kebab-trust-bundle.py).
 */
#if defined(KEBAB)
#include <kern/kalloc.h>
#include <libkern/libkern.h>
#include <libkern/crypto/sha2.h>
#include <libkern/zlib.h>
#include <pexpert/device_tree.h>
#include <pexpert/pexpert.h>
#include <sys/errno.h>
#include <sys/fcntl.h>
#include <sys/mount_internal.h>
#include <sys/namei.h>
#include <sys/param.h>
#include <sys/proc_internal.h>
#include <sys/systm.h>
#include <sys/uio.h>
#include <sys/vnode_internal.h>

#define APP_ROOT        "/private/preboot/Cryptexes/App"
#define PATH_MOST       1024
#define ARCHIVE_MOST    (16u << 20)

bool kebab_app_cryptex_staged;

static int
app_dir_identity(vnode_t directory, mount_t expected)
{
	return vnode_isdir(directory) && vnode_mount(directory) == expected ? 0 : EINVAL;
}

/* One directory, mode as given, root:wheel; an existing directory on the same mount is accepted. */
static int
app_mkdir(const char *path, uint32_t mode, mount_t expected, vfs_context_t context, bool *made)
{
	vnode_t directory = NULLVP, parent;
	struct nameidata name;
	int error = vnode_lookup(path, VNODE_LOOKUP_NOFOLLOW, &directory, context);

	*made = false;
	if (!error) {
		error = app_dir_identity(directory, expected);
		vnode_put(directory);
		return error;
	}
	if (error != ENOENT) {
		return error;
	}
	NDINIT(&name, CREATE, OP_MKDIR, LOCKPARENT, UIO_SYSSPACE, CAST_USER_ADDR_T(path), context);
	name.ni_cnd.cn_flags |= WILLBEDIR;
	error = namei(&name);
	if (error) {
		return error;
	}
	parent = name.ni_dvp;
	directory = name.ni_vp;
	if (!parent || vnode_mount(parent) != expected || !vnode_isdir(parent)) {
		error = EINVAL;
	}
	if (!error && directory) {
		error = app_dir_identity(directory, expected);
	} else if (!error) {
		struct vnode_attr attributes;

		VATTR_INIT(&attributes);
		VATTR_SET(&attributes, va_type, VDIR);
		VATTR_SET(&attributes, va_mode, mode & 07777);
		VATTR_SET(&attributes, va_uid, 0);
		VATTR_SET(&attributes, va_gid, 0);
		error = vn_create(parent, &directory, &name, &attributes, 0, 0, NULL, context);
		if (!error && directory) {
			error = app_dir_identity(directory, expected);
			*made = !error;
		}
		if (!error && !directory) {
			error = EIO;
		}
	}
	if (directory) {
		vnode_put(directory);
	}
	nameidone(&name);
	if (parent) {
		vnode_put(parent);
	}
	return error;
}

/* The same bytes there already: 0. Something else there: EEXIST. Nothing: ENOENT. */
static int
app_file_same(const char *path, const uint8_t *data, uint32_t size, mount_t expected, vfs_context_t context)
{
	vnode_t file = NULLVP;
	struct vnode_attr attributes;
	uint8_t *have = NULL;
	int error = vnode_lookup(path, VNODE_LOOKUP_NOFOLLOW, &file, context), residual = 0;

	if (error) {
		return error;
	}
	VATTR_INIT(&attributes);
	VATTR_WANTED(&attributes, va_data_size);
	if (vnode_vtype(file) != VREG || vnode_mount(file) != expected || vnode_getattr(file, &attributes, context) ||
	    attributes.va_data_size != size) {
		error = EEXIST;
	} else if (size != 0) {
		have = kalloc_data(size, Z_WAITOK);
		error = have == NULL ? ENOMEM : vn_rdwr(UIO_READ, file, (caddr_t)have, (int)size, 0, UIO_SYSSPACE, IO_NOCACHE,
		    vfs_context_ucred(context), &residual, NULL);
		if (!error && (residual || memcmp(have, data, size) != 0)) {
			error = EEXIST;
		}
		if (have != NULL) {
			kfree_data(have, size);
		}
	}
	vnode_put(file);
	return error;
}

static int
app_write(const char *path, uint32_t mode, const uint8_t *data, uint32_t size, mount_t expected, vfs_context_t context)
{
	vnode_t file = NULLVP;
	struct vnode_attr attributes;
	int error = vnode_open(path, FWRITE | O_CREAT | O_EXCL | O_NOFOLLOW, (int)(mode & 0777), 0, &file, context);
	int residual = 0, closed;

	if (error) {
		return error;
	}
	if (vnode_mount(file) != expected || vnode_vtype(file) != VREG) {
		error = EINVAL;
	}
	if (!error && size != 0) {
		error = vn_rdwr(UIO_WRITE, file, (caddr_t)(uintptr_t)data, (int)size, 0, UIO_SYSSPACE, IO_SYNC,
		    vfs_context_ucred(context), &residual, NULL);
		if (!error && residual) {
			error = EIO;
		}
	}
	if (!error) {
		VATTR_INIT(&attributes);
		VATTR_SET(&attributes, va_mode, mode & 07777);
		VATTR_SET(&attributes, va_uid, 0);
		VATTR_SET(&attributes, va_gid, 0);
		error = vnode_setattr(file, &attributes, context);
	}
	if (!error) {
		error = VNOP_FSYNC(file, MNT_WAIT, context);
	}
	closed = vnode_close(file, FWRITE, context);
	return error ? error : closed;
}

static bool
app_path_ok(const char *path, size_t length)
{
	if (length == 0 || path[0] == '/' || path[length - 1] == '/') {
		return false;
	}
	for (size_t i = 0; i < length; i++) {
		if (path[i] == 0 || (path[i] == '/' && path[i + 1] == '/')) {
			return false;
		}
		if ((i == 0 || path[i - 1] == '/') && path[i] == '.' && (i + 1 == length || path[i + 1] == '/' ||
		    (path[i + 1] == '.' && (i + 2 == length || path[i + 2] == '/')))) {
			return false;
		}
	}
	return true;
}

/*
 * zlib's allocators. This kernel's zlib is built with NO_ZCFUNCS: a stream without them calls address 0
 * (run 22a: uncompress() -> inflateInit_ -> ZALLOC, "instruction fetch abort at pc 0"). The size is kept
 * in front of each block for kfree_data().
 */
static voidpf
app_zalloc(__unused voidpf opaque, uInt items, uInt size)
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
app_zfree(__unused voidpf opaque, voidpf address)
{
	uint8_t *block = (uint8_t *)address - 16;
	size_t bytes;

	memcpy(&bytes, block, sizeof(bytes));
	kfree_data(block, bytes);
}

/* The whole stream into `out` (exactly `length` bytes): 0, or EINVAL. */
static int
app_inflate(const uint8_t *in, uint32_t in_length, uint8_t *out, uint32_t length)
{
	z_stream stream;
	int result;

	bzero(&stream, sizeof(stream));
	stream.next_in = (Bytef *)(uintptr_t)in;
	stream.avail_in = in_length;
	stream.next_out = out;
	stream.avail_out = length;
	stream.zalloc = app_zalloc;
	stream.zfree = app_zfree;
	if (inflateInit(&stream) != Z_OK) {
		return EINVAL;
	}
	result = inflate(&stream, Z_FINISH);
	inflateEnd(&stream);
	return result == Z_STREAM_END && stream.total_out == length && stream.avail_in == 0 ? 0 : EINVAL;
}

#define IMAGE_PATH      "/private/preboot/.hios-appos-v1.apfs"
#define IMAGE_BYTES     10485760u

/* kebab 0020: the App cryptex's disk image, if the ADT carries it. 0 also when it is not there. */
static int
app_image_stage(mount_t preboot, bool *staged)
{
	DTEntry entry;
	const uint8_t *property = NULL;
	unsigned int property_size = 0;
	uint32_t compressed, length;
	uint8_t digest[SHA256_DIGEST_LENGTH], *image = NULL;
	SHA256_CTX sha;
	vfs_context_t context = vfs_context_current();
	int error;

	*staged = false;
	if (SecureDTLookupEntry(NULL, "/chosen", &entry) != kSuccess ||
	    SecureDTGetProperty(entry, "hios-app-cryptex-image", (const void **)&property, &property_size) != kSuccess ||
	    property == NULL) {
		return 0;
	}
	if (property_size < 48 || memcmp(property, "KAPPI001", 8) != 0) {
		return EINVAL;
	}
	memcpy(&compressed, property + 8, 4);
	memcpy(&length, property + 12, 4);
	if (compressed != property_size - 48 || length != IMAGE_BYTES || (vfs_flags(preboot) & MNT_RDONLY)) {
		return EINVAL;
	}
	if ((image = kalloc_data(length, Z_WAITOK)) == NULL) {
		return ENOMEM;
	}
	error = app_inflate(property + 48, compressed, image, length);
	if (!error) {
		SHA256_Init(&sha);
		SHA256_Update(&sha, image, length);
		SHA256_Final(digest, &sha);
		if (memcmp(digest, property + 16, sizeof(digest)) != 0 || memcmp(image + 32, "NXSB", 4) != 0) {
			error = EINVAL;
		}
	}
	if (!error) {
		error = app_file_same(IMAGE_PATH, image, length, preboot, context);
		if (error == ENOENT) {
			error = app_write(IMAGE_PATH, 0600, image, length, preboot, context);
			*staged = !error;
		}
	}
	printf("KEBAB APP CRYPTEX: the disk image (%u bytes, SHA-256 %02x%02x%02x%02x...) at %s: %s (%d)\n", length,
	    property[16], property[17], property[18], property[19], IMAGE_PATH,
	    error ? "FAILED" : *staged ? "written" : "there already", error);
	kebab_app_cryptex_staged |= !error;
	kfree_data(image, length);
	return error;
}

int kebab_app_cryptex_stage(mount_t preboot);
int
kebab_app_cryptex_stage(mount_t preboot)
{
	DTEntry entry;
	const uint8_t *property = NULL;
	unsigned int property_size = 0;
	uint32_t compressed, length, count, dirs_made = 0, dirs_there = 0, files_made = 0, files_there = 0;
	uint64_t bytes_made = 0;
	uint8_t digest[SHA256_DIGEST_LENGTH], *archive = NULL;
	SHA256_CTX sha;
	vfs_context_t context = vfs_context_current();
	char *path = NULL;
	bool made, image_staged;
	int error = app_image_stage(preboot, &image_staged);

	if (error) {
		return error;
	}
	if (SecureDTLookupEntry(NULL, "/chosen", &entry) != kSuccess ||
	    SecureDTGetProperty(entry, "hios-app-cryptex", (const void **)&property, &property_size) != kSuccess ||
	    property == NULL) {
		return 0;
	}
	if (property_size < 48 || memcmp(property, "KAPPZ001", 8) != 0) {
		printf("KEBAB APP CRYPTEX: the ADT's archive has no valid header (%u bytes)\n", property_size);
		return EINVAL;
	}
	memcpy(&compressed, property + 8, 4);
	memcpy(&length, property + 12, 4);
	if (compressed != property_size - 48 || length < 16 || length > ARCHIVE_MOST || (vfs_flags(preboot) & MNT_RDONLY)) {
		printf("KEBAB APP CRYPTEX: sizes %u/%u of %u, or Preboot is read-only: refused\n", compressed, length, property_size);
		return EINVAL;
	}
	archive = kalloc_data(length, Z_WAITOK);
	path = kalloc_data(PATH_MOST, Z_WAITOK | Z_ZERO);
	if (archive == NULL || path == NULL) {
		error = ENOMEM;
		goto out;
	}
	if (app_inflate(property + 48, compressed, archive, length) != 0) {
		printf("KEBAB APP CRYPTEX: the archive does not decompress to %u bytes\n", length);
		error = EINVAL;
		goto out;
	}
	SHA256_Init(&sha);
	SHA256_Update(&sha, archive, length);
	SHA256_Final(digest, &sha);
	if (memcmp(digest, property + 16, sizeof(digest)) != 0 || memcmp(archive, "KAPPCX01", 8) != 0) {
		printf("KEBAB APP CRYPTEX: the archive's SHA-256 or magic differs: refused\n");
		error = EINVAL;
		goto out;
	}
	memcpy(&count, archive + 8, 4);
	printf("KEBAB APP CRYPTEX: %u entries, %u bytes (%u compressed), SHA-256 %02x%02x%02x%02x...: writing under %s\n",
	    count, length, compressed, digest[0], digest[1], digest[2], digest[3], APP_ROOT);
	error = app_mkdir(APP_ROOT, 0755, preboot, context, &made);
	dirs_made += made;
	dirs_there += !made;
	for (uint32_t i = 0, at = 16; !error && i < count; i++) {
		uint8_t kind;
		uint16_t name_length;
		uint32_t mode, size;

		if (at + 12 > length) {
			error = EINVAL;
			break;
		}
		kind = archive[at];
		memcpy(&name_length, archive + at + 2, 2);
		memcpy(&mode, archive + at + 4, 4);
		memcpy(&size, archive + at + 8, 4);
		at += 12;
		if (at + name_length > length || (kind == 2 && size > length - at - name_length) || (kind != 1 && kind != 2) ||
		    (kind == 1 && size != 0) ||
		    !app_path_ok((const char *)archive + at, name_length) || name_length + sizeof(APP_ROOT) + 1 > PATH_MOST) {
			printf("KEBAB APP CRYPTEX: entry %u is malformed: refused\n", i);
			error = EINVAL;
			break;
		}
		snprintf(path, PATH_MOST, "%s/%.*s", APP_ROOT, (int)name_length, (const char *)archive + at);
		at += name_length;
		if (kind == 1) {
			error = app_mkdir(path, mode, preboot, context, &made);
			dirs_made += made && !error;
			dirs_there += !made && !error;
		} else {
			error = app_file_same(path, archive + at, size, preboot, context);
			if (error == 0) {
				files_there++;
			} else if (error == ENOENT) {
				error = app_write(path, mode, archive + at, size, preboot, context);
				files_made += !error;
				bytes_made += error ? 0 : size;
			}
			at += size;
		}
		if (error) {
			/* (the path is Apple's, from the cryptex: not private) */
			printf("KEBAB APP CRYPTEX: %s: error %d\n", path, error);
		}
	}
	printf("KEBAB APP CRYPTEX: %s (%d): directories %u made, %u there; files %u made (%llu bytes), %u there already\n",
	    error ? "STOPPED" : "STAGED", error, dirs_made, dirs_there, files_made, bytes_made, files_there);
	kebab_app_cryptex_staged |= !error;
out:
	if (archive != NULL) {
		kfree_data(archive, length);
	}
	if (path != NULL) {
		kfree_data(path, PATH_MOST);
	}
	return error;
}
#endif /* KEBAB */
