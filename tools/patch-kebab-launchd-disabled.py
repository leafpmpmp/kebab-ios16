#!/usr/bin/env python3
"""Let an owner-measured /chosen property disable launchd jobs (on top of 0009).

Phase 6, 2026-12-07: Settings -> General -> About freezes. CommCenter (no
baseband on this board) crash-looped about once a minute after boot until
launchd stopped relaunching it; its MachServices stay registered, so a
CoreTelephony request from Settings waits on a port nothing serves. A job set
true in launchd's system-domain disabled list is never loaded, so its services
are never registered and lookups fail at once, as on a device without the
daemon.

Changes:
  bsd/kern/kebab_bootdiag.c
    1. Fixed capture/snapshot index 24 = /private/var/db/com.apple.xpc.launchd/
       disabled.plist (read-only, like the other entries; source 6 argument 24).
    2. kebab_launchd_disabled_once(): before PID 1 execs launchd, if /chosen has
       "hios-launchd-disabled" = u32 magic 'LDD1', u32 version 1, u32 old_size
       (0 = file absent), u32 new_size, u8 old_sha256[32], u8 new_sha256[32],
       then the complete new file, it
         - does nothing if the file already has the new content;
         - creates the file if it is absent and old_size is 0;
         - if the file matches old_size/old_sha256 exactly, copies it to
           disabled.plist.hios-before-launchd-20H392 (O_EXCL) and rewrites it;
         - refuses any other state without writing;
       then reads it back and prints one KEBAB LAUNCHD DISABLED line. It never
       panics: a refusal leaves boot unchanged.
  bsd/kern/kern_exec.c
    3. Call it right before kebab_offline_setup_once().

usage: patch-kebab-launchd-disabled.py path/to/kebab_bootdiag.c path/to/kern_exec.c
"""
import sys
from pathlib import Path

TABLE_OLD = """    kebab_offline_data_ark_backup,
    kebab_offline_data_ark_stage
};
"""
TABLE_NEW = """    kebab_offline_data_ark_backup,
    kebab_offline_data_ark_stage,
    /* index24 (kebab 0010): launchd's system-domain disabled list, read-only here. */
    "/private/var/db/com.apple.xpc.launchd/disabled.plist"
};
"""

FUNC_ANCHOR = '#include "kebab_offline_setup_impl.h"\n'
FUNC = r'''
/*
 * kebab 0010: launchd's system-domain disabled list, written once before PID 1
 * execs launchd, from an owner-measured /chosen property. A label set true there
 * is never loaded, so its MachServices are never registered and clients fail at
 * lookup instead of queueing on a crash-looping daemon (CommCenter: no baseband
 * on this board). The property pins the exact current state (absent, or size and
 * SHA-256) and carries the complete new file; any other state is refused without
 * a write. Already applied is a no-op, so an image may keep the property. Nothing
 * here panics.
 *
 *   hios-launchd-disabled: u32 'LDD1', u32 1, u32 old_size (0 = absent),
 *   u32 new_size, u8 old_sha256[32], u8 new_sha256[32], new bytes
 */
#define KEBAB_LAUNCHD_DISABLED_PATH "/private/var/db/com.apple.xpc.launchd/disabled.plist"
#define KEBAB_LAUNCHD_DISABLED_BACKUP KEBAB_LAUNCHD_DISABLED_PATH ".hios-before-launchd-20H392"
#define KEBAB_LAUNCHD_DISABLED_MAX 65536u
#define KEBAB_LAUNCHD_DISABLED_MAGIC 0x3144444cu

static void
kebab_launchd_sha(const void *data, uint32_t size, uint8_t digest[32])
{
    SHA256_CTX state;
    SHA256_Init(&state);
    if (size) SHA256_Update(&state, data, size);
    SHA256_Final(digest, &state);
}

static int
kebab_launchd_read(const char *path, void **out, uint32_t *size)
{
    *out = NULL; *size = 0;
    vfs_context_t context = vfs_context_current();
    vnode_t file = NULLVP;
    int error = vnode_lookup(path, VNODE_LOOKUP_NOFOLLOW, &file, context);
    if (error) return error;
    struct vnode_attr attr;
    VATTR_INIT(&attr); VATTR_WANTED(&attr, va_data_size);
    struct vfsstatfs *stats = vfs_statfs(vnode_mount(file));
    error = vnode_isreg(file) ? vnode_getattr(file, &attr, context) : EINVAL;
    if (!error && (!VATTR_IS_SUPPORTED(&attr, va_data_size) || attr.va_data_size > KEBAB_LAUNCHD_DISABLED_MAX ||
        !stats || strcmp(stats->f_fstypename, "apfs") || strcmp(stats->f_mntonname, "/private/var"))) error = EINVAL;
    uint32_t length = error ? 0 : (uint32_t)attr.va_data_size;
    void *data = NULL;
    if (!error && length) { data = kalloc_data(length, Z_WAITOK); if (!data) error = ENOMEM; }
    if (!error && length) {
        int residual = 0;
        error = vn_rdwr(UIO_READ, file, data, length, 0, UIO_SYSSPACE, 0, vfs_context_ucred(context), &residual, NULL);
        if (!error && residual) error = EIO;
    }
    vnode_put(file);
    if (error) { if (data) kfree_data(data, length); return error; }
    *out = data; *size = length;
    return 0;
}

static int
kebab_launchd_write(const char *path, int flags, int mode, const void *data, uint32_t length)
{
    vfs_context_t context = vfs_context_current();
    vnode_t file = NULLVP;
    int error = vnode_open(path, FWRITE | O_NOFOLLOW | flags, mode, 0, &file, context);
    if (error) return error;
    if (length) {
        int residual = 0;
        error = vn_rdwr(UIO_WRITE, file, (caddr_t)(uintptr_t)data, length, 0, UIO_SYSSPACE, IO_SYNC,
            vfs_context_ucred(context), &residual, NULL);
        if (!error && residual) error = EIO;
    }
    if (!error) error = VNOP_FSYNC(file, MNT_WAIT, context);
    int closed = vnode_close(file, FWRITE, context);
    return error ? error : closed;
}

int kebab_launchd_disabled_once(void);
int
kebab_launchd_disabled_once(void)
{
    DTEntry chosen; const void *raw = NULL; unsigned bytes = 0;
    if (SecureDTLookupEntry(NULL, "/chosen", &chosen) != kSuccess ||
        SecureDTGetProperty(chosen, "hios-launchd-disabled", &raw, &bytes) != kSuccess) return 0;
    if (current_proc() != initproc || initproc->p_textvp != NULLVP || panic_active() ||
        ml_at_interrupt_context() || get_preemption_level() != 0 || !ml_get_interrupts_enabled()) return EPERM;
    uint32_t head[4] = {}; uint8_t old_hash[32], new_hash[32], digest[32];
    int error = 0; const char *action = "refused";
    if (!raw || bytes < 80) error = EINVAL;
    if (!error) {
        memcpy(head, raw, 16);
        memcpy(old_hash, (const uint8_t *)raw + 16, 32);
        memcpy(new_hash, (const uint8_t *)raw + 48, 32);
        if (head[0] != KEBAB_LAUNCHD_DISABLED_MAGIC || head[1] != 1 || !head[3] ||
            head[2] > KEBAB_LAUNCHD_DISABLED_MAX || head[3] > KEBAB_LAUNCHD_DISABLED_MAX ||
            bytes != 80 + head[3]) error = EINVAL;
    }
    const uint8_t *payload = (const uint8_t *)raw + 80;
    if (!error) {
        kebab_launchd_sha(payload, head[3], digest);
        if (memcmp(digest, new_hash, 32)) error = EAUTH;
    }
    void *current = NULL; uint32_t current_size = 0; bool exists = false;
    if (!error) {
        int found = kebab_launchd_read(KEBAB_LAUNCHD_DISABLED_PATH, &current, &current_size);
        if (found == 0) exists = true;
        else if (found != ENOENT) error = found;
    }
    if (!error && exists) {
        kebab_launchd_sha(current, current_size, digest);
        if (current_size == head[3] && !memcmp(digest, new_hash, 32)) action = "already-applied";
        else if (!head[2] || current_size != head[2] || memcmp(digest, old_hash, 32)) error = ESTALE;
        else {
            error = kebab_launchd_write(KEBAB_LAUNCHD_DISABLED_BACKUP, O_CREAT | O_EXCL, 0600, current, current_size);
            if (!error) error = kebab_launchd_write(KEBAB_LAUNCHD_DISABLED_PATH, O_TRUNC, 0, payload, head[3]);
            if (!error) action = "rewritten-with-backup";
        }
    } else if (!error) {
        if (head[2]) error = ESTALE;
        else {
            error = kebab_launchd_write(KEBAB_LAUNCHD_DISABLED_PATH, O_CREAT | O_EXCL, 0644, payload, head[3]);
            if (!error) action = "created";
        }
    }
    if (!error && strcmp(action, "already-applied")) {
        void *check = NULL; uint32_t check_size = 0;
        error = kebab_launchd_read(KEBAB_LAUNCHD_DISABLED_PATH, &check, &check_size);
        if (!error) {
            kebab_launchd_sha(check, check_size, digest);
            if (check_size != head[3] || memcmp(digest, new_hash, 32)) error = EIO;
        }
        if (check) kfree_data(check, check_size);
    }
    if (current) kfree_data(current, current_size);
    printf("KEBAB LAUNCHD DISABLED: result=%d action=%s existed=%u old-bytes=%u new-bytes=%u; fixed path, measured state, backup kept, no panic\n",
        error, error ? "refused" : action, exists, current_size, head[3]);
    return error;
}
'''

EXEC_OLD = "   extern int kebab_offline_setup_once(void);\n"
EXEC_NEW = ("   extern int kebab_launchd_disabled_once(void);\n"
            "   (void)kebab_launchd_disabled_once(); /* kebab 0010: refusal is logged, never fatal */\n"
            "   extern int kebab_offline_setup_once(void);\n")


def patch(path, edits):
    text = path.read_text()
    for old, new in edits:
        if text.count(old) != 1:
            raise SystemExit(f'{path.name}: expected exactly one copy of:\n{old}')
        text = text.replace(old, new)
    path.write_text(text)
    print('patched', path)


def main():
    bootdiag, kern_exec = Path(sys.argv[1]), Path(sys.argv[2])
    if 'kebab_launchd_disabled_once' in bootdiag.read_text():
        raise SystemExit('already patched')
    patch(bootdiag, [(TABLE_OLD, TABLE_NEW), (FUNC_ANCHOR, FUNC_ANCHOR + FUNC)])
    patch(kern_exec, [(EXEC_OLD, EXEC_NEW)])


if __name__ == '__main__':
    main()
