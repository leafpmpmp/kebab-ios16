/* kebab 0103 to 0105 host test: kshim.h's calls over the host folder tree SNAP_TREE (see kshim.h). */
#define _GNU_SOURCE
#include <dirent.h>
#include <fcntl.h>
#include <stdlib.h>
#include <sys/stat.h>
#include "kshim.h"

struct shim_vnode {
	char host[8192];
	struct stat st;
};

struct shim_uio {
	off_t offset;
	char *base;
	size_t length, resid;
};

static int vnodes, opens;
static long allocs;

static const char *
tree(void)
{
	const char *t = getenv("SNAP_TREE");

	return t != NULL ? t : "/nonexistent-snap-tree";
}

int
vnode_lookup(const char *path, int flags, vnode_t *vpp, vfs_context_t context)
{
	struct shim_vnode *v;

	(void)context;
	if (path[0] != '/') {
		return EINVAL;
	}
	if (strlen(path) >= MAXPATHLEN) {
		return ENAMETOOLONG;
	}
	if ((v = calloc(1, sizeof(*v))) == NULL) {
		return ENOMEM;
	}
	snprintf(v->host, sizeof(v->host), "%s%s", tree(), path);
	if (((flags & VNODE_LOOKUP_NOFOLLOW) ? lstat(v->host, &v->st) : stat(v->host, &v->st)) != 0) {
		int error = errno;

		free(v);
		return error;
	}
	vnodes++;
	*vpp = v;
	return 0;
}

int vnode_put(vnode_t vp) { vnodes--; free(vp); return 0; }
int vnode_isdir(vnode_t vp) { return S_ISDIR(vp->st.st_mode); }
int vnode_isreg(vnode_t vp) { return S_ISREG(vp->st.st_mode); }

int
vnode_getattr(vnode_t vp, struct vnode_attr *va, vfs_context_t context)
{
	(void)context;
	va->va_data_size = (uint64_t)vp->st.st_size;
	va->va_create_time = vp->st.st_atim;
	va->va_modify_time = vp->st.st_mtim;
	va->va_supported = va->va_active;
	/* kebab 0105: SNAP_NO_SIZE=NAME: a file whose name ends so has no size given */
	if (getenv("SNAP_NO_SIZE") != NULL && strlen(vp->host) >= strlen(getenv("SNAP_NO_SIZE")) &&
	    strcmp(vp->host + strlen(vp->host) - strlen(getenv("SNAP_NO_SIZE")), getenv("SNAP_NO_SIZE")) == 0) {
		va->va_supported &= ~(uint64_t)VNODE_ATTR_va_data_size;
	}
	return 0;
}

int
VNOP_OPEN(vnode_t vp, int mode, vfs_context_t context)
{
	(void)mode;
	(void)context;
	if (!S_ISDIR(vp->st.st_mode)) {
		return EISDIR;
	}
	opens++;
	return 0;
}

int VNOP_CLOSE(vnode_t vp, int fflag, vfs_context_t context) { (void)vp; (void)fflag; (void)context; opens--; return 0; }

static int
by_name(const void *a, const void *b)
{
	return strcmp(*(char *const *)a, *(char *const *)b);
}

/* the folder's names, "." and ".." among them, in name order; the offset is an index into them */
int
VNOP_READDIR(vnode_t vp, uio_t uio, int flags, int *eofflag, int *numdirent, vfs_context_t context)
{
	DIR *d;
	struct dirent *e;
	char **names = NULL;
	size_t n = 0, i;
	int count = 0;

	(void)flags;
	(void)context;
	if ((d = opendir(vp->host)) == NULL) {
		return errno;
	}
	while ((e = readdir(d)) != NULL) {
		names = realloc(names, (n + 1) * sizeof(*names));
		names[n++] = strdup(e->d_name);
	}
	closedir(d);
	qsort(names, n, sizeof(*names), by_name);
	for (i = (size_t)uio->offset; i < n; i++) {
		size_t namlen = strlen(names[i]);
		uint16_t reclen = (uint16_t)((offsetof(struct kebab_dirent, d_name) + namlen + 1 + 3) & ~(size_t)3);
		struct kebab_dirent *k;

		if (reclen > uio->resid) {
			break;
		}
		k = (struct kebab_dirent *)(void *)(uio->base + (uio->length - uio->resid));
		memset(k, 0, reclen);
		k->d_ino = (uint32_t)(i + 1);
		k->d_reclen = reclen;
		k->d_namlen = (uint8_t)namlen;
		memcpy(k->d_name, names[i], namlen);
		uio->resid -= reclen;
		count++;
	}
	uio->offset = (off_t)i;
	*eofflag = i >= n;
	*numdirent = count;
	for (size_t j = 0; j < n; j++) {
		free(names[j]);
	}
	free(names);
	return 0;
}

uio_t
uio_create(int iovcount, off_t offset, int spacetype, int iodirection)
{
	uio_t u = calloc(1, sizeof(*u));

	(void)iovcount;
	(void)spacetype;
	(void)iodirection;
	if (u != NULL) {
		u->offset = offset;
		allocs++;
	}
	return u;
}

void
uio_reset(uio_t uio, off_t offset, int spacetype, int iodirection)
{
	(void)spacetype;
	(void)iodirection;
	uio->offset = offset;
	uio->base = NULL;
	uio->length = uio->resid = 0;
}

int
uio_addiov(uio_t uio, uint64_t baseaddr, uint64_t length)
{
	if (uio->base != NULL) {
		return EINVAL;
	}
	uio->base = (char *)(uintptr_t)baseaddr;
	uio->length = uio->resid = (size_t)length;
	return 0;
}

user_ssize_t uio_resid(uio_t uio) { return (user_ssize_t)uio->resid; }
off_t uio_offset(uio_t uio) { return uio->offset; }
void uio_free(uio_t uio) { allocs--; free(uio); }
vfs_context_t vfs_context_current(void) { return (vfs_context_t)0x1; }
void microtime(struct timeval *tv) { tv->tv_sec = 1765800000; tv->tv_usec = 0; }
void kebab_usb_log_flush(void) { fflush(stdout); }

void *
shim_alloc(size_t size, int flags)
{
	void *p = malloc(size);

	if (p != NULL) {
		memset(p, (flags & Z_ZERO) ? 0 : 0xa5, size);   /* what was not asked to be zeroed is not */
		allocs++;
	}
	return p;
}

void shim_free(void *p, size_t size) { (void)size; if (p != NULL) { allocs--; } free(p); }
int shim_vnodes(void) { return vnodes; }
int shim_opens(void) { return opens; }
long shim_allocs(void) { return allocs; }

/* a link at a step of path before its last, looked at without following: ELOOP */
static int
links_before_last(const char *path)
{
	char host[8192];
	size_t base = (size_t)snprintf(host, sizeof(host), "%s", tree()), length = strlen(path);
	struct stat st;

	for (size_t i = 1; i < length; i++) {
		if (path[i] == '/') {
			snprintf(host + base, sizeof(host) - base, "%.*s", (int)i, path);
			if (lstat(host, &st) == 0 && S_ISLNK(st.st_mode)) {
				return ELOOP;
			}
		}
	}
	return 0;
}

int
kebab_snap_rename(vfs_context_t context, const char *from, const char *to)
{
	char hf[8192], ht[8192];
	int error;

	(void)context;
	if (from[0] != '/' || to[0] != '/' || strlen(from) >= MAXPATHLEN || strlen(to) >= MAXPATHLEN) {
		error = EINVAL;
	} else if ((error = links_before_last(from)) == 0 && (error = links_before_last(to)) == 0) {
		snprintf(hf, sizeof(hf), "%s%s", tree(), from);
		snprintf(ht, sizeof(ht), "%s%s", tree(), to);
		error = renameat2(AT_FDCWD, hf, AT_FDCWD, ht, RENAME_NOREPLACE) == 0 ? 0 : errno;
	}
	fprintf(stderr, "rename %s -> %s: %d\n", from, to, error);
	return error;
}

kauth_cred_t vfs_context_ucred(vfs_context_t context) { (void)context; return (kauth_cred_t)0x2; }

int
vn_rdwr(int rw, vnode_t vp, caddr_t base, int len, off_t offset, int segflg, int ioflg, kauth_cred_t cred,
    int *aresid, void *p)
{
	FILE *f;
	size_t got = 0;

	(void)segflg;
	(void)ioflg;
	(void)cred;
	(void)p;
	if (rw != UIO_READ || len < 0 || !S_ISREG(vp->st.st_mode)) {
		return EINVAL;
	}
	fprintf(stderr, "read %s %d\n", vp->host + strlen(tree()), len);
	if ((f = fopen(vp->host, "rb")) == NULL) {
		return errno;
	}
	if (fseeko(f, offset, SEEK_SET) == 0) {
		got = fread(base, 1, (size_t)len, f);
	}
	fclose(f);
	*aresid = len - (int)got;
	return 0;
}

void *
kebab_wifi_known_forms_make(unsigned *count)
{
	if (getenv("SNAP_NO_WIFI") != NULL) {
		return NULL;
	}
	*count = 2;
	return shim_alloc(16, Z_ZERO);
}

static unsigned
blank_word(uint8_t *data, uint32_t length, const char *word)
{
	size_t n = strlen(word);
	unsigned found = 0;

	for (uint32_t i = 0; i + n <= length; i++) {
		if (memcmp(data + i, word, n) == 0) {
			memset(data + i, 0, n);
			found++;
		}
	}
	return found;
}

void
kebab_wifi_known_forms_blank(const void *forms, unsigned count, uint8_t *data, uint32_t length, unsigned found[3])
{
	if (forms == NULL || count != 2) {
		abort();
	}
	found[0] = blank_word(data, length, "KEBABNET");
	found[1] = blank_word(data, length, "KEBABPASS");
	found[2] = 0;
}

void kebab_wifi_known_forms_free(void *forms) { shim_free(forms, 16); }
void kebab_usb_log_whole(const char *buf, size_t len) { fwrite(buf, 1, len, stdout); }
