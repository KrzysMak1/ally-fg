use super::*;
use std::ffi::CString;
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::DirBuilderExt;
use std::process::Command as SystemCommand;
use std::time::Instant;

#[repr(C)]
struct Api {
    submit: unsafe extern "C" fn(
        *const Handle,
        *const PairV1,
        *const u8,
        usize,
        *const u8,
        usize,
        *const u8,
        usize,
        *const u8,
        usize,
    ) -> i32,
    poll: unsafe extern "C" fn(*const Handle, *mut StateInfo) -> i32,
    take: unsafe extern "C" fn(
        *const Handle,
        *const PairV1,
        *mut ResultInfo,
        *mut u8,
        usize,
        *mut u8,
        usize,
    ) -> i32,
    finish: unsafe extern "C" fn(*const Handle, u64) -> i32,
    cancel: unsafe extern "C" fn(*const Handle) -> i32,
}
struct Temp(PathBuf);
impl Temp {
    fn new() -> io::Result<Self> {
        for i in 0..100 {
            let path = std::env::temp_dir().join(format!(
                "ally-rife-cpp-{}-{}-{i}",
                std::process::id(),
                now().unwrap_or(0)
            ));
            match std::fs::DirBuilder::new().mode(0o700).create(&path) {
                Ok(()) => return Ok(Self(path)),
                Err(e) if e.kind() == io::ErrorKind::AlreadyExists => continue,
                Err(e) => return Err(e),
            }
        }
        Err(io::Error::other("private fixture directory collision"))
    }
}
impl Drop for Temp {
    fn drop(&mut self) {
        let _ = std::fs::remove_file(self.0.join("bridge.so"));
        let _ = std::fs::remove_dir(&self.0);
    }
}
struct Library(*mut libc::c_void);
impl Drop for Library {
    fn drop(&mut self) {
        unsafe {
            libc::dlclose(self.0);
        }
    }
}
fn create(mode: u32) -> *mut Handle {
    let config = Config {
        generation: 1,
        admission_deadline: now().unwrap() + 5_000_000_000,
        fixture: mode,
        reserved: 0,
    };
    let mut handle = std::ptr::null_mut();
    assert_eq!(
        unsafe { ally_rife_neutral_create(&config, &mut handle) },
        OK
    );
    assert!(!handle.is_null());
    handle
}
fn cleanup(handle: *mut Handle) {
    unsafe {
        ally_rife_neutral_cancel(handle);
    }
    let until = Instant::now() + Duration::from_secs(8);
    loop {
        let code = unsafe { ally_rife_neutral_destroy(handle) };
        if code == OK {
            return;
        }
        assert_eq!(code, BUSY);
        assert!(Instant::now() < until, "neutral FFI cleanup not proved");
        unsafe {
            ally_rife_neutral_cancel(handle);
        }
        thread::sleep(Duration::from_millis(10));
    }
}
#[test]
fn actual_cpp_ffi_owned_neutral_rife() {
    let temp = Temp::new().unwrap();
    let base = Path::new(env!("CARGO_MANIFEST_DIR"));
    let shared = temp.0.join("bridge.so");
    let status = SystemCommand::new("c++")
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
        ])
        .arg("-I")
        .arg(base.join("include"))
        .arg(base.join("tests/bridge.cpp"))
        .arg("-o")
        .arg(&shared)
        .status()
        .unwrap();
    assert!(status.success());
    let path = CString::new(shared.as_os_str().as_bytes()).unwrap();
    let raw = unsafe { libc::dlopen(path.as_ptr(), libc::RTLD_NOW | libc::RTLD_LOCAL) };
    assert!(!raw.is_null());
    let library = Library(raw);
    let symbol = unsafe { libc::dlsym(library.0, c"run_rife_bridge".as_ptr()) };
    assert!(!symbol.is_null());
    let run: unsafe extern "C" fn(*const Api, *mut Handle, *mut Handle, *mut Handle) -> i32 =
        unsafe { std::mem::transmute(symbol) };
    let api = Api {
        submit: ally_rife_neutral_submit,
        poll: ally_rife_neutral_poll,
        take: ally_rife_neutral_take,
        finish: ally_rife_neutral_finish,
        cancel: ally_rife_neutral_cancel,
    };
    let normal = create(0);
    let slow = create(1);
    let bad = create(2);
    // Actual C++ owns its input/output buffers, calls C ABI and returns
    // after all calls quiesce. Rust harness always cleans each handle.
    let result = unsafe { run(&api, normal, slow, bad) };
    for h in [normal, slow, bad] {
        cleanup(h);
    }
    assert_eq!(result, 0, "C++ fixture failure line");
}
#[test]
fn active_destroy_refused_and_cancel_cleanup() {
    let handle = create(0);
    let until = Instant::now() + Duration::from_secs(5);
    loop {
        let mut state = StateInfo {
            key: PairV1 {
                generation: 0,
                pair: 0,
                first: 0,
                second: 0,
                width: 0,
                height: 0,
                a_pts: 0,
                b_pts: 0,
                deadline: 0,
            },
            phase: 0,
            hardware_verified: 0,
            process_retired: 0,
            reserved: 0,
        };
        let code = unsafe { ally_rife_neutral_poll(handle, &mut state) };
        if code == OK && state.phase == IDLE {
            break;
        }
        assert!(Instant::now() < until, "fixture admission");
        thread::sleep(Duration::from_millis(5));
    }
    assert_eq!(unsafe { ally_rife_neutral_destroy(handle) }, BUSY);
    cleanup(handle);
}
#[test]
fn invalid_config_no_output_or_launch() {
    let config = Config {
        generation: 0,
        admission_deadline: now().unwrap() + 1_000_000_000,
        fixture: 0,
        reserved: 0,
    };
    let mut out = std::ptr::null_mut();
    assert_eq!(
        unsafe { ally_rife_neutral_create(&config, &mut out) },
        INVALID
    );
    assert!(out.is_null());
}

fn state(handle: *mut Handle) -> StateInfo {
    let mut out = StateInfo {
        key: PairV1 {
            generation: 0,
            pair: 0,
            first: 0,
            second: 0,
            width: 0,
            height: 0,
            a_pts: 0,
            b_pts: 0,
            deadline: 0,
        },
        phase: 0,
        hardware_verified: 0,
        process_retired: 0,
        reserved: 0,
    };
    loop {
        let code = unsafe { ally_rife_neutral_poll(handle, &mut out) };
        if code == OK {
            return out;
        }
        assert!(matches!(code, BUSY | EXPIRED));
        thread::sleep(Duration::from_millis(1));
    }
}
fn wait_phase(handle: *mut Handle, phase: u32) {
    let until = Instant::now() + Duration::from_secs(5);
    loop {
        let s = state(handle);
        if s.phase == phase {
            return;
        }
        assert!(
            !matches!(
                s.phase,
                FAILED_PHASE | CANCELED | COMPLETE | CLEANUP_UNKNOWN
            ),
            "unexpected terminal {}",
            s.phase
        );
        assert!(Instant::now() < until, "fixture phase {phase}");
        thread::sleep(Duration::from_millis(5));
    }
}
fn submit_one(handle: *mut Handle, ms: u64) -> PairV1 {
    wait_phase(handle, IDLE);
    let key = PairV1 {
        generation: 1,
        pair: 1,
        first: 7,
        second: 8,
        width: 32,
        height: 18,
        a_pts: 100,
        b_pts: 105,
        deadline: now().unwrap() + ms * 1_000_000,
    };
    let native = vec![7; 32 * 18 * 4];
    let reduced = vec![0; FRAME_BYTES];
    assert_eq!(
        unsafe {
            ally_rife_neutral_submit(
                handle,
                &key,
                native.as_ptr(),
                native.len(),
                native.as_ptr(),
                native.len(),
                reduced.as_ptr(),
                reduced.len(),
                reduced.as_ptr(),
                reduced.len(),
            )
        },
        OK
    );
    key
}
fn blank_info(key: PairV1) -> ResultInfo {
    ResultInfo {
        key,
        model: [0; 32],
        report: [0; 32],
        profile: [0; 32],
        fields: [0; 32],
        source_a: [0; 32],
        source_b: [0; 32],
        flow_bytes: 0,
        mask_bytes: 0,
        hardware_verified: 0,
        reserved: 0,
    }
}
#[test]
fn ready_wrong_identity_cancels_without_writing_outputs() {
    let handle = create(0);
    let key = submit_one(handle, 5000);
    wait_phase(handle, READY);
    let mut wrong = key;
    wrong.second += 1;
    let mut info = blank_info(key);
    let mut flow = vec![0xcc; RIFE_FLOW_BYTES];
    let mut mask = vec![0xcc; RIFE_MASK_BYTES];
    assert_eq!(
        unsafe {
            ally_rife_neutral_take(
                handle,
                &wrong,
                &mut info,
                flow.as_mut_ptr(),
                flow.len(),
                mask.as_mut_ptr(),
                mask.len(),
            )
        },
        INVALID
    );
    assert_eq!(info.flow_bytes, 0);
    assert!(flow.iter().all(|&x| x == 0xcc) && mask.iter().all(|&x| x == 0xcc));
    cleanup(handle);
}
#[test]
fn ready_expiration_and_absent_receipt_never_expose_fields() {
    for mode in [0, 3] {
        let handle = create(mode);
        let key = submit_one(handle, 1800);
        if mode == 0 {
            wait_phase(handle, READY);
        }
        // Missing receipt cannot transition to READY even while matching SA
        // is readable, and an expired previously Ready record is canceled.
        while now().unwrap() < key.deadline {
            if mode == 3 {
                assert_ne!(state(handle).phase, READY);
            }
            thread::sleep(Duration::from_millis(10));
        }
        let mut info = blank_info(key);
        let mut flow = vec![0xcc; RIFE_FLOW_BYTES];
        let mut mask = vec![0xcc; RIFE_MASK_BYTES];
        let code = unsafe {
            ally_rife_neutral_take(
                handle,
                &key,
                &mut info,
                flow.as_mut_ptr(),
                flow.len(),
                mask.as_mut_ptr(),
                mask.len(),
            )
        };
        assert!(matches!(code, EXPIRED | CLOSED | EMPTY | BUSY));
        assert_eq!(info.flow_bytes, 0);
        assert!(flow.iter().all(|&x| x == 0xcc) && mask.iter().all(|&x| x == 0xcc));
        cleanup(handle);
    }
}
#[test]
fn cleanup_pending_keeps_terminal_false_until_explicit_retry() {
    let shared = Arc::new(Shared {
        generation: 1,
        drop_v2: false,
        canceled: AtomicBool::new(false),
        retry: AtomicBool::new(false),
        state: Mutex::new(State {
            phase: PENDING,
            active: None,
            last: None,
            last_dropped: false,
            drop_ack: None,
            ready: None,
            count: 0,
            retired: false,
        }),
    });
    let (tx, rx) = mpsc::sync_channel(1);
    let copy = shared.clone();
    let worker = thread::spawn(move || {
        let mut attempts = 0;
        retry_cleanup(&copy, &rx, FAILED_PHASE, || {
            attempts += 1;
            attempts == 2
        });
        attempts
    });
    let until = Instant::now() + Duration::from_secs(2);
    loop {
        let state = shared.lock();
        if state.phase == CLEANUP_PENDING {
            assert!(!state.retired);
            break;
        }
        drop(state);
        assert!(Instant::now() < until);
        thread::sleep(Duration::from_millis(5));
    }
    shared.retry.store(true, Ordering::Release);
    tx.send(Command::Wake).unwrap();
    assert_eq!(worker.join().unwrap(), 2);
    let state = shared.lock();
    assert_eq!(state.phase, FAILED_PHASE);
    assert!(state.retired);
}

#[test]
fn joined_panic_has_distinct_consuming_destroy_status_after_actual_retirement() {
    let handle = create(0);
    wait_phase(handle, IDLE);
    assert_eq!(unsafe { ally_rife_neutral_cancel(handle) }, OK);
    let until = Instant::now() + Duration::from_secs(5);
    while !state(handle).process_retired.eq(&1) {
        assert!(Instant::now() < until, "actual neutral group retirement");
        thread::sleep(Duration::from_millis(5));
    }
    // Real owner has retired both groups. Inject only a test join failure,
    // preserving the proven retirement state and production worker code.
    let h = unsafe { &*handle };
    let mut slot = h.thread.lock().unwrap();
    let actual = slot.take().unwrap();
    assert!(actual.join().is_ok());
    let injected = thread::spawn(|| panic!("neutral joined-panic fixture"));
    while !injected.is_finished() {
        thread::sleep(Duration::from_millis(1));
    }
    *slot = Some(injected);
    drop(slot);
    assert_eq!(unsafe { ally_rife_neutral_destroy(handle) }, PANIC_CONSUMED);
    // The raw pointer is consumed: deliberately never retry or access it.
}

fn create_drop() -> *mut Handle {
    let config = Config {
        generation: 1,
        admission_deadline: now().unwrap() + 5_000_000_000,
        fixture: 0,
        reserved: 0,
    };
    let mut handle = std::ptr::null_mut();
    assert_eq!(
        unsafe { ally_rife_neutral_create_drop_v2(&config, &mut handle) },
        OK
    );
    handle
}
fn retry_busy(mut f: impl FnMut() -> i32) -> i32 {
    let until = Instant::now() + Duration::from_secs(3);
    loop {
        let code = f();
        if code != BUSY {
            return code;
        }
        assert!(Instant::now() < until);
        thread::sleep(Duration::from_millis(1));
    }
}
fn submit_key(handle: *mut Handle, key: &PairV1) -> i32 {
    let native = vec![7; 32 * 18 * 4];
    let reduced = vec![0; FRAME_BYTES];
    retry_busy(|| unsafe {
        ally_rife_neutral_submit(
            handle,
            key,
            native.as_ptr(),
            native.len(),
            native.as_ptr(),
            native.len(),
            reduced.as_ptr(),
            reduced.len(),
            reduced.as_ptr(),
            reduced.len(),
        )
    })
}
fn blank_ack(key: PairV1) -> DropAckV2 {
    DropAckV2 {
        evidence: blank_info(key),
        version: 0,
        disposition: 0,
        reserved: [0; 2],
    }
}
#[test]
fn actual_drop_v2_two_phase_ack_and_new_nonoverlap_pair() {
    assert_eq!(ally_rife_neutral_drop_api_version(), 2);
    let h = create_drop();
    let key = submit_one(h, 5000);
    wait_phase(h, READY);
    let mut ack = blank_ack(key);
    assert_eq!(
        retry_busy(|| unsafe { ally_rife_neutral_discard_ready_v2(h, &key, &mut ack) }),
        OK
    );
    assert_eq!(ack.version, 2);
    assert_eq!(ack.disposition, 1);
    assert_eq!(ack.reserved, [0; 2]);
    assert_eq!(ack.evidence.key, key);
    assert_eq!(ack.evidence.hardware_verified, 0);
    assert_eq!(ack.evidence.report, [0xaa; 32]);
    assert_eq!(ack.evidence.profile, [0xbb; 32]);
    let expected_hash: Hash = Sha256::digest(vec![7; 32 * 18 * 4]).into();
    assert_eq!(ack.evidence.source_a, expected_hash);
    assert_eq!(ack.evidence.source_b, expected_hash);
    let mut expected_fields = Sha256::new();
    for _ in 0..(RIFE_FLOW_BYTES / 16) {
        for x in [1.0f32, -2.0, 3.0, -4.0] {
            expected_fields.update(x.to_le_bytes());
        }
    }
    for _ in 0..(RIFE_MASK_BYTES / 4) {
        expected_fields.update(0.25f32.to_le_bytes());
    }
    let expected_fields: Hash = expected_fields.finalize().into();
    assert_eq!(ack.evidence.fields, expected_fields);
    wait_phase(h, DROP_ACK_PENDING);
    let mut next = key;
    next.pair = 2;
    next.first = 9;
    next.second = 10;
    next.a_pts = 110;
    next.b_pts = 115;
    next.deadline = now().unwrap() + 5_000_000_000;
    // direct one call expects BUSY even if lock briefly busy; no submission
    let native = vec![7; 32 * 18 * 4];
    let reduced = vec![0; FRAME_BYTES];
    assert_eq!(
        unsafe {
            ally_rife_neutral_submit(
                h,
                &next,
                native.as_ptr(),
                native.len(),
                native.as_ptr(),
                native.len(),
                reduced.as_ptr(),
                reduced.len(),
                reduced.as_ptr(),
                reduced.len(),
            )
        },
        BUSY
    );
    assert_eq!(unsafe { ally_rife_neutral_finish(h, next.deadline) }, BUSY);
    let mut flow = vec![0xcc; RIFE_FLOW_BYTES];
    let mut mask = vec![0xcc; RIFE_MASK_BYTES];
    let mut stale = blank_info(key);
    assert_eq!(
        retry_busy(|| unsafe {
            ally_rife_neutral_take(
                h,
                &key,
                &mut stale,
                flow.as_mut_ptr(),
                flow.len(),
                mask.as_mut_ptr(),
                mask.len(),
            )
        }),
        CLOSED
    );
    assert!(flow.iter().all(|&x| x == 0xcc) && mask.iter().all(|&x| x == 0xcc));
    assert_eq!(stale.flow_bytes, 0);
    assert_eq!(
        retry_busy(|| unsafe { ally_rife_neutral_confirm_drop_v2(h, &ack) }),
        OK
    );
    wait_phase(h, IDLE);
    assert_eq!(
        retry_busy(|| unsafe { ally_rife_neutral_confirm_drop_v2(h, &ack) }),
        EMPTY
    );
    let mut old_anchor = next;
    old_anchor.first = key.second;
    old_anchor.a_pts = key.b_pts;
    assert_eq!(submit_key(h, &old_anchor), INVALID);
    assert_eq!(submit_key(h, &next), OK);
    wait_phase(h, READY);
    let mut info = blank_info(next);
    assert_eq!(
        retry_busy(|| unsafe {
            ally_rife_neutral_take(
                h,
                &next,
                &mut info,
                flow.as_mut_ptr(),
                flow.len(),
                mask.as_mut_ptr(),
                mask.len(),
            )
        }),
        OK
    );
    assert_eq!(info.key, next);
    assert_eq!(
        retry_busy(|| unsafe { ally_rife_neutral_finish(h, now().unwrap() + 5_000_000_000) }),
        OK
    );
    wait_phase(h, COMPLETE);
    assert_eq!(state(h).process_retired, 1);
    cleanup(h);
}
#[test]
fn drop_v2_bad_ack_and_v1_handle_fail_closed() {
    let v1 = create(0);
    let key = submit_one(v1, 5000);
    wait_phase(v1, READY);
    let mut ack = blank_ack(key);
    assert_eq!(
        retry_busy(|| unsafe { ally_rife_neutral_discard_ready_v2(v1, &key, &mut ack) }),
        INVALID
    );
    assert_eq!(ack.version, 0);
    assert_eq!(state(v1).phase, READY);
    cleanup(v1);
    let h = create_drop();
    let key = submit_one(h, 5000);
    wait_phase(h, READY);
    let mut ack = blank_ack(key);
    assert_eq!(
        retry_busy(|| unsafe { ally_rife_neutral_discard_ready_v2(h, &key, &mut ack) }),
        OK
    );
    ack.evidence.fields[0] ^= 1;
    assert_eq!(
        retry_busy(|| unsafe { ally_rife_neutral_confirm_drop_v2(h, &ack) }),
        INVALID
    );
    cleanup(h);
}

#[test]
fn drop_v2_expired_unconfirmed_ack_never_reopens() {
    let h = create_drop();
    let key = submit_one(h, 1800);
    wait_phase(h, READY);
    let mut ack = blank_ack(key);
    assert_eq!(
        retry_busy(|| unsafe { ally_rife_neutral_discard_ready_v2(h, &key, &mut ack) }),
        OK
    );
    wait_phase(h, DROP_ACK_PENDING);
    while now().unwrap() < key.deadline {
        thread::sleep(Duration::from_millis(5));
    }
    let code = retry_busy(|| unsafe { ally_rife_neutral_confirm_drop_v2(h, &ack) });
    assert!(matches!(code, EXPIRED | CLOSED));
    assert_ne!(state(h).phase, IDLE);
    cleanup(h);
}

thread_local! {
    static EXPIRE_FINAL_CONFIRM: std::cell::Cell<bool> = const { std::cell::Cell::new(false) };
}

// Only the invoking test thread can activate this barrier. The worker cannot
// mutate state while this final-confirm call holds the state mutex.
pub(super) fn confirm_before_final_current(key: PairV1) {
    if EXPIRE_FINAL_CONFIRM.get() {
        while now().unwrap() < key.deadline {
            thread::sleep(Duration::from_millis(1));
        }
    }
}

pub(super) fn confirm_before_cancel_unlock(handle: &Handle, state: &State) {
    if EXPIRE_FINAL_CONFIRM.get() {
        // Observe the exact state that a competing submit could acquire as
        // soon as this mutex is released, before request_cancel runs.
        assert_eq!(state.phase, CANCELING);
        assert!(handle.shared.canceled.load(Ordering::Acquire));
        assert!(state.active.is_some());
        assert!(state.drop_ack.is_some());
        assert_eq!(state.count, 0);
        assert!(state.last.is_none());
    }
}

#[test]
fn drop_v2_expiry_during_final_confirm_cannot_publish_idle() {
    let h = create_drop();
    let key = submit_one(h, 3000);
    wait_phase(h, READY);
    let mut ack = blank_ack(key);
    assert_eq!(
        retry_busy(|| unsafe { ally_rife_neutral_discard_ready_v2(h, &key, &mut ack) }),
        OK
    );
    wait_phase(h, DROP_ACK_PENDING);
    EXPIRE_FINAL_CONFIRM.set(true);
    let code = retry_busy(|| unsafe { ally_rife_neutral_confirm_drop_v2(h, &ack) });
    EXPIRE_FINAL_CONFIRM.set(false);
    assert_eq!(code, EXPIRED);
    let next = PairV1 {
        pair: 2,
        first: 9,
        second: 10,
        a_pts: 110,
        b_pts: 115,
        deadline: now().unwrap() + 5_000_000_000,
        ..key
    };
    assert_eq!(submit_key(h, &next), CLOSED);
    assert_ne!(state(h).phase, IDLE);
    cleanup(h);
}
