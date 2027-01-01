use ally_rs01_controller::{owned::OwnedNeutralSession, FRAME_BYTES};
use ally_rs01_owner::dual::{DualExit, LaunchFailure};
use ally_rs01_receiver::{EvidenceDigests, Hash, PairKey, RetainedPair};
use ally_vulkan_native::{RIFE_FLOW_BYTES, RIFE_MASK_BYTES};
use sha2::{Digest, Sha256};
use std::io;
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{mpsc, Arc, Mutex, MutexGuard};
use std::thread::{self, JoinHandle};
use std::time::Duration;

const OK: i32 = 0;
const BUSY: i32 = 1;
const EMPTY: i32 = 2;
const INVALID: i32 = -1;
const EXPIRED: i32 = -2;
const CLOSED: i32 = -3;
const FAILED: i32 = -4;
const PANIC: i32 = -5;
const PANIC_CONSUMED: i32 = -6;
const MAX_NS: u64 = 30_000_000_000;
const MAX_ADMISSION_NS: u64 = 30_000_000_000;
const ADMITTING: u32 = 1;
const IDLE: u32 = 2;
const COPYING: u32 = 3;
const PENDING: u32 = 4;
const READY: u32 = 5;
const FINISHING: u32 = 6;
const CANCELING: u32 = 7;
const COMPLETE: u32 = 8;
const CANCELED: u32 = 9;
const FAILED_PHASE: u32 = 10;
const CLEANUP_PENDING: u32 = 11;
const CLEANUP_UNKNOWN: u32 = 12;
const DROP_ACK_PENDING: u32 = 13;

#[repr(C)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct PairV1 {
    pub generation: u64,
    pub pair: u64,
    pub first: u64,
    pub second: u64,
    pub width: u32,
    pub height: u32,
    pub a_pts: u64,
    pub b_pts: u64,
    pub deadline: u64,
}
impl From<PairV1> for PairKey {
    fn from(k: PairV1) -> Self {
        Self {
            generation: k.generation,
            pair: k.pair,
            first: k.first,
            second: k.second,
            width: k.width,
            height: k.height,
            a_pts: k.a_pts,
            b_pts: k.b_pts,
            deadline: k.deadline,
        }
    }
}
#[repr(C)]
#[derive(Clone, Copy)]
pub struct Config {
    pub generation: u64,
    pub admission_deadline: u64,
    pub fixture: u32,
    pub reserved: u32,
}
#[repr(C)]
#[derive(Clone, Copy)]
pub struct StateInfo {
    pub key: PairV1,
    pub phase: u32,
    pub hardware_verified: u32,
    pub process_retired: u32,
    pub reserved: u32,
}
#[repr(C)]
#[derive(Clone, Copy, PartialEq, Eq)]
pub struct ResultInfo {
    pub key: PairV1,
    pub model: Hash,
    pub report: Hash,
    pub profile: Hash,
    pub fields: Hash,
    pub source_a: Hash,
    pub source_b: Hash,
    pub flow_bytes: u32,
    pub mask_bytes: u32,
    pub hardware_verified: u32,
    pub reserved: u32,
}
const _: () = assert!(std::mem::size_of::<PairV1>() == 64);
const _: () = assert!(std::mem::size_of::<Config>() == 24);
const _: () = assert!(std::mem::size_of::<StateInfo>() == 80);
const _: () = assert!(std::mem::size_of::<ResultInfo>() == 272);
#[repr(C)]
#[derive(Clone, Copy, PartialEq, Eq)]
pub struct DropAckV2 {
    pub evidence: ResultInfo,
    pub version: u32,
    pub disposition: u32,
    pub reserved: [u32; 2],
}
const _: () = assert!(std::mem::size_of::<DropAckV2>() == 288);

struct Work {
    key: PairV1,
    retained: Arc<RetainedPair>,
    a: Box<[u8]>,
    b: Box<[u8]>,
}
struct Ready {
    info: ResultInfo,
    flow: Box<[u8]>,
    mask: Box<[u8]>,
}
enum Command {
    Pair(Work),
    Finish(u64),
    Wake,
}
struct State {
    phase: u32,
    active: Option<PairV1>,
    last: Option<PairV1>,
    last_dropped: bool,
    drop_ack: Option<DropAckV2>,
    ready: Option<Ready>,
    count: u32,
    retired: bool,
}
struct Shared {
    generation: u64,
    drop_v2: bool,
    canceled: AtomicBool,
    retry: AtomicBool,
    state: Mutex<State>,
}
impl Shared {
    fn lock(&self) -> MutexGuard<'_, State> {
        self.state.lock().unwrap_or_else(|e| e.into_inner())
    }
    fn current(&self, key: PairV1) -> bool {
        !self.canceled.load(Ordering::Acquire) && live(key.deadline, MAX_NS)
    }
    fn invalidate(&self) {
        self.canceled.store(true, Ordering::Release);
        let mut state = self.lock();
        if !matches!(
            state.phase,
            COMPLETE | CANCELED | FAILED_PHASE | CLEANUP_PENDING | CLEANUP_UNKNOWN
        ) {
            state.phase = CANCELING;
        }
        state.ready = None;
        state.drop_ack = None;
        // Keep only small exact identity metadata for cancellation polling.
    }
    fn terminal(&self, phase: u32, retired: bool) {
        let mut state = self.lock();
        state.phase = phase;
        state.ready = None;
        state.drop_ack = None;
        state.retired = retired;
    }
}
pub struct Handle {
    shared: Arc<Shared>,
    tx: mpsc::SyncSender<Command>,
    thread: Mutex<Option<JoinHandle<()>>>,
}

fn now() -> Option<u64> {
    let mut time: libc::timespec = unsafe { std::mem::zeroed() };
    if unsafe { libc::clock_gettime(libc::CLOCK_MONOTONIC, &mut time) } != 0
        || !(0..1_000_000_000).contains(&time.tv_nsec)
    {
        return None;
    }
    u64::try_from(time.tv_sec)
        .ok()?
        .checked_mul(1_000_000_000)?
        .checked_add(time.tv_nsec as u64)
}
fn live(deadline: u64, max: u64) -> bool {
    now()
        .and_then(|n| deadline.checked_sub(n))
        .is_some_and(|d| d > 0 && d <= max)
}
fn valid_key(k: PairV1, generation: u64, last: Option<PairV1>) -> bool {
    if k.generation != generation
        || k.pair == 0
        || k.first == 0
        || k.second <= k.first
        || !(2..=1920).contains(&k.width)
        || !(2..=1080).contains(&k.height)
        || k.a_pts >= k.b_pts
        || k.b_pts == u64::MAX
        || !(2..=250_000_000).contains(&(k.b_pts - k.a_pts))
        || !live(k.deadline, MAX_NS)
    {
        return false;
    }
    if let Some(last) = last {
        if k.pair <= last.pair
            || k.first < last.second
            || (k.width, k.height) != (last.width, last.height)
            || (k.first == last.second && k.a_pts != last.b_pts)
            || (k.first > last.second && k.a_pts <= last.b_pts)
        {
            return false;
        }
    }
    true
}
fn owned(bytes: &[u8]) -> std::result::Result<Box<[u8]>, i32> {
    let mut data = Vec::new();
    data.try_reserve_exact(bytes.len()).map_err(|_| FAILED)?;
    data.extend_from_slice(bytes);
    Ok(data.into_boxed_slice())
}
fn fixture_paths() -> io::Result<(PathBuf, PathBuf, PathBuf, String)> {
    let python = if let Some(path) = std::env::var_os("ALLY_TEST_PYTHON") {
        PathBuf::from(path)
    } else {
        std::env::var_os("PATH")
            .and_then(|paths| {
                std::env::split_paths(&paths)
                    .map(|dir| dir.join("python3"))
                    .find(|p| p.is_absolute() && p.is_file())
            })
            .ok_or_else(|| io::Error::other("Python fixture interpreter missing"))?
    };
    if !python.is_absolute() {
        return Err(io::Error::other("absolute fixture interpreter required"));
    }
    let base = Path::new(env!("CARGO_MANIFEST_DIR")).join("../rs01-controller/tests");
    Ok((
        python,
        base.join("neutral_native.py"),
        base.join("neutral_supervisor.py"),
        std::env::var("PYTHONPATH").unwrap_or_default(),
    ))
}
fn spawn(config: Config) -> std::result::Result<OwnedNeutralSession, Option<LaunchFailure>> {
    let (python, native, supervisor, deps) = fixture_paths().map_err(|_| None)?;
    let (native_mode, supervisor_mode) = match config.fixture {
        0 => ("normal", "normal"),
        1 => ("stall", "normal"),
        2 => ("normal", "status_mismatch"),
        3 => ("normal", "no_receipt"),
        4 => ("normal", "terminal_fail"),
        _ => return Err(None),
    };
    OwnedNeutralSession::spawn(
        &python,
        &native,
        &supervisor,
        &[native_mode],
        &[supervisor_mode, "--dual-owner", &deps],
        config.generation,
        [0xaa; 32],
        config.admission_deadline,
    )
    .map_err(Some)
}
fn retired_both(exit: DualExit) -> bool {
    exit.native.is_some() && exit.supervisor.is_some()
}
// Retain exact failed cleanup owner/session and wait for explicit retry.
// No detached process authority or fake terminal status on a timeout.
fn retry_cleanup(
    shared: &Shared,
    rx: &mpsc::Receiver<Command>,
    terminal: u32,
    mut cleanup: impl FnMut() -> bool,
) {
    shared.invalidate();
    if cleanup() {
        shared.terminal(terminal, true);
        return;
    }
    shared.terminal(CLEANUP_PENDING, false);
    // A prior cancel may have queued one coalesced bounded retry already.
    // Once that bit is consumed, wait for a new explicit cancel request.
    loop {
        if shared.retry.swap(false, Ordering::AcqRel) && cleanup() {
            shared.terminal(terminal, true);
            return;
        }
        match rx.recv_timeout(Duration::from_millis(50)) {
            Ok(_) | Err(mpsc::RecvTimeoutError::Timeout) => (),
            Err(mpsc::RecvTimeoutError::Disconnected) => thread::sleep(Duration::from_millis(50)),
        }
    }
}
fn cleanup_session(
    shared: &Shared,
    rx: &mpsc::Receiver<Command>,
    session: &mut OwnedNeutralSession,
    phase: u32,
) {
    retry_cleanup(shared, rx, phase, || {
        session
            .cancel(Duration::from_secs(2))
            .is_ok_and(retired_both)
    });
}
fn worker(shared: Arc<Shared>, rx: mpsc::Receiver<Command>, config: Config) {
    let mut session = match spawn(config) {
        Ok(session) => session,
        Err(Some(mut failure)) => {
            // A partial launch may have only one or no child; successful
            // retry_cleanup proves no remaining group lease.
            retry_cleanup(&shared, &rx, FAILED_PHASE, || {
                failure.retry_cleanup(Duration::from_secs(2)).is_ok()
            });
            return;
        }
        Err(None) => {
            shared.terminal(FAILED_PHASE, true);
            return;
        }
    };
    if catch_unwind(AssertUnwindSafe(|| run_session(&shared, &rx, &mut session))).is_err() {
        // Retain the exact session across all unexpected event-loop panics.
        cleanup_session(&shared, &rx, &mut session, FAILED_PHASE);
    }
}
fn run_session(shared: &Shared, rx: &mpsc::Receiver<Command>, session: &mut OwnedNeutralSession) {
    let admitted = catch_unwind(AssertUnwindSafe(|| {
        session.admit(|| !shared.canceled.load(Ordering::Acquire))
    }));
    if !matches!(admitted, Ok(Ok(()))) {
        let phase = if shared.canceled.load(Ordering::Acquire) {
            CANCELED
        } else {
            FAILED_PHASE
        };
        cleanup_session(shared, rx, session, phase);
        return;
    }
    {
        let mut state = shared.lock();
        if !shared.canceled.load(Ordering::Acquire) {
            state.phase = IDLE;
        }
    }
    loop {
        if shared.canceled.load(Ordering::Acquire) {
            cleanup_session(shared, rx, session, CANCELED);
            return;
        }
        let expired = {
            let state = shared.lock();
            matches!(state.phase, READY | DROP_ACK_PENDING)
                && state.active.is_some_and(|k| !shared.current(k))
        };
        if expired {
            cleanup_session(shared, rx, session, CANCELED);
            return;
        }
        match rx.recv_timeout(Duration::from_millis(25)) {
            Ok(Command::Pair(work)) => {
                let key = work.key;
                let outcome = catch_unwind(AssertUnwindSafe(|| {
                    let current =
                        |p: &RetainedPair| p.key() == PairKey::from(key) && shared.current(key);
                    let evidence = session
                        .exchange(work.retained.clone(), &work.a, &work.b, current)
                        .map_err(|_| FAILED)?;
                    session
                        .consume(&work.retained, current, |input, _| {
                            ready(
                                key,
                                evidence,
                                input.frame_a,
                                input.frame_b,
                                input.flow,
                                input.mask,
                            )
                        })
                        .map_err(|_| FAILED)?
                }));
                match outcome {
                    Ok(Ok(ready)) => {
                        let mut state = shared.lock();
                        if state.phase == PENDING
                            && state.active == Some(key)
                            && shared.current(key)
                        {
                            state.ready = Some(ready);
                            state.phase = READY;
                            continue;
                        }
                        drop(state);
                        cleanup_session(shared, rx, session, CANCELED);
                        return;
                    }
                    _ => {
                        let phase = if shared.canceled.load(Ordering::Acquire)
                            || !live(key.deadline, MAX_NS)
                        {
                            CANCELED
                        } else {
                            FAILED_PHASE
                        };
                        cleanup_session(shared, rx, session, phase);
                        return;
                    }
                }
            }
            Ok(Command::Finish(deadline)) => {
                let outcome = catch_unwind(AssertUnwindSafe(|| {
                    session.finish(deadline, || !shared.canceled.load(Ordering::Acquire))
                }));
                if let Ok(Ok(exit)) = outcome {
                    if retired_both(exit) {
                        let mut state = shared.lock();
                        let success =
                            !shared.canceled.load(Ordering::Acquire) && live(deadline, MAX_NS);
                        state.phase = if success { COMPLETE } else { CANCELED };
                        state.ready = None;
                        state.active = None;
                        state.retired = true;
                        // If cancellation was already published while this
                        // terminal state was set, never claim completion.
                        if shared.canceled.load(Ordering::Acquire) {
                            state.phase = CANCELED;
                        }
                        return;
                    }
                }
                let phase = if shared.canceled.load(Ordering::Acquire) || !live(deadline, MAX_NS) {
                    CANCELED
                } else {
                    FAILED_PHASE
                };
                cleanup_session(shared, rx, session, phase);
                return;
            }
            Ok(Command::Wake) | Err(mpsc::RecvTimeoutError::Timeout) => (),
            Err(mpsc::RecvTimeoutError::Disconnected) => {
                cleanup_session(shared, rx, session, CANCELED);
                return;
            }
        }
    }
}

fn ready(
    key: PairV1,
    evidence: EvidenceDigests,
    a: &[u8],
    b: &[u8],
    flow: &[u8],
    mask: &[u8],
) -> std::result::Result<Ready, i32> {
    if flow.len() != RIFE_FLOW_BYTES || mask.len() != RIFE_MASK_BYTES {
        return Err(FAILED);
    }
    Ok(Ready {
        info: ResultInfo {
            key,
            model: evidence.model,
            report: evidence.report,
            profile: evidence.profile,
            fields: evidence.fields,
            source_a: Sha256::digest(a).into(),
            source_b: Sha256::digest(b).into(),
            flow_bytes: RIFE_FLOW_BYTES as u32,
            mask_bytes: RIFE_MASK_BYTES as u32,
            hardware_verified: 0,
            reserved: 0,
        },
        flow: owned(flow)?,
        mask: owned(mask)?,
    })
}
fn request_cancel(handle: &Handle) {
    handle.shared.invalidate();
    handle.shared.retry.store(true, Ordering::Release);
    let _ = handle.tx.try_send(Command::Wake);
}
fn guarded(handle: &Handle, f: impl FnOnce() -> i32) -> i32 {
    match catch_unwind(AssertUnwindSafe(f)) {
        Ok(code) => code,
        Err(_) => {
            request_cancel(handle);
            PANIC
        }
    }
}
fn aligned<T>(ptr: *const T) -> bool {
    !ptr.is_null() && ptr.is_aligned()
}
#[no_mangle]
pub extern "C" fn ally_rife_neutral_api_version() -> u32 {
    1
}
#[no_mangle]
pub unsafe extern "C" fn ally_rife_neutral_create(
    config: *const Config,
    out: *mut *mut Handle,
) -> i32 {
    unsafe { create_impl(config, out, false) }
}
#[no_mangle]
pub extern "C" fn ally_rife_neutral_drop_api_version() -> u32 {
    2
}
#[no_mangle]
pub unsafe extern "C" fn ally_rife_neutral_create_drop_v2(
    config: *const Config,
    out: *mut *mut Handle,
) -> i32 {
    unsafe { create_impl(config, out, true) }
}
unsafe fn create_impl(config: *const Config, out: *mut *mut Handle, drop_v2: bool) -> i32 {
    if !aligned(config) || !aligned(out) {
        return INVALID;
    }
    let Some(c) = range(config as usize, std::mem::size_of::<Config>()) else {
        return INVALID;
    };
    let Some(o) = range(out as usize, std::mem::size_of::<*mut Handle>()) else {
        return INVALID;
    };
    if !disjoint(c, o) {
        return INVALID;
    }
    match catch_unwind(AssertUnwindSafe(|| {
        let config = unsafe { *config };
        if config.generation == 0
            || config.fixture > 4
            || config.reserved != 0
            || !live(config.admission_deadline, MAX_ADMISSION_NS)
        {
            return INVALID;
        }
        let shared = Arc::new(Shared {
            generation: config.generation,
            drop_v2,
            canceled: AtomicBool::new(false),
            retry: AtomicBool::new(false),
            state: Mutex::new(State {
                phase: ADMITTING,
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
        let handle = Box::new(Handle {
            shared,
            tx,
            thread: Mutex::new(None),
        });
        let thread = match thread::Builder::new()
            .name("ally-rife-neutral".into())
            .spawn(move || {
                let report = copy.clone();
                // An unexpected startup/worker panic must never masquerade as
                // retired. Normal transport panics are handled with the session
                // still owned inside worker.
                if catch_unwind(AssertUnwindSafe(|| worker(copy, rx, config))).is_err() {
                    report.invalidate();
                    report.terminal(CLEANUP_UNKNOWN, false);
                }
            }) {
            Ok(thread) => thread,
            Err(_) => return FAILED,
        };
        *handle.thread.lock().unwrap_or_else(|e| e.into_inner()) = Some(thread);
        unsafe {
            out.write(Box::into_raw(handle));
        }
        OK
    })) {
        Ok(code) => code,
        Err(_) => PANIC,
    }
}
#[no_mangle]
pub unsafe extern "C" fn ally_rife_neutral_submit(
    handle: *const Handle,
    key: *const PairV1,
    a: *const u8,
    a_bytes: usize,
    b: *const u8,
    b_bytes: usize,
    reduced_a: *const u8,
    reduced_a_bytes: usize,
    reduced_b: *const u8,
    reduced_b_bytes: usize,
) -> i32 {
    if !aligned(handle)
        || !aligned(key)
        || a.is_null()
        || b.is_null()
        || reduced_a.is_null()
        || reduced_b.is_null()
    {
        return INVALID;
    }
    let Some(h) = range(handle as usize, std::mem::size_of::<Handle>()) else {
        return INVALID;
    };
    let Some(k) = range(key as usize, std::mem::size_of::<PairV1>()) else {
        return INVALID;
    };
    if !disjoint(h, k) {
        return INVALID;
    }
    for (ptr, len) in [
        (a, a_bytes),
        (b, b_bytes),
        (reduced_a, reduced_a_bytes),
        (reduced_b, reduced_b_bytes),
    ] {
        let Some(r) = range(ptr as usize, len) else {
            return INVALID;
        };
        if !disjoint(h, r) {
            return INVALID;
        }
    }
    let handle = unsafe { &*handle };
    guarded(handle, || {
        let key = unsafe { *key };
        let size = match (key.width as usize)
            .checked_mul(key.height as usize)
            .and_then(|n| n.checked_mul(4))
        {
            Some(n) => n,
            None => return INVALID,
        };
        if a_bytes != size
            || b_bytes != size
            || reduced_a_bytes != FRAME_BYTES
            || reduced_b_bytes != FRAME_BYTES
        {
            return INVALID;
        }
        {
            let Ok(mut state) = handle.shared.state.try_lock() else {
                return BUSY;
            };
            if state.phase != IDLE {
                return if matches!(
                    state.phase,
                    ADMITTING | COPYING | PENDING | READY | FINISHING | DROP_ACK_PENDING
                ) {
                    BUSY
                } else {
                    CLOSED
                };
            }
            if handle.shared.canceled.load(Ordering::Acquire) {
                return CLOSED;
            }
            if state.count >= 32
                || !valid_key(key, handle.shared.generation, state.last)
                || (state.last_dropped && state.last.is_some_and(|last| key.first <= last.second))
            {
                return INVALID;
            }
            state.phase = COPYING;
            state.active = Some(key);
        }
        // Caller promises valid readable regions for exact bounded lengths,
        // immutable during this call; never retain a foreign pointer.
        let copied = (|| {
            let a = owned(unsafe { std::slice::from_raw_parts(a, a_bytes) })?;
            let b = owned(unsafe { std::slice::from_raw_parts(b, b_bytes) })?;
            let ra = owned(unsafe { std::slice::from_raw_parts(reduced_a, reduced_a_bytes) })?;
            let rb = owned(unsafe { std::slice::from_raw_parts(reduced_b, reduced_b_bytes) })?;
            let retained = Arc::new(RetainedPair::new(key.into(), a, b).map_err(|_| INVALID)?);
            Ok::<_, i32>(Work {
                key,
                retained,
                a: ra,
                b: rb,
            })
        })();
        let work = match copied {
            Ok(work) => work,
            Err(code) => {
                request_cancel(handle);
                return code;
            }
        };
        let mut state = handle.shared.lock();
        if state.phase != COPYING || state.active != Some(key) || !handle.shared.current(key) {
            drop(state);
            request_cancel(handle);
            return EXPIRED;
        }
        state.phase = PENDING;
        if handle.tx.try_send(Command::Pair(work)).is_err() {
            drop(state);
            request_cancel(handle);
            return FAILED;
        }
        OK
    })
}
#[no_mangle]
pub unsafe extern "C" fn ally_rife_neutral_poll(handle: *const Handle, out: *mut StateInfo) -> i32 {
    if !aligned(handle) || !aligned(out) {
        return INVALID;
    }
    let Some(h) = range(handle as usize, std::mem::size_of::<Handle>()) else {
        return INVALID;
    };
    let Some(o) = range(out as usize, std::mem::size_of::<StateInfo>()) else {
        return INVALID;
    };
    if !disjoint(h, o) {
        return INVALID;
    }
    let handle = unsafe { &*handle };
    guarded(handle, || {
        let Ok(state) = handle.shared.state.try_lock() else {
            return BUSY;
        };
        if matches!(state.phase, READY | DROP_ACK_PENDING)
            && state.active.is_some_and(|k| !handle.shared.current(k))
        {
            drop(state);
            request_cancel(handle);
            return EXPIRED;
        }
        let value = StateInfo {
            key: state.active.or(state.last).unwrap_or(PairV1 {
                generation: handle.shared.generation,
                pair: 0,
                first: 0,
                second: 0,
                width: 0,
                height: 0,
                a_pts: 0,
                b_pts: 0,
                deadline: 0,
            }),
            phase: state.phase,
            hardware_verified: 0,
            process_retired: u32::from(state.retired),
            reserved: 0,
        };
        unsafe {
            out.write(value);
        }
        OK
    })
}
fn range(ptr: usize, len: usize) -> Option<(usize, usize)> {
    Some((ptr, ptr.checked_add(len)?))
}
fn disjoint(a: (usize, usize), b: (usize, usize)) -> bool {
    a.1 <= b.0 || b.1 <= a.0
}
#[no_mangle]
pub unsafe extern "C" fn ally_rife_neutral_take(
    handle: *const Handle,
    key: *const PairV1,
    out: *mut ResultInfo,
    flow: *mut u8,
    flow_bytes: usize,
    mask: *mut u8,
    mask_bytes: usize,
) -> i32 {
    if !aligned(handle)
        || !aligned(key)
        || !aligned(out)
        || flow.is_null()
        || mask.is_null()
        || flow_bytes != RIFE_FLOW_BYTES
        || mask_bytes != RIFE_MASK_BYTES
    {
        return INVALID;
    }
    let Some(f) = range(flow as usize, flow_bytes) else {
        return INVALID;
    };
    let Some(m) = range(mask as usize, mask_bytes) else {
        return INVALID;
    };
    let Some(o) = range(out as usize, std::mem::size_of::<ResultInfo>()) else {
        return INVALID;
    };
    let Some(k) = range(key as usize, std::mem::size_of::<PairV1>()) else {
        return INVALID;
    };
    let Some(h) = range(handle as usize, std::mem::size_of::<Handle>()) else {
        return INVALID;
    };
    if !disjoint(h, f) || !disjoint(h, m) || !disjoint(h, o) || !disjoint(h, k) {
        return INVALID;
    }
    if !disjoint(f, m)
        || !disjoint(f, o)
        || !disjoint(m, o)
        || !disjoint(f, k)
        || !disjoint(m, k)
        || !disjoint(o, k)
    {
        return INVALID;
    }
    let handle = unsafe { &*handle };
    guarded(handle, || {
        let expected = unsafe { *key };
        let Ok(mut state) = handle.shared.state.try_lock() else {
            return BUSY;
        };
        if state.phase != READY {
            return if matches!(state.phase, ADMITTING | COPYING | PENDING | IDLE) {
                EMPTY
            } else {
                CLOSED
            };
        }
        let Some(ready) = state.ready.as_ref() else {
            return FAILED;
        };
        if ready.info.key != expected || state.active != Some(expected) {
            drop(state);
            request_cancel(handle);
            return INVALID;
        }
        if !handle.shared.current(expected) {
            drop(state);
            request_cancel(handle);
            return EXPIRED;
        }
        // State lock serializes take against cancel. Foreign output memory
        // is exclusively caller-owned until the call returns.
        unsafe {
            std::ptr::copy_nonoverlapping(ready.flow.as_ptr(), flow, flow_bytes);
            std::ptr::copy_nonoverlapping(ready.mask.as_ptr(), mask, mask_bytes);
        }
        if !handle.shared.current(expected) {
            // Deadline/cancel during copy: no success metadata, scrub the
            // caller's two output regions before returning EXPIRED.
            unsafe {
                std::ptr::write_bytes(flow, 0, flow_bytes);
                std::ptr::write_bytes(mask, 0, mask_bytes);
            }
            drop(state);
            request_cancel(handle);
            return EXPIRED;
        }
        unsafe {
            out.write(ready.info);
        }
        state.last = Some(expected);
        state.last_dropped = false;
        state.active = None;
        state.ready = None;
        state.count += 1;
        state.phase = IDLE;
        OK
    })
}

// Versioned neutral-only two-step discard: existing exact native/controller
// receipt is already consumed into READY. Never copy stale field bytes to
// the outer owner. Stay non-idle until exact outer acknowledgement.
#[no_mangle]
pub unsafe extern "C" fn ally_rife_neutral_discard_ready_v2(
    handle: *const Handle,
    key: *const PairV1,
    out: *mut DropAckV2,
) -> i32 {
    if !aligned(handle) || !aligned(key) || !aligned(out) {
        return INVALID;
    }
    let (Some(h), Some(k), Some(o)) = (
        range(handle as usize, std::mem::size_of::<Handle>()),
        range(key as usize, std::mem::size_of::<PairV1>()),
        range(out as usize, std::mem::size_of::<DropAckV2>()),
    ) else {
        return INVALID;
    };
    if !disjoint(h, k) || !disjoint(h, o) || !disjoint(k, o) {
        return INVALID;
    }
    let handle = unsafe { &*handle };
    guarded(handle, || {
        if !handle.shared.drop_v2 {
            return INVALID;
        }
        let expected = unsafe { *key };
        let Ok(mut state) = handle.shared.state.try_lock() else {
            return BUSY;
        };
        if state.phase != READY {
            return if matches!(
                state.phase,
                ADMITTING | COPYING | PENDING | IDLE | DROP_ACK_PENDING
            ) {
                EMPTY
            } else {
                CLOSED
            };
        }
        let Some(ready) = state.ready.as_ref() else {
            drop(state);
            request_cancel(handle);
            return FAILED;
        };
        if state.active != Some(expected) || ready.info.key != expected {
            drop(state);
            request_cancel(handle);
            return INVALID;
        }
        if !handle.shared.current(expected) {
            drop(state);
            request_cancel(handle);
            return EXPIRED;
        }
        let mut hash = Sha256::new();
        hash.update(&ready.flow);
        hash.update(&ready.mask);
        let digest: Hash = hash.finalize().into();
        if digest != ready.info.fields
            || ready.info.hardware_verified != 0
            || ready.info.reserved != 0
            || ready.flow.len() != RIFE_FLOW_BYTES
            || ready.mask.len() != RIFE_MASK_BYTES
            || ready.info.flow_bytes != RIFE_FLOW_BYTES as u32
            || ready.info.mask_bytes != RIFE_MASK_BYTES as u32
        {
            drop(state);
            request_cancel(handle);
            return FAILED;
        }
        if !handle.shared.current(expected) {
            drop(state);
            request_cancel(handle);
            return EXPIRED;
        }
        let ack = DropAckV2 {
            evidence: ready.info,
            version: 2,
            disposition: 1,
            reserved: [0; 2],
        };
        state.ready = None;
        state.drop_ack = Some(ack);
        state.phase = DROP_ACK_PENDING;
        if !handle.shared.current(expected) {
            drop(state);
            request_cancel(handle);
            return EXPIRED;
        }
        unsafe {
            out.write(ack);
        }
        OK
    })
}
#[no_mangle]
pub unsafe extern "C" fn ally_rife_neutral_confirm_drop_v2(
    handle: *const Handle,
    ack: *const DropAckV2,
) -> i32 {
    if !aligned(handle) || !aligned(ack) {
        return INVALID;
    }
    let (Some(h), Some(a)) = (
        range(handle as usize, std::mem::size_of::<Handle>()),
        range(ack as usize, std::mem::size_of::<DropAckV2>()),
    ) else {
        return INVALID;
    };
    if !disjoint(h, a) {
        return INVALID;
    }
    let handle = unsafe { &*handle };
    guarded(handle, || {
        if !handle.shared.drop_v2 {
            return INVALID;
        }
        let supplied = unsafe { *ack };
        let key = supplied.evidence.key;
        let Ok(mut state) = handle.shared.state.try_lock() else {
            return BUSY;
        };
        if state.phase != DROP_ACK_PENDING {
            return if matches!(state.phase, ADMITTING | COPYING | PENDING | READY | IDLE) {
                EMPTY
            } else {
                CLOSED
            };
        }
        if state.active != Some(key) || state.drop_ack != Some(supplied) {
            handle.shared.canceled.store(true, Ordering::Release);
            state.phase = CANCELING;
            drop(state);
            request_cancel(handle);
            return INVALID;
        }
        if !handle.shared.current(key) {
            handle.shared.canceled.store(true, Ordering::Release);
            state.phase = CANCELING;
            drop(state);
            request_cancel(handle);
            return EXPIRED;
        }
        #[cfg(test)]
        tests::confirm_before_final_current(key);
        // Commit the new Idle state only after the final current check.
        // On refusal, publish cancellation under this same lock before
        // cleanup can unlock: no next submit or confirmation can overtake it.
        if !handle.shared.current(key) {
            handle.shared.canceled.store(true, Ordering::Release);
            state.phase = CANCELING;
            #[cfg(test)]
            tests::confirm_before_cancel_unlock(handle, &state);
            drop(state);
            request_cancel(handle);
            return EXPIRED;
        }
        state.last = Some(key);
        state.last_dropped = true;
        state.active = None;
        state.drop_ack = None;
        state.count += 1;
        state.phase = IDLE;
        OK
    })
}
#[no_mangle]
pub unsafe extern "C" fn ally_rife_neutral_finish(handle: *const Handle, deadline: u64) -> i32 {
    if !aligned(handle) {
        return INVALID;
    }
    let handle = unsafe { &*handle };
    guarded(handle, || {
        if !live(deadline, MAX_NS) {
            return INVALID;
        }
        let Ok(mut state) = handle.shared.state.try_lock() else {
            return BUSY;
        };
        if state.phase != IDLE {
            return if matches!(
                state.phase,
                ADMITTING | COPYING | PENDING | READY | FINISHING | DROP_ACK_PENDING
            ) {
                BUSY
            } else {
                CLOSED
            };
        }
        if state.count == 0 || handle.shared.canceled.load(Ordering::Acquire) {
            return INVALID;
        }
        state.phase = FINISHING;
        if handle.tx.try_send(Command::Finish(deadline)).is_err() {
            drop(state);
            request_cancel(handle);
            return FAILED;
        }
        OK
    })
}
#[no_mangle]
pub unsafe extern "C" fn ally_rife_neutral_cancel(handle: *const Handle) -> i32 {
    if !aligned(handle) {
        return INVALID;
    }
    let handle = unsafe { &*handle };
    guarded(handle, || {
        request_cancel(handle);
        OK
    })
}
#[no_mangle]
pub unsafe extern "C" fn ally_rife_neutral_destroy(handle: *mut Handle) -> i32 {
    if !aligned(handle) {
        return INVALID;
    }
    let h = unsafe { &*handle };
    let state = h.shared.lock();
    if !state.retired || !matches!(state.phase, COMPLETE | CANCELED | FAILED_PHASE) {
        return BUSY;
    }
    drop(state);
    let mut thread = h.thread.lock().unwrap_or_else(|e| e.into_inner());
    if !thread.as_ref().is_some_and(|t| t.is_finished()) {
        return BUSY;
    }
    let joined = thread.take().unwrap().join();
    drop(thread);
    // Caller has quiesced all other calls; handle consumed after known
    // retired terminal state and joined worker only.
    unsafe {
        drop(Box::from_raw(handle));
    }
    if joined.is_ok() {
        OK
    } else {
        // Distinct consuming status: the caller must never retry/destroy or
        // access this pointer after a joined-worker panic.
        PANIC_CONSUMED
    }
}
#[cfg(test)]
mod tests;
