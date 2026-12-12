#!/bin/bash
# Host test of kebab 0090: AES-XTS on the ARMv8 AES instructions (tools/kebab_xts_ce.s and tools/kebab_xts_ce.h,
# which tools/patch-kebab-xts-ce.py copies into the kernel). Runs on an arm64 Mac, whose CPU has the instructions:
# - FIPS-197's key expansion (A.1) and cipher (C.1) examples, SubWord and InvMixColumns alone, and 2,000 random
#   keys against CommonCrypto's AES, both ways;
# - the kernel's own XTS known answer (kebab_file_keys_selftest()'s SHA-256);
# - 3,000 random cases (1-4 units, unit numbers at their edges and random) against kebab_xts128_crypt()'s
#   software loop over CommonCrypto's AES, both ways and in place;
# - VECTORS, from vectors.py (Python's cryptography, OpenSSL's XTS), both ways;
# - kxc_check() against that software loop, and against software paths that refuse, swap the key's halves or
#   flip a bit in one case's encryption or decryption (it must name that case), and that it wipes its buffer.
# Under ASan and UBSan. Then: the assembly must not touch v8-v15, x16-x30 or the stack, and must assemble for
# iOS arm64 and arm64e; the header must be quiet under -Weverything; and each mutation in MUTANTS, applied to a
# copy of the assembly or the header, must fail the test.
# Usage, in an empty directory on the Mac:  bash build.sh HEADER ASM VECTORS
set -u
[ $# -eq 3 ] || { echo "usage: build.sh HEADER ASM VECTORS" >&2; exit 2; }
H=$(cd "$(dirname "$0")" && pwd)
HEADER=$1 ASM=$2 VECTORS=$3
mkdir -p src mut || exit 1
cp "$HEADER" src/kebab_xts_ce.h && cp "$ASM" src/kebab_xts_ce.s && cp "$H/test.c" test.c || exit 1
FLAGS="-arch arm64 -O1 -g -Wall -Wextra -Werror -include stdint.h -include stdbool.h -include stddef.h -include string.h"
SAN="-fsanitize=address,undefined -fno-sanitize-recover=undefined"
build() {  # build OUT DIR: the assembly on its own (the C headers are forced into C only), then the test
  xcrun clang -arch arm64 -x assembler-with-cpp -c -o "$2/kebab_xts_ce.o" "$2/kebab_xts_ce.s" &&
  xcrun clang $FLAGS $SAN -I"$2" -o "$1" test.c "$2/kebab_xts_ce.o"
}
build xts-test src || exit 1
./xts-test "$VECTORS" || exit 1
KXC_SPEED=1 ./xts-test "$VECTORS" | grep speed
# The assembly's registers: only v0, v1, v16-v26 and x0-x10 (caller-saved), no stack.
if grep -v -E '^\s*(/\*|\*)' src/kebab_xts_ce.s | grep -n -E '\b([vqd](8|9|1[0-5])|x(1[6-9]|2[0-9]|30)|w(1[6-9]|2[0-9]|30)|sp|fp|lr)\b'; then
  echo "the assembly touches a callee-saved register or the stack" >&2; exit 1
fi
echo "registers: v0, v1, v16-v26, x0-x10 only"
for arch in arm64 arm64e; do
  DEVELOPER_DIR=${DEVELOPER_DIR:-/Applications/Xcode.app/Contents/Developer} xcrun -sdk iphoneos clang -arch $arch \
    -x assembler-with-cpp -c -o ios-$arch.o src/kebab_xts_ce.s || exit 1
  otool -tv ios-$arch.o | grep -c -E 'aes(e|d|mc|imc)' | grep -q -x 40 || { echo "ios-$arch.o: not the 40 AES instructions" >&2; exit 1; }
done
echo "assembles for iOS arm64 and arm64e (40 AES instructions each)"
printf '#include <stdint.h>\n#include <stdbool.h>\n#include <stddef.h>\n#include <string.h>\n#include "kebab_xts_ce.h"\nint g(const uint8_t *k, uint8_t *b, uint8_t *s);\nint g(const uint8_t *k, uint8_t *b, uint8_t *s) { kxc_crypt(k, 1, b, b, 4096, true); return kxc_check((kxc_soft_fn)0, s); }\n' > quiet.c
xcrun clang -arch arm64 -std=gnu11 -Weverything -Wno-reserved-identifier -Wno-unsafe-buffer-usage -Wno-poison-system-directories -Wno-declaration-after-statement -Werror -fsyntax-only -Isrc quiet.c || exit 1
echo "header: quiet under -Weverything"
xcrun clang -arch arm64 -std=gnu11 -Weverything -Wno-reserved-identifier -Wno-unsafe-buffer-usage -Wno-poison-system-directories -fsyntax-only -Isrc quiet.c 2>&1 | grep -c 'declaration-after-statement' | sed 's/^/declaration-after-statement warnings in the header: /'
# Each mutation: the file, the text (its first copy is replaced), what replaces it.
MUTANTS=(
  s 'mov	x9, #0x87'                                 'mov	x9, #0x86'
  s 'extr	x7, x7, x6, #63'                           'extr	x7, x7, x6, #62'
  s 'asr	x10, x7, #63'                              'lsr	x10, x7, #63'
  s 'aese	v0.16b, v25.16b'                           'aese	v0.16b, v26.16b'
  s 'aesd	v0.16b, v20.16b'                           'aesd	v0.16b, v21.16b'
  s 'aesmc	v0.16b, v0.16b
	aese	v0.16b, v22.16b'                              'aese	v0.16b, v22.16b'
  s 'eor	v0.16b, v0.16b, v1.16b
	st1'                                               'st1'
  s 'dup	v1.4s, w0'                                 'dup	v1.4s, wzr'
  s 'aesimc	v0.16b, v0.16b
	st1	{v0.16b}, [x1]'                              'st1	{v0.16b}, [x1]'
  h 't = (t >> 8 | t << 24) ^ rcon[i / 4 - 1];'      't = (t << 8 | t >> 24) ^ rcon[i / 4 - 1];'
  h '0x1b, 0x36'                                     '0x1b, 0x37'
  h 'kebab_aes_ce_invmix(ek + 16 * (10 - i), dk + 16 * i);' 'kebab_aes_ce_invmix(ek + 16 * i, dk + 16 * i);'
  h '(uint8_t)(unit >> (8 * i))'                     '(uint8_t)(unit >> (8 * (7 - i)))'
  h 'offset += KXC_UNIT, unit++'                     'offset += KXC_UNIT'
  h 'if (memcmp(a, b, bytes) != 0) {'                'if (0) {'
  h 'kxc_wipe(scratch, KXC_CHECK_SCRATCH);'          ''
)
caught=0; total=0
for ((i = 0; i < ${#MUTANTS[@]}; i += 3)); do
  total=$((total + 1))
  rm -f mut/*; cp src/kebab_xts_ce.h src/kebab_xts_ce.s mut/
  f=mut/kebab_xts_ce.${MUTANTS[i]}
  python3 -I - "$f" "${MUTANTS[i+1]}" "${MUTANTS[i+2]}" <<'PY' || exit 1
import sys
t = open(sys.argv[1]).read()
assert sys.argv[2] in t, 'mutation site not found: ' + sys.argv[2]
open(sys.argv[1], 'w').write(t.replace(sys.argv[2], sys.argv[3], 1))
PY
  if build mut-test mut 2>/dev/null && ./mut-test "$VECTORS" > /dev/null 2>&1; then
    echo "MUTANT SURVIVED: ${MUTANTS[i+1]} -> ${MUTANTS[i+2]}"
  else
    caught=$((caught + 1))
  fi
done
echo "mutants caught: $caught of $total"
[ "$caught" -eq "$total" ]
