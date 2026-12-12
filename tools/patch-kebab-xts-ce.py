#!/usr/bin/env python3
"""AES-XTS on the CPU's AES instructions (kebab 0090).

Adds osfmk/arm64/kebab_xts_ce.s (tools/kebab_xts_ce.s: AES-128 rounds on AESE/AESMC and AESD/AESIMC, XTS's
tweak in general registers) and bsd/kern/kebab_xts_ce.h (tools/kebab_xts_ce.h: the key schedule, the XTS
loop over 4 KiB units and kxc_check()), and lists the assembly in osfmk/conf/files.arm64.

bsd/kern/kebab_file_keys.c: kebab_xts128_crypt() becomes a dispatcher. The software XTS it was stays, as
kebab_xts128_soft(), with the same argument checks (now kfk_xts_args(), which both use). On its first call
kebab_xts128_crypt() decides, once, whether to use the instructions: not when boot-arg kebab_xts_ce=0, not
when ID_AA64ISAR0_EL1 does not report AES, and only when kxc_check() finds them equal to the software path
in 24 cases (encrypt and decrypt, in place too, unit numbers at their edges) and they give the kernel's own
XTS known answer (kebab_file_keys_selftest()'s SHA-256). Until then, and if not, the software path runs.
One line, KEBAB XTS:, says what was decided.

usage: patch-kebab-xts-ce.py XNU_TREE TOOLS_DIR
"""
import sys
from pathlib import Path

FILES_EDITS = [
    ('osfmk/arm64/memcmp_zero.s\tstandard\n',
     'osfmk/arm64/memcmp_zero.s\tstandard\nosfmk/arm64/kebab_xts_ce.s\tstandard\n'),
]

KEYS_EDITS = [
    ('#include "kebab_file_keys.h"\n',
     '''#include "kebab_file_keys.h"
#include <kern/clock.h>             /* kebab 0090 */
#include <pexpert/pexpert.h>
#include <arm64/proc_reg.h>
#include "kebab_xts_ce.h"
'''),
    ('''int
kebab_xts128_crypt(const uint8_t key[32], uint64_t unit, const void *input, void *output, size_t bytes, bool encrypt)
{
 if (!kfk_range(key,32) || !kfk_range(input,bytes) || !kfk_range(output,bytes) || bytes%4096 ||
     bytes>16u*1024u*1024u || unit>UINT64_MAX-(bytes/4096-1) ||
     (input!=output && kfk_overlap(input,bytes,output,bytes))) return (int)kIOReturnBadArgument;
''', '''/* kebab 0090: the arguments kebab_xts128_crypt() takes, either way it runs: whole 4 KiB units, at most 16 MiB,
 * a last unit number that does not wrap, and input and output the same or apart. */
static bool
kfk_xts_args(const uint8_t key[32], uint64_t unit, const void *input, const void *output, size_t bytes)
{
 return kfk_range(key,32) && kfk_range(input,bytes) && kfk_range(output,bytes) && bytes%4096==0 &&
     bytes<=16u*1024u*1024u && unit<=UINT64_MAX-(bytes/4096-1) &&
     (input==output || !kfk_overlap(input,bytes,output,bytes));
}

/* The software XTS (kebab 0090 renamed it from kebab_xts128_crypt(); its body is unchanged). */
static int
kebab_xts128_soft(const uint8_t key[32], uint64_t unit, const void *input, void *output, size_t bytes, bool encrypt)
{
 if (!kfk_xts_args(key,unit,input,output,bytes)) return (int)kIOReturnBadArgument;
'''),
    ('''kfk_wipe(tweak,sizeof(tweak));kfk_wipe(block,sizeof(block));kfk_wipe(iv,sizeof(iv));return error;
}
''', '''kfk_wipe(tweak,sizeof(tweak));kfk_wipe(block,sizeof(block));kfk_wipe(iv,sizeof(iv));return error;
}

/*
 * kebab 0090: XTS on the CPU's AES instructions (kebab_xts_ce.h, osfmk/arm64/kebab_xts_ce.s), decided once, on
 * the first call of kebab_xts128_crypt() that may block (kfk_context(): the check allocates and takes tens of
 * milliseconds). The first such caller decides; any other call meanwhile, and every call when the answer is no,
 * runs kebab_xts128_soft().
 */
enum { KFK_XTS_UNDECIDED = 0, KFK_XTS_DECIDING = 1, KFK_XTS_INSTRUCTIONS = 2, KFK_XTS_SOFTWARE = 3 };
static uint32_t kfk_xts_mode;

static uint32_t
kfk_xts_decide(void)
{
 /* kebab_file_keys_selftest()'s known answer: SHA-256 of XTS of bytes 0..255 (16 times) under key 0..31 at
  * unit 0x123456789abcdef. */
 static const uint8_t xts_digest[32]={0xe4,0x41,0x9c,0x20,0x34,0x78,0x44,0xa0,0x13,0xee,0x15,0x9b,0xbd,0x42,0x7a,0x12,
     0x3c,0x33,0x0c,0x21,0xbf,0xe0,0x32,0x76,0x9d,0x0c,0x51,0x7f,0x5d,0xed,0xaa,0x05};
 uint32_t wanted=1;
 uint64_t isar0=__builtin_arm_rsr64("ID_AA64ISAR0_EL1"),begin,ns;
 uint8_t key[32],digest[32],*scratch;
 SHA256_CTX hash;
 int failed;

 if (PE_parse_boot_argn("kebab_xts_ce",&wanted,sizeof(wanted)) && wanted==0) {
  printf("KEBAB XTS: software (boot-arg kebab_xts_ce=0)\\n");
  return KFK_XTS_SOFTWARE;
 }
 if ((isar0&ID_AA64ISAR0_EL1_AES_MASK)<ID_AA64ISAR0_EL1_AES_EN) {
  printf("KEBAB XTS: software (ID_AA64ISAR0_EL1 AES=%llu: no AES instructions)\\n",
      (unsigned long long)((isar0&ID_AA64ISAR0_EL1_AES_MASK)>>ID_AA64ISAR0_EL1_AES_OFFSET));
  return KFK_XTS_SOFTWARE;
 }
 scratch=kalloc_data(KXC_CHECK_SCRATCH,Z_WAITOK|Z_ZERO);
 if (!scratch) {
  printf("KEBAB XTS: software (no memory for the check)\\n");
  return KFK_XTS_SOFTWARE;
 }
 begin=mach_absolute_time();
 failed=kxc_check(kebab_xts128_soft,scratch);
 if (!failed) {
  for(unsigned i=0;i<32;++i)key[i]=(uint8_t)i;
  for(unsigned i=0;i<KXC_UNIT;++i)scratch[i]=(uint8_t)i;
  kxc_crypt(key,0x123456789abcdefull,scratch,scratch+KXC_UNIT,KXC_UNIT,true);
  SHA256_Init(&hash);SHA256_Update(&hash,scratch+KXC_UNIT,KXC_UNIT);SHA256_Final(digest,&hash);
  if (memcmp(digest,xts_digest,32)) failed=KXC_CHECK_CASES+1;
  kfk_wipe(&hash,sizeof(hash));kfk_wipe(key,sizeof(key));kfk_wipe(scratch,KXC_CHECK_SCRATCH);
 }
 absolutetime_to_nanoseconds(mach_absolute_time()-begin,&ns);
 kfree_data(scratch,KXC_CHECK_SCRATCH);
 if (failed) {
  printf("KEBAB XTS: software (the AES instructions differ in check %d of %d; %d is the known answer)\\n",
      failed,KXC_CHECK_CASES+1,KXC_CHECK_CASES+1);
  return KFK_XTS_SOFTWARE;
 }
 printf("KEBAB XTS: AES instructions (ID_AA64ISAR0_EL1 AES=%llu; %d cases and the known answer agree; check %llu us)\\n",
     (unsigned long long)((isar0&ID_AA64ISAR0_EL1_AES_MASK)>>ID_AA64ISAR0_EL1_AES_OFFSET),KXC_CHECK_CASES,
     (unsigned long long)(ns/1000));
 return KFK_XTS_INSTRUCTIONS;
}

static bool
kfk_xts_instructions(void)
{
 uint32_t mode=__atomic_load_n(&kfk_xts_mode,__ATOMIC_ACQUIRE);
 if (mode==KFK_XTS_UNDECIDED && kfk_context() &&
     __atomic_compare_exchange_n(&kfk_xts_mode,&mode,KFK_XTS_DECIDING,false,__ATOMIC_ACQ_REL,__ATOMIC_ACQUIRE)) {
  mode=kfk_xts_decide();
  __atomic_store_n(&kfk_xts_mode,mode,__ATOMIC_RELEASE);
 }
 return mode==KFK_XTS_INSTRUCTIONS;
}

int
kebab_xts128_crypt(const uint8_t key[32], uint64_t unit, const void *input, void *output, size_t bytes, bool encrypt)
{
 if (!kfk_xts_instructions()) return kebab_xts128_soft(key,unit,input,output,bytes,encrypt);
 if (!kfk_xts_args(key,unit,input,output,bytes)) return (int)kIOReturnBadArgument;
 kxc_crypt(key,unit,(const uint8_t *)input,(uint8_t *)output,bytes,encrypt);
 return 0;
}
'''),
]


def patch(path, edits):
    raw = path.read_bytes()
    if b'\r\n' in raw:
        raise SystemExit(f'{path}: CRLF line endings; this script writes LF only')
    text = raw.decode()
    for old, new in edits:
        if text.count(old) != 1:
            raise SystemExit(f'{path}: expected exactly one copy of:\n{old}')
        text = text.replace(old, new)
    path.write_bytes(text.encode())
    print('patched', path)


def main():
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    tree, tools = Path(sys.argv[1]), Path(sys.argv[2])
    added = [(tree / 'osfmk/arm64/kebab_xts_ce.s', tools / 'kebab_xts_ce.s'),
             (tree / 'bsd/kern/kebab_xts_ce.h', tools / 'kebab_xts_ce.h')]
    if any(dest.exists() for dest, _ in added):
        raise SystemExit('already patched')
    patch(tree / 'osfmk/conf/files.arm64', FILES_EDITS)
    patch(tree / 'bsd/kern/kebab_file_keys.c', KEYS_EDITS)
    for dest, source in added:
        dest.write_bytes(source.read_bytes())
        print('added', dest)


if __name__ == '__main__':
    main()
