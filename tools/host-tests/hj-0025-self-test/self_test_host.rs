//! kebab hj-0025's host test: the plug-in's NativeSelfTest.rs, as it is, on this PC's driver.
//!
//! ```sh
//! self_test_host QUARTZCORE.metallib PACK OUT/selftest.bin        # run(): every case
//! self_test_host --start PACK                                     # start(): once, empty pack, no library on a host
//! ```

#[path = "self_test/NativeSelfTest.rs"]
mod self_test;

use metal2vulkan_runtime::{Device, DeviceOptions};
use std::sync::atomic::Ordering;
use std::time::{Duration, Instant};

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let args: Vec<String> = std::env::args().collect();
    // The plug-in's device options that bear on these draws (hj-0023); the others need Turnip's sysmem.
    let mut options = DeviceOptions::default();
    options.fresh_textures_read_zero = true;
    let device = Device::system_default_with(&options)?;
    eprintln!("device: {}", device.name());
    if args.get(1).map(String::as_str) == Some("--start") {
        static P1: self_test::Progress = self_test::Progress::new();
        static P2: self_test::Progress = self_test::Progress::new();
        let pack: &'static [u8] = Box::leak(std::fs::read(&args[2])?.into_boxed_slice());
        let dir = std::env::temp_dir();
        let first = self_test::start(device.clone(), dir.clone(), pack, Duration::ZERO, &P1);
        let again = self_test::start(device.clone(), dir.clone(), pack, Duration::ZERO, &P1);
        let empty = self_test::start(device.clone(), dir, &[], Duration::ZERO, &P2);
        let began = Instant::now();
        while matches!(P1.state.load(Ordering::Acquire), self_test::WAITING | self_test::DRAWING) && began.elapsed() < Duration::from_secs(20) {
            std::thread::sleep(Duration::from_millis(20));
        }
        println!("start first={first} again={again} empty={empty} state={} empty-state={} why={:?}",
            P1.state.load(Ordering::Acquire), P2.state.load(Ordering::Acquire), P1.why.lock().map(|w| w.clone()).unwrap_or_default());
        return Ok(());
    }
    if args.len() < 4 {
        return Err("usage: self_test_host QUARTZCORE.metallib PACK OUT | --start PACK".into());
    }
    let library = std::fs::read(&args[1])?;
    let pack = std::fs::read(&args[2])?;
    let mut out = std::fs::File::create(&args[3])?;
    let progress = self_test::Progress::new();
    let result = self_test::run(&device, &library, &pack, &mut out, &progress);
    println!("run {:?} cases={} failed={} ms={} bytes={} why={:?}", result.as_ref().err(), progress.cases.load(Ordering::Relaxed),
        progress.failed.load(Ordering::Relaxed), progress.millis.load(Ordering::Relaxed), progress.bytes.load(Ordering::Relaxed),
        progress.why.lock().map(|w| w.clone()).unwrap_or_default());
    Ok(())
}
