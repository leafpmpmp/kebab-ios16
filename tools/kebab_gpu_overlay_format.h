/*
 * bsd/dev/kebab_gpu_overlay_format.h -- kebab 0072 (stage 3 step 3): the formats of the GPU overlay.
 *
 * tools/kebab-gpu-overlay.py writes them; bsd/dev/kebab_gpu_overlay.c reads them. Nothing here depends on the
 * kernel (the includer supplies memcpy, memcmp and the fixed-width types), so the same code is tested on the host.
 * Every number is little endian and read with memcpy (no alignment is assumed).
 *
 * /chosen/hios-gpu-overlay, the manifest (every boot that mounts the overlay, and the staging boot):
 *   "KGPUOV01", u32 generation (1-9999), u32 entry count (1-32), u32 the property's size, u32 0
 *   then per entry: u8 kind (1 directory, 2 file), u8 0, u16 path length, u32 mode, u64 size, SHA-256 (32 bytes),
 *   the path, and zero bytes up to a multiple of 4.
 *   Paths are relative to the overlay's root (/private/preboot/.hios-gpu-<generation>), made of components of
 *   [A-Za-z0-9._+-] that are not "." or "..", joined by single slashes. Each entry's parent is the root or an
 *   earlier directory entry; no path twice. Directories: mode 0755, size 0, hash all zero. Files: mode 0644 or
 *   0755, at most 64 MiB each and 128 MiB together. Everything is root:wheel.
 *
 * /chosen/hios-gpu-overlay-stage, where the staging boot finds the files (the staging boot only):
 *   "KGPUST01", u64 offset in boot_b, u64 boot_b's size, u32 compressed length, u32 archive length,
 *   SHA-256 of the compressed bytes (64 bytes in all). The offset is a multiple of 4096.
 *
 * The archive, a zlib stream of that many bytes at that offset in boot_b (after our own boot image), inflated:
 *   "KGPUAR01", u32 entry count, u32 0, then per entry, in the manifest's order: u8 kind, u8 0, u16 path length,
 *   u32 mode, u32 size, the path, the file's bytes. Each entry must equal the manifest's (its file's SHA-256 is
 *   checked by the caller) and nothing may follow the last.
 */
#ifndef KEBAB_GPU_OVERLAY_FORMAT_H
#define KEBAB_GPU_OVERLAY_FORMAT_H

#define KGO_ENTRIES_MOST        32u
#define KGO_PATH_MOST           200u
#define KGO_FILE_MOST           (64u << 20)
#define KGO_FILES_MOST          (128u << 20)
#define KGO_GENERATION_MOST     9999u
#define KGO_MANIFEST_HEADER     24u
#define KGO_ENTRY_FIXED         48u
#define KGO_STAGE_BYTES         64u
#define KGO_ARCHIVE_HEADER      16u
#define KGO_ARCHIVE_FIXED       12u
#define KGO_BLOCK               4096u
#define KGO_KIND_DIRECTORY      1u
#define KGO_KIND_FILE           2u

enum kgo_reason {
	KGO_OK = 0,
	KGO_R_HEADER,           /* magic, the size field or the reserved word */
	KGO_R_GENERATION,
	KGO_R_ENTRIES,          /* the entry count */
	KGO_R_TRUNCATED,        /* an entry runs past the end */
	KGO_R_KIND,
	KGO_R_PATH,
	KGO_R_DUPLICATE,
	KGO_R_PARENT,           /* the parent is not an earlier directory entry */
	KGO_R_MODE,
	KGO_R_SIZE,             /* a directory with a size or a hash; a file or all files too large */
	KGO_R_PADDING,
	KGO_R_TRAILING,         /* bytes after the last entry */
	KGO_R_STAGE,            /* the stage record */
	KGO_R_ARCHIVE,          /* the archive's header, or an entry that differs from the manifest's */
	KGO_REASONS
};

static const char *const kgo_reason_names[KGO_REASONS] = {
	"ok", "header", "generation", "entry count", "truncated", "kind", "path", "duplicate path", "parent",
	"mode", "size", "padding", "trailing bytes", "stage record", "archive",
};

struct kgo_entry {
	const char *path;               /* not NUL-terminated */
	const uint8_t *sha256;
	uint64_t size;
	uint32_t mode;
	uint16_t path_length;
	uint16_t name_offset;           /* where the last component starts */
	int16_t parent;                 /* the parent directory's entry, -1 for the overlay's root */
	uint8_t kind;
};

struct kgo_manifest {
	uint32_t generation;
	uint32_t count;
	uint64_t file_bytes;
	struct kgo_entry entry[KGO_ENTRIES_MOST];
};

struct kgo_stage {
	uint64_t offset;
	uint64_t partition_bytes;
	uint32_t compressed;
	uint32_t length;
	const uint8_t *sha256;
};

static inline uint16_t
kgo_u16(const uint8_t *p)
{
	uint16_t v;
	memcpy(&v, p, sizeof(v));
	return v;
}

static inline uint32_t
kgo_u32(const uint8_t *p)
{
	uint32_t v;
	memcpy(&v, p, sizeof(v));
	return v;
}

static inline uint64_t
kgo_u64(const uint8_t *p)
{
	uint64_t v;
	memcpy(&v, p, sizeof(v));
	return v;
}

static inline int
kgo_path_ok(const char *path, uint32_t length)
{
	uint32_t component = 0;

	if (length == 0 || length > KGO_PATH_MOST) {
		return 0;
	}
	for (uint32_t i = 0; i <= length; i++) {
		char c;

		if (i == length || path[i] == '/') {
			const char *start = path + i - component;

			if (component == 0 || (component == 1 && start[0] == '.') ||
			    (component == 2 && start[0] == '.' && start[1] == '.')) {
				return 0;
			}
			component = 0;
			continue;
		}
		c = path[i];
		if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') ||
		    c == '.' || c == '_' || c == '-' || c == '+')) {
			return 0;
		}
		component++;
	}
	return 1;
}

static inline int
kgo_same_path(const struct kgo_entry *e, const char *path, uint32_t length)
{
	return e->path_length == length && memcmp(e->path, path, length) == 0;
}

/* The manifest property: KGO_OK, or why it is refused. On success *failed is -1; otherwise the entry it stopped at. */
static inline enum kgo_reason
kgo_manifest_parse(const uint8_t *p, uint64_t size, struct kgo_manifest *m, int *failed)
{
	static const uint8_t zero[32] = {0};
	uint64_t at = KGO_MANIFEST_HEADER;

	*failed = -1;
	memset(m, 0, sizeof(*m));
	if (size < KGO_MANIFEST_HEADER || memcmp(p, "KGPUOV01", 8) != 0 || kgo_u32(p + 16) != size || kgo_u32(p + 20) != 0) {
		return KGO_R_HEADER;
	}
	m->generation = kgo_u32(p + 8);
	m->count = kgo_u32(p + 12);
	if (m->generation == 0 || m->generation > KGO_GENERATION_MOST) {
		return KGO_R_GENERATION;
	}
	if (m->count == 0 || m->count > KGO_ENTRIES_MOST) {
		return KGO_R_ENTRIES;
	}
	for (uint32_t i = 0; i < m->count; i++) {
		struct kgo_entry *e = &m->entry[i];
		uint64_t padded;

		*failed = (int)i;
		if (size - at < KGO_ENTRY_FIXED) {
			return KGO_R_TRUNCATED;
		}
		e->kind = p[at];
		e->path_length = kgo_u16(p + at + 2);
		e->mode = kgo_u32(p + at + 4);
		e->size = kgo_u64(p + at + 8);
		e->sha256 = p + at + 16;
		e->path = (const char *)p + at + KGO_ENTRY_FIXED;
		padded = ((uint64_t)e->path_length + 3) & ~(uint64_t)3;
		if (size - at - KGO_ENTRY_FIXED < padded) {
			return KGO_R_TRUNCATED;
		}
		if ((e->kind != KGO_KIND_DIRECTORY && e->kind != KGO_KIND_FILE) || p[at + 1] != 0) {
			return KGO_R_KIND;
		}
		if (!kgo_path_ok(e->path, e->path_length)) {
			return KGO_R_PATH;
		}
		for (uint64_t j = e->path_length; j < padded; j++) {
			if (p[at + KGO_ENTRY_FIXED + j] != 0) {
				return KGO_R_PADDING;
			}
		}
		e->parent = -1;
		e->name_offset = 0;
		for (uint16_t j = e->path_length; j > 0; j--) {
			if (e->path[j - 1] == '/') {
				e->name_offset = j;
				break;
			}
		}
		if (e->name_offset != 0) {
			for (uint32_t j = 0; j < i; j++) {
				if (m->entry[j].kind == KGO_KIND_DIRECTORY &&
				    kgo_same_path(&m->entry[j], e->path, (uint32_t)e->name_offset - 1)) {
					e->parent = (int16_t)j;
					break;
				}
			}
			if (e->parent < 0) {
				return KGO_R_PARENT;
			}
		}
		for (uint32_t j = 0; j < i; j++) {
			if (kgo_same_path(&m->entry[j], e->path, e->path_length)) {
				return KGO_R_DUPLICATE;
			}
		}
		if (e->kind == KGO_KIND_DIRECTORY) {
			if (e->mode != 0755) {
				return KGO_R_MODE;
			}
			if (e->size != 0 || memcmp(e->sha256, zero, sizeof(zero)) != 0) {
				return KGO_R_SIZE;
			}
		} else {
			if (e->mode != 0644 && e->mode != 0755) {
				return KGO_R_MODE;
			}
			if (e->size > KGO_FILE_MOST || m->file_bytes + e->size > KGO_FILES_MOST) {
				return KGO_R_SIZE;
			}
			m->file_bytes += e->size;
		}
		at += KGO_ENTRY_FIXED + padded;
	}
	*failed = -1;
	return at == size ? KGO_OK : KGO_R_TRAILING;
}

/* The archive's exact size for this manifest. */
static inline uint64_t
kgo_archive_bytes(const struct kgo_manifest *m)
{
	uint64_t bytes = KGO_ARCHIVE_HEADER;

	for (uint32_t i = 0; i < m->count; i++) {
		bytes += KGO_ARCHIVE_FIXED + m->entry[i].path_length + m->entry[i].size;
	}
	return bytes;
}

/* The stage property, against the manifest it stages. */
static inline enum kgo_reason
kgo_stage_parse(const uint8_t *p, uint64_t size, const struct kgo_manifest *m, struct kgo_stage *s)
{
	uint64_t span;

	memset(s, 0, sizeof(*s));
	if (size != KGO_STAGE_BYTES || memcmp(p, "KGPUST01", 8) != 0) {
		return KGO_R_STAGE;
	}
	s->offset = kgo_u64(p + 8);
	s->partition_bytes = kgo_u64(p + 16);
	s->compressed = kgo_u32(p + 24);
	s->length = kgo_u32(p + 28);
	s->sha256 = p + 32;
	span = ((uint64_t)s->compressed + KGO_BLOCK - 1) & ~(uint64_t)(KGO_BLOCK - 1);
	if (s->offset == 0 || s->offset % KGO_BLOCK || s->partition_bytes % KGO_BLOCK || s->compressed == 0 ||
	    s->compressed > KGO_FILES_MOST || s->offset > s->partition_bytes || span > s->partition_bytes - s->offset ||
	    s->length != kgo_archive_bytes(m)) {
		return KGO_R_STAGE;
	}
	return KGO_OK;
}

/* The inflated archive against the manifest: data[i] is entry i's bytes (NULL for a directory). */
static inline enum kgo_reason
kgo_archive_check(const uint8_t *a, uint64_t length, const struct kgo_manifest *m, const uint8_t **data, int *failed)
{
	uint64_t at = KGO_ARCHIVE_HEADER;

	*failed = -1;
	if (length < KGO_ARCHIVE_HEADER || memcmp(a, "KGPUAR01", 8) != 0 || kgo_u32(a + 8) != m->count ||
	    kgo_u32(a + 12) != 0) {
		return KGO_R_ARCHIVE;
	}
	for (uint32_t i = 0; i < m->count; i++) {
		const struct kgo_entry *e = &m->entry[i];

		*failed = (int)i;
		if (length - at < KGO_ARCHIVE_FIXED || a[at] != e->kind || a[at + 1] != 0 ||
		    kgo_u16(a + at + 2) != e->path_length || kgo_u32(a + at + 4) != e->mode ||
		    kgo_u32(a + at + 8) != e->size) {
			return KGO_R_ARCHIVE;
		}
		at += KGO_ARCHIVE_FIXED;
		if (length - at < e->path_length || memcmp(a + at, e->path, e->path_length) != 0) {
			return KGO_R_ARCHIVE;
		}
		at += e->path_length;
		if (length - at < e->size) {
			return KGO_R_ARCHIVE;
		}
		data[i] = e->kind == KGO_KIND_FILE ? a + at : NULL;
		at += e->size;
	}
	*failed = -1;
	return at == length ? KGO_OK : KGO_R_TRAILING;
}

/* The entry named name directly under parent (-1: the root), or -1. */
static inline int
kgo_child(const struct kgo_manifest *m, int parent, const char *name, uint32_t length)
{
	for (uint32_t i = 0; i < m->count; i++) {
		const struct kgo_entry *e = &m->entry[i];

		if (e->parent == parent && (uint32_t)(e->path_length - e->name_offset) == length &&
		    memcmp(e->path + e->name_offset, name, length) == 0) {
			return (int)i;
		}
	}
	return -1;
}

static inline uint32_t
kgo_children(const struct kgo_manifest *m, int parent)
{
	uint32_t n = 0;

	for (uint32_t i = 0; i < m->count; i++) {
		if (m->entry[i].parent == parent) {
			n++;
		}
	}
	return n;
}

#endif /* KEBAB_GPU_OVERLAY_FORMAT_H */
