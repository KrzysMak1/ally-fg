//! Private neutral SC01/SA01 controller, separate from process/hardware authority.
#![cfg(target_os = "linux")]
pub use ally_rs01_receiver::{CompositeLeaseToken, CompositeSlot, CompositeStamp, ReducedLease};
use ally_rs01_receiver::{EvidenceDigests, Hash, PairKey, Receiver, RetainedPair};
use ally_vulkan_native::{FrameExtent, RifeInputs};
use sha2::{Digest, Sha256};
use std::io;
use std::os::fd::{AsRawFd, BorrowedFd, OwnedFd};
use std::panic::{catch_unwind, resume_unwind, AssertUnwindSafe};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;

pub const REQUEST_BYTES: usize = 84;
pub const STATUS_BYTES: usize = 180;
pub const CANCEL_BYTES: usize = 24;
pub const FRAME_BYTES: usize = 3 * 256 * 384 * 4;
pub const INPUT_BYTES: usize = 2 * FRAME_BYTES;
const MAX_PAIR_NS: u64 = 30_000_000_000;
const MAX_ADMISSION_NS: u64 = 3_700_000_000_000;
const ZERO: Hash = [0; 32];

#[derive(Debug)]
pub enum Error {
    Invalid,
    Busy,
    Poisoned,
    Timeout,
    Canceled,
    Mismatch,
    Incomplete,
    Io(io::Error),
    Receiver(ally_rs01_receiver::Error),
}
impl From<io::Error> for Error {
    fn from(e: io::Error) -> Self {
        Self::Io(e)
    }
}
impl From<ally_rs01_receiver::Error> for Error {
    fn from(e: ally_rs01_receiver::Error) -> Self {
        Self::Receiver(e)
    }
}
type Result<T> = std::result::Result<T, Error>;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Phase {
    Admission,
    Idle,
    Receiving,
    Ready,
    Finished,
    Poisoned,
}

#[derive(Clone)]
enum Retention {
    Native(Arc<RetainedPair>),
    Reduced(Arc<ReducedLease>),
}
impl Retention {
    fn key(&self) -> PairKey {
        match self {
            Self::Native(p) => p.key(),
            Self::Reduced(p) => p.key(),
        }
    }
    fn reduced(&self) -> bool {
        matches!(self, Self::Reduced(_))
    }
    fn stage(
        &self,
        receiver: &mut Receiver,
        check: &impl Fn() -> bool,
    ) -> ally_rs01_receiver::Result<()> {
        match self {
            Self::Native(p) => receiver.stage(p.clone(), |_| check()),
            Self::Reduced(p) => receiver.stage_reduced(p.clone(), |_| check()),
        }
    }
    fn receipt(
        &self,
        receiver: &mut Receiver,
        check: &impl Fn() -> bool,
    ) -> ally_rs01_receiver::Result<EvidenceDigests> {
        match self {
            Self::Native(p) => {
                receiver.accept_receipt(p, |_| check())?;
                receiver.diagnostic_receipt_evidence(p, |_| check())
            }
            Self::Reduced(p) => {
                receiver.accept_reduced_receipt(p, |_| check())?;
                receiver.reduced_receipt_evidence(p, |_| check())
            }
        }
    }
}

/// Three private controller channels plus exact result/receipt reader.
/// No process ownership is accepted or created here. The external direct
/// process owner must already own the exact two groups, invalidate current
/// state and retire both groups immediately on error/cancel.
pub struct Controller {
    request: Option<OwnedFd>,
    cancel: Option<OwnedFd>,
    status: Option<OwnedFd>,
    receiver: Receiver,
    generation: u64,
    report: Hash,
    admission_deadline: u64,
    phase: Phase,
    count: u32,
    last: Option<PairKey>,
    pending: Option<Retention>,
    reduced_mode: bool,
    chain: Sha256,
}

impl Controller {
    /// Transfer the five outer endpoints and borrow the two exact native
    /// control endpoints for pre-mutation identity checks. All seven must
    /// be distinct anonymous pipes (including stdio and opposite-end
    /// aliases), correct access, and exclusive owner provenance.
    /// Both native FDs stay unchanged. All five owned FDs are consumed on
    /// error. SIGPIPE must remain ignored in this process, as in the
    /// default Rust executable; no global signal handler changes.
    pub fn new(
        request: OwnedFd,
        cancel: OwnedFd,
        status: OwnedFd,
        result: OwnedFd,
        receipt: OwnedFd,
        native: [BorrowedFd<'_>; 2],
        generation: u64,
        expected_report: Hash,
        admission_deadline: u64,
    ) -> Result<Self> {
        if expected_report == ZERO {
            return Err(Error::Invalid);
        }
        Self::new_inner(
            request,
            cancel,
            status,
            result,
            receipt,
            native,
            generation,
            expected_report,
            admission_deadline,
            false,
        )
    }

    /// Preflight all seven pipe identities before either child is spawned.
    /// Real compiler evidence does not exist until the private admission.
    pub fn new_awaiting_report(
        request: OwnedFd,
        cancel: OwnedFd,
        status: OwnedFd,
        result: OwnedFd,
        receipt: OwnedFd,
        native: [BorrowedFd<'_>; 2],
        generation: u64,
        admission_deadline: u64,
    ) -> Result<Self> {
        Self::new_inner(
            request,
            cancel,
            status,
            result,
            receipt,
            native,
            generation,
            ZERO,
            admission_deadline,
            false,
        )
    }
    fn new_inner(
        request: OwnedFd,
        cancel: OwnedFd,
        status: OwnedFd,
        result: OwnedFd,
        receipt: OwnedFd,
        native: [BorrowedFd<'_>; 2],
        generation: u64,
        expected_report: Hash,
        admission_deadline: u64,
        reduced_mode: bool,
    ) -> Result<Self> {
        if generation == 0 || reduced_mode && expected_report != ZERO {
            return Err(Error::Invalid);
        }
        live(admission_deadline, MAX_ADMISSION_NS, &|| true)?;
        require_sigpipe_ignored()?;
        let fds = [
            (request.as_raw_fd(), libc::O_WRONLY),
            (cancel.as_raw_fd(), libc::O_WRONLY),
            (status.as_raw_fd(), libc::O_RDONLY),
            (result.as_raw_fd(), libc::O_RDONLY),
            (receipt.as_raw_fd(), libc::O_RDONLY),
            (native[0].as_raw_fd(), libc::O_WRONLY),
            (native[1].as_raw_fd(), libc::O_RDONLY),
        ];
        let mut infos = Vec::with_capacity(fds.len());
        for (fd, access) in fds {
            let info = inspect(fd, access)?;
            if infos
                .iter()
                .any(|other: &PipeInfo| other.identity == info.identity)
            {
                return Err(Error::Invalid);
            }
            infos.push(info);
        }
        for (fd, bytes) in [
            (cancel.as_raw_fd(), CANCEL_BYTES),
            (status.as_raw_fd(), STATUS_BYTES),
            (receipt.as_raw_fd(), ally_rs01_receiver::HEADER_BYTES),
        ] {
            if unsafe { libc::fpathconf(fd, libc::_PC_PIPE_BUF) } < bytes as libc::c_long {
                return Err(Error::Invalid);
            }
        }
        for (fd, info) in [&request, &cancel, &status].into_iter().zip(&infos) {
            configure(fd.as_raw_fd(), info)?;
        }
        let receiver = if reduced_mode {
            Receiver::new_reduced_awaiting_report(result, receipt, &native, generation)?
        } else if expected_report == ZERO {
            Receiver::new_awaiting_report(result, receipt, &native, generation)?
        } else {
            Receiver::new(result, receipt, &native, generation, expected_report)?
        };
        Ok(Self {
            request: Some(request),
            cancel: Some(cancel),
            status: Some(status),
            receiver,
            generation,
            report: expected_report,
            admission_deadline,
            phase: Phase::Admission,
            count: 0,
            last: None,
            pending: None,
            reduced_mode,
            chain: Sha256::new(),
        })
    }

    /// The expected report is externally pinned by the trusted cache owner;
    /// ADMITTED status is only corroboration, not a way to create trust.
    pub fn admit(&mut self, current: impl Fn() -> bool) -> Result<()> {
        self.admit_inner(current, None::<fn() -> Result<Hash>>)
    }

    /// Real-session integration seam: after exact structural ADMITTED,
    /// ask the independent fresh-cache owner for its verified compiler
    /// report digest. No status bytes are passed to this callback. It must
    /// be bounded and verify the actual pinned model/compiler assignment
    /// independently; this controller itself grants no vendor authority.
    pub fn admit_independent(
        &mut self,
        current: impl Fn() -> bool,
        independent: impl FnOnce() -> Result<Hash>,
    ) -> Result<()> {
        self.admit_inner(current, Some(independent))
    }
    fn admit_inner(
        &mut self,
        current: impl Fn() -> bool,
        independent: Option<impl FnOnce() -> Result<Hash>>,
    ) -> Result<()> {
        self.run(|this| {
            if this.phase != Phase::Admission || (this.report == ZERO) != independent.is_some() {
                return Err(Error::Busy);
            }
            let h = read_status(
                this.status_fd()?,
                this.admission_deadline,
                MAX_ADMISSION_NS,
                &current,
            )?;
            let mut expected = [0; REQUEST_BYTES];
            expected[..4].copy_from_slice(b"SA01");
            expected[4..6].copy_from_slice(&1u16.to_le_bytes());
            expected[6..8].copy_from_slice(&1u16.to_le_bytes());
            expected[12..20].copy_from_slice(&this.generation.to_le_bytes());
            expected[76..84].copy_from_slice(&this.admission_deadline.to_le_bytes());
            if h[..84] != expected || h[116..] != [0; 64] || h[84..116] == ZERO {
                return Err(Error::Mismatch);
            }
            live(this.admission_deadline, MAX_ADMISSION_NS, &current)?;
            let report = match independent {
                Some(verify) => verify()?,
                None => this.report,
            };
            if report == ZERO {
                return Err(Error::Invalid);
            }
            live(this.admission_deadline, MAX_ADMISSION_NS, &current)?;
            match_status(&h, expected, report, ZERO, ZERO)?;
            if this.report == ZERO {
                this.receiver.bind_report(report)?;
                this.report = report;
            }
            live(this.admission_deadline, MAX_ADMISSION_NS, &current)?;
            this.phase = Phase::Idle;
            Ok(())
        })
    }

    /// Exactly two fixed immutable reduced LE FLOAT32 [1,3,256,384] arrays.
    /// Original retained Arc/IDs and reduced-frame provenance are the
    /// external owner's responsibility. No motion is computed here.
    /// The scoped writer and unaccepted RS01 reader run concurrently to
    /// avoid capacity deadlock, with a shared failure/current condition.
    pub fn exchange(
        &mut self,
        retained: Arc<RetainedPair>,
        reduced_a: &[u8],
        reduced_b: &[u8],
        current: impl Fn(&RetainedPair) -> bool + Sync,
    ) -> Result<EvidenceDigests> {
        self.exchange_inner(
            Retention::Native(retained.clone()),
            reduced_a,
            reduced_b,
            || current(&retained),
        )
    }
    fn exchange_inner(
        &mut self,
        retained: Retention,
        reduced_a: &[u8],
        reduced_b: &[u8],
        current: impl Fn() -> bool + Sync,
    ) -> Result<EvidenceDigests> {
        self.run(|this| {
            if this.phase != Phase::Idle || this.reduced_mode != retained.reduced() {
                return Err(Error::Busy);
            }
            let key = retained.key();
            validate_key(key, this.generation, this.last)?;
            // Check before the scoped writer can send any request bytes.
            // The receiver independently repeats this before reading RS01.
            if let Retention::Reduced(lease) = &retained {
                this.receiver.preflight_reduced(lease)?;
            }
            if this.count >= ally_rs01_receiver::MAX_PAIRS {
                return Err(Error::Invalid);
            }
            let check = &current;
            live(key.deadline, MAX_PAIR_NS, check)?;
            for frame in [reduced_a, reduced_b] {
                validate_frame(frame, key.deadline, check)?;
            }
            this.pending = Some(retained.clone());
            this.phase = Phase::Receiving;
            let fd = this.request.as_ref().ok_or(Error::Poisoned)?.as_raw_fd();
            let request_header = header(b"SC01", 1, INPUT_BYTES as u32, key);
            let failed = AtomicBool::new(false);
            let pair_current = || !failed.load(Ordering::Acquire) && current();
            std::thread::scope(|scope| {
                let writer = scope.spawn(|| {
                    // Panic/error marks the reader's current predicate false
                    // before the writer unwinds, preserving a bounded wait.
                    struct Failure<'a>(&'a AtomicBool, bool);
                    impl Drop for Failure<'_> {
                        fn drop(&mut self) {
                            if !self.1 {
                                self.0.store(true, Ordering::Release);
                            }
                        }
                    }
                    let mut guard = Failure(&failed, false);
                    let ok = &pair_current;
                    for bytes in [&request_header[..], reduced_a, reduced_b] {
                        write_exact(fd, bytes, key.deadline, ok)?;
                    }
                    guard.1 = true;
                    Ok::<_, Error>(())
                });
                let staged = catch_unwind(AssertUnwindSafe(|| {
                    retained.stage(&mut this.receiver, &pair_current)
                }));
                if !matches!(&staged, Ok(Ok(()))) {
                    failed.store(true, Ordering::Release);
                }
                let written = match writer.join() {
                    Ok(value) => value,
                    Err(panic) => resume_unwind(panic),
                };
                let staged = match staged {
                    Ok(value) => value,
                    Err(panic) => resume_unwind(panic),
                };
                written?;
                staged?;
                Ok::<_, Error>(())
            })?;
            let evidence = retained.receipt(&mut this.receiver, &pair_current)?;
            let raw = read_status(this.status_fd()?, key.deadline, MAX_PAIR_NS, &|| {
                pair_current()
            })?;
            match_status(
                &raw,
                header(b"SA01", 2, 0, key),
                evidence.report,
                evidence.profile,
                evidence.fields,
            )?;
            if evidence.report != this.report {
                return Err(Error::Mismatch);
            }
            live(key.deadline, MAX_PAIR_NS, &|| pair_current())?;
            this.chain.update(raw);
            this.phase = Phase::Ready;
            Ok(evidence)
        })
    }

    /// Only after RA01 and matching SA01, same exact retained Arc and
    /// current pair at actual one-shot diagnostic callback. Cannot present.
    pub fn consume<R>(
        &mut self,
        retained: &Arc<RetainedPair>,
        current: impl Fn(&RetainedPair) -> bool,
        use_fields: impl for<'a> FnOnce(RifeInputs<'a>, FrameExtent) -> R,
    ) -> Result<R> {
        self.run(|this| {
            if this.phase != Phase::Ready
                || !matches!(&this.pending, Some(Retention::Native(p)) if Arc::ptr_eq(p,retained))
            {
                return Err(Error::Mismatch);
            }
            let out = this
                .receiver
                .with_diagnostic_renderer_input(retained, current, use_fields)?;
            this.last = Some(retained.key());
            this.count += 1;
            this.pending = None;
            this.phase = Phase::Idle;
            Ok(out)
        })
    }

    /// New terminal deadline; exact last successfully consumed pair.
    /// Explicit FINISH followed by actual request EOF and exact terminal
    /// status + all three read-end EOFs. This is NOT process exit proof.
    pub fn finish(&mut self, deadline: u64, current: impl Fn() -> bool) -> Result<()> {
        self.run(|this| {
            if this.phase != Phase::Idle {
                return Err(Error::Busy);
            }
            let mut key = this.last.ok_or(Error::Invalid)?;
            key.deadline = deadline;
            live(deadline, MAX_PAIR_NS, &current)?;
            let fd = this.request.as_ref().ok_or(Error::Poisoned)?.as_raw_fd();
            write_exact(fd, &header(b"SC01", 2, 0, key), deadline, &current)?;
            this.request = None; // exact request EOF while cancel stays owned
            let raw = read_status(this.status_fd()?, deadline, MAX_PAIR_NS, &current)?;
            match_status(
                &raw,
                header(b"SA01", 3, 0, key),
                this.report,
                this.chain.clone().finalize().into(),
                ZERO,
            )?;
            read_eof(this.status_fd()?, deadline, &current)?;
            this.receiver.diagnostic_finish_eof(deadline, &current)?;
            live(deadline, MAX_PAIR_NS, &current)?;
            this.status = None;
            // Keep cancellation writer until outer verifies/reaps both
            // independently owned leaders. No process claim inside finish.
            this.phase = Phase::Finished;
            Ok(())
        })
    }

    /// Local invalidate first, best-effort atomic cancellation + writer EOF,
    /// then close all private channels. The outer direct owner must also
    /// retire both groups; cancel does not interrupt a vendor Run itself.
    pub fn cancel(&mut self) {
        if self.phase == Phase::Poisoned {
            return;
        }
        let pair = self
            .pending
            .as_ref()
            .map(|p| p.key().pair)
            .or_else(|| self.last.map(|k| k.pair))
            .unwrap_or(0);
        self.phase = Phase::Poisoned;
        self.receiver.cancel();
        if let Some(fd) = self.cancel.take() {
            if require_sigpipe_ignored().is_ok() {
                let mut record = [0; CANCEL_BYTES];
                record[..4].copy_from_slice(b"CX01");
                record[4..6].copy_from_slice(&1u16.to_le_bytes());
                record[8..16].copy_from_slice(&self.generation.to_le_bytes());
                record[16..24].copy_from_slice(&pair.to_le_bytes());
                // EAGAIN/short/EPIPE still poisons by writer EOF. No retry
                // loop or unbounded cancellation call.
                unsafe {
                    libc::write(fd.as_raw_fd(), record.as_ptr().cast(), record.len());
                }
            }
        }
        self.request = None;
        self.status = None;
        self.pending = None;
    }
    pub fn is_finished(&self) -> bool {
        self.phase == Phase::Finished
    }
    pub fn is_poisoned(&self) -> bool {
        self.phase == Phase::Poisoned
    }
    fn status_fd(&self) -> Result<i32> {
        self.status
            .as_ref()
            .map(AsRawFd::as_raw_fd)
            .ok_or(Error::Poisoned)
    }
    fn run<R>(&mut self, f: impl FnOnce(&mut Self) -> Result<R>) -> Result<R> {
        if self.phase == Phase::Poisoned {
            return Err(Error::Poisoned);
        }
        match catch_unwind(AssertUnwindSafe(|| f(self))) {
            Ok(Ok(out)) => Ok(out),
            Ok(Err(e)) => {
                self.cancel();
                Err(e)
            }
            Err(panic) => {
                self.cancel();
                resume_unwind(panic)
            }
        }
    }
}

/// Metadata from exact checked reduced-only transport. It is not a GPU
/// source proof, native pixel hash, real NPU attestation or display receipt.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct ReducedDiagnosticReceipt {
    pub token: CompositeLeaseToken,
    pub key: PairKey,
    pub reduced_digests: [Hash; 2],
    pub evidence: EvidenceDigests,
}
/// Explicit diagnostic-only mode with separate type and no native/renderer
/// API. Caller retains both GPU textures outside Rust through this entire
/// blocking control-thread exchange; the current callback must be fast,
/// bounded, Sync, independently owned and reject-only. No stock activation.
pub struct ReducedDiagnosticController {
    inner: Controller,
}
impl ReducedDiagnosticController {
    pub fn new_awaiting_report(
        request: OwnedFd,
        cancel: OwnedFd,
        status: OwnedFd,
        result: OwnedFd,
        receipt: OwnedFd,
        native: [BorrowedFd<'_>; 2],
        generation: u64,
        admission_deadline: u64,
    ) -> Result<Self> {
        Ok(Self {
            inner: Controller::new_inner(
                request,
                cancel,
                status,
                result,
                receipt,
                native,
                generation,
                ZERO,
                admission_deadline,
                true,
            )?,
        })
    }
    pub fn admit_independent(
        &mut self,
        current: impl Fn() -> bool,
        independent: impl FnOnce() -> Result<Hash>,
    ) -> Result<()> {
        self.inner.admit_independent(current, independent)
    }
    /// Independent trusted private cache owner checks the exact pair profile
    /// without receiving a status/hash/path from the transport.
    pub fn exchange(
        &mut self,
        lease: Arc<ReducedLease>,
        current: impl Fn(&ReducedLease) -> bool + Sync,
        independent_profile: impl FnOnce(&ReducedLease) -> Result<Hash>,
    ) -> Result<ReducedDiagnosticReceipt> {
        let [a, b] = lease.reduced();
        let evidence =
            self.inner
                .exchange_inner(Retention::Reduced(lease.clone()), a, b, || current(&lease))?;
        self.inner.run(|this| {
            if this.phase != Phase::Ready
                || !matches!(&this.pending,Some(Retention::Reduced(p)) if Arc::ptr_eq(p,&lease))
            {
                return Err(Error::Mismatch);
            }
            let key = lease.key();
            live(key.deadline, MAX_PAIR_NS, &|| current(&lease))?;
            let profile = independent_profile(&lease)?;
            live(key.deadline, MAX_PAIR_NS, &|| current(&lease))?;
            if profile == ZERO || profile != evidence.profile {
                return Err(Error::Mismatch);
            }
            let discarded = this.receiver.discard_reduced(&lease, &current)?;
            if discarded != evidence {
                return Err(Error::Mismatch);
            }
            live(key.deadline, MAX_PAIR_NS, &|| current(&lease))?;
            this.last = Some(key);
            this.count += 1;
            this.pending = None;
            this.phase = Phase::Idle;
            Ok(ReducedDiagnosticReceipt {
                token: lease.token(),
                key,
                reduced_digests: lease.reduced_digests(),
                evidence,
            })
        })
    }
    pub fn finish(&mut self, deadline: u64, current: impl Fn() -> bool) -> Result<()> {
        self.inner.finish(deadline, current)
    }
    pub fn cancel(&mut self) {
        self.inner.cancel();
    }
    pub fn is_finished(&self) -> bool {
        self.inner.is_finished()
    }
    pub fn is_poisoned(&self) -> bool {
        self.inner.is_poisoned()
    }
}

impl Drop for Controller {
    fn drop(&mut self) {
        if self.phase != Phase::Finished {
            self.cancel();
        }
        // Finished still closes cancel by RAII after the caller has checked
        // actual process teardown, or invalidates it on early drop.
    }
}

fn now() -> Result<u64> {
    let mut time: libc::timespec = unsafe { std::mem::zeroed() };
    if unsafe { libc::clock_gettime(libc::CLOCK_MONOTONIC, &mut time) } != 0 {
        return Err(io::Error::last_os_error().into());
    }
    if !(0..1_000_000_000).contains(&time.tv_nsec) {
        return Err(Error::Invalid);
    }
    u64::try_from(time.tv_sec)
        .ok()
        .and_then(|s| s.checked_mul(1_000_000_000))
        .and_then(|s| s.checked_add(time.tv_nsec as u64))
        .ok_or(Error::Invalid)
}
fn live(deadline: u64, max: u64, current: &impl Fn() -> bool) -> Result<u64> {
    if !current() {
        return Err(Error::Canceled);
    }
    let remain = deadline.checked_sub(now()?).ok_or(Error::Timeout)?;
    if remain == 0 {
        return Err(Error::Timeout);
    }
    if remain > max {
        return Err(Error::Invalid);
    }
    Ok(remain)
}
fn validate_key(k: PairKey, generation: u64, last: Option<PairKey>) -> Result<()> {
    if k.generation != generation
        || k.pair == 0
        || k.first == 0
        || k.second <= k.first
        || !(2..=1920).contains(&k.width)
        || !(2..=1080).contains(&k.height)
        || k.a_pts >= k.b_pts
        || k.b_pts == u64::MAX
        || !(2..=250_000_000).contains(&(k.b_pts - k.a_pts))
    {
        return Err(Error::Invalid);
    }
    if let Some(last) = last {
        if k.pair <= last.pair
            || k.first < last.second
            || (k.width, k.height) != (last.width, last.height)
            || (k.first == last.second && k.a_pts != last.b_pts)
            || (k.first > last.second && k.a_pts <= last.b_pts)
        {
            return Err(Error::Invalid);
        }
    }
    Ok(())
}
fn validate_frame(frame: &[u8], deadline: u64, current: &impl Fn() -> bool) -> Result<()> {
    if frame.len() != FRAME_BYTES {
        return Err(Error::Invalid);
    }
    for block in frame.chunks(65_536) {
        live(deadline, MAX_PAIR_NS, current)?;
        for lane in block.chunks_exact(4) {
            let value = f32::from_le_bytes(lane.try_into().unwrap());
            if !value.is_finite() || !(0.0..=1.0).contains(&value) {
                return Err(Error::Invalid);
            }
        }
    }
    Ok(())
}
fn header(magic: &[u8; 4], op: u16, length: u32, k: PairKey) -> [u8; REQUEST_BYTES] {
    let mut out = [0; REQUEST_BYTES];
    out[..4].copy_from_slice(magic);
    out[4..6].copy_from_slice(&1u16.to_le_bytes());
    out[6..8].copy_from_slice(&op.to_le_bytes());
    out[8..12].copy_from_slice(&length.to_le_bytes());
    out[44..48].copy_from_slice(&k.width.to_le_bytes());
    out[48..52].copy_from_slice(&k.height.to_le_bytes());
    for (offset, val) in [
        (12, k.generation),
        (20, k.pair),
        (28, k.first),
        (36, k.second),
        (52, k.a_pts),
        (60, k.b_pts),
        (68, k.a_pts + (k.b_pts - k.a_pts) / 2),
        (76, k.deadline),
    ] {
        out[offset..offset + 8].copy_from_slice(&val.to_le_bytes());
    }
    out
}
fn match_status(
    raw: &[u8; STATUS_BYTES],
    h: [u8; REQUEST_BYTES],
    report: Hash,
    profile: Hash,
    fields: Hash,
) -> Result<()> {
    if raw[..84] != h || raw[84..116] != report || raw[116..148] != profile || raw[148..] != fields
    {
        return Err(Error::Mismatch);
    }
    Ok(())
}
fn wait(fd: i32, event: i16, deadline: u64, max: u64, current: &impl Fn() -> bool) -> Result<()> {
    loop {
        let remain = live(deadline, max, current)?;
        let mut poll = libc::pollfd {
            fd,
            events: event,
            revents: 0,
        };
        let n = unsafe {
            libc::poll(
                &mut poll,
                1,
                remain.min(50_000_000).div_ceil(1_000_000) as i32,
            )
        };
        if n < 0 {
            let e = io::Error::last_os_error();
            if e.kind() == io::ErrorKind::Interrupted {
                continue;
            }
            return Err(e.into());
        }
        if n == 0 {
            continue;
        }
        live(deadline, max, current)?;
        if poll.revents & (libc::POLLERR | libc::POLLNVAL) != 0 {
            return Err(Error::Incomplete);
        }
        if poll.revents & (event | libc::POLLHUP) != 0 {
            return Ok(());
        }
    }
}
fn write_exact(
    fd: i32,
    mut bytes: &[u8],
    deadline: u64,
    current: &impl Fn() -> bool,
) -> Result<()> {
    while !bytes.is_empty() {
        wait(fd, libc::POLLOUT, deadline, MAX_PAIR_NS, current)?;
        require_sigpipe_ignored()?;
        let n = unsafe { libc::write(fd, bytes.as_ptr().cast(), bytes.len().min(65_536)) };
        if n < 0 {
            let e = io::Error::last_os_error();
            if matches!(
                e.kind(),
                io::ErrorKind::Interrupted | io::ErrorKind::WouldBlock
            ) {
                continue;
            }
            return Err(e.into());
        }
        if n == 0 {
            return Err(Error::Incomplete);
        }
        bytes = &bytes[n as usize..];
    }
    live(deadline, MAX_PAIR_NS, current)?;
    Ok(())
}
fn read_status(
    fd: i32,
    deadline: u64,
    max: u64,
    current: &impl Fn() -> bool,
) -> Result<[u8; STATUS_BYTES]> {
    let mut bytes = [0; STATUS_BYTES];
    let mut offset = 0;
    while offset < bytes.len() {
        wait(fd, libc::POLLIN, deadline, max, current)?;
        let n = unsafe {
            libc::read(
                fd,
                bytes[offset..].as_mut_ptr().cast(),
                bytes.len() - offset,
            )
        };
        if n < 0 {
            let e = io::Error::last_os_error();
            if matches!(
                e.kind(),
                io::ErrorKind::Interrupted | io::ErrorKind::WouldBlock
            ) {
                continue;
            }
            return Err(e.into());
        }
        if n == 0 {
            return Err(Error::Incomplete);
        }
        offset += n as usize;
    }
    live(deadline, max, current)?;
    Ok(bytes)
}
fn read_eof(fd: i32, deadline: u64, current: &impl Fn() -> bool) -> Result<()> {
    loop {
        wait(fd, libc::POLLIN, deadline, MAX_PAIR_NS, current)?;
        let mut byte = 0u8;
        let n = unsafe { libc::read(fd, (&mut byte as *mut u8).cast(), 1) };
        if n < 0 {
            let e = io::Error::last_os_error();
            if matches!(
                e.kind(),
                io::ErrorKind::Interrupted | io::ErrorKind::WouldBlock
            ) {
                continue;
            }
            return Err(e.into());
        }
        if n != 0 {
            return Err(Error::Mismatch);
        }
        live(deadline, MAX_PAIR_NS, current)?;
        return Ok(());
    }
}
fn require_sigpipe_ignored() -> Result<()> {
    let mut action: libc::sigaction = unsafe { std::mem::zeroed() };
    if unsafe { libc::sigaction(libc::SIGPIPE, std::ptr::null(), &mut action) } != 0 {
        return Err(io::Error::last_os_error().into());
    }
    if action.sa_sigaction != libc::SIG_IGN {
        return Err(Error::Invalid);
    }
    Ok(())
}
struct PipeInfo {
    identity: (libc::dev_t, libc::ino_t),
    flags: i32,
    descriptor: i32,
}
fn fstat(fd: i32) -> io::Result<libc::stat> {
    let mut st: libc::stat = unsafe { std::mem::zeroed() };
    if unsafe { libc::fstat(fd, &mut st) } != 0 {
        return Err(io::Error::last_os_error());
    }
    Ok(st)
}
fn inspect(fd: i32, access: i32) -> Result<PipeInfo> {
    if fd < 3 {
        return Err(Error::Invalid);
    }
    let st = fstat(fd)?;
    let link = std::fs::read_link(format!("/proc/self/fd/{fd}"))?;
    let anonymous = link
        .to_str()
        .and_then(|s| s.strip_prefix("pipe:["))
        .and_then(|s| s.strip_suffix(']'))
        .is_some_and(|s| !s.is_empty() && s.bytes().all(|c| c.is_ascii_digit()));
    let flags = unsafe { libc::fcntl(fd, libc::F_GETFL) };
    let descriptor = unsafe { libc::fcntl(fd, libc::F_GETFD) };
    if flags < 0 || descriptor < 0 {
        return Err(io::Error::last_os_error().into());
    }
    if st.st_mode & libc::S_IFMT != libc::S_IFIFO || !anonymous || flags & libc::O_ACCMODE != access
    {
        return Err(Error::Invalid);
    }
    let identity = (st.st_dev, st.st_ino);
    for fd in 0..=2 {
        match fstat(fd) {
            Ok(st) if (st.st_dev, st.st_ino) == identity => return Err(Error::Invalid),
            Ok(_) => (),
            Err(e) if e.raw_os_error() == Some(libc::EBADF) => (),
            Err(e) => return Err(e.into()),
        }
    }
    Ok(PipeInfo {
        identity,
        flags,
        descriptor,
    })
}
fn configure(fd: i32, info: &PipeInfo) -> Result<()> {
    if unsafe { libc::fcntl(fd, libc::F_SETFD, info.descriptor | libc::FD_CLOEXEC) } < 0
        || unsafe { libc::fcntl(fd, libc::F_SETFL, info.flags | libc::O_NONBLOCK) } < 0
    {
        return Err(io::Error::last_os_error().into());
    }
    Ok(())
}

#[cfg(all(
    feature = "reduced-cabi-test",
    target_endian = "little",
    target_pointer_width = "64"
))]
pub mod reduced_cabi;

pub mod owned;

#[cfg(test)]
mod tests;
