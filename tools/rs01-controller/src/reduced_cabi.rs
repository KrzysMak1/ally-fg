//! Explicit test-only borrowed C ABI for the synchronous reduced diagnostic.
//! No exported launcher/handle constructors, native image input or field output.
use super::{
    now, CompositeLeaseToken, CompositeSlot, CompositeStamp, Hash, PairKey,
    ReducedDiagnosticController, ReducedLease, Result, FRAME_BYTES,
};
use std::cell::UnsafeCell;
use std::ffi::c_void;
use std::mem::{align_of, offset_of, size_of};
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use std::thread::ThreadId;

const VERSION: u32 = 1;
const OK: i32 = 0;
const INVALID: i32 = -1;
const FAILED: i32 = -2;
const SPENT: i32 = -3;
const PANIC: i32 = -4;
#[repr(C)]
#[derive(Clone, Copy, PartialEq, Eq)]
pub struct PairV1 {
    generation: u64,
    pair: u64,
    first: u64,
    second: u64,
    width: u32,
    height: u32,
    a_pts: u64,
    b_pts: u64,
    deadline: u64,
}
#[repr(C)]
#[derive(Clone, Copy, PartialEq, Eq)]
pub struct StampV1 {
    app: u32,
    width: u32,
    height: u32,
    refresh: u32,
    window: u64,
    commit: u64,
    ready_ns: u64,
    focus: u64,
    connector_id: u64,
}
#[repr(C)]
#[derive(Clone, Copy, PartialEq, Eq)]
pub struct SlotV1 {
    index: u64,
    ticket: u64,
    sequence: u64,
    stamp: StampV1,
}
#[repr(C)]
#[derive(Clone, Copy, PartialEq, Eq)]
pub struct LeaseV1 {
    generation: u64,
    serial: u64,
    deadline: u64,
    a: SlotV1,
    b: SlotV1,
}
#[repr(C)]
#[derive(Clone, Copy, PartialEq, Eq)]
pub struct IdentityV1 {
    version: u32,
    size: u32,
    reserved: [u32; 2],
    key: PairV1,
    lease: LeaseV1,
    sha_a: Hash,
    sha_b: Hash,
}
#[repr(C)]
#[derive(Clone, Copy)]
pub struct AckV1 {
    identity: IdentityV1,
    consumed_and_discarded: u32,
    reserved: u32,
}
const _: () = assert!(size_of::<PairV1>() == 64 && offset_of!(PairV1, a_pts) == 40);
const _: () = assert!(size_of::<StampV1>() == 56 && offset_of!(StampV1, window) == 16);
const _: () = assert!(size_of::<SlotV1>() == 80 && offset_of!(SlotV1, stamp) == 24);
const _: () = assert!(
    size_of::<LeaseV1>() == 184 && offset_of!(LeaseV1, a) == 24 && offset_of!(LeaseV1, b) == 104
);
const _: () = assert!(
    size_of::<IdentityV1>() == 328
        && align_of::<IdentityV1>() == 8
        && offset_of!(IdentityV1, key) == 16
        && offset_of!(IdentityV1, lease) == 80
        && offset_of!(IdentityV1, sha_a) == 264
        && offset_of!(IdentityV1, sha_b) == 296
);
const _: () = assert!(
    size_of::<AckV1>() == 336
        && align_of::<AckV1>() == 8
        && offset_of!(AckV1, consumed_and_discarded) == 328
);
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
impl From<StampV1> for CompositeStamp {
    fn from(s: StampV1) -> Self {
        Self {
            app: s.app,
            width: s.width,
            height: s.height,
            refresh: s.refresh,
            window: s.window,
            commit: s.commit,
            ready_ns: s.ready_ns,
            focus: s.focus,
            connector_id: s.connector_id,
        }
    }
}
impl SlotV1 {
    fn decode(self) -> Option<CompositeSlot> {
        Some(CompositeSlot {
            index: usize::try_from(self.index).ok()?,
            ticket: self.ticket,
            sequence: self.sequence,
            stamp: self.stamp.into(),
        })
    }
}
impl LeaseV1 {
    fn decode(self) -> Option<CompositeLeaseToken> {
        Some(CompositeLeaseToken {
            generation: self.generation,
            serial: self.serial,
            deadline: self.deadline,
            a: self.a.decode()?,
            b: self.b.decode()?,
        })
    }
}

/// The C caller must provide valid, mutually disjoint, correctly aligned
/// identity/input/output/bridge regions of the declared lengths, and keep
/// inputs immutable. Rust never dereferences the opaque current context;
/// it may own/contain the identity (as in the C++ adapter). Callback/context
/// remain live through both joined transport threads.
/// Only exactly 1 means current; C code must never unwind or retain pointers.
pub type CurrentV1 = unsafe extern "C" fn(*mut c_void, *const IdentityV1) -> i32;
pub type ExchangeV1 = unsafe extern "C" fn(
    *mut c_void,
    *const IdentityV1,
    usize,
    *const u8,
    usize,
    *const u8,
    usize,
    Option<CurrentV1>,
    *mut c_void,
    *mut AckV1,
    usize,
) -> i32;
#[derive(Clone, Copy)]
pub struct DiagnosticSession {
    pub generation: u64,
    pub expiry: u64,
}
struct State<'a> {
    controller: &'a mut ReducedDiagnosticController,
    profile: &'a mut dyn FnMut(&ReducedLease) -> Result<Hash>,
}
struct Bridge<'a> {
    pid: libc::pid_t,
    thread: ThreadId,
    spent: AtomicBool,
    completed: AtomicBool,
    session: DiagnosticSession,
    state: UnsafeCell<Option<State<'a>>>,
}
// Foreign callbacks may attempt a concurrent/reentrant invocation: only the
// original thread/PID can take State, with a single atomic one-shot gate.
// State itself is not accessed on any other thread.
unsafe impl Sync for Bridge<'_> {}
struct CurrentCall {
    call: CurrentV1,
    context: *mut c_void,
    identity: IdentityV1,
    expiry: u64,
}
// Safety: the narrowly scoped trusted C caller explicitly guarantees the
// callback and its context are thread-safe and alive until exchange returns.
// All Rust readers/writers are joined before return, never store the pointer.
unsafe impl Sync for CurrentCall {}
impl CurrentCall {
    fn check(&self) -> bool {
        let alive = || {
            now().is_ok_and(|n| {
                n > 0 && n < self.identity.key.deadline && self.identity.key.deadline <= self.expiry
            })
        };
        alive() && unsafe { (self.call)(self.context, &self.identity) } == 1 && alive()
    }
}
fn region(ptr: *const u8, n: usize, alignment: usize) -> Option<(usize, usize)> {
    let base = ptr as usize;
    if base == 0 || base % alignment != 0 || n == 0 || n > isize::MAX as usize {
        return None;
    }
    Some((base, base.checked_add(n)?))
}
fn disjoint(a: (usize, usize), b: (usize, usize)) -> bool {
    a.1 <= b.0 || b.1 <= a.0
}
fn checked_regions(
    bridge_range: (usize, usize),
    id: *const IdentityV1,
    id_bytes: usize,
    a: *const u8,
    a_bytes: usize,
    b: *const u8,
    b_bytes: usize,
    out: *mut AckV1,
    out_bytes: usize,
) -> Option<()> {
    if id_bytes != size_of::<IdentityV1>()
        || out_bytes != size_of::<AckV1>()
        || a_bytes != FRAME_BYTES
        || b_bytes != FRAME_BYTES
    {
        return None;
    }
    let ranges = [
        bridge_range,
        region(id.cast(), id_bytes, align_of::<IdentityV1>())?,
        region(a, a_bytes, 1)?,
        region(b, b_bytes, 1)?,
        region(out.cast(), out_bytes, align_of::<AckV1>())?,
    ];
    for i in 0..ranges.len() {
        for j in i + 1..ranges.len() {
            if !disjoint(ranges[i], ranges[j]) {
                return None;
            }
        }
    }
    Some(())
}
fn copy_frame(bytes: &[u8]) -> std::result::Result<Box<[u8]>, i32> {
    let mut owned = Vec::new();
    owned.try_reserve_exact(FRAME_BYTES).map_err(|_| FAILED)?;
    owned.extend_from_slice(bytes);
    Ok(owned.into_boxed_slice())
}
// Safety: raw pointer validity and immutability are established by the
// trusted caller contract, beyond these arithmetic/size/alignment checks.
unsafe fn exchange_inner(
    state: &mut State<'_>,
    session: DiagnosticSession,
    bridge_range: (usize, usize),
    id: *const IdentityV1,
    id_bytes: usize,
    a: *const u8,
    a_bytes: usize,
    b: *const u8,
    b_bytes: usize,
    current: Option<CurrentV1>,
    context: *mut c_void,
    out: *mut AckV1,
    out_bytes: usize,
) -> std::result::Result<AckV1, i32> {
    checked_regions(
        bridge_range,
        id,
        id_bytes,
        a,
        a_bytes,
        b,
        b_bytes,
        out,
        out_bytes,
    )
    .ok_or(INVALID)?;
    let call = current.ok_or(INVALID)?;
    if context.is_null() {
        return Err(INVALID);
    }
    let identity = unsafe { id.read() };
    if identity.version != VERSION
        || identity.size as usize != size_of::<IdentityV1>()
        || identity.reserved != [0; 2]
        || identity.key.generation != session.generation
        || session.generation == 0
        || identity.key.deadline > session.expiry
    {
        return Err(INVALID);
    }
    let current = CurrentCall {
        call,
        context,
        identity,
        expiry: session.expiry,
    };
    if !current.check() {
        return Err(FAILED);
    }
    let a = copy_frame(unsafe { std::slice::from_raw_parts(a, a_bytes) })?;
    let b = copy_frame(unsafe { std::slice::from_raw_parts(b, b_bytes) })?;
    if !current.check() {
        return Err(FAILED);
    }
    let token = identity.lease.decode().ok_or(INVALID)?;
    let key = PairKey::from(identity.key);
    let hashes = [identity.sha_a, identity.sha_b];
    let lease =
        Arc::new(ReducedLease::new(session.generation, token, a, b, hashes).map_err(|_| INVALID)?);
    if lease.key() != key
        || lease.token() != token
        || lease.reduced_digests() != hashes
        || !current.check()
    {
        return Err(INVALID);
    }
    let receipt = state
        .controller
        .exchange(
            lease,
            |p| {
                p.key() == key
                    && p.token() == token
                    && p.reduced_digests() == hashes
                    && current.check()
            },
            |p| (state.profile)(p),
        )
        .map_err(|_| FAILED)?;
    if receipt.key != key
        || receipt.token != token
        || receipt.reduced_digests != hashes
        || !current.check()
    {
        return Err(FAILED);
    }
    Ok(AckV1 {
        identity,
        consumed_and_discarded: 1,
        reserved: 0,
    })
}
// A trapped Rust panic payload can have an arbitrary, itself-panicking
// destructor. Never drop it at this boundary, including cancellation panic.
// This terminal, one-shot diagnostic leaks that payload deliberately instead
// of risking unwinding/abort across the C ABI. Outer owner retires processes.
fn cancel_without_unwind(controller: &mut ReducedDiagnosticController) -> bool {
    match catch_unwind(AssertUnwindSafe(|| controller.cancel())) {
        Ok(()) => true,
        Err(payload) => {
            std::mem::forget(payload);
            false
        }
    }
}
unsafe extern "C" fn exchange(
    ctx: *mut c_void,
    id: *const IdentityV1,
    id_bytes: usize,
    a: *const u8,
    a_bytes: usize,
    b: *const u8,
    b_bytes: usize,
    current: Option<CurrentV1>,
    context: *mut c_void,
    out: *mut AckV1,
    out_bytes: usize,
) -> i32 {
    // The bridge address itself must originate from with_reduced_bridge;
    // numeric checks cannot validate arbitrary foreign memory or its lifetime.
    let Some(bridge_range) = region(
        ctx.cast(),
        size_of::<Bridge<'_>>(),
        align_of::<Bridge<'_>>(),
    ) else {
        return INVALID;
    };
    let bridge = unsafe { &*ctx.cast::<Bridge<'_>>() };
    if unsafe { libc::getpid() } != bridge.pid || std::thread::current().id() != bridge.thread {
        return INVALID;
    }
    if bridge.spent.swap(true, Ordering::AcqRel) {
        return SPENT;
    }
    // Only the original thread can take this exclusive Borrow. No locks or
    // mutable state borrow are held while callbacks run.
    let Some(mut state) = (unsafe { &mut *bridge.state.get() }).take() else {
        return SPENT;
    };
    let result = catch_unwind(AssertUnwindSafe(|| unsafe {
        exchange_inner(
            &mut state,
            bridge.session,
            bridge_range,
            id,
            id_bytes,
            a,
            a_bytes,
            b,
            b_bytes,
            current,
            context,
            out,
            out_bytes,
        )
    }));
    match result {
        Ok(Ok(ack)) => {
            unsafe { out.write(ack) };
            bridge.completed.store(true, Ordering::Release);
            OK
        }
        Ok(Err(code)) => {
            if cancel_without_unwind(state.controller) {
                code
            } else {
                PANIC
            }
        }
        Err(payload) => {
            std::mem::forget(payload);
            let _ = cancel_without_unwind(state.controller);
            PANIC
        }
    }
}
/// Synchronously borrow the existing admitted controller. The outer Rust
/// owner supplies the exact independent session and independently checked
/// profile callback; no wire hash/path reaches that callback. The `invoke`
/// function may pass the opaque pointer and ExchangeV1 to checked C++, but
/// must never retain either context or borrowed memory after return. Invoking
/// the unsafe C function with an expired/untrusted pointer is invalid.
/// No worker or process is launched here; no production FFI symbol is exported.
pub fn with_reduced_bridge(
    controller: &mut ReducedDiagnosticController,
    session: DiagnosticSession,
    mut profile: impl FnMut(&ReducedLease) -> Result<Hash>,
    invoke: impl FnOnce(*mut c_void, ExchangeV1) -> bool,
) -> bool {
    // Even a completed Rust diagnostic remains tentative until the original
    // synchronous C++ claim/current/owner check returns acceptance. Any other
    // outcome invalidates this exact private controller session.
    let accepted = {
        let bridge = Bridge {
            pid: unsafe { libc::getpid() },
            thread: std::thread::current().id(),
            spent: AtomicBool::new(false),
            completed: AtomicBool::new(false),
            session,
            state: UnsafeCell::new(Some(State {
                controller,
                profile: &mut profile,
            })),
        };
        let result = catch_unwind(AssertUnwindSafe(|| {
            invoke((&bridge as *const Bridge<'_>).cast_mut().cast(), exchange)
        }));
        match result {
            Ok(accepted) => accepted && bridge.completed.load(Ordering::Acquire),
            Err(payload) => {
                std::mem::forget(payload);
                false
            }
        }
    };
    if !accepted {
        let _ = cancel_without_unwind(controller);
    }
    accepted
}
