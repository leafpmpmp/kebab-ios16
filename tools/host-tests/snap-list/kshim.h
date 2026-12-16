/*
 * kebab 0103 to 0107 host test: the kernel calls kebab_snap_list(), kebab_snap_move(), kebab_snap_get(), kebab_pb_move()
 * and kebab_poster_move()
 * make, done over a host folder tree by shim.c.
 * The tree is the folder SNAP_TREE names, standing for "/". A file's access time stands for its creation time
 * (the test sets both; nothing here opens a file, so neither changes).
 */
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/time.h>
#include <sys/types.h>
#include <time.h>

#define MAXPATHLEN              1024
#define NULLVP                  ((vnode_t)0)
#define VNODE_LOOKUP_NOFOLLOW   0x1
#define FREAD                   0x1
#define Z_WAITOK                0x1
#define Z_ZERO                  0x2
#define UIO_SYSSPACE            2
#define UIO_READ                0

typedef struct shim_vnode *vnode_t;
typedef struct shim_uio *uio_t;
typedef void *vfs_context_t;
typedef long user_ssize_t;

struct vnode_attr {
	uint64_t va_supported, va_active;
	uint64_t va_data_size;
	struct timespec va_create_time, va_modify_time;
};
#define VNODE_ATTR_va_data_size         (1ull << 0)
#define VNODE_ATTR_va_create_time       (1ull << 1)
#define VNODE_ATTR_va_modify_time       (1ull << 2)
#define VATTR_INIT(v)                   do { (v)->va_supported = (v)->va_active = 0; } while (0)
#define VATTR_WANTED(v, a)              ((v)->va_active |= VNODE_ATTR_ ## a)
#define VATTR_IS_SUPPORTED(v, a)        (((v)->va_supported & VNODE_ATTR_ ## a) != 0)

/* the kernel's struct dirent (32-bit inode), as VNOP_READDIR without flags writes it */
struct kebab_dirent {
	uint32_t d_ino;
	uint16_t d_reclen;
	uint8_t d_type;
	uint8_t d_namlen;
	char d_name[256];
};

int vnode_lookup(const char *path, int flags, vnode_t *vpp, vfs_context_t context);
int vnode_put(vnode_t vp);
int vnode_isdir(vnode_t vp);
int vnode_isreg(vnode_t vp);
int vnode_getattr(vnode_t vp, struct vnode_attr *va, vfs_context_t context);
int VNOP_OPEN(vnode_t vp, int mode, vfs_context_t context);
int VNOP_CLOSE(vnode_t vp, int fflag, vfs_context_t context);
int VNOP_READDIR(vnode_t vp, uio_t uio, int flags, int *eofflag, int *numdirent, vfs_context_t context);
uio_t uio_create(int iovcount, off_t offset, int spacetype, int iodirection);
void uio_reset(uio_t uio, off_t offset, int spacetype, int iodirection);
int uio_addiov(uio_t uio, uint64_t baseaddr, uint64_t length);
user_ssize_t uio_resid(uio_t uio);
off_t uio_offset(uio_t uio);
void uio_free(uio_t uio);
vfs_context_t vfs_context_current(void);
void microtime(struct timeval *tv);
void kebab_usb_log_flush(void);
void *shim_alloc(size_t size, int flags);
void shim_free(void *p, size_t size);
int shim_vnodes(void);          /* looked up and not put back */
int shim_opens(void);           /* opened and not closed */
long shim_allocs(void);         /* allocated and not freed */
/* kebab 0104: vfs_syscalls.c's renameat_internal(RENAME_EXCL | RENAME_NOFOLLOW_ANY) over SNAP_TREE: a link at
 * any step but the last refuses (ELOOP), a target that is there refuses (EEXIST); each call is told on stderr */
int kebab_snap_rename(vfs_context_t context, const char *from, const char *to);
/* kebab 0105: the file read LOGGET uses (each read told on stderr), the Wi-Fi blanking (the network's name stands as
 * KEBABNET, its passphrase as KEBABPASS; SNAP_NO_WIFI set: no network joined) and the console's whole-line write */
typedef char *caddr_t;
typedef void *kauth_cred_t;
kauth_cred_t vfs_context_ucred(vfs_context_t context);
int vn_rdwr(int rw, vnode_t vp, caddr_t base, int len, off_t offset, int segflg, int ioflg, kauth_cred_t cred,
    int *aresid, void *p);
void *kebab_wifi_known_forms_make(unsigned *count);
void kebab_wifi_known_forms_blank(const void *forms, unsigned count, uint8_t *data, uint32_t length, unsigned found[3]);
void kebab_wifi_known_forms_free(void *forms);
void kebab_usb_log_whole(const char *buf, size_t len);

#define kalloc_data(size, flags)        shim_alloc((size), (flags))
#define kfree_data(p, size)             shim_free((p), (size))
#define kalloc_type(type, flags)        ((type *)shim_alloc(sizeof(type), (flags)))
#define kfree_type(type, p)             shim_free((p), sizeof(type))
