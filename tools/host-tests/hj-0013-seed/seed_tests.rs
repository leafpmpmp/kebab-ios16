// Host test of kebab hj-0013's seed log (houji's bridge/NativeSurfaceSeed.rs) against the runtime's DirtyPages contract
// (metal2vulkan-runtime's dirty_pages.rs, lifted as it is). A fake surface seed stands in for IOSurface. Run with one test
// thread: the log's counts are global.

use crate::surface_seed::{counts, Seed, SeedLog, PAGE};
use metal2vulkan_runtime::{DirtyPages, DirtyStamp};
use std::num::NonZeroU64;
use std::ops::Range;
use std::sync::atomic::{AtomicBool, AtomicU32, Ordering};
use std::sync::Arc;

/// The fake surface: its seed, how far a bump moves it (1 as IOSurface does; 2 as if another writer let go of a lock in
/// between; 0 as if the unlock left it), and whether a bump's lock is refused.
#[derive(Default)]
struct Surface {
    seed: AtomicU32,
    step: AtomicU32,
    refuse: AtomicBool,
}

#[derive(Clone)]
struct Fake(Arc<Surface>);

impl Seed for Fake {
    fn now(&self) -> u32 {
        self.0.seed.load(Ordering::SeqCst)
    }
    fn bump(&self) -> bool {
        if self.0.refuse.load(Ordering::SeqCst) {
            return false;
        }
        let step = self.0.step.load(Ordering::SeqCst);
        self.0.seed.fetch_add(step, Ordering::SeqCst);
        true
    }
}

fn surface(seed: u32) -> Arc<Surface> {
    let s = Arc::new(Surface::default());
    s.seed.store(seed, Ordering::SeqCst);
    s.step.store(1, Ordering::SeqCst);
    s
}

/// An outside writer's lock let go.
fn outside(s: &Surface) {
    s.seed.fetch_add(1, Ordering::SeqCst);
}

fn w(n: u64) -> NonZeroU64 {
    NonZeroU64::new(n).unwrap()
}

fn changed(log: &SeedLog<Fake>, since: DirtyStamp) -> Vec<Range<u64>> {
    let mut out = Vec::new();
    log.changed(since, &mut out);
    out
}

fn changed_except(log: &SeedLog<Fake>, since: DirtyStamp, writer: NonZeroU64) -> Vec<Range<u64>> {
    let mut out = Vec::new();
    log.changed_except(since, writer, &mut out);
    out
}

const LEN: u64 = 10 * PAGE + 4096; // 11 pages, the last cut short

fn delta(before: [u64; 8]) -> [u64; 8] {
    let now = counts();
    std::array::from_fn(|i| now[i] - before[i])
}

#[test]
fn unwatched_pages_count_as_changed() {
    let s = surface(7);
    let log = SeedLog::new(Fake(s.clone()), LEN);
    let at = log.request();
    assert!(log.wait(at));
    assert_eq!(changed(&log, at), vec![0..LEN], "every page, merged into one run and cut to the length");
}

#[test]
fn a_watched_unchanged_surface_is_skipped() {
    let s = surface(7);
    let log = SeedLog::new(Fake(s.clone()), LEN);
    let _watch = log.watch(0..LEN);
    let at = log.request();
    assert!(log.wait(at));
    assert!(changed(&log, at).is_empty());
    assert!(changed_except(&log, at, w(3)).is_empty());
}

#[test]
fn a_watch_begun_after_the_stamp_counts() {
    let s = surface(7);
    let log = SeedLog::new(Fake(s.clone()), LEN);
    let early = log.request();
    let _watch = log.watch(PAGE..3 * PAGE);
    let mut runs = changed(&log, early);
    runs.sort_by_key(|r| r.start);
    assert_eq!(runs, vec![0..LEN], "watched pages began after the stamp; the rest are unwatched");
    let later = log.request();
    assert_eq!(changed(&log, later), vec![0..PAGE, 3 * PAGE..LEN], "only the unwatched pages");
}

#[test]
fn a_second_watch_keeps_the_first_watch_s_start() {
    let s = surface(7);
    let log = SeedLog::new(Fake(s.clone()), LEN);
    let first = log.watch(0..LEN);
    let at = log.request();
    let second = log.watch(0..LEN);
    assert!(changed(&log, at).is_empty(), "the continuous watch began before the stamp");
    drop(first);
    assert!(changed(&log, at).is_empty(), "still watched");
    drop(second);
    assert_eq!(changed(&log, at), vec![0..LEN], "unwatched again: changed at every stamp");
}

#[test]
fn a_moved_seed_is_every_page() {
    let s = surface(7);
    let before = counts();
    let log = SeedLog::new(Fake(s.clone()), LEN);
    let _watch = log.watch(0..LEN);
    let at = log.request();
    outside(&s);
    assert_eq!(changed(&log, at), vec![0..LEN]);
    assert_eq!(changed_except(&log, at, w(5)), vec![0..LEN], "the consumer's write is no copy's own");
    let next = log.request();
    assert!(changed(&log, next).is_empty(), "seen once, stamped before the next request");
    let d = delta(before);
    assert_eq!((d[0], d[1]), (1, 1), "one log, one move seen");
}

#[test]
fn a_move_before_the_request_is_inside_it() {
    let s = surface(7);
    let log = SeedLog::new(Fake(s.clone()), LEN);
    let _watch = log.watch(0..LEN);
    let first = log.request();
    outside(&s);
    let second = log.request();
    assert_eq!(changed(&log, first), vec![0..LEN]);
    assert!(changed(&log, second).is_empty(), "the write came before the second stamp: a copy synced to it holds it");
}

#[test]
fn the_runtime_s_own_writes_are_left_out_of_its_own_copy() {
    let s = surface(7);
    let before = counts();
    let log = SeedLog::new(Fake(s.clone()), LEN);
    let _watch = log.watch(0..LEN);
    let at = log.request();
    log.wrote_as(0..2 * PAGE, w(1));
    log.wrote_as(0..2 * PAGE, w(1)); // the commit's report, then the completion's
    assert_eq!(s.seed.load(Ordering::SeqCst), 9, "each report moves the seed for other processes");
    assert!(changed_except(&log, at, w(1)).is_empty(), "only its own writes");
    assert_eq!(changed(&log, at), vec![0..2 * PAGE], "another copy sees them");
    assert_eq!(changed_except(&log, at, w(2)), vec![0..2 * PAGE]);
    let d = delta(before);
    assert_eq!((d[1], d[2], d[3]), (0, 2, 0), "two own moves, no move seen, none of another's");
}

#[test]
fn another_writer_s_write_still_counts_for_the_copy_that_wrote_last() {
    let s = surface(7);
    let log = SeedLog::new(Fake(s.clone()), LEN);
    let _watch = log.watch(0..LEN);
    let at = log.request();
    log.wrote_as(PAGE..PAGE + 1, w(2));
    log.wrote_as(PAGE..PAGE + 1, w(1));
    assert_eq!(changed_except(&log, at, w(1)), vec![PAGE..2 * PAGE], "w2 wrote the page since");
    let later = log.request();
    log.wrote_as(PAGE..PAGE + 1, w(1));
    assert!(changed_except(&log, later, w(1)).is_empty(), "w2's write is before the stamp");
}

#[test]
fn the_runtime_s_consumer_writes_count_for_every_copy() {
    let s = surface(7);
    let log = SeedLog::new(Fake(s.clone()), LEN);
    let _watch = log.watch(0..LEN);
    let at = log.request();
    log.wrote(3 * PAGE..4 * PAGE + 1);
    assert_eq!(changed_except(&log, at, w(1)), vec![3 * PAGE..5 * PAGE]);
}

#[test]
fn a_bump_that_meets_another_move_is_every_page() {
    let s = surface(7);
    let before = counts();
    let log = SeedLog::new(Fake(s.clone()), LEN);
    let _watch = log.watch(0..LEN);
    let at = log.request();
    s.step.store(2, Ordering::SeqCst);
    log.wrote_as(0..PAGE, w(1));
    assert_eq!(changed_except(&log, at, w(1)), vec![0..LEN]);
    let d = delta(before);
    assert_eq!((d[2], d[3]), (0, 1));
}

#[test]
fn a_move_not_yet_seen_before_a_bump_is_every_page() {
    let s = surface(7);
    let log = SeedLog::new(Fake(s.clone()), LEN);
    let _watch = log.watch(0..LEN);
    let at = log.request();
    outside(&s);
    log.wrote_as(0..PAGE, w(1));
    assert_eq!(changed_except(&log, at, w(1)), vec![0..LEN], "the outside write must not pass as the log's own move");
}

#[test]
fn an_unseen_move_before_a_flat_bump_is_not_the_log_s_own() {
    // Where the log's lock leaves the seed (a nested lock, say), another writer's move just before it would read as the
    // log's own move by one, but for the look before the bump.
    let s = surface(7);
    let before = counts();
    let log = SeedLog::new(Fake(s.clone()), LEN);
    let _watch = log.watch(0..LEN);
    let at = log.request();
    s.step.store(0, Ordering::SeqCst);
    outside(&s);
    log.wrote_as(0..PAGE, w(1));
    assert_eq!(changed_except(&log, at, w(1)), vec![0..LEN]);
    let d = delta(before);
    assert_eq!((d[1], d[2], d[3], d[4]), (1, 0, 0, 1), "the move seen, the bump flat");
}

#[test]
fn a_flat_or_refused_bump_is_counted_and_keeps_the_log_true() {
    let s = surface(7);
    let before = counts();
    let log = SeedLog::new(Fake(s.clone()), LEN);
    let _watch = log.watch(0..LEN);
    let at = log.request();
    s.step.store(0, Ordering::SeqCst);
    log.wrote_as(0..PAGE, w(1));
    s.refuse.store(true, Ordering::SeqCst);
    log.wrote_as(0..PAGE, w(1));
    assert!(changed_except(&log, at, w(1)).is_empty());
    assert_eq!(changed(&log, at), vec![0..PAGE]);
    outside(&s);
    assert_eq!(changed_except(&log, at, w(1)), vec![0..LEN], "a later move is still seen");
    let d = delta(before);
    assert_eq!((d[2], d[3], d[4], d[5]), (0, 0, 1, 1));
}

#[test]
fn ranges_map_to_their_pages_and_are_cut_to_the_log() {
    let s = surface(7);
    let log = SeedLog::new(Fake(s.clone()), LEN);
    let _watch = log.watch(0..u64::MAX);
    let at = log.request();
    log.wrote_as(PAGE - 1..PAGE + 1, w(4));
    log.wrote_as(LEN - 1..u64::MAX, w(4));
    log.wrote_as(u64::MAX - 1..u64::MAX, w(4));
    log.wrote_as(5 * PAGE..5 * PAGE, w(4));
    assert_eq!(changed(&log, at), vec![0..2 * PAGE, 10 * PAGE..LEN]);
}

#[test]
fn stamps_rise() {
    let s = surface(7);
    let log = SeedLog::new(Fake(s.clone()), LEN);
    let a = log.request();
    log.wrote_as(0..1, w(1));
    let b = log.request();
    assert!(b > a);
}

#[test]
fn a_watch_drops_on_another_thread() {
    let s = surface(7);
    let log = SeedLog::new(Fake(s.clone()), LEN);
    let watch = log.watch(0..LEN);
    let at = log.request();
    std::thread::spawn(move || drop(watch)).join().unwrap();
    assert_eq!(changed(&log, at), vec![0..LEN]);
}
