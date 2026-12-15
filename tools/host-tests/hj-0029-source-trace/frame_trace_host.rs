// kebab hj-0029: hj-0026's host test (tools/host-tests/hj-0026-frame-trace/frame_trace_host.rs) with the watched windows
// (`FrameTrace::force`, `Settings::SOURCE`) checked at its end; hj-0026's checks are unchanged but for the settings' new field.
// kebab hj-0026 host test: the plug-in's NativeFrameTrace.rs through the runtime on lavapipe. Passes are made as the
// plug-in's frontend makes them (the trace's pass, its copies before, the render encoder, its end, the copies after), over
// textures of known contents; every copy's line must measure what the texture held, and the windows, caps, skips, bindings,
// refusals and abandoned command buffers must be written as NativeFrameTrace.rs states. Prints `PASS name` or
// `FAIL name: why` per check and a last line; exits 1 on any failure.
#[path = "frame_trace/NativeFrameTrace.rs"]
mod frame_trace;

use frame_trace::{measure, stats_text, Attachment, FrameTrace, Settings};
use metal2vulkan_runtime::{
    BlitOption, ClearColor, CommandBuffer, CommandBufferStatus, CommandQueue, Device, DeviceOptions, LoadAction,
    Origin, Region, RenderPassDescriptor, ResourceOptions, Size, StorageMode, StoreAction, Texture, TextureDescriptor,
};
use metal2vulkan::metal::{PixelFormat, TextureType, TextureUsage};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

type Lines = Arc<Mutex<Vec<String>>>;

struct Checks {
    failed: u32,
    passed: u32,
}

impl Checks {
    fn check(&mut self, name: &str, ok: bool, why: impl FnOnce() -> String) {
        if ok {
            self.passed += 1;
            println!("PASS {name}");
        } else {
            self.failed += 1;
            println!("FAIL {name}: {}", why());
        }
    }
}

fn texture(device: &Device, format: PixelFormat, w: u64, h: u64, f: impl FnOnce(&mut TextureDescriptor)) -> Texture {
    let mut d = TextureDescriptor::texture_2d(format, w, h, false);
    d.usage = TextureUsage::SHADER_READ | TextureUsage::RENDER_TARGET;
    d.resource_options = ResourceOptions::shared();
    f(&mut d);
    device.new_texture(&d).expect("a texture")
}

fn fill(t: &Texture, level: u64, slice: u64, w: u64, h: u64, row: u64, bytes: &[u8]) {
    t.replace_region(Region { origin: Origin::new(0, 0, 0), size: Size::new(w, h, 1) }, level, slice, bytes, row, 0).expect("filled");
}

fn bgra(c: [u8; 4]) -> [u8; 4] {
    [c[2], c[1], c[0], c[3]]
}

/// A: 16 × 8 BGRA8, columns 0-7 grey 45, 8-15 `662166`, (15, 7) opaque magenta.
fn pattern_a() -> Vec<u8> {
    let mut v = Vec::new();
    for y in 0..8 {
        for x in 0..16 {
            let c = if x == 15 && y == 7 { [255, 0, 255, 255] } else if x < 8 { [45, 45, 45, 255] } else { [102, 33, 102, 255] };
            v.extend_from_slice(&bgra(c));
        }
    }
    v
}

fn ramp(n: usize, f: impl Fn(usize) -> Vec<u8>) -> Vec<u8> {
    (0..n).flat_map(f).collect()
}

fn half(x: f32) -> [u8; 2] {
    // Values used here are exact in half precision.
    let bits: u16 = match x {
        v if v == 0.0 => 0,
        v if v == 0.5 => 0x3800,
        v if v == 1.0 => 0x3c00,
        v if v == 0.25 => 0x3400,
        v if v == -1.0 => 0xbc00,
        v if v == 2.0 => 0x4000,
        _ => panic!("no half for {x}"),
    };
    bits.to_le_bytes()
}

fn wait_idle(trace: &FrameTrace) {
    let began = Instant::now();
    while !trace.idle() && began.elapsed() < Duration::from_secs(20) {
        std::thread::sleep(Duration::from_millis(20));
    }
}

fn start(device: &Device, settings: Settings) -> (Arc<FrameTrace>, Lines) {
    let lines: Lines = Arc::new(Mutex::new(Vec::new()));
    let sink = Arc::clone(&lines);
    let trace = FrameTrace::start(device.clone(), settings, Box::new(move |text: &str| {
        sink.lock().unwrap().extend(text.split('\n').map(str::to_string));
    }));
    (trace, lines)
}

/// The frontend's order for one pass: the trace's pass, the copies before, the render encoder and its end, the copies after.
/// `colors`: each attachment's texture, its key (the plug-in passes its texture handle's address), level, slice, load, clear.
fn pass(trace: &FrameTrace, cb: &CommandBuffer, colors: &[(Texture, u64, u64, u64, LoadAction, [f64; 4])], during: impl FnOnce(u64)) -> u64 {
    let key = cb as *const CommandBuffer as u64;
    let (w, h, s) = {
        let (t, _, level, _, _, _) = &colors[0];
        (t.width() >> level, t.height() >> level, t.sample_count())
    };
    let attachments: Vec<Option<Attachment<'_>>> = colors.iter().map(|(t, k, level, slice, load, clear)| Some(Attachment {
        texture: t,
        key: *k,
        kind: 0,
        level: *level,
        slice: *slice,
        load: match load { LoadAction::DontCare => 0, LoadAction::Load => 1, _ => 2 },
        store: 1,
        clear: *clear,
    })).collect();
    let id = trace.pass(cb, key, [w, h, s], &attachments);
    trace.copies(cb, id, false);
    let mut d = RenderPassDescriptor::new();
    for (i, (t, _, level, slice, load, clear)) in colors.iter().enumerate() {
        let a = &mut d.color_attachments[i];
        a.texture = Some(t.clone());
        a.level = *level;
        a.slice = *slice;
        a.load_action = *load;
        a.store_action = if t.sample_count() > 1 || t.storage_mode() == StorageMode::Memoryless { StoreAction::DontCare } else { StoreAction::Store };
        a.clear_color = ClearColor::new(clear[0], clear[1], clear[2], clear[3]);
    }
    let e = cb.render_command_encoder(&d).expect("a render encoder");
    during(id);
    e.end_encoding().expect("ended");
    trace.copies(cb, id, true);
    id
}

fn commit_wait(cb: &CommandBuffer) -> CommandBufferStatus {
    cb.commit().expect("committed");
    let _ = cb.wait_until_completed_for(Duration::from_secs(20));
    cb.status()
}

fn find<'a>(lines: &'a [String], prefix: &str) -> Vec<&'a String> {
    lines.iter().filter(|l| l.starts_with(prefix)).collect()
}

/// The `T C` line's measure part (after `WxH `).
fn measured(line: &str) -> String {
    line.splitn(8, ' ').nth(7).unwrap_or("").to_string()
}

fn expect(format: u32, bytes: &[u8], w: u64, h: u64) -> String {
    let size = frame_trace::texel_bytes(format).unwrap();
    measure(format, bytes, w, h, w * size).map(|s| stats_text(&s)).unwrap_or_default()
}

fn main() {
    let mut options = DeviceOptions::default();
    options.fresh_textures_read_zero = true;
    let device = Device::system_default_with(&options).expect("a device");
    eprintln!("device: {}", device.name());
    let queue: CommandQueue = device.new_command_queue().expect("a queue");
    let mut c = Checks { failed: 0, passed: 0 };

    // ---- measuring alone ----
    {
        let px = [[45, 45, 45, 255], [102, 33, 102, 255], [255, 0, 255, 255], [255, 255, 255, 128]];
        let bytes: Vec<u8> = px.iter().flat_map(|p| bgra(*p)).collect();
        let s = measure(80, &bytes, 2, 2, 8).unwrap();
        c.check("measure bgra8 counts", s.grey == 2 && s.signature == Some(2) && s.magenta == Some(1)
            && s.signature_box == Some([0, 0, 1, 1]) && s.alpha == [128, 255], || format!("{s:?}"));
        c.check("measure bgra8 grid", s.grid == vec![[45, 45, 45, 255], [102, 33, 102, 255], [255, 0, 255, 255], [255, 255, 255, 128]],
            || format!("{:?}", s.grid));
        // Rows 12 bytes apart for 2 texels of 4 bytes: the padding must not be read as texels.
        let mut padded = vec![0xeeu8; 24];
        padded[0..8].copy_from_slice(&[10, 20, 30, 255, 10, 20, 30, 255]);
        padded[12..20].copy_from_slice(&[10, 20, 30, 255, 10, 20, 30, 255]);
        let s = measure(70, &padded, 2, 2, 12).unwrap();
        c.check("measure row pitch", s.grid.iter().all(|g| *g == [10, 20, 30, 255]), || format!("{:?}", s.grid));
        let h: Vec<u8> = [0.5f32, 1.0, 2.0, -1.0].iter().flat_map(|v| half(*v)).collect();
        let s = measure(115, &h, 1, 1, 8).unwrap();
        c.check("measure half floats", s.grid == vec![[128, 255, 255, 0]], || format!("{:?}", s.grid));
        let v: u32 = 1023 | (512 << 10) | (0 << 20) | (3 << 30);
        let s = measure(90, &v.to_le_bytes(), 1, 1, 4).unwrap();
        let s94 = measure(94, &v.to_le_bytes(), 1, 1, 4).unwrap();
        c.check("measure 10-bit", s.grid == vec![[255, 128, 0, 255]] && s94.grid == vec![[0, 128, 255, 255]],
            || format!("{:?} {:?}", s.grid, s94.grid));
        let s = measure(1, &[0, 64, 128, 255], 4, 1, 4).unwrap();
        c.check("measure a8", s.signature.is_none() && s.grey == 4 && s.alpha == [0, 255] && s.columns == 4,
            || format!("{s:?}"));
        let big: Vec<u8> = ramp(20 * 20, |i| bgra([(i % 20) as u8 * 10, 0, 0, 255]).to_vec());
        let s = measure(80, &big, 20, 20, 80).unwrap();
        c.check("measure 8x8 cells", s.columns == 8 && s.rows == 8 && s.grid[0][0] == 10 && s.grid[7][0] == 185,
            || format!("{:?}", &s.grid[..8]));
        c.check("measure refuses short data", measure(80, &big[..100], 20, 20, 80).is_none(), || "measured".into());
    }

    // ---- window 1: copies of known contents ----
    let settings = Settings {
        start: Duration::ZERO,
        interval: Duration::from_secs(1),
        windows: 3,
        window: Duration::from_secs(2),
        passes: 7,
        bytes: 1 << 20,
        abandon: Duration::from_secs(5),
        journal: 1 << 30,
        forced: 0,
    };
    let (trace, lines) = start(&device, settings);
    let a = texture(&device, PixelFormat::BGRA8Unorm, 16, 8, |_| {});
    let pa = pattern_a();
    fill(&a, 0, 0, 16, 8, 64, &pa);
    let a2 = texture(&device, PixelFormat::RGBA8Unorm, 8, 8, |d| {
        d.texture_type = TextureType::Type2DArray;
        d.array_length = 2;
    });
    let pa2: Vec<u8> = ramp(64, |i| vec![(i * 4) as u8, 200, 7, 255]);
    fill(&a2, 0, 0, 8, 8, 32, &[0u8; 256]);
    fill(&a2, 0, 1, 8, 8, 32, &pa2);
    let m = texture(&device, PixelFormat::BGRA8Unorm, 16, 16, |d| d.mipmap_level_count = 2);
    let pm: Vec<u8> = ramp(64, |i| bgra([9, (i * 3) as u8, 9, 255]).to_vec());
    fill(&m, 0, 0, 16, 16, 64, &[0u8; 1024]);
    fill(&m, 1, 0, 8, 8, 32, &pm);
    let s1 = texture(&device, PixelFormat::RGBA16Float, 4, 4, |d| d.usage = TextureUsage::SHADER_READ);
    let ps1: Vec<u8> = ramp(16, |i| {
        let v = if i < 8 { 0.25 } else { 1.0 };
        [half(v), half(0.5), half(v), half(1.0)].concat()
    });
    fill(&s1, 0, 0, 4, 4, 32, &ps1);
    let s2 = texture(&device, PixelFormat::A8Unorm, 8, 4, |d| d.usage = TextureUsage::SHADER_READ);
    let ps2: Vec<u8> = ramp(32, |i| vec![(i * 8) as u8]);
    fill(&s2, 0, 0, 8, 4, 8, &ps2);
    let s3 = texture(&device, PixelFormat::RGB10A2Unorm, 4, 2, |d| d.usage = TextureUsage::SHADER_READ);
    let ps3: Vec<u8> = ramp(8, |i| ((i as u32 * 100) | (1023 << 10) | (3 << 30)).to_le_bytes().to_vec());
    fill(&s3, 0, 0, 4, 2, 16, &ps3);
    let s4 = texture(&device, PixelFormat::R32Float, 2, 2, |d| d.usage = TextureUsage::SHADER_READ);
    let s5 = texture(&device, PixelFormat::BGRA8Unorm, 2, 2, |d| {
        d.texture_type = TextureType::Type3D;
        d.depth = 2;
        d.usage = TextureUsage::SHADER_READ;
    });
    let ms = texture(&device, PixelFormat::BGRA8Unorm, 8, 8, |d| {
        d.texture_type = TextureType::Type2DMultisample;
        d.sample_count = 4;
        d.usage = TextureUsage::RENDER_TARGET;
        d.resource_options = ResourceOptions::private();
    });
    // The runtime makes no framebuffer-only texture (plain Metal's rule), so that skip is not reached here; a memoryless one is.
    let ml = texture(&device, PixelFormat::BGRA8Unorm, 8, 8, |d| {
        d.usage = TextureUsage::RENDER_TARGET;
        d.resource_options = ResourceOptions::from_raw(0x30).expect("memoryless");
    });
    let shared = device.new_buffer_with_bytes(&(0..512).map(|i| (i % 251) as u8).collect::<Vec<_>>(), ResourceOptions::shared()).unwrap();
    let private = device.new_buffer(256, ResourceOptions::private()).unwrap();
    let white = device.new_buffer_with_bytes(&[255u8; 512], ResourceOptions::shared()).unwrap();

    let cb1 = queue.command_buffer().unwrap();
    let k1 = &cb1 as *const CommandBuffer as u64;
    let p1 = pass(&trace, &cb1, &[(a.clone(), 1, 0, 0, LoadAction::Load, [0.0; 4])], |p| {
        trace.pipeline(p, 7, "R t=1 a pipeline");
        for (i, t) in [&s1, &s2, &s3, &s4, &s5].iter().enumerate() {
            trace.texture(p, 2, i as u32, Some((t, 11 + i as u64, 1 << i)));
        }
        trace.sampler(p, 2, 0, 0x55);
        trace.bytes(p, 2, 0, &[1, 2, 3, 4, 5]);
        trace.buffer(p, 1, 0, Some((&shared, 0xb1)), 16);
        trace.buffer(p, 2, 1, Some((&private, 0xb2)), 0);
        trace.state(p, 0, [0.0, 0.0, 16.0, 8.0, 0.0, 1.0]);
        trace.draw(p, [3, 0, 6, 1, 0, 0, 0, 0]);
        trace.draw(p, [3, 0, 6, 1, 0, 0, 0, 0]);
        trace.offset(p, 1, 0, 32);
        trace.state(p, 2, [0.5, 0.25, 0.0, 1.0, 0.0, 0.0]);
        trace.draw(p, [3, 6, 0, 2, 1, 2, 64, (-3i64) as u64]);
    });
    let p2 = pass(&trace, &cb1, &[(a.clone(), 1, 0, 0, LoadAction::Load, [0.0; 4])], |p| {
        trace.pipeline(p, 7, "R t=1 a pipeline");
        trace.texture(p, 2, 0, Some((&s1, 11, 1)));
        trace.draw(p, [3, 0, 6, 1, 0, 0, 0, 0]);
        trace.pipeline(p, 7, "R t=2 another pipeline");
        trace.draw(p, [3, 0, 6, 1, 0, 0, 0, 0]);
    });
    // The render server's own blit writes A white between passes: the next pass's copy before must see it.
    trace.other_encoder(k1);
    {
        let mut b = cb1.blit_command_encoder().unwrap();
        b.copy_from_buffer_to_texture(&white, 0, 64, 512, Size::new(16, 8, 1), &a, 0, 0, Origin::new(0, 0, 0), BlitOption::None).unwrap();
        b.end_encoding().unwrap();
    }
    let p3 = pass(&trace, &cb1, &[(a.clone(), 1, 0, 0, LoadAction::Load, [0.0; 4])], |_| {});
    let p4 = pass(&trace, &cb1, &[(a2.clone(), 2, 0, 1, LoadAction::Load, [0.0; 4]), (m.clone(), 3, 1, 0, LoadAction::Load, [0.0; 4])], |_| {});
    let st1 = commit_wait(&cb1);
    let cb2 = queue.command_buffer().unwrap();
    let p5 = pass(&trace, &cb2, &[(a.clone(), 1, 0, 0, LoadAction::Clear, [0.4, 0.13, 0.4, 1.0])], |_| {});
    let p6 = pass(&trace, &cb2, &[(ms.clone(), 20, 0, 0, LoadAction::Clear, [0.0; 4])], |_| {});
    let p7 = pass(&trace, &cb2, &[(ml.clone(), 21, 0, 0, LoadAction::Clear, [0.0; 4])], |_| {});
    let p8 = pass(&trace, &cb2, &[(a.clone(), 1, 0, 0, LoadAction::Load, [0.0; 4])], |_| {});
    let st2 = commit_wait(&cb2);
    wait_idle(&trace);
    let l = lines.lock().unwrap().clone();
    // The lines as written, for tools/kebab-frame-trace.py (test.sh reads them back).
    if let Some(path) = std::env::var_os("FRAME_TRACE_LINES") {
        std::fs::write(path, l.join("\n") + "\n").expect("the lines written");
    }
    c.check("window 1 command buffers complete", st1 == CommandBufferStatus::Completed && st2 == CommandBufferStatus::Completed,
        || format!("{st1:?} {st2:?}"));
    c.check("seven passes traced, the eighth past the cap not", [p1, p2, p3, p4, p5, p6, p7].iter().all(|p| *p != 0) && p8 == 0,
        || format!("{:?}", [p1, p2, p3, p4, p5, p6, p7, p8]));
    c.check("one window line", find(&l, "T W ").len() == 1 && find(&l, "T W 1 ").len() == 1, || format!("{:?}", find(&l, "T W")));
    let ca = |prefix: &str| find(&l, prefix).into_iter().map(|x| measured(x)).collect::<Vec<_>>();
    c.check("pass 1: A before, as filled", ca("T C 1.1 before t1 f80 16x8 ") == vec![expect(80, &pa, 16, 8)], || format!("{:?}", ca("T C 1.1 before")));
    c.check("pass 1: A after, unchanged by a pass without draws", ca("T C 1.1 after t1 f80 16x8 ") == vec![expect(80, &pa, 16, 8)],
        || format!("{:?}", ca("T C 1.1 after")));
    c.check("pass 1: A's signature counted", ca("T C 1.1 after")[0].contains("sig=64 mag=1 box=8,0,15,7"), || ca("T C 1.1 after")[0].clone());
    c.check("pass 1: RGBA16Float sampled", ca("T C 1.1 in t2 f115 4x4 ") == vec![expect(115, &ps1, 4, 4)], || format!("{:?}", ca("T C 1.1 in t2")));
    c.check("pass 1: A8 sampled", ca("T C 1.1 in t3 f1 8x4 ") == vec![expect(1, &ps2, 8, 4)], || format!("{:?}", ca("T C 1.1 in t3")));
    c.check("pass 1: RGB10A2 sampled", ca("T C 1.1 in t4 f90 4x2 ") == vec![expect(90, &ps3, 4, 2)], || format!("{:?}", ca("T C 1.1 in t4")));
    c.check("pass 1: unmeasured format and 3D skipped", find(&l, "T S 1.1 in t5 format 55").len() == 1 && find(&l, "T S 1.1 in t6 type 7").len() == 1,
        || format!("{:?}", find(&l, "T S 1.1")));
    c.check("pass 1: texture lines with kinds", find(&l, "T K 1 t2 f115 4x4x1 l1 a1 s1 ty2 sm0 ").len() == 1
        && find(&l, "T K 1 t6 f80 2x2x2 ").iter().any(|x| x.ends_with(" k10")), || format!("{:?}", find(&l, "T K")));
    c.check("pipelines written once each", find(&l, "T R 1 R t=1 a pipeline").len() == 1 && find(&l, "T R 2 R t=2 another pipeline").len() == 1
        && find(&l, "T R ").len() == 2, || format!("{:?}", find(&l, "T R")));
    let d = find(&l, "T D 1.1.");
    c.check("draw lines", d.len() == 3 && d[0].starts_with("T D 1.1.1 r1 pr3 v0+6 i1+0 ft=0:t2,1:t3,2:t4,3:t5,4:t6 vt= fs=0:s1 vp=0,0,16,8,0,1")
        && d[2].starts_with("T D 1.1.3 r1 pr3 x1:6@64 bv-3 i2+1 ") && d[2].ends_with(" bc=0.5,0.25,0,1"), || format!("{d:?}"));
    let expect_v0 = |o: usize| format!("T B 1.1.{} v0 shared b1 o{o} l256 {}", if o == 16 { 1 } else { 3 },
        (o..o + 256).map(|i| format!("{:02x}", (i % 251) as u8)).collect::<String>());
    c.check("bindings at the first draw", find(&l, "T B 1.1.1 ").len() == 3 && l.contains(&expect_v0(16))
        && l.contains(&"T B 1.1.1 f0 bytes l5 0102030405".to_string()) && l.contains(&"T B 1.1.1 f1 private b2 o0".to_string()),
        || format!("{:?}", find(&l, "T B 1.1.1")));
    c.check("no binding line for an unchanged draw", find(&l, "T B 1.1.2 ").is_empty(), || format!("{:?}", find(&l, "T B 1.1.2")));
    c.check("a changed offset written again", find(&l, "T B 1.1.3 ").len() == 1 && l.contains(&expect_v0(32)),
        || format!("{:?}", find(&l, "T B 1.1.3")));
    c.check("pass 2: no copy before (A taken after pass 1), one after", find(&l, "T C 1.2 before").is_empty()
        && find(&l, "T C 1.2 after t1 ").len() == 1, || format!("{:?}", find(&l, "T C 1.2")));
    c.check("pass 2: a sampled texture already taken is not taken again", find(&l, "T C 1.2 in").is_empty(), || format!("{:?}", find(&l, "T C 1.2 in")));
    let whites = vec![255u8; 512];
    c.check("pass 3: after the render server's blit, the copy before sees it", ca("T C 1.3 before t1 f80 16x8 ") == vec![expect(80, &whites, 16, 8)],
        || format!("{:?}", ca("T C 1.3 before")));
    c.check("pass 4: an array slice and a mip level", ca("T C 1.4 before t7 f70 8x8 ") == vec![expect(70, &pa2, 8, 8)]
        && ca("T C 1.4 before t8 f80 8x8 ") == vec![expect(80, &pm, 8, 8)] && find(&l, "T C 1.4 after").len() == 2,
        || format!("{:?}", find(&l, "T C 1.4")));
    c.check("pass 4: attachments described", find(&l, "T P 1.4 cb1 8x8 s1 c0=t7:l0:sl1:L1S1:0.000,0.000,0.000,0.000 c1=t8:l1:sl0:L1S1:").len() == 1,
        || format!("{:?}", find(&l, "T P 1.4")));
    let cleared: Vec<u8> = (0..128).flat_map(|_| bgra([102, 33, 102, 255])).collect();
    c.check("pass 5: a clear, no copy before, the purple after", find(&l, "T C 1.5 before").is_empty()
        && ca("T C 1.5 after t1 f80 16x8 ") == vec![expect(80, &cleared, 16, 8)] && find(&l, "T P 1.5 cb2 ").len() == 1,
        || format!("{:?}", find(&l, "T C 1.5")));
    c.check("pass 6: multisampled skipped", find(&l, "T S 1.6 after t9 multisampled").len() == 1, || format!("{:?}", find(&l, "T S 1.6")));
    c.check("pass 7: memoryless skipped", find(&l, "T S 1.7 after t10 memoryless").len() == 1, || format!("{:?}", find(&l, "T S 1.7")));
    c.check("nothing failed or abandoned", find(&l, "T E").is_empty() && find(&l, "T X").is_empty(), || format!("{:?}", find(&l, "T E")));
    let (pr, why) = trace.progress();
    c.check("progress after window 1", pr == [frame_trace::TRACING, 1, 7, 5, 13, pr[5], 4] && why.is_empty(), || format!("{pr:?} {why:?}"));

    // ---- window 2: the bytes cap; window 3: closed by time, then a refused copy ----
    std::thread::sleep(Duration::from_millis(1100));
    lines.lock().unwrap().clear();
    let big = texture(&device, PixelFormat::BGRA8Unorm, 512, 512, |_| {});
    let cb3 = queue.command_buffer().unwrap();
    let p9 = pass(&trace, &cb3, &[(big.clone(), 30, 0, 0, LoadAction::Load, [0.0; 4])], |_| {});
    let st3 = commit_wait(&cb3);
    std::thread::sleep(Duration::from_millis(2100));
    let cb4 = queue.command_buffer().unwrap();
    let k4 = &cb4 as *const CommandBuffer as u64;
    let a_only: Vec<Option<Attachment<'_>>> = vec![Some(Attachment { texture: &a, key: 1, kind: 0, level: 0, slice: 0, load: 1, store: 1, clear: [0.0; 4] })];
    let p10 = trace.pass(&cb4, k4, [16, 8, 1], &a_only);
    cb4.commit().unwrap();
    trace.copies(&cb4, p10, false);
    let _ = cb4.wait_until_completed_for(Duration::from_secs(20));
    let st4 = cb4.status();
    wait_idle(&trace);
    let l = lines.lock().unwrap().clone();
    c.check("window 2: the copy before within the cap, the copy after past it", p9 != 0 && find(&l, "T C 2.1 before t1 f80 512x512 ").len() == 1
        && find(&l, "T S 2.1 after t1 cap").len() == 1 && st3 == CommandBufferStatus::Completed, || format!("{:?}", find(&l, "T ")));
    c.check("window 3 opened after window 2's time", find(&l, "T W 3 ").len() == 1 && find(&l, "T P 3.1 ").len() == 1, || format!("{:?}", find(&l, "T W")));
    c.check("a refused copy is written, its command buffer whole", find(&l, "T E 3.1 blit encoder").len() == 1
        && st4 == CommandBufferStatus::Completed, || format!("{:?} {st4:?}", find(&l, "T E")));
    // Past the arming interval: still no window.
    std::thread::sleep(Duration::from_millis(1100));
    let (pr, why) = trace.progress();
    c.check("all windows taken: done, no pass traced", pr[0] == frame_trace::DONE && pr[1] == 3 && !trace.due() && why.starts_with("blit encoder"),
        || format!("{pr:?} {why:?}"));
    let cb5 = queue.command_buffer().unwrap();
    let late = trace.pass(&cb5, &cb5 as *const CommandBuffer as u64, [16, 8, 1], &a_only);
    c.check("a pass after the last window is not traced", late == 0, || format!("{late}"));
    drop(cb5);

    // ---- a command buffer whose passes fall in two windows: one record, written once it completes ----
    let (t4, lines4) = start(&device, Settings { interval: Duration::ZERO, window: Duration::from_millis(50), ..settings });
    let cb7 = queue.command_buffer().unwrap();
    let q1 = pass(&t4, &cb7, &[(a.clone(), 1, 0, 0, LoadAction::Load, [0.0; 4])], |_| {});
    std::thread::sleep(Duration::from_millis(120));
    let q2 = pass(&t4, &cb7, &[(a.clone(), 1, 0, 0, LoadAction::Load, [0.0; 4])], |_| {});
    let st7 = commit_wait(&cb7);
    wait_idle(&t4);
    let l = lines4.lock().unwrap().clone();
    c.check("a command buffer in two windows: both passes written with their copies", q1 != 0 && q2 != 0
        && st7 == CommandBufferStatus::Completed && find(&l, "T W 2 ").len() == 1 && find(&l, "T P 1.1 cb1 ").len() == 1
        && find(&l, "T P 2.1 cb1 ").len() == 1 && find(&l, "T C 1.1 after").len() == 1 && find(&l, "T C 2.1 after").len() == 1
        && find(&l, "T X").is_empty() && find(&l, "T E").is_empty(), || format!("{l:?}"));

    // ---- abandoned command buffers; three refusals stop the trace ----
    let (t2, lines2) = start(&device, Settings { abandon: Duration::from_millis(500), ..settings });
    let cb6 = queue.command_buffer().unwrap();
    let p11 = pass(&t2, &cb6, &[(a.clone(), 1, 0, 0, LoadAction::Load, [0.0; 4])], |_| {});
    std::thread::sleep(Duration::from_millis(1700));
    let l = lines2.lock().unwrap().clone();
    c.check("a command buffer not completed is written as such", p11 != 0 && find(&l, "T X 1.1 command buffer not completed").len() == 1
        && find(&l, "T C").is_empty() && t2.idle(), || format!("{l:?}"));
    drop(cb6);
    let (t3, lines3) = start(&device, Settings { interval: Duration::ZERO, windows: 5, ..settings });
    for _ in 0..3 {
        let cb = queue.command_buffer().unwrap();
        let k = &cb as *const CommandBuffer as u64;
        let p = t3.pass(&cb, k, [16, 8, 1], &a_only);
        cb.commit().unwrap();
        t3.copies(&cb, p, false);
        let _ = cb.wait_until_completed_for(Duration::from_secs(20));
        wait_idle(&t3);
    }
    let (pr, _) = t3.progress();
    let l = lines3.lock().unwrap().clone();
    c.check("three refusals stop the trace", pr[0] == frame_trace::STOPPED && !t3.due() && find(&l, "T E ").len() == 3,
        || format!("{pr:?} {:?}", find(&l, "T E")));

    // ---- the journal cap: once that many bytes are written, no pass is traced ----
    let (t5, lines5) = start(&device, Settings { interval: Duration::ZERO, window: Duration::ZERO, journal: 64, ..settings });
    let cb8 = queue.command_buffer().unwrap();
    let r1 = pass(&t5, &cb8, &[(a.clone(), 1, 0, 0, LoadAction::Load, [0.0; 4])], |_| {});
    let _ = commit_wait(&cb8);
    wait_idle(&t5);
    let cb9 = queue.command_buffer().unwrap();
    let r2 = pass(&t5, &cb9, &[(a.clone(), 1, 0, 0, LoadAction::Load, [0.0; 4])], |_| {});
    let _ = commit_wait(&cb9);
    wait_idle(&t5);
    let (pr, why) = t5.progress();
    let l = lines5.lock().unwrap().clone();
    c.check("the journal cap stops the trace", r1 != 0 && r2 == 0 && pr[0] == frame_trace::STOPPED && why == "journal cap"
        && !t5.due() && find(&l, "T W ").len() == 1, || format!("{r1} {r2} {pr:?} {why:?} {:?}", find(&l, "T W")));

    // ---- kebab hj-0029: watched passes (`force`) open windows whatever the arming, at most `forced`; others join an open one ----
    let one = [(a.clone(), 1, 0, 0, LoadAction::Load, [0.0; 4])];
    let (t6, lines6) = start(&device, Settings { window: Duration::from_millis(150), forced: 2, ..Settings::SOURCE });
    let (pr0, _) = t6.progress();
    let due0 = t6.due();
    let cw1 = queue.command_buffer().unwrap();
    let n0 = pass(&t6, &cw1, &one, |_| {});
    t6.force();
    let due1 = t6.due();
    let w1 = pass(&t6, &cw1, &one, |_| {});
    t6.force();   // marked while a window is open: joins it, and the mark goes with it
    let j1 = pass(&t6, &cw1, &one, |_| {});
    let sw1 = commit_wait(&cw1);
    std::thread::sleep(Duration::from_millis(250));
    let cw2 = queue.command_buffer().unwrap();
    let n1 = pass(&t6, &cw2, &one, |_| {});
    let due2 = t6.due();
    t6.force();
    let w2 = pass(&t6, &cw2, &one, |_| {});
    let sw2 = commit_wait(&cw2);
    std::thread::sleep(Duration::from_millis(250));
    let cw3 = queue.command_buffer().unwrap();
    t6.force();
    let w3 = pass(&t6, &cw3, &one, |_| {});   // window 2, past its time, closes; no mark past the cap
    let due3 = t6.due();
    t6.force();
    let due4 = t6.due();
    let _ = commit_wait(&cw3);
    wait_idle(&t6);
    let (pr6, why6) = t6.progress();
    let l6 = lines6.lock().unwrap().clone();
    if let Some(path) = std::env::var_os("FRAME_TRACE_WATCHED_LINES") {
        std::fs::write(path, l6.join("\n") + "\n").expect("the lines written");
    }
    let tw = find(&l6, "T W ");
    c.check("watched: no window by time, nothing due, waiting", !due0 && n0 == 0 && pr0[0] == frame_trace::WAITING,
        || format!("{due0} {n0} {pr0:?}"));
    c.check("watched: a marked pass opens a window at once, written as forced", due1 && w1 != 0 && tw.len() == 2
        && tw[0].starts_with("T W 1 t=") && tw[0].ends_with(" n=1 forced") && find(&l6, "T P 1.1 ").len() == 1, || format!("{w1} {tw:?}"));
    c.check("watched: a pass in an open window joins it", j1 != 0 && find(&l6, "T P 1.2 ").len() == 1 && sw1 == CommandBufferStatus::Completed,
        || format!("{j1} {:?}", find(&l6, "T P")));
    c.check("watched: past its time, an unmarked pass opens none (the mark went with the joining pass)", n1 == 0 && !due2,
        || format!("{n1} {due2}"));
    c.check("watched: a second marked pass opens window 2", w2 != 0 && tw.len() == 2 && tw[1].starts_with("T W 2 t=")
        && tw[1].ends_with(" n=2 forced") && find(&l6, "T P 2.1 ").len() == 1 && sw2 == CommandBufferStatus::Completed, || format!("{w2} {tw:?}"));
    c.check("watched: past the cap, nothing marked, no window; done", !due3 && !due4 && w3 == 0 && pr6[0] == frame_trace::DONE
        && pr6[1] == 2 && why6.is_empty() && find(&l6, "T E").is_empty() && find(&l6, "T X").is_empty(),
        || format!("{due3} {due4} {w3} {pr6:?} {why6:?}"));
    // Timed windows beside forced ones: a forced window takes nothing of the arming.
    let (t7, lines7) = start(&device, Settings { interval: Duration::from_millis(400), windows: 1, window: Duration::from_millis(100),
                                                  forced: 1, ..settings });
    let cm1 = queue.command_buffer().unwrap();
    t7.force();
    let m1 = pass(&t7, &cm1, &one, |_| {});
    std::thread::sleep(Duration::from_millis(180));
    let m2 = pass(&t7, &cm1, &one, |_| {});
    std::thread::sleep(Duration::from_millis(180));
    let m3 = pass(&t7, &cm1, &one, |_| {});
    t7.force();
    let m4 = pass(&t7, &cm1, &one, |_| {});
    let _ = commit_wait(&cm1);
    wait_idle(&t7);
    let (pr7, _) = t7.progress();
    let l7 = lines7.lock().unwrap().clone();
    let tw7 = find(&l7, "T W ");
    c.check("watched beside timed: the forced window first, then the timed one as armed, then none", m1 != 0 && m2 != 0 && m3 == 0
        && m4 == 0 && tw7.len() == 2 && tw7[0].ends_with(" n=1 forced") && tw7[1].ends_with(" n=2") && pr7[0] == frame_trace::DONE
        && pr7[1] == 2, || format!("{:?} {tw7:?} {pr7:?}", [m1, m2, m3, m4]));

    if c.failed == 0 {
        println!("frame trace host: {} checks passed", c.passed);
    } else {
        println!("frame trace host: {} of {} checks FAILED", c.failed, c.passed + c.failed);
        std::process::exit(1);
    }
}
