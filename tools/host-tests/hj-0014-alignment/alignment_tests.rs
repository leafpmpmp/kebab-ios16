// Host test of kebab hj-0014's linear alignment (houji's bridge/NativeLinearAlignment.rs): freedreno's rule for a linear image
// at an explicit layout (fd6_layout.c, fdl6_layout_image: cpp_shift = ffs(cpp) - 1, or of the next power of two; pitchalign 0
// at or below 4 bytes, cpp_shift - 2 above, cpp_shift for others; then fdl_set_pitchalign(pitchalign + 6); base_align 64), as
// read from Turnip's tree. Run with one test thread: the counts are global.

use crate::linear_alignment::{alignment, counts, device_alignment, pitch_alignment, answered_device, answered_format, replaced, BASE};

#[test]
fn pitch_alignment_is_freedreno_s() {
    let table = [(1, 64), (2, 64), (4, 64), (8, 128), (16, 256), (3, 256), (6, 512), (12, 1024)];
    for (bytes, expected) in table {
        assert_eq!(pitch_alignment(bytes), Some(expected), "{bytes}-byte texels");
    }
    assert_eq!(pitch_alignment(0), None);
}

#[test]
fn the_base_is_64_bytes() {
    assert_eq!(BASE, 64);
}

#[test]
fn alignment_takes_the_largest_of_base_pitch_and_runtime() {
    assert_eq!(alignment(4, 16), Some(64));
    assert_eq!(alignment(1, 16), Some(64));
    assert_eq!(alignment(8, 16), Some(128));
    assert_eq!(alignment(16, 16), Some(256));
    assert_eq!(alignment(1, 128), Some(128), "never below the runtime's");
    assert_eq!(alignment(0, 16), None);
}

#[test]
fn the_device_answer_is_four_byte_texels() {
    assert_eq!(device_alignment(16), 64);
    assert_eq!(device_alignment(256), 256);
}

#[test]
fn counts_add_up() {
    let before = counts();
    answered_device();
    answered_device();
    answered_format();
    replaced(100);
    replaced(28);
    let now = counts();
    let delta: Vec<u64> = (0..4).map(|i| now[i] - before[i]).collect();
    assert_eq!(delta, vec![2, 1, 2, 128]);
}
