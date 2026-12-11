/* Layouts shared by the kernel file under test and the host stand-in (kshim.c). */
#ifndef KSHIM_IFACE_H
#define KSHIM_IFACE_H
#include <stdint.h>

struct kshim_dirent {
	uint64_t d_ino;
	uint16_t d_reclen;
	uint8_t d_type;
	uint8_t d_namlen;
	char d_name[256];
};

enum {
	KSHIM_BIT_va_uid = 1, KSHIM_BIT_va_gid = 2, KSHIM_BIT_va_mode = 4, KSHIM_BIT_va_nlink = 8,
	KSHIM_BIT_va_data_size = 16, KSHIM_BIT_va_fileid = 32, KSHIM_BIT_va_type = 64,
};

struct kshim_vattr {
	uint64_t va_active, va_supported;
	uint32_t va_uid, va_gid;
	uint16_t va_mode;
	uint64_t va_nlink, va_data_size, va_fileid;
	int va_type;
};

struct kshim_componentname {
	uint32_t cn_flags;
};

struct kshim_nameidata {
	struct kvnode *ni_dvp, *ni_vp;
	struct kshim_componentname ni_cnd;
	char path[1024];
};
#endif
