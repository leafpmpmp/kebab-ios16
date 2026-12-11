/* Host stand-in for the kernel interfaces bsd/dev/kebab_gpu_overlay.c uses (kebab 0072 host test). */
#ifndef KSHIM_H
#define KSHIM_H
#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>
#include <string.h>
#include <strings.h>
#include <stdio.h>
#include <stdlib.h>
#include <errno.h>
#include <zlib.h>
#include <openssl/sha.h>

#define __unused __attribute__((unused))

typedef struct kvnode *vnode_t;
typedef struct kmount *mount_t;
typedef void *vfs_context_t;
typedef void *kauth_cred_t;
typedef char *caddr_t;
typedef uint64_t user_addr_t;
typedef uint64_t user_size_t;
typedef int64_t user_ssize_t;
typedef struct kuio *uio_t;
#define fsid_t kshim_fsid_t
typedef struct { int32_t val[2]; } fsid_t;
typedef int errno_t;
#define NULLVP ((vnode_t)0)
extern vnode_t rootvnode;

struct vfsstatfs {
	char f_fstypename[16];
	fsid_t f_fsid;
};

#define MNT_RDONLY      0x00000001
#define MNT_NOSUID      0x00000008
#define MNT_NODEV       0x00000010
#define MNT_UNION       0x00000020
#define MNT_WAIT        1
#define FREAD           0x0001
#define FWRITE          0x0002
#undef O_CREAT
#undef O_EXCL
#undef O_NOFOLLOW
#define O_CREAT         0x0200
#define O_EXCL          0x0800
#define O_NOFOLLOW      0x0100
#define IO_SYNC         0x0004
#define IO_NOCACHE      0x40000
enum uio_rw { UIO_READ = 0, UIO_WRITE = 1 };
#define UIO_SYSSPACE    2
#define CAST_USER_ADDR_T(x) ((user_addr_t)(uintptr_t)(x))
#define VNODE_LOOKUP_NOFOLLOW 0x1

#include "kshim_iface.h"
#define dirent kshim_dirent
#define vnode_attr kshim_vattr

#define VATTR_INIT(v)           memset((v), 0, sizeof(*(v)))
#define VATTR_WANTED(v, f)      ((v)->va_active |= KSHIM_BIT_##f)
#define VATTR_SET(v, f, x)      do { (v)->f = (x); (v)->va_active |= KSHIM_BIT_##f; } while (0)
#define VATTR_IS_SUPPORTED(v, f) (((v)->va_supported & KSHIM_BIT_##f) != 0)
#define VDIR 2

#define CREATE          1
#define OP_MKDIR        1
#define LOCKPARENT      0x8
#define WILLBEDIR       0x80000
#define NDINIT(nd, op, pop, flags, seg, path, ctx) kshim_ndinit((nd), (path))

typedef const void *DTEntry;
#define kSuccess 0
int SecureDTLookupEntry(const void *parent, const char *path, DTEntry *entry);
int SecureDTGetProperty(DTEntry entry, const char *name, const void **value, unsigned int *size);

void *kalloc_data(size_t size, int flags);
void kfree_data(void *p, size_t size);
#define Z_WAITOK 0
#define Z_ZERO   1
#define kalloc_type(T, f) ((T *)kalloc_data(sizeof(T), Z_ZERO))
#define kfree_type(T, p) kfree_data((p), sizeof(T))

uint64_t mach_absolute_time(void);
void absolutetime_to_nanoseconds(uint64_t abstime, uint64_t *result);
void panic(const char *format, ...) __attribute__((noreturn, format(printf, 1, 2)));

int vnode_lookup(const char *path, int flags, vnode_t *vpp, vfs_context_t ctx);
int vnode_open(const char *path, int fmode, int cmode, int flags, vnode_t *vpp, vfs_context_t ctx);
int vnode_close(vnode_t vp, int flags, vfs_context_t ctx);
int vnode_put(vnode_t vp);
mount_t vnode_mount(vnode_t vp);
int vnode_isdir(vnode_t vp);
int vnode_isreg(vnode_t vp);
int vnode_isvroot(vnode_t vp);
mount_t vnode_mountedhere(vnode_t vp);
int vnode_getattr(vnode_t vp, struct kshim_vattr *va, vfs_context_t ctx);
int vnode_setattr(vnode_t vp, struct kshim_vattr *va, vfs_context_t ctx);
int vn_rdwr(enum uio_rw rw, vnode_t vp, caddr_t base, int len, int64_t offset, int segflg, int ioflg,
    kauth_cred_t cred, int *aresid, void *p);
int VNOP_FSYNC(vnode_t vp, int waitfor, vfs_context_t ctx);
int VNOP_OPEN(vnode_t vp, int mode, vfs_context_t ctx);
int VNOP_CLOSE(vnode_t vp, int mode, vfs_context_t ctx);
int VNOP_READDIR(vnode_t vp, uio_t uio, int flags, int *eofflag, int *numdirent, vfs_context_t ctx);
uio_t uio_create(int iovcount, int64_t offset, int spacetype, int iodirection);
void uio_free(uio_t uio);
void uio_reset(uio_t uio, int64_t offset, int spacetype, int iodirection);
int uio_addiov(uio_t uio, user_addr_t base, user_size_t length);
int64_t uio_offset(uio_t uio);
user_ssize_t uio_resid(uio_t uio);
struct vfsstatfs *vfs_statfs(mount_t mp);
uint64_t vfs_flags(mount_t mp);
int vfs_unmountbyfsid(fsid_t *fsid, int flags, vfs_context_t ctx);
int kernel_mount(const char *fstype, vnode_t pvp, vnode_t vp, const char *path, void *data, size_t datalen,
    int syscall_flags, uint32_t kern_flags, vfs_context_t ctx);
vfs_context_t vfs_context_kernel(void);
vfs_context_t vfs_context_current(void);
kauth_cred_t vfs_context_ucred(vfs_context_t ctx);
void kshim_ndinit(struct kshim_nameidata *nd, user_addr_t path);
#define nameidata kshim_nameidata
int namei(struct kshim_nameidata *nd);
void nameidone(struct kshim_nameidata *nd);
int vn_create(vnode_t dvp, vnode_t *vpp, struct kshim_nameidata *nd, struct kshim_vattr *va, uint32_t flags,
    int fmode, uint32_t *statusp, vfs_context_t ctx);
#endif
