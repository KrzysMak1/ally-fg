// Included exclusively from the crate's #[cfg(test)] module. This module
// starts the existing neutral mock process, not the production create path.
use super::*;
use std::ffi::CString;
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::DirBuilderExt;

struct Temp(std::path::PathBuf);
impl Temp {
    fn claim(path: std::path::PathBuf) -> std::io::Result<Self> {
        // Exclusive, nonrecursive mkdir. Construct ownership only after
        // success; in particular AlreadyExists must never run cleanup.
        std::fs::DirBuilder::new().mode(0o700).create(&path)?;
        Ok(Self(path))
    }

    fn new() -> std::io::Result<Self> {
        let stamp = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map_err(std::io::Error::other)?
            .as_nanos();
        for attempt in 0..8 {
            let path = std::env::temp_dir().join(format!(
                "ally-afgp-host-test-{}-{stamp}-{attempt}",
                std::process::id()
            ));
            match Self::claim(path) {
                Ok(temp) => return Ok(temp),
                Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => continue,
                Err(error) => return Err(error),
            }
        }
        Err(std::io::Error::new(
            std::io::ErrorKind::AlreadyExists,
            "could not claim a unique private fixture directory",
        ))
    }
}
impl Drop for Temp {
    fn drop(&mut self) {
        // Remove only this fixture's known output and empty directory.
        // Never recursively delete an unexpected child tree.
        let _ = std::fs::remove_file(self.0.join("host_bridge.so"));
        let _ = std::fs::remove_dir(&self.0);
    }
}
struct Library(*mut libc::c_void);
impl Drop for Library {
    fn drop(&mut self) {
        unsafe { libc::dlclose(self.0) };
    }
}

type SubmitFn = unsafe extern "C" fn(*const Handle, u64, u64, u64, *const u8, usize) -> i32;
type PollFn = unsafe extern "C" fn(*const Handle, *mut ResultInfo, *mut u8, usize) -> i32;
type TestFn = unsafe extern "C" fn(*mut Handle, *mut Handle, SubmitFn, PollFn) -> i32;

fn neutral_handle(mode: &str) -> Box<Handle> {
    let mut command = Command::new("python3");
    command.args([
        "-B",
        concat!(env!("CARGO_MANIFEST_DIR"), "/../afgp-async/tests/mock.py"),
        mode,
    ]);
    Box::new(Handle {
        dispatcher: Dispatcher::spawn(command, Duration::from_secs(2)).unwrap(),
    })
}

fn run_cpp_fixture(source: &str, symbol: &std::ffi::CStr) {
    // Only the test process compiles/loads this fixture. No build.rs, no
    // production mock symbol, no alternative runtime provider/model.
    let temp = Temp::new().expect("claim private test fixture directory");
    let shared = temp.0.join("host_bridge.so");
    let status = Command::new("c++")
        .args([
            "-std=c++20",
            "-fPIC",
            "-shared",
            "-pthread",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-pedantic",
            "-fno-exceptions",
            "-ffast-math",
            source,
            "-o",
        ])
        .arg(&shared)
        .status()
        .expect("C++20 compiler for test fixture");
    assert!(status.success(), "C++ host fixture compilation");
    let path = CString::new(shared.as_os_str().as_bytes()).unwrap();
    // SAFETY: this test just built the trusted fixture at this unique path.
    // The exported entry's declared C-compatible signature matches TestFn.
    let raw = unsafe { libc::dlopen(path.as_ptr(), libc::RTLD_NOW | libc::RTLD_LOCAL) };
    assert!(!raw.is_null(), "load test-only host fixture");
    let library = Library(raw);
    let symbol = unsafe { libc::dlsym(library.0, symbol.as_ptr()) };
    assert!(!symbol.is_null(), "resolve only test-only host entry");
    let run: TestFn = unsafe { std::mem::transmute(symbol) };
    let normal = neutral_handle("normal");
    let slow = neutral_handle("slow");
    let (normal, slow) = (Box::into_raw(normal), Box::into_raw(slow));
    // SAFETY: live handles remain exclusively owned here. The C++ fixture
    // owns input/output buffers, calls only the real FFI functions and
    // returns after all calls have quiesced; no handle retained by C++.
    let result = unsafe { run(normal, slow, ally_afgp_submit, ally_afgp_poll) };
    // Always consume handles before asserting test result or unloading DSO.
    let stop_normal = unsafe { ally_afgp_stop(normal) };
    let stop_slow = unsafe { ally_afgp_stop(slow) };
    assert_eq!(stop_normal, OK);
    assert_eq!(stop_slow, OK);
    assert_eq!(result, 0, "C++ fixture assertion line");
}

#[test]
fn actual_ffi_cpp_host_policy_bridge() {
    run_cpp_fixture(
        concat!(env!("CARGO_MANIFEST_DIR"), "/tests/host_bridge.cpp"),
        c"run_host_bridge",
    );
}

#[test]
fn actual_owned_snapshot_adapter_bridge() {
    run_cpp_fixture(
        concat!(env!("CARGO_MANIFEST_DIR"), "/tests/owned_adapter.cpp"),
        c"run_owned_adapter",
    );
}

#[test]
fn existing_fixture_directory_is_not_claimed_or_deleted() {
    use std::os::unix::fs::PermissionsExt;
    // The test creates its own parent and child. No unrelated path is
    // involved or modified, even if a collision occurs.
    let parent = Temp::new().unwrap();
    let mode = std::fs::metadata(&parent.0).unwrap().permissions().mode();
    assert_eq!(mode & 0o077, 0, "private fixture directory");
    let existing = parent.0.join("existing");
    std::fs::DirBuilder::new()
        .mode(0o700)
        .create(&existing)
        .unwrap();
    let sentinel = existing.join("sentinel");
    std::fs::write(&sentinel, b"preserve").unwrap();
    let collision = Temp::claim(existing.clone());
    assert!(matches!(collision, Err(ref e) if e.kind()==std::io::ErrorKind::AlreadyExists));
    assert_eq!(std::fs::read(&sentinel).unwrap(), b"preserve");
    std::fs::remove_file(&sentinel).unwrap();
    std::fs::remove_dir(&existing).unwrap();
}
