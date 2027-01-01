#![cfg_attr(all(windows, not(debug_assertions)), windows_subsystem = "windows")]

#[cfg(any(windows, target_os = "linux", test))]
mod motion;

#[cfg(windows)]
mod ort_npu;
#[cfg(windows)]
mod windows_main;

#[cfg(windows)]
fn main() {
    windows_main::main();
}

#[cfg(target_os = "linux")]
mod linux;

#[cfg(target_os = "linux")]
fn main() -> std::process::ExitCode {
    linux::main()
}

#[cfg(not(any(windows, target_os = "linux")))]
compile_error!("Ally FrameGen supports Windows and experimental Linux builds only");
