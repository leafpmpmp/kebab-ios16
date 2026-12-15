//! kebab hj-0028 host test: the plug-in's NativeAstcCheck.rs, as patched, run through the runtime on lavapipe, with the
//! read kernel (astc_read.ll, assembled into NMB_ASTC_READ_AIR when this example is built).
//!
//! Lavapipe has no ASTC, so the runtime cannot make the native raw texture over block rows that the phone's check reads
//! (hj-0027). Its own ASTC textures hold their blocks in a carrier and read through its decoder; this reads those, made with
//! the same blocks, through the check's own code from the read on:
//!   - the kernel over an RGBA8 texture of known texels: centres, whole rows and an odd grid, each texel at its clamp;
//!   - the startup check's read (`start_read`) at the three sizes: every known block's centre right, zero blocks magenta,
//!     the copy through an image unchanged, every texel of the first and last block rows right;
//!   - a snapshot's check (`check`): stored and read colours, the signature, a block the memory holds other than the
//!     texture (differ, and its centre read other than stored), valid blocks.
//! Prints `astc check host: N checks passed` or `... checks FAILED`.
//!
//! VK_DRIVER_FILES=.../lvp_icd.json NMB_ASTC_READ_AIR=astc_read.air cargo run --release -p metal2vulkan-runtime --example astc_check_host
//! It runs on lavapipe only (llvmpipe), never another device.

use metal2vulkan::metal::{PixelFormat, TextureUsage};
use metal2vulkan_runtime::{Device, Region, ResourceOptions, Texture, TextureDescriptor};

pub struct NmbDevice(pub Device);
pub struct NmbTexture(pub Texture);

fn get<'a, T>(handle: *const T) -> Result<&'a T, String> {
    // SAFETY: the test's own handles.
    unsafe { handle.as_ref() }.ok_or_else(|| "null handle".to_string())
}

fn get_mut<'a, T>(handle: *mut T) -> Result<&'a mut T, String> {
    // SAFETY: the test's own handles.
    unsafe { handle.as_mut() }.ok_or_else(|| "null handle".to_string())
}

fn guard<T>(fallback: T, body: impl FnOnce() -> Result<T, String>) -> T {
    body().unwrap_or_else(|why| {
        println!("error: {why}");
        fallback
    })
}

fn e<E: std::fmt::Debug>(what: &'static str) -> impl FnOnce(E) -> String {
    move |error| format!("{what}: {error:?}")
}

/// The phone's cache maintenance; lavapipe's memory is the CPU's.
fn dcache_flush(_bytes: &[u8]) {}

#[path = "astc_check/NativeAstcCheck.rs"]
mod astc_check;
use astc_check::blocks::{self, Class, NmbAstcCheck};
use astc_check::{Grid, NmbAstcStart, SIZES};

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

/// An ASTC texture of the runtime's own (a carrier on lavapipe) holding `blocks`, rows of `across` x 16 bytes.
fn astc(device: &Device, width: u64, height: u64, blocks: &[u8]) -> Result<Texture, String> {
    let mut d = TextureDescriptor::texture_2d(PixelFormat::ASTC4x4LDR, width, height, false);
    d.usage = TextureUsage::SHADER_READ;
    d.resource_options = ResourceOptions::shared();
    let texture = device.new_texture(&d).map_err(e("ASTC texture"))?;
    texture.replace_region(Region::new_2d(0, 0, width, height), 0, 0, blocks, width.div_ceil(4) * 16, 0).map_err(e("replace"))?;
    Ok(texture)
}

/// A texel of the RGBA8 test texture.
fn rgba(x: u32, y: u32) -> [u8; 4] {
    [(x * 7) as u8, (y * 5) as u8, (x * 3 + y * 11) as u8, (255 - x - y) as u8]
}

fn kernel(device: &Device, t: &mut Tally) -> Result<(), String> {
    let (w, h) = (37u32, 23u32);
    let mut d = TextureDescriptor::texture_2d(PixelFormat::RGBA8Unorm, u64::from(w), u64::from(h), false);
    d.usage = TextureUsage::SHADER_READ;
    d.resource_options = ResourceOptions::shared();
    let texture = device.new_texture(&d).map_err(e("RGBA8 texture"))?;
    let texels: Vec<u8> = (0..h).flat_map(|y| (0..w).flat_map(move |x| rgba(x, y))).collect();
    texture.replace_region(Region::new_2d(0, 0, u64::from(w), u64::from(h)), 0, 0, &texels, u64::from(w) * 4, 0).map_err(e("replace"))?;
    let grids = [
        Grid { origin: [2, 2], step: [4, 4], last: [w - 1, h - 1], size: [w.div_ceil(4), h.div_ceil(4)] },
        Grid { origin: [0, 0], step: [1, 1], last: [w - 1, h - 1], size: [w, h] },
        Grid { origin: [5, 3], step: [2, 3], last: [30, 20], size: [20, 9] },
    ];
    let read = astc_check::read(device, &texture, 1, 1, &grids, false)?;
    t.check("kernel: no copy asked, none made", read.back.is_none());
    for (n, (g, got)) in grids.iter().zip(&read.grids).enumerate() {
        let mut wrong = 0;
        for y in 0..g.size[1] {
            for x in 0..g.size[0] {
                let (cx, cy) = ((g.origin[0] + x * g.step[0]).min(g.last[0]), (g.origin[1] + y * g.step[1]).min(g.last[1]));
                let i = ((y * g.size[0] + x) * 4) as usize;
                let read = [blocks::code(got[i]), blocks::code(got[i + 1]), blocks::code(got[i + 2]), blocks::code(got[i + 3])];
                wrong += u32::from(read != rgba(cx, cy));
            }
        }
        t.check(&format!("kernel: grid {n}: {wrong} texels wrong"), wrong == 0);
    }
    Ok(())
}

fn start(device: &Device, t: &mut Tally) -> Result<(), String> {
    for (w, h) in SIZES {
        let blocks = astc_check::known_blocks(w, h);
        let texture = astc(device, w, h, &blocks)?;
        let mut out = NmbAstcStart::default();
        astc_check::start_read(device, &texture, &blocks, &mut out)?;
        let c = &out.check;
        let (across, rows) = (w.div_ceil(4), h.div_ceil(4));
        let zero = (0..rows).flat_map(|y| (0..across).map(move |x| (x, y))).filter(|(x, y)| astc_check::known(*x, *y).is_none()).count() as u64;
        let last = h - (rows - 1) * 4;
        println!(
            "start {w}x{h}: void {} reserved {} zero {} {:08x} vx {} eo {} differ {} edge {}/{} last {}",
            c.classes[Class::VoidLdr as usize], c.classes[Class::Reserved as usize], out.zero, out.zero_colour, c.void_mismatch, c.error_other,
            c.differ, out.edge_wrong, out.edge, out.edge_wrong_last
        );
        t.check(&format!("start {w}x{h}: size"), (out.width, out.height) == (w, h));
        t.check(&format!("start {w}x{h}: classes"), c.classes[Class::VoidLdr as usize] == across * rows - zero && c.classes[Class::Reserved as usize] == zero && zero > 0);
        t.check(&format!("start {w}x{h}: every void-extent centre its colour"), c.void_mismatch == 0 && c.stored == c.at_void);
        t.check(&format!("start {w}x{h}: zero blocks magenta"), out.zero == zero && out.zero_colour == 0xff00ffff && c.error_other == 0 && c.magenta == zero);
        t.check(&format!("start {w}x{h}: copied through an image unchanged"), c.differ == 0 && c.differ_first == u64::MAX);
        t.check(&format!("start {w}x{h}: every texel of the first and last block rows"), out.edge == w * (4 + last) && out.edge_wrong == 0);
    }
    Ok(())
}

fn snapshot(device: &Device, t: &mut Tally) -> Result<(), String> {
    // 846 x 1827: purple void-extent blocks in the top quarter, neutral ones below, a valid block every 9th, zeros in
    // block row 3. The texture holds it all; the memory given to the check differs in one block of block row 456 (the
    // partial last row), as a copy that lost it would.
    let (w, h) = (846u64, 1827u64);
    let (across, rows) = (w.div_ceil(4), h.div_ceil(4));
    let valid: [u8; 16] = [0x42, 0x00, 0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00];
    t.check("snapshot: the valid block is valid", blocks::classify(&valid) == Class::Valid);
    let mut memory = Vec::new();
    let (mut purple, mut neutral, mut valids, mut zeros) = (0u64, 0u64, 0u64, 0u64);
    for by in 0..rows {
        for bx in 0..across {
            let block = if by == 3 {
                zeros += 1;
                [0; 16]
            } else if (bx + by) % 9 == 0 {
                valids += 1;
                valid
            } else if by < rows / 4 {
                purple += 1;
                astc_check::void_block([0xf5, 0xc4, 0xf6, 0xff])
            } else {
                neutral += 1;
                astc_check::void_block([0xf9, 0xf5, 0xed, 0xff])
            };
            memory.extend_from_slice(&block);
        }
    }
    let texture = astc(device, w, h, &memory)?;
    let at = ((rows - 1) * across + 100) as usize * 16;
    let held = memory[at..at + 16].to_vec();
    memory[at..at + 16].copy_from_slice(&astc_check::void_block([0x20, 0x40, 0x60, 0xff]));
    let mut c = NmbAstcCheck::default();
    astc_check::check(device, &texture, &memory, across, rows, across * 16, &mut c)?;
    let changed_was_neutral = blocks::classify(held[..].try_into().unwrap()) == Class::VoidLdr;
    println!(
        "snapshot: classes {:?} sv {} /{} dv {} /{} vx {} dk {} /{} km {} eo {} mag {} differ {}@{}-{}",
        c.classes, blocks::mean(c.stored, c.classes[0]), c.stored_signature, blocks::mean(c.at_void, c.classes[0]), c.at_void_signature,
        c.void_mismatch, blocks::mean(c.at_valid, c.classes[6]), c.at_valid_signature, c.valid_magenta, c.error_other, c.magenta, c.differ,
        c.differ_first, c.differ_last
    );
    t.check("snapshot: classes", c.classes[Class::VoidLdr as usize] == purple + neutral && c.classes[Class::Valid as usize] == valids && c.classes[Class::Reserved as usize] == zeros);
    t.check("snapshot: the stored signature counts the purple blocks", c.stored_signature == purple);
    t.check("snapshot: read with the signature as stored", c.at_void_signature == purple);
    t.check("snapshot: the block the memory holds otherwise, read other than stored", changed_was_neutral && c.void_mismatch == 1);
    t.check("snapshot: that block alone differs, in the last block row", c.differ == 1 && c.differ_first == rows - 1 && c.differ_last == rows - 1);
    t.check("snapshot: zero blocks read magenta", c.error_other == 0 && c.magenta >= zeros);
    t.check("snapshot: valid blocks read, not magenta", c.valid_magenta == 0 && c.at_valid.iter().any(|s| *s > 0));
    t.check("snapshot: times", c.gpu_us > 0);
    // The frontend's entry: a null memory is refused, and the texture must be the blocks'.
    let device_handle = NmbDevice(device.clone());
    let texture_handle = NmbTexture(texture);
    let mut out = NmbAstcCheck::default();
    // SAFETY: memory holds rows * across * 16 bytes.
    let ok = unsafe { astc_check::nmb_astc_check(&device_handle, &texture_handle, memory.as_ptr(), across, rows, across * 16, &mut out) };
    t.check("snapshot: the frontend's entry gives the same", ok && out.classes == c.classes && out.differ == 1);
    // SAFETY: as above.
    let refused = unsafe { astc_check::nmb_astc_check(&device_handle, &texture_handle, memory.as_ptr(), across + 1, rows, across * 16 + 16, &mut out) };
    t.check("snapshot: blocks not the texture's refused", !refused);
    Ok(())
}

fn main() {
    let device = Device::system_default().expect("device");
    println!("device: {}", device.name());
    if !device.name().starts_with("llvmpipe") {
        println!("not lavapipe: set VK_DRIVER_FILES to lavapipe's ICD");
        std::process::exit(2);
    }
    let mut t = Tally { checks: 0, failed: 0 };
    let parts: [(&str, fn(&Device, &mut Tally) -> Result<(), String>); 3] = [("kernel", kernel), ("start", start), ("snapshot", snapshot)];
    for (name, part) in parts {
        if let Err(why) = part(&device, &mut t) {
            t.check(&format!("{name}: {why}"), false);
        }
    }
    if t.failed > 0 {
        println!("astc check host: {} of {} checks FAILED", t.failed, t.checks);
        std::process::exit(1);
    }
    println!("astc check host: {} checks passed", t.checks);
}
