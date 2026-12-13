// kebab hj-0009 host test: the bridge's linear alignment answers (align.rs, copied out of the patched NativeMetalObjects.rs by
// build.sh) against Turnip's rule for a linear image with an explicit layout, written here as fd6_layout.c has it.
#![allow(dead_code)]

/// The runtime's PrivateCount, as far as the block names it, with two counts it must leave alone.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum PrivateCount {
    GpuCoreCount,
    MaxVertexBuffers,
    DeviceLinearTextureAlignmentBytes,
    LinearTextureAlignmentBytes,
    IosurfaceTextureAlignmentBytes,
    IosurfaceReadOnlyTextureAlignmentBytes,
}

include!("align.rs");

/// fdl6_layout_image() (Mesa, src/freedreno/fdl/fd6_layout.c) for a linear layout given by the caller: whether a row of
/// `pitch` bytes of `cpp`-byte texels is taken. pitchalign starts at 0; a power-of-two texel over 4 bytes takes cpp_shift - 2
/// (the explicit layout skips the "more than necessary" step); another size takes the shift of its next power of two; then
/// fdl_set_pitchalign(pitchalign + 6), and the pitch must be a multiple of 1 << that.
fn turnip_takes(cpp: u64, pitch: u64) -> bool {
    let mut pitchalign: u32 = 0;
    if cpp.is_power_of_two() {
        let cpp_shift = cpp.trailing_zeros();
        if cpp > 4 {
            pitchalign = cpp_shift - 2;
        }
    } else {
        let cpp_shift = (cpp.next_power_of_two()).trailing_zeros();
        pitchalign = cpp_shift;
    }
    pitchalign += 6;
    let a = 1u64 << pitchalign;
    (pitch + a - 1) / a * a == pitch
}

/// The runtime's own answer, Apple's (linear_plan.rs LINEAR_ALIGNMENT).
const RUNTIME: u64 = 16;

fn answer(texel: u64) -> u64 {
    RUNTIME.max(turnip_linear_pitch(texel))
}

fn up(x: u64, a: u64) -> u64 {
    (x + a - 1) / a * a
}

#[test]
fn known_sizes() {
    for (texel, want) in [(1, 64), (2, 64), (4, 64), (8, 128), (16, 256), (3, 256), (6, 512), (12, 1024), (0, 0)] {
        assert_eq!(turnip_linear_pitch(texel), want, "texel {texel}");
    }
}

#[test]
fn smallest_pitch_turnip_takes() {
    // For every texel size and width, rows laid at the answer are taken, and the answer is the smallest power of two that
    // always is: half of it is refused for some width.
    for texel in 1..=32u64 {
        let a = turnip_linear_pitch(texel);
        assert!(a.is_power_of_two() && a >= RUNTIME, "texel {texel}");
        for width in 1..=4096u64 {
            assert!(turnip_takes(texel, up(width * texel, a)), "texel {texel} width {width}");
        }
        let half = a / 2;
        assert!((1..=4096u64).any(|w| !turnip_takes(texel, up(w * texel, half))), "texel {texel}: half of {a} is always taken");
    }
}

#[test]
fn run_120_rows() {
    // The refused rows of run 120: a 1080-pixel RGBA8Unorm row at Apple's 16 bytes is 4320 bytes, refused; at the answer, taken.
    assert!(!turnip_takes(4, up(1080 * 4, RUNTIME)));
    assert!(turnip_takes(4, up(1080 * 4, answer(4))));
    assert_eq!(up(1080 * 4, answer(4)), 4352);
    // The iPhone X's 1125 pixels: A8Unorm, BGRA8Unorm and RGBA16Float.
    for texel in [1u64, 4, 8] {
        assert!(!turnip_takes(texel, up(1125 * texel, RUNTIME)), "texel {texel} at 16");
        assert!(turnip_takes(texel, up(1125 * texel, answer(texel))), "texel {texel} at the answer");
    }
}

#[test]
fn counts() {
    use PrivateCount as C;
    for c in [C::DeviceLinearTextureAlignmentBytes, C::LinearTextureAlignmentBytes, C::IosurfaceTextureAlignmentBytes,
        C::IosurfaceReadOnlyTextureAlignmentBytes]
    {
        assert!(linear_alignment_count(c), "{c:?}");
    }
    for c in [C::GpuCoreCount, C::MaxVertexBuffers] {
        assert!(!linear_alignment_count(c), "{c:?}");
    }
    // The counts name no format: they cover every Metal texel of up to 8 bytes (1, 2, 4, 8), at every width; not 16 bytes.
    for texel in [1u64, 2, 4, 8] {
        assert_eq!(TURNIP_LINEAR_PITCH_ANY % turnip_linear_pitch(texel), 0, "texel {texel}");
        for width in 1..=4096u64 {
            assert!(turnip_takes(texel, up(width * texel, TURNIP_LINEAR_PITCH_ANY)), "texel {texel} width {width}");
        }
    }
    assert!(!turnip_takes(16, up(1125 * 16, TURNIP_LINEAR_PITCH_ANY)));
    assert_eq!(TURNIP_LINEAR_PITCH_ANY, 128);
}
