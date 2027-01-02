//! Private Linux RS01/RA01 diagnostic receiver. No supervisor process owner
//! or hardware admission exists here. Staged bytes are never renderer inputs.
//! Receipt bytes are accepted only from a separately owned trusted local pipe.
#![cfg(target_os = "linux")]

use ally_vulkan_native::{FrameExtent, RifeInputs, RIFE_FLOW_BYTES, RIFE_MASK_BYTES};
use sha2::{Digest, Sha256};
use std::io;
use std::os::fd::{AsRawFd, BorrowedFd, OwnedFd};
use std::panic::{catch_unwind, resume_unwind, AssertUnwindSafe};
use std::sync::Arc;

mod reduced;
pub use reduced::{
    CompositeLeaseToken, CompositeSlot, CompositeStamp, ReducedLease, LEASE_FRESHNESS_NS,
    REDUCED_FRAME_BYTES,
};

pub const HEADER_BYTES: usize = 212;
pub const PAYLOAD_BYTES: usize = RIFE_FLOW_BYTES + RIFE_MASK_BYTES;
pub const MAX_PAIRS: u32 = 32;
const MAX_DEADLINE_NS: u64 = 30_000_000_000;
pub type Hash = [u8; 32];
// Exact native_rife_admit.py PINNED at protocol source 1bf11175.
pub const PINNED_MODEL: Hash = [
    0xdc, 0x99, 0xbe, 0x65, 0xbf, 0x93, 0xc0, 0xb9, 0x3d, 0x00, 0x00, 0x72, 0x57, 0xf4, 0xf4, 0x1d,
    0x56, 0xb1, 0xdb, 0x61, 0x38, 0xec, 0xec, 0x7a, 0xf2, 0x36, 0xb5, 0xcb, 0x6b, 0x97, 0xaf, 0x24,
];
const _: () = assert!(RIFE_FLOW_BYTES == 1_572_864 && RIFE_MASK_BYTES == 393_216);

#[derive(Debug)]
pub enum Error {
    InvalidPipe,
    InvalidPair,
    StalePair,
    InvalidHeader,
    EvidenceMismatch,
    InvalidFields,
    Incomplete,
    Timeout,
    Canceled,
    Busy,
    Poisoned,
    MissingReceipt,
    NoRecord,
    Allocation,
    Io(io::Error),
}
impl From<io::Error> for Error {
    fn from(value: io::Error) -> Self {
        Self::Io(value)
    }
}
pub type Result<T> = std::result::Result<T, Error>;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct PairKey {
    pub generation: u64,
    pub pair: u64,
    pub first: u64,
    pub second: u64,
    pub width: u32,
    pub height: u32,
    pub a_pts: u64,
    pub b_pts: u64,
    /// Exact caller-owned Linux CLOCK_MONOTONIC deadline (ns).
    pub deadline: u64,
}
impl PairKey {
    fn geometry(self) -> Result<FrameExtent> {
        if self.width < 2 || self.height < 2 {
            return Err(Error::InvalidPair);
        }
        FrameExtent::new(self.width, self.height).map_err(|_| Error::InvalidPair)
    }
    fn validate(self, now: u64) -> Result<()> {
        self.geometry()?;
        if self.generation == 0
            || self.pair == 0
            || self.first == 0
            || self.second <= self.first
            || self.b_pts == u64::MAX
            || !(2..=250_000_000).contains(&self.b_pts.saturating_sub(self.a_pts))
        {
            return Err(Error::InvalidPair);
        }
        let remaining = self.deadline.checked_sub(now).ok_or(Error::Timeout)?;
        if remaining == 0 {
            return Err(Error::Timeout);
        }
        if remaining > MAX_DEADLINE_NS {
            return Err(Error::InvalidPair);
        }
        Ok(())
    }
    fn midpoint(self) -> u64 {
        // Only called after validation (ordered PTS, bounded difference).
        self.a_pts + (self.b_pts - self.a_pts) / 2
    }
}

/// Exact native BGRA originals retained by the trusted local owner. This
/// object is immutable, bounded, and the same Arc identity must survive
/// staging, receipt admission and the diagnostic consumer callback. The
/// owner remains responsible for the truth of source-frame IDs/PTS.
pub struct RetainedPair {
    key: PairKey,
    a: Box<[u8]>,
    b: Box<[u8]>,
}
impl RetainedPair {
    pub fn new(key: PairKey, a: Box<[u8]>, b: Box<[u8]>) -> Result<Self> {
        key.validate(monotonic_ns()?)?;
        let size = key.geometry()?.bytes();
        if a.len() != size || b.len() != size {
            return Err(Error::InvalidPair);
        }
        Ok(Self { key, a, b })
    }
    pub fn key(&self) -> PairKey {
        self.key
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct EvidenceDigests {
    pub model: Hash,
    pub report: Hash,
    pub profile: Hash,
    pub fields: Hash,
}
impl EvidenceDigests {
    fn valid(self) -> bool {
        self.model == PINNED_MODEL
            && self.report != [0; 32]
            && self.profile != [0; 32]
            && self.fields != [0; 32]
    }
}

// A receipt is internal, produced only by reading/validating the separate
// RA01 channel. No public receipt constructor or arbitrary byte-injection API.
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
    fn same(&self, b: &Self) -> bool {
        match (self, b) {
            (Self::Native(a), Self::Native(b)) => Arc::ptr_eq(a, b),
            (Self::Reduced(a), Self::Reduced(b)) => Arc::ptr_eq(a, b),
            _ => false,
        }
    }
}
struct Staged {
    retained: Retention,
    header: [u8; HEADER_BYTES],
    evidence: EvidenceDigests,
    payload: Box<[u8]>,
}
enum Phase {
    Idle,
    Staged(Staged),
    Ready(Staged),
    Finished,
    Poisoned,
}

/// Receiver is a private control-thread API: one outstanding record, fixed
/// buffer after header admission, no model/scheduler/presentation activation.
/// No concurrent calls/FD close. Cancellation is observed through the
/// current-pair callback at least every 50 ms while waiting on the pipe.
pub struct Receiver {
    fd: Option<OwnedFd>,
    receipt_fd: Option<OwnedFd>,
    phase: Phase,
    generation: u64,
    report: Hash,
    count: u32,
    last: Option<PairKey>,
    last_now: u64,
    reduced_mode: bool,
    last_reduced: Option<reduced::ReducedAnchor>,
}

impl Receiver {
    /// Transfer the exclusively owned anonymous read-only result and RA01
    /// receipt ends of distinct pipes. The caller must own the trusted local
    /// supervisor writer/process group and supply its native child pipe FDs
    /// in forbidden_native (empty only for neutral tests with no native
    /// child). A pipe is not authentication against an unknown writer.
    /// No alias of each other, stdio or native private FDs; validate both
    /// before mutating descriptor flags. Both FDs are consumed on error.
    /// This type never kills/reaps a child.
    pub fn new(
        fd: OwnedFd,
        receipt_fd: OwnedFd,
        forbidden_native: &[BorrowedFd<'_>],
        generation: u64,
        expected_report: Hash,
    ) -> Result<Self> {
        if expected_report == [0; 32] {
            return Err(Error::InvalidPair);
        }
        Self::new_inner(
            fd,
            receipt_fd,
            forbidden_native,
            generation,
            expected_report,
            false,
        )
    }

    /// Preflight pipes before spawn; cannot stage until the independently
    /// admitted report is bound. This never derives trust from wire bytes.
    pub fn new_awaiting_report(
        fd: OwnedFd,
        receipt_fd: OwnedFd,
        forbidden_native: &[BorrowedFd<'_>],
        generation: u64,
    ) -> Result<Self> {
        Self::new_inner(fd, receipt_fd, forbidden_native, generation, [0; 32], false)
    }
    /// Distinct opt-in reduced-only metadata diagnostic. No native renderer
    /// access is possible; independently admitted report is still mandatory.
    pub fn new_reduced_awaiting_report(
        fd: OwnedFd,
        receipt_fd: OwnedFd,
        forbidden_native: &[BorrowedFd<'_>],
        generation: u64,
    ) -> Result<Self> {
        Self::new_inner(fd, receipt_fd, forbidden_native, generation, [0; 32], true)
    }
    fn new_inner(
        fd: OwnedFd,
        receipt_fd: OwnedFd,
        forbidden_native: &[BorrowedFd<'_>],
        generation: u64,
        expected_report: Hash,
        reduced_mode: bool,
    ) -> Result<Self> {
        if generation == 0 {
            return Err(Error::InvalidPair);
        }
        let data = inspect_private_reader(&fd)?;
        let receipt = inspect_private_reader(&receipt_fd)?;
        if data.identity == receipt.identity
            || unsafe { libc::fpathconf(receipt_fd.as_raw_fd(), libc::_PC_PIPE_BUF) }
                < HEADER_BYTES as libc::c_long
        {
            return Err(Error::InvalidPipe);
        }
        for native in forbidden_native {
            let info = fstat(native.as_raw_fd())?;
            if data.identity == (info.st_dev, info.st_ino)
                || receipt.identity == (info.st_dev, info.st_ino)
            {
                return Err(Error::InvalidPipe);
            }
        }
        configure_private_reader(&fd, &data)?;
        configure_private_reader(&receipt_fd, &receipt)?;
        Ok(Self {
            fd: Some(fd),
            receipt_fd: Some(receipt_fd),
            phase: Phase::Idle,
            generation,
            report: expected_report,
            count: 0,
            last: None,
            last_now: 0,
            reduced_mode,
            last_reduced: None,
        })
    }
    /// One-time independent report binding, before reading any field bytes.
    pub fn bind_report(&mut self, report: Hash) -> Result<()> {
        if self.report != [0; 32]
            || report == [0; 32]
            || !matches!(self.phase, Phase::Idle)
            || self.count != 0
        {
            self.poison();
            return Err(Error::InvalidPair);
        }
        self.report = report;
        Ok(())
    }
    pub fn is_poisoned(&self) -> bool {
        matches!(self.phase, Phase::Poisoned)
    }
    pub fn cancel(&mut self) {
        self.poison();
    }
    fn poison(&mut self) {
        self.phase = Phase::Poisoned;
        self.fd = None;
        self.receipt_fd = None;
    }
    fn check_live(&mut self, key: PairKey, current: &impl Fn() -> bool) -> Result<u64> {
        if !current() {
            return Err(Error::Canceled);
        }
        let now = monotonic_ns()?;
        if now < self.last_now {
            return Err(Error::Canceled);
        }
        self.last_now = now;
        key.validate(now)?;
        Ok(now)
    }
    fn ordering(&self, key: PairKey) -> Result<()> {
        if key.generation != self.generation || self.count >= MAX_PAIRS {
            return Err(Error::StalePair);
        }
        if let Some(last) = self.last {
            if key.pair <= last.pair
                || key.first < last.second
                || key.width != last.width
                || key.height != last.height
                || (key.first == last.second && key.a_pts != last.b_pts)
                || (key.first > last.second && key.a_pts <= last.b_pts)
            {
                return Err(Error::StalePair);
            }
        }
        Ok(())
    }

    /// Before sending any request bytes, check the exact independently
    /// supplied lease against this reduced-only session's prior consumed B.
    /// A controller must poison/cancel on failure, not change domains within
    /// an admitted generation. The receiver repeats this check before read.
    pub fn preflight_reduced(&self, retained: &ReducedLease) -> Result<()> {
        if !self.reduced_mode || self.report == [0; 32] || !matches!(self.phase, Phase::Idle) {
            return Err(Error::InvalidPair);
        }
        self.ordering(retained.key())?;
        match &self.last_reduced {
            None if self.count == 0 => Ok(()),
            Some(anchor) if self.count != 0 && anchor.accepts(retained) => Ok(()),
            _ => Err(Error::StalePair),
        }
    }

    /// Drain the private pipe while the writer is running, but retain only
    /// UNACCEPTED owned bytes internally. The writer emits its separate
    /// receipt after the full write; waiting for that receipt before
    /// draining the >1.9MB record would deadlock an ordinary pipe.
    pub fn stage(
        &mut self,
        retained: Arc<RetainedPair>,
        current: impl Fn(&RetainedPair) -> bool,
    ) -> Result<()> {
        let check = || current(&retained);
        self.stage_source(Retention::Native(retained.clone()), &check)
    }
    pub fn stage_reduced(
        &mut self,
        retained: Arc<ReducedLease>,
        current: impl Fn(&ReducedLease) -> bool,
    ) -> Result<()> {
        let check = || current(&retained);
        self.stage_source(Retention::Reduced(retained.clone()), &check)
    }
    fn stage_source(&mut self, retained: Retention, current: &impl Fn() -> bool) -> Result<()> {
        if self.report == [0; 32] || retained.reduced() != self.reduced_mode {
            self.poison();
            return Err(Error::InvalidPair);
        }
        match self.phase {
            Phase::Poisoned | Phase::Finished => return Err(Error::Poisoned),
            Phase::Idle => (),
            _ => return Err(Error::Busy),
        }
        let outcome = catch_unwind(AssertUnwindSafe(|| self.stage_inner(retained, current)));
        match outcome {
            Ok(Ok(staged)) => {
                self.phase = Phase::Staged(staged);
                Ok(())
            }
            Ok(Err(error)) => {
                self.poison();
                Err(error)
            }
            Err(panic) => {
                self.poison();
                resume_unwind(panic)
            }
        }
    }
    fn stage_inner(&mut self, retained: Retention, current: &impl Fn() -> bool) -> Result<Staged> {
        let key = retained.key();
        self.check_live(key, current)?;
        self.ordering(key)?;
        if let Retention::Reduced(lease) = &retained {
            self.preflight_reduced(lease)?;
        }
        let fd = self.fd.as_ref().ok_or(Error::Poisoned)?.as_raw_fd();
        let mut header = [0; HEADER_BYTES];
        self.read_exact(fd, key, current, &mut header)?;
        let evidence = parse_header(&header, key, self.report)?;
        // Fixed allocation only after the actual header is admitted.
        let mut payload = Vec::new();
        payload
            .try_reserve_exact(PAYLOAD_BYTES)
            .map_err(|_| Error::Allocation)?;
        payload.resize(PAYLOAD_BYTES, 0);
        self.read_exact(fd, key, current, &mut payload)?;
        self.check_live(key, current)?;
        if Hash::from(Sha256::digest(&payload)) != evidence.fields {
            return Err(Error::EvidenceMismatch);
        }
        validate_fields(&payload)?;
        self.check_live(key, current)?;
        Ok(Staged {
            retained,
            header,
            evidence,
            payload: payload.into_boxed_slice(),
        })
    }
    fn read_exact(
        &mut self,
        fd: i32,
        key: PairKey,
        current: &impl Fn() -> bool,
        mut bytes: &mut [u8],
    ) -> Result<()> {
        while !bytes.is_empty() {
            let now = self.check_live(key, current)?;
            let wait = (key.deadline - now).min(50_000_000);
            let ms = wait.div_ceil(1_000_000) as i32;
            let mut item = libc::pollfd {
                fd,
                events: libc::POLLIN,
                revents: 0,
            };
            let n = unsafe { libc::poll(&mut item, 1, ms) };
            if n < 0 {
                let error = io::Error::last_os_error();
                if error.kind() == io::ErrorKind::Interrupted {
                    continue;
                }
                return Err(error.into());
            }
            if n == 0 {
                continue;
            }
            self.check_live(key, current)?;
            if item.revents & (libc::POLLERR | libc::POLLNVAL) != 0 {
                return Err(Error::Incomplete);
            }
            if item.revents & (libc::POLLIN | libc::POLLHUP) == 0 {
                continue;
            }
            let n = unsafe { libc::read(fd, bytes.as_mut_ptr().cast(), bytes.len().min(65_536)) };
            if n < 0 {
                let error = io::Error::last_os_error();
                if matches!(
                    error.kind(),
                    io::ErrorKind::Interrupted | io::ErrorKind::WouldBlock
                ) {
                    continue;
                }
                return Err(error.into());
            }
            if n == 0 {
                return Err(Error::Incomplete);
            }
            bytes = &mut bytes[n as usize..];
        }
        self.check_live(key, current)?;
        Ok(())
    }

    /// Read exactly the distinct trusted supervisor RA01 receipt after
    /// staging; no public receipt mint/injection API. The receipt repeats
    /// current identity and all evidence digests independently of the data
    /// pipe. A partial, stale, wrong, canceled or late receipt poisons both.
    pub fn accept_receipt(
        &mut self,
        retained: &Arc<RetainedPair>,
        current: impl Fn(&RetainedPair) -> bool,
    ) -> Result<()> {
        self.accept_source(&Retention::Native(retained.clone()), &|| current(retained))
    }
    pub fn accept_reduced_receipt(
        &mut self,
        retained: &Arc<ReducedLease>,
        current: impl Fn(&ReducedLease) -> bool,
    ) -> Result<()> {
        self.accept_source(&Retention::Reduced(retained.clone()), &|| current(retained))
    }
    fn accept_source(&mut self, retained: &Retention, current: &impl Fn() -> bool) -> Result<()> {
        if retained.reduced() != self.reduced_mode {
            self.poison();
            return Err(Error::InvalidPair);
        }
        let key = retained.key();
        let staged = match std::mem::replace(&mut self.phase, Phase::Idle) {
            Phase::Staged(staged) => staged,
            Phase::Poisoned => {
                self.phase = Phase::Poisoned;
                return Err(Error::Poisoned);
            }
            Phase::Finished => {
                self.phase = Phase::Finished;
                return Err(Error::NoRecord);
            }
            _ => {
                self.poison();
                return Err(Error::NoRecord);
            }
        };
        let outcome = catch_unwind(AssertUnwindSafe(|| {
            if !retained.same(&staged.retained) {
                return Err(Error::StalePair);
            }
            self.check_live(key, current)?;
            let fd = self.receipt_fd.as_ref().ok_or(Error::Poisoned)?.as_raw_fd();
            let mut receipt = [0; HEADER_BYTES];
            self.read_exact(fd, key, current, &mut receipt)?;
            // RA01 contains no payload. Its identity and all four digests
            // exactly repeat RS01, but come from the separate trusted pipe.
            if &receipt[..4] != b"RA01"
                || receipt[4..8] != [1, 0, 0, 0]
                || receipt[8..12] != [0; 4]
                || receipt[12..] != staged.header[12..]
            {
                return Err(Error::EvidenceMismatch);
            }
            receipt[..4].copy_from_slice(b"RS01");
            receipt[8..12].copy_from_slice(&(PAYLOAD_BYTES as u32).to_le_bytes());
            let receipt_evidence = parse_header(&receipt, key, self.report)?;
            if receipt_evidence != staged.evidence {
                return Err(Error::EvidenceMismatch);
            }
            self.check_live(key, current)?;
            Ok(())
        }));
        match outcome {
            Ok(Ok(())) => {
                self.last = Some(key);
                self.count += 1;
                self.phase = Phase::Ready(staged);
                Ok(())
            }
            Ok(Err(error)) => {
                self.poison();
                Err(error)
            }
            Err(panic) => {
                self.poison();
                resume_unwind(panic)
            }
        }
    }

    /// Correlation evidence from the exact already-admitted RA01 receipt.
    /// No public receipt construction, no authority before Ready, and no
    /// field access. Preserve the one-shot consumer state on success.
    pub fn diagnostic_receipt_evidence(
        &mut self,
        retained: &Arc<RetainedPair>,
        current: impl Fn(&RetainedPair) -> bool,
    ) -> Result<EvidenceDigests> {
        self.source_evidence(&Retention::Native(retained.clone()), &|| current(retained))
    }
    pub fn reduced_receipt_evidence(
        &mut self,
        retained: &Arc<ReducedLease>,
        current: impl Fn(&ReducedLease) -> bool,
    ) -> Result<EvidenceDigests> {
        self.source_evidence(&Retention::Reduced(retained.clone()), &|| current(retained))
    }
    fn source_evidence(
        &mut self,
        retained: &Retention,
        current: &impl Fn() -> bool,
    ) -> Result<EvidenceDigests> {
        if retained.reduced() != self.reduced_mode {
            self.poison();
            return Err(Error::InvalidPair);
        }
        let evidence = match &self.phase {
            Phase::Ready(ready) if retained.same(&ready.retained) => ready.evidence,
            Phase::Ready(_) => {
                self.poison();
                return Err(Error::StalePair);
            }
            Phase::Staged(_) => return Err(Error::MissingReceipt),
            Phase::Poisoned => return Err(Error::Poisoned),
            _ => return Err(Error::NoRecord),
        };
        match catch_unwind(AssertUnwindSafe(|| {
            self.check_live(retained.key(), current)
        })) {
            Ok(Ok(_)) => Ok(evidence),
            Ok(Err(e)) => {
                self.poison();
                Err(e)
            }
            Err(panic) => {
                self.poison();
                resume_unwind(panic)
            }
        }
    }

    pub fn discard_reduced(
        &mut self,
        retained: &Arc<ReducedLease>,
        current: impl Fn(&ReducedLease) -> bool,
    ) -> Result<EvidenceDigests> {
        if !self.reduced_mode {
            self.poison();
            return Err(Error::InvalidPair);
        }
        let key = retained.key();
        let outcome = catch_unwind(AssertUnwindSafe(|| {
            let ready = match std::mem::replace(&mut self.phase, Phase::Idle) {
                Phase::Ready(ready)
                    if Retention::Reduced(retained.clone()).same(&ready.retained) =>
                {
                    ready
                }
                _ => return Err(Error::NoRecord),
            };
            self.check_live(key, &|| current(retained))?;
            let evidence = ready.evidence;
            drop(ready); // no native/field access; discard exact accepted payload
            self.check_live(key, &|| current(retained))?;
            self.last_reduced = Some(reduced::ReducedAnchor::from_lease(retained));
            Ok(evidence)
        }));
        match outcome {
            Ok(Ok(evidence)) => Ok(evidence),
            Ok(Err(e)) => {
                self.poison();
                Err(e)
            }
            Err(panic) => {
                self.poison();
                resume_unwind(panic)
            }
        }
    }

    /// Terminal diagnostic EOF on both exact privately owned channels.
    /// Only after at least one pair was accepted AND consumed (Idle).
    /// Does not represent process exit or hardware/presentation authority.
    pub fn diagnostic_finish_eof(
        &mut self,
        deadline: u64,
        current: impl Fn() -> bool,
    ) -> Result<()> {
        if matches!(self.phase, Phase::Finished) {
            return Err(Error::NoRecord);
        }
        if !matches!(self.phase, Phase::Idle) || self.count == 0 {
            self.poison();
            return Err(Error::NoRecord);
        }
        let outcome = catch_unwind(AssertUnwindSafe(|| {
            for fd in [
                self.fd.as_ref().ok_or(Error::Poisoned)?.as_raw_fd(),
                self.receipt_fd.as_ref().ok_or(Error::Poisoned)?.as_raw_fd(),
            ] {
                loop {
                    let now = self.check_terminal(deadline, &current)?;
                    let mut p = libc::pollfd {
                        fd,
                        events: libc::POLLIN,
                        revents: 0,
                    };
                    let ms = (deadline - now).min(50_000_000).div_ceil(1_000_000) as i32;
                    let result = unsafe { libc::poll(&mut p, 1, ms) };
                    if result < 0 {
                        let error = io::Error::last_os_error();
                        if error.kind() == io::ErrorKind::Interrupted {
                            continue;
                        }
                        return Err(error.into());
                    }
                    if result == 0 {
                        continue;
                    }
                    self.check_terminal(deadline, &current)?;
                    if p.revents & (libc::POLLERR | libc::POLLNVAL) != 0 {
                        return Err(Error::Incomplete);
                    }
                    if p.revents & (libc::POLLIN | libc::POLLHUP) == 0 {
                        continue;
                    }
                    let mut byte = 0u8;
                    let n = unsafe { libc::read(fd, (&mut byte as *mut u8).cast(), 1) };
                    if n < 0 {
                        let error = io::Error::last_os_error();
                        if matches!(
                            error.kind(),
                            io::ErrorKind::Interrupted | io::ErrorKind::WouldBlock
                        ) {
                            continue;
                        }
                        return Err(error.into());
                    }
                    if n != 0 {
                        return Err(Error::InvalidHeader);
                    }
                    break;
                }
            }
            self.check_terminal(deadline, &current)?;
            Ok(())
        }));
        match outcome {
            Ok(Ok(())) => {
                self.phase = Phase::Finished;
                self.fd = None;
                self.receipt_fd = None;
                Ok(())
            }
            Ok(Err(e)) => {
                self.poison();
                Err(e)
            }
            Err(panic) => {
                self.poison();
                resume_unwind(panic)
            }
        }
    }
    fn check_terminal(&mut self, deadline: u64, current: &impl Fn() -> bool) -> Result<u64> {
        if !current() {
            return Err(Error::Canceled);
        }
        let now = monotonic_ns()?;
        if now < self.last_now {
            return Err(Error::Canceled);
        }
        self.last_now = now;
        let remaining = deadline.checked_sub(now).ok_or(Error::Timeout)?;
        if remaining == 0 {
            return Err(Error::Timeout);
        }
        if remaining > MAX_DEADLINE_NS {
            return Err(Error::InvalidPair);
        }
        Ok(now)
    }

    /// One-shot, borrowed diagnostic renderer field seam. No shader/graphics
    /// call is made; real RifeInputs layout and validation are reused.
    /// Current source/epoch/deadline is rechecked immediately before use
    /// and after the callback. Do not turn this diagnostic into a display
    /// transaction: live authority and presentation remain unimplemented.
    pub fn with_diagnostic_renderer_input<R>(
        &mut self,
        retained: &Arc<RetainedPair>,
        current: impl Fn(&RetainedPair) -> bool,
        use_fields: impl for<'a> FnOnce(RifeInputs<'a>, FrameExtent) -> R,
    ) -> Result<R> {
        if self.reduced_mode {
            self.poison();
            return Err(Error::InvalidPair);
        }
        let identity = Retention::Native(retained.clone());
        let check = || current(retained);
        let key = retained.key();
        let ready = match std::mem::replace(&mut self.phase, Phase::Idle) {
            Phase::Ready(ready) => ready,
            Phase::Staged(staged) => {
                if !identity.same(&staged.retained) {
                    self.poison();
                    return Err(Error::StalePair);
                }
                let live = catch_unwind(AssertUnwindSafe(|| self.check_live(key, &check)));
                match live {
                    Ok(Ok(_)) => (),
                    Ok(Err(e)) => {
                        self.poison();
                        return Err(e);
                    }
                    Err(panic) => {
                        self.poison();
                        resume_unwind(panic)
                    }
                }
                self.phase = Phase::Staged(staged);
                return Err(Error::MissingReceipt);
            }
            Phase::Poisoned => {
                self.phase = Phase::Poisoned;
                return Err(Error::Poisoned);
            }
            Phase::Idle => return Err(Error::NoRecord),
            Phase::Finished => {
                self.phase = Phase::Finished;
                return Err(Error::NoRecord);
            }
        };
        let result = catch_unwind(AssertUnwindSafe(|| {
            if !identity.same(&ready.retained) {
                return Err(Error::StalePair);
            }
            self.check_live(key, &check)?;
            let extent = retained.key.geometry()?;
            let input = RifeInputs {
                frame_a: &retained.a,
                frame_b: &retained.b,
                flow: &ready.payload[..RIFE_FLOW_BYTES],
                mask: &ready.payload[RIFE_FLOW_BYTES..],
            };
            input.validate(extent).map_err(|_| Error::InvalidFields)?;
            self.check_live(key, &check)?;
            let result = use_fields(input, extent);
            self.check_live(key, &check)?;
            Ok(result)
        }));
        match result {
            Ok(Ok(value)) => Ok(value),
            Ok(Err(error)) => {
                self.poison();
                Err(error)
            }
            Err(panic) => {
                self.poison();
                resume_unwind(panic)
            }
        }
    }
}

fn monotonic_ns() -> Result<u64> {
    let mut time = libc::timespec {
        tv_sec: 0,
        tv_nsec: 0,
    };
    if unsafe { libc::clock_gettime(libc::CLOCK_MONOTONIC, &mut time) } != 0 {
        return Err(io::Error::last_os_error().into());
    }
    if !(0..1_000_000_000).contains(&time.tv_nsec) {
        return Err(Error::Timeout);
    }
    let ns = u64::try_from(time.tv_sec)
        .ok()
        .and_then(|secs| secs.checked_mul(1_000_000_000))
        .and_then(|secs| secs.checked_add(u64::try_from(time.tv_nsec).ok()?))
        .ok_or(Error::Timeout)?;
    Ok(ns)
}

fn fstat(fd: i32) -> io::Result<libc::stat> {
    let mut info = std::mem::MaybeUninit::<libc::stat>::uninit();
    if unsafe { libc::fstat(fd, info.as_mut_ptr()) } != 0 {
        return Err(io::Error::last_os_error());
    }
    Ok(unsafe { info.assume_init() })
}
struct PipeInfo {
    identity: (libc::dev_t, libc::ino_t),
    flags: i32,
    descriptor_flags: i32,
}
fn inspect_private_reader(fd: &OwnedFd) -> Result<PipeInfo> {
    let raw = fd.as_raw_fd();
    if raw < 3 {
        return Err(Error::InvalidPipe);
    }
    let info = fstat(raw)?;
    let link = std::fs::read_link(format!("/proc/self/fd/{raw}"))?;
    let link = link.to_str().ok_or(Error::InvalidPipe)?;
    let anonymous = link
        .strip_prefix("pipe:[")
        .and_then(|s| s.strip_suffix(']'))
        .is_some_and(|s| !s.is_empty() && s.bytes().all(|c| c.is_ascii_digit()));
    let flags = unsafe { libc::fcntl(raw, libc::F_GETFL) };
    if flags < 0 {
        return Err(io::Error::last_os_error().into());
    }
    if info.st_mode & libc::S_IFMT != libc::S_IFIFO
        || !anonymous
        || flags & libc::O_ACCMODE != libc::O_RDONLY
    {
        return Err(Error::InvalidPipe);
    }
    for standard in 0..=2 {
        match fstat(standard) {
            Ok(s) if (s.st_dev, s.st_ino) == (info.st_dev, info.st_ino) => {
                return Err(Error::InvalidPipe);
            }
            Ok(_) => {}
            Err(e) if e.raw_os_error() == Some(libc::EBADF) => {}
            Err(e) => return Err(e.into()),
        }
    }
    let descriptor_flags = unsafe { libc::fcntl(raw, libc::F_GETFD) };
    if descriptor_flags < 0 {
        return Err(io::Error::last_os_error().into());
    }
    Ok(PipeInfo {
        identity: (info.st_dev, info.st_ino),
        flags,
        descriptor_flags,
    })
}
fn configure_private_reader(fd: &OwnedFd, info: &PipeInfo) -> Result<()> {
    let raw = fd.as_raw_fd();
    if unsafe { libc::fcntl(raw, libc::F_SETFD, info.descriptor_flags | libc::FD_CLOEXEC) } < 0
        || unsafe { libc::fcntl(raw, libc::F_SETFL, info.flags | libc::O_NONBLOCK) } < 0
    {
        return Err(io::Error::last_os_error().into());
    }
    Ok(())
}

fn parse_header(
    header: &[u8; HEADER_BYTES],
    expected: PairKey,
    report: Hash,
) -> Result<EvidenceDigests> {
    let u16le = |offset: usize| u16::from_le_bytes(header[offset..offset + 2].try_into().unwrap());
    let u32le = |offset: usize| u32::from_le_bytes(header[offset..offset + 4].try_into().unwrap());
    let u64le = |offset: usize| u64::from_le_bytes(header[offset..offset + 8].try_into().unwrap());
    let hash = |offset: usize| -> Hash { header[offset..offset + 32].try_into().unwrap() };
    if &header[..4] != b"RS01"
        || u16le(4) != 1
        || u16le(6) != 0
        || u32le(8) as usize != PAYLOAD_BYTES
    {
        return Err(Error::InvalidHeader);
    }
    let key = PairKey {
        generation: u64le(12),
        pair: u64le(20),
        first: u64le(28),
        second: u64le(36),
        width: u32le(44),
        height: u32le(48),
        a_pts: u64le(52),
        b_pts: u64le(60),
        deadline: u64le(76),
    };
    if key != expected || u64le(68) != expected.midpoint() {
        return Err(Error::StalePair);
    }
    let evidence = EvidenceDigests {
        model: hash(84),
        report: hash(116),
        profile: hash(148),
        fields: hash(180),
    };
    if !evidence.valid() || evidence.report != report {
        return Err(Error::EvidenceMismatch);
    }
    Ok(evidence)
}

fn validate_fields(payload: &[u8]) -> Result<()> {
    if payload.len() != PAYLOAD_BYTES {
        return Err(Error::Incomplete);
    }
    let (flow, mask) = payload.split_at(RIFE_FLOW_BYTES);
    for (i, lane) in flow.chunks_exact(4).enumerate() {
        let value = f32::from_le_bytes(lane.try_into().unwrap());
        let limit = if i % 2 == 0 { 383.0 } else { 255.0 };
        if !value.is_finite() || !(-limit..=limit).contains(&value) {
            return Err(Error::InvalidFields);
        }
    }
    for lane in mask.chunks_exact(4) {
        let value = f32::from_le_bytes(lane.try_into().unwrap());
        if !value.is_finite() || !(0.0..=1.0).contains(&value) {
            return Err(Error::InvalidFields);
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests;
