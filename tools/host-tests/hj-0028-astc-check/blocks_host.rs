//! kebab hj-0028 host test: the plug-in's NativeAstcBlocks.rs, as patched, alone (no GPU, no runtime).
//!   1. Hand-made blocks, one per rule: their classes and a void-extent block's colour.
//!   2. Apple's decoder's answers (apple-answers.bin, from apple-blocks.m on an Apple GPU, over make-blocks.py's blocks): a
//!      block the LDR profile decodes to the error colour must be one Apple decodes to opaque magenta at all 16 texels, and
//!      the other way round; a void-extent LDR block reads its own colour at every texel. Apple's GPUs have the HDR profile,
//!      so its answers for blocks with HDR endpoints or HDR void-extent blocks are counted, not judged.
//!   3. The statistics (`tally`, `mean`, `signature`) over hand-made blocks and reads.
//! Prints `astc blocks host: N checks passed` or `... checks FAILED`.
//!
//! rustc --edition 2021 -O blocks_host.rs (with NativeAstcBlocks.rs beside it); ./blocks_host BLOCKS ANSWERS

#[path = "NativeAstcBlocks.rs"]
mod blocks;
use blocks::{classify, Class, NmbAstcCheck, CLASSES};

struct Tally {
    checks: u32,
    failed: u32,
}

impl Tally {
    fn check(&mut self, what: &str, ok: bool) {
        self.checks += 1;
        if !ok {
            self.failed += 1;
            println!("FAIL {what}");
        }
    }
}

fn block(value: u128) -> [u8; 16] {
    value.to_le_bytes()
}

/// An LDR void-extent block of `c`, no extent.
fn void(c: [u8; 4]) -> [u8; 16] {
    let mut b = [0xfc, 0xfd, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0, 0, 0, 0, 0, 0, 0, 0];
    for (i, v) in c.iter().enumerate() {
        b[8 + 2 * i..10 + 2 * i].copy_from_slice(&(u16::from(*v) * 257).to_le_bytes());
    }
    b
}

/// A block of mode `mode`, `partitions`, with `fields` at bit 13 (CEM, or partition index then CEM field).
fn mode(mode: u128, partitions: u128, fields: u128) -> [u8; 16] {
    block(mode | ((partitions - 1) << 11) | (fields << 13))
}

fn hand(t: &mut Tally) {
    let ones = ((1u128 << 52) - 1) << 12;
    let cases: Vec<(&str, [u8; 16], Class)> = vec![
        ("all zeros", [0; 16], Class::Reserved),
        ("void-extent LDR", void([1, 2, 3, 4]), Class::VoidLdr),
        ("void-extent HDR", block(0x1fc | 1 << 9 | 3 << 10 | ones), Class::VoidHdr),
        ("void-extent reserved bits 01", block(0x1fc | 1 << 10 | ones), Class::VoidBad),
        ("void-extent reserved bits 10", block(0x1fc | 2 << 10 | ones), Class::VoidBad),
        ("void-extent S extent empty", block(0x1fc | 3 << 10 | 5 << 12 | 5 << 25 | 1 << 38 | 9 << 51), Class::VoidBad),
        ("void-extent T extent reversed", block(0x1fc | 3 << 10 | 1 << 12 | 9 << 25 | 9 << 38 | 1 << 51), Class::VoidBad),
        ("void-extent extents set", block(0x1fc | 3 << 10 | 1 << 12 | 9 << 25 | 1 << 38 | 9 << 51), Class::VoidLdr),
        ("void-extent S all ones, T not", block(0x1fc | 3 << 10 | 0x1fff << 12 | 0x1fff << 25 | 1 << 38 | 9 << 51), Class::VoidBad),
        ("reserved: low 4 bits zero", block(0x7f0), Class::Reserved),
        ("reserved: 1 1 1 x in bits 8-5", block(0x1c0 | 1 << 2), Class::Reserved),
        // 4x4 grid (mode 0x42: B+4 x A+2, A=2, B=0), 4 levels, one partition, CEM 8 (RGB direct)
        ("valid 4x4 RGB", block(0x42 | 1 << 16), Class::Valid),
        ("valid 4x4 luminance", mode(0x42, 1, 0), Class::Valid),
        ("HDR CEM 2", mode(0x42, 1, 2), Class::Hdr),
        ("HDR CEM 3", mode(0x42, 1, 3), Class::Hdr),
        ("HDR CEM 7", mode(0x42, 1, 7), Class::Hdr),
        ("HDR CEM 11", mode(0x42, 1, 11), Class::Hdr),
        ("HDR CEM 14", mode(0x42, 1, 14), Class::Hdr),
        ("HDR CEM 15", mode(0x42, 1, 15), Class::Hdr),
        // 12 x A+2: wider than the block
        ("grid wider than the block", block(0x0c), Class::Invalid),
        // 6 x 10
        ("grid 6 x 10", block(0x18c), Class::Invalid),
        // mode 0x42 with D (bit 10): two planes; four partitions
        ("dual plane, four partitions", mode(0x42 | 1 << 10, 4, 0), Class::Invalid),
        ("dual plane, three partitions", mode(0x42 | 1 << 10, 3, 0), Class::Valid),
        // four partitions, selector 3 (classes 2-3), every C bit 1: four RGBA modes, 32 values
        ("32 colour values", mode(0x42, 4, (3 | 0xf << 2) << 10), Class::Invalid),
        // 2x2 grid at 2 levels: 4 weights, 4 bits (< 24)
        ("too few weight bits", block(0x01 | 0 << 4 | 0 << 5 | 0 << 7 | 3 << 2 | 1 << 8), Class::Invalid),
        // 4x4 grid, 20 levels (H set), two planes: 32 weights, 139 bits (> 96)
        ("too many weight bits", block(0x42 | 1 << 4 | 1 << 1 | 1 << 9 | 1 << 10), Class::Invalid),
        // 4x4 grid, 20 levels: 70 weight bits; one partition RGBA direct (8 values) needs 21 bits, 41 there
        ("colours just fit", mode(0x42 | 1 << 4 | 1 << 1 | 1 << 9, 1, 12), Class::Valid),
        // three partitions, selector 3 and every C bit 1: three RGBA modes, 24 values; selector 2: three RGB modes, 18 values
        ("colours over 18 values", mode(0x42, 3, (3 | 0x7 << 2) << 10), Class::Invalid),
        ("18 colour values", mode(0x42, 3, (2 | 0x7 << 2) << 10), Class::Valid),
    ];
    for (name, b, want) in cases {
        let got = classify(&b);
        t.check(&format!("hand: {name}: {got:?}, want {want:?}"), got == want);
    }
    t.check("hand: void colour", blocks::void_colour(&void([1, 2, 254, 255])) == [1, 2, 254, 255]);
    t.check("hand: void colour rounds", blocks::void_colour(&block(0x1fc | 3 << 10 | ones | 0x0081u128 << 64)) == [1, 0, 0, 0]);
    t.check("hand: error classes", Class::Reserved.error() && Class::Invalid.error() && Class::Hdr.error() && Class::VoidHdr.error() && Class::VoidBad.error());
    t.check("hand: non-error classes", !Class::Valid.error() && !Class::VoidLdr.error());
}

fn apple(t: &mut Tally, blocks_path: &str, answers_path: &str) {
    let data = std::fs::read(blocks_path).expect("blocks");
    let answers = std::fs::read(answers_path).expect("answers");
    t.check("apple: an answer for every block", answers.len() == data.len() / 16 * 9);
    let (mut by_class, mut apple_error) = ([0u32; CLASSES], [0u32; CLASSES]);
    let mut shown = 0;
    for (i, b) in data.chunks_exact(16).enumerate() {
        let b: &[u8; 16] = b.try_into().unwrap();
        let a = &answers[i * 9..i * 9 + 9];
        let (magenta, same) = (a[0] & 1 != 0, a[0] & 2 != 0);
        let centre = [a[1], a[2], a[3], a[4]];
        let class = classify(b);
        by_class[class as usize] += 1;
        apple_error[class as usize] += u32::from(magenta);
        let agree = match class {
            Class::Hdr | Class::VoidHdr => true,
            Class::VoidLdr => {
                let c = blocks::void_colour(b);
                !magenta && same && centre.iter().zip(c).all(|(x, y)| x.abs_diff(y) <= 1)
            }
            c => c.error() == magenta,
        };
        if !agree {
            t.check(&format!("apple: block {i} {:032x} {class:?}: Apple's flags {} centre {:02x?}", u128::from_le_bytes(*b), a[0], centre), false);
            shown += 1;
            if shown > 20 {
                break;
            }
        } else {
            t.checks += 1;
        }
    }
    let names = ["void LDR", "void HDR", "void bad", "reserved", "invalid", "HDR", "valid"];
    for (n, name) in names.iter().enumerate() {
        println!("apple: {name}: {} blocks, {} decoded by Apple to the error colour", by_class[n], apple_error[n]);
    }
    t.check("apple: every class met", by_class.iter().all(|n| *n > 0));
    t.check("apple: at least 1000 valid blocks", by_class[Class::Valid as usize] >= 1000);
}

fn stats(t: &mut Tally) {
    t.check("stats: signature (f5c4f6)", blocks::signature([0xf5, 0xc4, 0xf6, 0xff]));
    t.check("stats: signature (443744)", blocks::signature([0x44, 0x37, 0x44, 0xff]));
    t.check("stats: no signature (white)", !blocks::signature([0xff, 0xff, 0xff, 0xff]));
    t.check("stats: no signature (f9f5ed)", !blocks::signature([0xf9, 0xf5, 0xed, 0xff]));
    t.check("stats: no signature (red)", !blocks::signature([0xff, 0x00, 0x40, 0xff]));
    t.check("stats: no signature (9 over green)", !blocks::signature([0x50, 0x47, 0x50, 0xff]));
    t.check("stats: mean", blocks::mean([10, 21, 0, 4], 2) == "050b0002" && blocks::mean([1, 1, 1, 1], 0) == "-");
    t.check("stats: code", blocks::code(1.0) == 255 && blocks::code(0.5) == 128 && blocks::code(-1.0) == 0 && blocks::code(2.0) == 255);
    // Three blocks a row, two rows, rows 64 bytes apart: purple void, white void, zero / valid, purple void read white,
    // a zero block read black.
    let purple = void([0xf5, 0xc4, 0xf6, 0xff]);
    let white = void([0xff, 0xff, 0xff, 0xff]);
    let valid = block(0x42 | 1 << 16);
    let row = 64;
    let mut memory = vec![0xeeu8; row * 2];
    for (i, b) in [purple, white, [0; 16], valid, purple, [0; 16]].iter().enumerate() {
        let at = (i / 3) * row + (i % 3) * 16;
        memory[at..at + 16].copy_from_slice(b);
    }
    let read = |c: [u8; 4]| c.map(|v| f32::from(v) / 255.0);
    let centres: Vec<f32> = [read([0xf5, 0xc4, 0xf6, 0xff]), read([0xff, 0xff, 0xff, 0xff]), read([255, 0, 255, 255]), read([0, 0, 0, 255]),
        read([0xff, 0xff, 0xff, 0xff]), read([0, 0, 0, 255])].concat();
    let mut back: Vec<u8> = Vec::new();
    for y in 0..2 {
        back.extend_from_slice(&memory[y * row..y * row + 48]);
    }
    back[16 * 4] ^= 1; // blocks (1, 1) and (0, 0) came back changed
    back[0] ^= 1;
    let mut c = NmbAstcCheck::default();
    blocks::tally(&mut c, &memory, row, 3, 2, Some(&back), &centres, false);
    t.check(&format!("stats: classes {:?}", c.classes), c.classes == [3, 0, 0, 2, 0, 0, 1]);
    t.check("stats: stored", c.stored == [0xf5 * 2 + 0xff, 0xc4 * 2 + 0xff, 0xf6 * 2 + 0xff, 0xff * 3] && c.stored_signature == 2);
    t.check("stats: at void", c.at_void == [0xf5 + 0xff * 2, 0xc4 + 0xff * 2, 0xf6 + 0xff * 2, 0xff * 3] && c.at_void_signature == 1);
    t.check("stats: void mismatch", c.void_mismatch == 1);
    t.check("stats: valid", c.at_valid == [0, 0, 0, 255] && c.at_valid_signature == 0 && c.valid_magenta == 0);
    t.check("stats: error blocks", c.error_other == 1 && c.magenta == 1);
    t.check("stats: differ", c.differ == 2 && c.differ_first == 0 && c.differ_last == 1);
    let mut d = NmbAstcCheck::default();
    blocks::tally(&mut d, &memory, row, 3, 2, None, &centres, false);
    t.check("stats: nothing differs without a copy", d.differ == 0 && d.differ_first == u64::MAX);
    // An sRGB texture reads a stored code through the sRGB curve: 0x80 reads 0x37.
    let mut s = NmbAstcCheck::default();
    blocks::tally(&mut s, &void([0x80, 0x80, 0x80, 0x80]), 16, 1, 1, None, &read([0x37, 0x37, 0x37, 0x80]), true);
    t.check("stats: sRGB read as stored", s.void_mismatch == 0);
    let mut l = NmbAstcCheck::default();
    blocks::tally(&mut l, &void([0x80, 0x80, 0x80, 0x80]), 16, 1, 1, None, &read([0x37, 0x37, 0x37, 0x80]), false);
    t.check("stats: LDR read through the sRGB curve is a mismatch", l.void_mismatch == 1);
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let mut t = Tally { checks: 0, failed: 0 };
    hand(&mut t);
    if args.len() == 3 {
        apple(&mut t, &args[1], &args[2]);
    } else {
        t.check("usage: blocks_host BLOCKS ANSWERS", false);
    }
    stats(&mut t);
    if t.failed > 0 {
        println!("astc blocks host: {} of {} checks FAILED", t.failed, t.checks);
        std::process::exit(1);
    }
    println!("astc blocks host: {} checks passed", t.checks);
}
