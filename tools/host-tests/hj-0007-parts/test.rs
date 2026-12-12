// kebab hj-0007 host test: the plug-in's summing of the creation log's per-making split (NativeMetalObjects.rs, the block between
// its "kebab hj-0007 parts" markers, which build.sh copies to parts.rs), against lines in the runtime's own format
// (metal2vulkan-runtime pipeline/creation_log.rs: `split_text` and its test's line, and `Line::made`'s layout).
// MAKING_PARTS and SLOWEST_SPLIT are process-wide and the harness runs tests on threads: each test holds SERIAL and clears both
// first (`reset`), since a longest is a maximum and cannot be read as a difference.
#![allow(dead_code)]
include!("parts.rs");

use std::sync::atomic::Ordering::Relaxed;
use std::sync::Mutex;

// The tests share MAKING_PARTS and SLOWEST_SPLIT: one at a time.
static SERIAL: Mutex<()> = Mutex::new(());

fn words() -> [u64; MAKING_PART_WORDS] {
    std::array::from_fn(|i| MAKING_PARTS[i].load(Relaxed))
}

fn added(before: &[u64; MAKING_PART_WORDS]) -> [u64; MAKING_PART_WORDS] {
    let after = words();
    std::array::from_fn(|i| after[i] - before[i])
}

fn slowest() -> (u64, String) {
    SLOWEST_SPLIT.lock().unwrap().clone()
}

fn reset() {
    for word in &MAKING_PARTS {
        word.store(0, Relaxed);
    }
    *SLOWEST_SPLIT.lock().unwrap() = (0, String::new());
}

#[test]
fn the_runtimes_own_line() {
    let _one = SERIAL.lock().unwrap();
    // creation_log.rs's test: `split_text` of a content part and a fragment shader library made with no record.
    let line = "metal2vulkan: pipeline creation: state 1 (v, f) pipeline 1: made in 6812.4 ms; parts: content 0.3 ms, \
                fragment shader library (made, record missed) 6812.0 ms; largest module 900 words";
    assert_eq!(making_parts(line), [("content", 300), ("fragment shader library (made, record missed)", 6_812_000)]);
    reset();
    let before = words();
    note_making_parts(line, 6_812_400);
    let a = added(&before);
    assert_eq!(&a[3..6], &[1, 6_812_000, 6_812_000], "a shader part with no record");
    assert_eq!(a[17], 300, "content is the rest");
    assert_eq!(a[0] + a[6] + a[8] + a[10] + a[13], 0, "nothing else counted");
    assert_eq!(slowest(), (6_812_400, " fs-6812".to_owned()), "content is under 1 ms");
}

#[test]
fn a_making_linked_from_libraries() {
    let _one = SERIAL.lock().unwrap();
    // `Line::made`: the head, `made in`, `after waiting` where it waited, the split, then `; largest module`, the line's note and
    // the key's fields, which hold ", " and " ms"-free values; the parts in graphics.rs's order.
    let line = "metal2vulkan: pipeline creation: state 7 \"layer, 2\" (vertexShader, fragmentShader) pipeline 3: made in 23.4 ms \
                after waiting 2.0 ms for its turn; parts: content 0.2 ms, record 0.1 ms, turn 2.0 ms, vertex input library (made) \
                0.4 ms, pre-rasterization library (made, record loaded) 12.5 ms, fragment shader library (another caller's) 3.1 ms, \
                fragment output library (made) 0.3 ms, link 6.6 ms, kept 0.1 ms; largest module 1234 words; topology: Triangle, \
                pass: Pass { colors: [B8G8R8A8_UNORM], samples: 1 }";
    let names: Vec<&str> = making_parts(line).iter().map(|(name, _)| *name).collect();
    assert_eq!(names.len(), 9, "{names:?}");
    reset();
    let before = words();
    note_making_parts(line, 23_400);
    let a = added(&before);
    assert_eq!(&a[0..3], &[1, 12_500, 12_500], "pre-rasterization from its record");
    assert_eq!(&a[3..6], &[0, 0, 0], "no record missed");
    assert_eq!(&a[6..8], &[1, 3_100], "the fragment shader part another caller made");
    assert_eq!(&a[8..10], &[2, 700], "vertex input and fragment output");
    assert_eq!(&a[10..13], &[1, 6_600, 6_600], "the link");
    assert_eq!(&a[13..16], &[0, 0, 0], "no whole pipeline");
    assert_eq!(a[16], 2_000, "the turn");
    assert_eq!(a[17], 400, "content, record, kept");
    assert_eq!(slowest(), (23_400, " t2 pr+13 fs~3 k7".to_owned()));
}

#[test]
fn a_whole_pipeline_and_the_slowest_kept() {
    let _one = SERIAL.lock().unwrap();
    let slow = "metal2vulkan: pipeline creation: state 2 (v, f) pipeline 1: made in 15.6 ms; parts: content 0.1 ms, record 0.0 ms, \
                infos 0.2 ms, pipeline (made, record loaded) 15.0 ms, kept 0.1 ms; largest module 400 words";
    let fast = "metal2vulkan: pipeline creation: state 2 (v, f) pipeline 2: made in 4.0 ms; parts: content 0.1 ms, \
                pipeline (made, record missed) 3.8 ms; largest module 400 words";
    reset();
    let before = words();
    note_making_parts(slow, 15_600);
    note_making_parts(fast, 4_000);
    let a = added(&before);
    assert_eq!(&a[13..16], &[2, 18_800, 15_000], "two whole pipelines, the longest kept");
    assert_eq!(a[17], 500, "content, record, infos, kept");
    assert_eq!(slowest(), (15_600, " P+15".to_owned()), "the faster making leaves the slowest's split");
}

#[test]
fn what_follows_the_split_is_not_summed() {
    let _one = SERIAL.lock().unwrap();
    // On MoltenVK the line ends with its own split, `; MoltenVK: <activity> <n>x <ms> ms, ...` (`split`), after `; largest module`:
    // its milliseconds are not parts.
    let line = "metal2vulkan: pipeline creation: state 4 (v, f) pipeline 1: made in 31.0 ms; parts: content 0.2 ms, link 5.0 ms; \
                largest module 800 words; MoltenVK: SPIR-V to MSL 2x 12.5 ms, MSL compile 2x 9.0 ms, pipeline compile 1x 4.0 ms";
    assert_eq!(making_parts(line), [("content", 200), ("link", 5_000)]);
    reset();
    let before = words();
    note_making_parts(line, 31_000);
    let a = added(&before);
    assert_eq!(&a[10..13], &[1, 5_000, 5_000]);
    assert_eq!(a[17], 200, "content alone is the rest");
    assert_eq!(slowest(), (31_000, " k5".to_owned()));
}

#[test]
fn lines_without_a_split_or_with_a_broken_one() {
    let _one = SERIAL.lock().unwrap();
    reset();
    let before = words();
    // MoltenVK's split and no `parts:` (the variable on, no split noted): nothing summed, the slowest still timed.
    note_making_parts("metal2vulkan: pipeline creation: state 1 (v) pipeline 1: failed in 1.5 ms; largest module 3 words", 1_500);
    assert_eq!(slowest(), (1_500, String::new()));
    // A value that is no number ends the split where it is.
    note_making_parts("x: made in 9.0 ms; parts: content 0.5 ms, link nine ms, kept 0.1 ms", 900);
    // An unknown part's name is the rest, its short name `?`.
    note_making_parts("x: made in 9.0 ms; parts: something new (made) 8.0 ms", 9_000);
    let a = added(&before);
    assert_eq!(a[17], 500 + 8_000, "content, then the unknown part");
    assert_eq!(a[10], 0, "the broken link part is not counted");
    assert_eq!(slowest(), (9_000, " ?8".to_owned()));
    // An empty line, a lone marker, a part with no space before its value.
    for text in ["", "; parts: ", "; parts: link6.0 ms", "; parts: link 6.0", "; parts:  ms"] {
        let before = words();
        note_making_parts(text, 0);
        assert_eq!(added(&before), [0; MAKING_PART_WORDS], "{text:?}");
    }
}

#[test]
fn every_part_name_the_runtime_writes() {
    // graphics.rs's notes and libraries.rs's Part::kind, each with every way a part is made.
    let cases = [
        ("content", "c", 7),
        ("record", "rc", 7),
        ("turn", "t", 6),
        ("infos", "i", 7),
        ("kept", "kp", 7),
        ("link", "k", 4),
        ("pipeline (made)", "P", 5),
        ("pipeline (made, record loaded)", "P+", 5),
        ("pipeline (made, record missed)", "P-", 5),
        ("vertex input library (made)", "vi", 3),
        ("vertex input library (another caller's)", "vi~", 2),
        ("pre-rasterization library (made)", "pr", 3),
        ("pre-rasterization library (made, record loaded)", "pr+", 0),
        ("pre-rasterization library (made, record missed)", "pr-", 1),
        ("pre-rasterization library (another caller's)", "pr~", 2),
        ("fragment shader library (made, record loaded)", "fs+", 0),
        ("fragment shader library (made, record missed)", "fs-", 1),
        ("fragment shader library (another caller's)", "fs~", 2),
        ("fragment output library (made)", "fo", 3),
        ("fragment output library (another caller's)", "fo~", 2),
    ];
    for (name, short, slot) in cases {
        assert_eq!(part_kind(name), (short.to_owned(), slot), "{name}");
    }
}
