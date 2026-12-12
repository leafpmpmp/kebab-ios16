//! kebab hj-0005: the runtime's own spares tests, and pools given back through
//! `Spares::give_command_pool` past the bounds.

#[path = "runtime_tests.rs"]
mod spares;

use crate::device::DeviceShared;
use crate::spares::{CommandPool, Spares, COMMAND_BUFFERS, COMMAND_POOLS};
use ash::vk::{self, Handle};
use std::sync::Arc;

fn pool(raw: u64, family: u32) -> CommandPool {
    CommandPool::new(vk::CommandPool::from_raw(raw), family)
}

/// `pool` with `count` primaries made.
fn with_primaries(mut pool: CommandPool, count: u64) -> CommandPool {
    for n in 0..count {
        pool.made(
            vk::CommandBufferLevel::PRIMARY,
            vk::CommandBuffer::from_raw(pool.raw.as_raw() * 1000 + n + 1),
        );
    }
    pool
}

/// Every spare of `family` taken out, newest first.
fn take_all(spares: &Spares, device: &DeviceShared, family: u32) -> Vec<CommandPool> {
    let mut taken = Vec::new();
    while let Some(pool) = spares.command_pool(device, family).expect("taken") {
        taken.push(pool);
    }
    taken
}

#[test]
fn the_spares_of_a_family_are_bounded_and_the_rest_released() {
    let device = DeviceShared::default();
    let spares = Spares::default();
    let bound = COMMAND_POOLS as u64;
    for n in 1..=bound {
        spares.give_command_pool(&device, pool(n, 0), true);
    }
    assert!(device.released().is_empty(), "within the bound, every one kept");
    assert_eq!(device.secondaries_made(), COMMAND_POOLS, "each kept one stocked");
    spares.give_command_pool(&device, pool(100, 0), true);
    assert_eq!(device.released(), vec![100], "past the bound: released");
    assert_eq!(device.secondaries_made(), COMMAND_POOLS, "and not stocked first");
    spares.give_command_pool(&device, pool(101, 1), true);
    assert_eq!(device.released(), vec![100], "another family's spare kept");
    let taken = spares.command_pool(&device, 0).unwrap().expect("a spare");
    assert_eq!(taken.raw.as_raw(), bound, "the newest");
    spares.give_command_pool(&device, pool(102, 0), true);
    assert_eq!(device.released(), vec![100], "room again once one is taken");
    spares.give_command_pool(&device, taken, true);
    assert_eq!(device.released(), vec![100, bound], "full again: the taken one released");
    assert_eq!(take_all(&spares, &device, 0).len(), COMMAND_POOLS);
    assert_eq!(take_all(&spares, &device, 1).len(), 1);
}

#[test]
fn a_pool_that_made_past_the_bound_is_released_with_room_left() {
    let device = DeviceShared::default();
    let spares = Spares::default();
    let large = with_primaries(pool(7, 0), COMMAND_BUFFERS as u64 + 1);
    spares.give_command_pool(&device, large, true);
    assert_eq!(device.released(), vec![7]);
    assert_eq!(device.secondaries_made(), 0);
    // At the bound once stocked: 31 primaries and its secondary.
    let at = with_primaries(pool(8, 0), COMMAND_BUFFERS as u64 - 1);
    spares.give_command_pool(&device, at, true);
    assert_eq!(device.released(), vec![7], "at the bound: kept");
    let back = spares.command_pool(&device, 0).unwrap().expect("kept");
    assert_eq!(back.command_buffers(), COMMAND_BUFFERS);
    // Stocked past it (32 primaries, no secondary): the stocking does not release it; its next
    // giving back does.
    let full = with_primaries(pool(9, 0), COMMAND_BUFFERS as u64);
    spares.give_command_pool(&device, full, true);
    assert_eq!(device.released(), vec![7]);
    let full = spares.command_pool(&device, 0).unwrap().expect("kept");
    assert_eq!(full.command_buffers(), COMMAND_BUFFERS + 1);
    spares.give_command_pool(&device, full, true);
    assert_eq!(device.released(), vec![7, 9]);
}

#[test]
fn an_unsettled_pool_is_kept_and_its_taker_resets_it() {
    let device = DeviceShared::default();
    let spares = Spares::default();
    spares.give_command_pool(&device, with_primaries(pool(5, 0), 3), false);
    assert!(device.released().is_empty());
    let taken = spares.command_pool(&device, 0).unwrap().expect("kept");
    assert_eq!(taken.raw.as_raw(), 5);
    assert_eq!(device.pool_resets(), vec![5]);
    // Past the bound, unsettled, it goes all the same (none of it pending).
    for n in 10..10 + COMMAND_POOLS as u64 {
        spares.give_command_pool(&device, pool(n, 0), true);
    }
    spares.give_command_pool(&device, taken, false);
    assert_eq!(device.released(), vec![5]);
}

#[test]
fn eight_threads_giving_back_keep_no_more_than_the_bound() {
    let device = Arc::new(DeviceShared::default());
    let spares = Arc::new(Spares::default());
    let threads: Vec<_> = (0..8u64)
        .map(|t| {
            let (device, spares) = (Arc::clone(&device), Arc::clone(&spares));
            std::thread::spawn(move || {
                for n in 0..500u64 {
                    let raw = (t + 1) * 10_000 + n;
                    spares.give_command_pool(&device, with_primaries(pool(raw, 0), n % 40), true);
                    if n % 3 == 0 {
                        if let Some(taken) = spares.command_pool(&device, 0).unwrap() {
                            spares.give_command_pool(&device, taken, n % 2 == 0);
                        }
                    }
                }
            })
        })
        .collect();
    for thread in threads {
        thread.join().unwrap();
    }
    let kept = take_all(&spares, &device, 0);
    assert!(kept.len() <= COMMAND_POOLS, "{} kept", kept.len());
    let mut released = device.released();
    assert_eq!(released.len() + kept.len(), 8 * 500, "each pool kept or released");
    released.sort_unstable();
    released.dedup();
    assert_eq!(released.len() + kept.len(), 8 * 500, "none released twice");
    for pool in &kept {
        assert!(pool.command_buffers() <= COMMAND_BUFFERS + 1);
        assert!(!released.contains(&pool.raw.as_raw()), "a kept pool not released");
    }
}
