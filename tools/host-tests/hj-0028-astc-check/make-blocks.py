#!/usr/bin/env python3
"""kebab hj-0028: the ASTC 4x4 blocks the classifier is tested on against Apple's decoder, written to OUT, 16 bytes each.

Usage: python3 -I make-blocks.py OUT

Deterministic (seeded), so the Mac's answers (apple-answers.bin) stay the blocks' own. The blocks, in order:
  - every 11-bit block mode, 4 times, the rest of the block random (8192);
  - every block mode again with its partition count and colour-mode fields set: one partition and a random CEM; two with
    one CEM for all; three and four with per-partition CEMs (selector 1-3) (8192);
  - modes whose weight grid fits the block (4 x 2-4, or 2-3 x 2-4), weight levels, two planes and partitions random, the
    colour modes LDR ones where one is given for all, the rest random (3000);
  - void-extent blocks: LDR with no extent (600), HDR with no extent (300), reserved bits not 11 (300), extents valid
    (300), extents empty on an axis (300), one axis all ones and the other not (200);
  - random 128-bit blocks (1000);
  - specials: all zeros, all ones, an LDR void-extent black, the host test's valid block.
"""
import random
import sys

BLOCK = (1 << 128) - 1


def block(value):
    return (value & BLOCK).to_bytes(16, 'little')


def main():
    rng = random.Random(0x0028)
    out = []
    rand = lambda: rng.getrandbits(128)
    for m in range(2048):
        for _ in range(4):
            out.append(block((rand() & ~0x7FF) | m))
    for m in range(2048):
        r = rand() & ~((1 << 29) - 1)               # keep bits 29.. random, set 0..28
        out.append(block(r | m | (0 << 11) | (rng.randrange(16) << 13) | (rng.getrandbits(12) << 17)))
        out.append(block(r | m | (1 << 11) | (rng.getrandbits(10) << 13) | ((rng.randrange(16) << 2) << 23)))
        for parts in (3, 4):
            out.append(block(r | m | ((parts - 1) << 11) | (rng.getrandbits(10) << 13) | ((rng.randrange(1, 4) | (rng.getrandbits(4) << 2)) << 23)))
    ldr = [0, 1, 4, 5, 6, 8, 9, 10, 12, 13]
    for _ in range(3000):
        a = rng.randrange(3)
        if rng.random() < 0.5:
            m = rng.randrange(1, 4) | (0 << 2) | (rng.getrandbits(1) << 4) | (a << 5)
        else:
            m = rng.randrange(1, 4) | (3 << 2) | (rng.getrandbits(1) << 4) | (a << 5) | (rng.getrandbits(1) << 7) | (1 << 8)
        m |= rng.getrandbits(2) << 9
        parts = rng.randrange(1, 5)
        if parts == 1:
            fields = rng.choice(ldr) | (rng.getrandbits(12) << 4)
        elif rng.random() < 0.5:
            fields = rng.getrandbits(10) | ((rng.choice(ldr) << 2) << 10)
        else:
            fields = rng.getrandbits(10) | ((rng.randrange(1, 4) | (rng.getrandbits(4) << 2)) << 10)
        out.append(block((rand() & ~((1 << 29) - 1)) | m | ((parts - 1) << 11) | (fields << 13)))
    void = 0x1FC | (3 << 10)
    ones = ((1 << 52) - 1) << 12                    # all four 13-bit extents all ones
    colour = lambda: rng.getrandbits(64) << 64
    for _ in range(600):
        out.append(block(void | ones | colour()))
    for _ in range(300):
        out.append(block(void | (1 << 9) | ones | colour()))
    for _ in range(300):
        out.append(block(0x1FC | (rng.choice([0, 1, 2]) << 10) | (rng.getrandbits(1) << 9) | ones | colour()))

    def extents(s0, s1, t0, t1):
        return (s0 << 12) | (s1 << 25) | (t0 << 38) | (t1 << 51)
    for _ in range(300):
        s0 = rng.randrange(0, 0x1FFE); t0 = rng.randrange(0, 0x1FFE)
        out.append(block(void | extents(s0, rng.randrange(s0 + 1, 0x1FFF), t0, rng.randrange(t0 + 1, 0x1FFF)) | colour()))
    for _ in range(300):
        s0 = rng.randrange(1, 0x1FFF); t0 = rng.randrange(0, 0x1FFE)
        bad_s = rng.random() < 0.5
        s1 = rng.randrange(0, s0 + 1) if bad_s else rng.randrange(s0 + 1, 0x2000) if s0 < 0x1FFF else 0x1FFF
        t1 = rng.randrange(t0 + 1, 0x1FFF) if bad_s else rng.randrange(0, t0 + 1)
        out.append(block(void | extents(s0, s1, t0, t1) | colour()))
    for _ in range(200):
        t0 = rng.randrange(0, 0x1FFE)
        t1 = rng.randrange(0, 0x2000)
        e = extents(0x1FFF, 0x1FFF, t0, t1) if rng.random() < 0.5 else extents(t0, t1, 0x1FFF, 0x1FFF)
        out.append(block(void | e | colour()))
    for _ in range(1000):
        out.append(block(rand()))
    out.append(bytes(16))
    out.append(b'\xff' * 16)
    out.append(bytes([0xfc, 0xfd, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0, 0, 0, 0, 0, 0, 0xff, 0xff]))
    out.append(bytes([0x42, 0x00, 0x01] + [0] * 13))
    open(sys.argv[1], 'wb').write(b''.join(out))
    print('%d blocks' % len(out))


main()
