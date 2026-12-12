//! kebab hj-0005 host test: metal2vulkan-runtime's spares.rs, compiled alone. The modules below
//! stand in for what it reaches of the runtime; descriptor_arena's two types are the runtime's own.
#![allow(dead_code)]

mod descriptor_arena {
    use ash::vk;
    include!("descriptor_arena_lifted.rs");
}

mod error {
    /// The runtime's error, as far as spares.rs makes one.
    #[derive(Debug)]
    pub struct Error(pub ash::vk::Result);
    pub fn vulkan(result: ash::vk::Result) -> Error {
        Error(result)
    }
}

mod exit_guard {
    /// Never closing, never in a section: the guard as the threads that encode and complete see it.
    pub struct Busy;
    pub fn enter() -> Option<Busy> {
        Some(Busy)
    }
    pub fn in_section() -> bool {
        false
    }
    pub enum Call {
        BeginCommandBuffer,
    }
    pub fn called(_: Call) {}
}

mod release {
    use ash::vk::{self, Handle};
    /// The objects spares.rs releases.
    pub trait Released: Copy {
        fn raw(self) -> u64;
    }
    impl Released for vk::CommandPool {
        fn raw(self) -> u64 {
            self.as_raw()
        }
    }
    impl Released for vk::DescriptorPool {
        fn raw(self) -> u64 {
            self.as_raw() | 1 << 63
        }
    }
    /// # Safety
    /// None: the stand-in only records the release (descriptor pools with the top bit set).
    pub unsafe fn object<T: Released>(device: &crate::device::Vk, object: T) {
        device.released.lock().unwrap().push(object.raw());
    }
}

pub(crate) mod device {
    use ash::vk::{self, Handle};
    use std::sync::atomic::{AtomicU64, AtomicUsize, Ordering};
    use std::sync::{Mutex, MutexGuard};

    pub fn lock<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
        mutex.lock().unwrap()
    }

    /// The device's functions spares.rs calls, recording each.
    #[derive(Default)]
    pub struct Vk {
        pub released: Mutex<Vec<u64>>,
        pub pool_resets: Mutex<Vec<u64>>,
        pub begun: Mutex<Vec<u64>>,
    }
    impl Vk {
        /// # Safety
        /// None: recorded.
        pub unsafe fn reset_command_pool(
            &self,
            pool: vk::CommandPool,
            _: vk::CommandPoolResetFlags,
        ) -> Result<(), vk::Result> {
            self.pool_resets.lock().unwrap().push(pool.as_raw());
            Ok(())
        }
        /// # Safety
        /// None: recorded.
        pub unsafe fn begin_command_buffer(
            &self,
            buffer: vk::CommandBuffer,
            _: &vk::CommandBufferBeginInfo,
        ) -> Result<(), vk::Result> {
            self.begun.lock().unwrap().push(buffer.as_raw());
            Ok(())
        }
        /// # Safety
        /// None.
        pub unsafe fn reset_descriptor_pool(
            &self,
            _: vk::DescriptorPool,
            _: vk::DescriptorPoolResetFlags,
        ) -> Result<(), vk::Result> {
            Ok(())
        }
    }

    #[derive(Default)]
    pub struct Counts {
        pub reset: AtomicUsize,
        pub taken: AtomicUsize,
        pub begun_ahead: AtomicUsize,
    }
    impl Counts {
        pub fn spare_command_pool_reset(&self) {
            self.reset.fetch_add(1, Ordering::Relaxed);
        }
        pub fn spare_command_pool_taken(&self) {
            self.taken.fetch_add(1, Ordering::Relaxed);
        }
        pub fn primary_begun_ahead(&self) {
            self.begun_ahead.fetch_add(1, Ordering::Relaxed);
        }
    }

    /// A device that makes command buffers with fresh handles (from 1 << 32) and records each
    /// making's pool and level.
    pub struct DeviceShared {
        vk: Vk,
        pub counts: Counts,
        next: AtomicU64,
        pub allocated: Mutex<Vec<(u64, vk::CommandBufferLevel)>>,
    }
    impl Default for DeviceShared {
        fn default() -> Self {
            DeviceShared {
                vk: Vk::default(),
                counts: Counts::default(),
                next: AtomicU64::new(1 << 32),
                allocated: Mutex::new(Vec::new()),
            }
        }
    }
    impl DeviceShared {
        pub fn vk(&self) -> &Vk {
            &self.vk
        }
        pub fn allocate_command_buffers(
            &self,
            info: &vk::CommandBufferAllocateInfo,
        ) -> Result<Vec<vk::CommandBuffer>, vk::Result> {
            let mut made = Vec::new();
            for _ in 0..info.command_buffer_count {
                made.push(vk::CommandBuffer::from_raw(
                    self.next.fetch_add(1, Ordering::Relaxed),
                ));
                self.allocated
                    .lock()
                    .unwrap()
                    .push((info.command_pool.as_raw(), info.level));
            }
            Ok(made)
        }
        /// The command pools released, in order.
        pub fn released(&self) -> Vec<u64> {
            self.vk.released.lock().unwrap().clone()
        }
        /// The command pools reset, in order.
        pub fn pool_resets(&self) -> Vec<u64> {
            self.vk.pool_resets.lock().unwrap().clone()
        }
        /// The secondary command buffers made.
        pub fn secondaries_made(&self) -> usize {
            (self.allocated.lock().unwrap().iter())
                .filter(|(_, level)| *level == vk::CommandBufferLevel::SECONDARY)
                .count()
        }
    }
}

#[path = "spares.rs"]
mod spares;

#[cfg(test)]
mod tests;
