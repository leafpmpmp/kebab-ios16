#!/usr/bin/env python3
"""XTS-AES-128 vectors for tools/host-tests/xts-ce/ from another implementation: Python's cryptography (OpenSSL's XTS).

One case a line: the 32-byte key (data key, then tweak key) in hex, the first data unit's number, the plaintext
and the ciphertext in hex. Each 4 KiB unit is its own XTS data unit, its tweak the unit's number as 8
little-endian bytes and 8 zero bytes, as kebab_xts128_crypt() does it. Random, from a fixed seed.

usage: python3 -I vectors.py OUT [CASES]
"""
import random
import sys

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

EDGES = [0, 1, 0xffffffff, 1 << 32, 1 << 63, (1 << 64) - 4, (1 << 64) - 1]


def main():
    out, cases = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 200
    rng = random.Random(0x6b656261623930)
    with open(out, 'w') as f:
        for n in range(cases):
            units = rng.randint(1, 3)
            unit = EDGES[n] if n < len(EDGES) else rng.getrandbits(64)
            unit = min(unit, (1 << 64) - units)
            while True:
                key = rng.randbytes(32)
                if key[:16] != key[16:]:
                    break
            pt = rng.randbytes(4096 * units)
            ct = b''
            for k in range(units):
                tweak = (unit + k).to_bytes(8, 'little') + bytes(8)
                enc = Cipher(algorithms.AES(key), modes.XTS(tweak)).encryptor()
                ct += enc.update(pt[4096 * k:4096 * (k + 1)]) + enc.finalize()
            f.write(f'{key.hex()} {unit} {pt.hex()} {ct.hex()}\n')


if __name__ == '__main__':
    main()
