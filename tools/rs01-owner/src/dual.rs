//! Neutral dual-child topology: the outer owner, not the intermediary,
//! retains direct parent/reaping rights for both independent native and
//! supervisor groups. No production admission or executable launcher.
use super::*;
use std::os::fd::{AsFd, BorrowedFd};

pub struct DualOwner {
    native: Option<DiagnosticOwner>,
    supervisor: Option<DiagnosticOwner>,
    native_status: Option<ExitStatus>,
    supervisor_status: Option<ExitStatus>,
}
#[derive(Debug, Clone, Copy)]
pub struct DualExit {
    pub native: Option<ExitStatus>,
    pub supervisor: Option<ExitStatus>,
}
/// Five exact outer control/result endpoints. Two additional native
/// endpoints are borrowed during construction, before either child exists.
pub struct OuterControlChannels {
    pub request: OwnedFd,
    pub cancel: OwnedFd,
    pub status: OwnedFd,
    pub result: OwnedFd,
    pub receipt: OwnedFd,
}

/// On partial launch failure, any still-owned process is retained for cleanup
/// retry, rather than silently dropping the sole numeric group lease.
pub struct LaunchFailure {
    pub error: io::Error,
    owner: DualOwner,
}
impl std::fmt::Debug for LaunchFailure {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("LaunchFailure")
            .field("error", &self.error)
            .finish()
    }
}
impl LaunchFailure {
    pub fn retry_cleanup(&mut self, timeout: Duration) -> io::Result<DualExit> {
        self.owner.retire(timeout)
    }
}

fn group(command: &mut Command, inherited: &[i32]) -> io::Result<DiagnosticOwner> {
    let inherited = inherited.to_vec(); // allocation only before child pre_exec
    unsafe {
        command.pre_exec(move || {
            if libc::setsid() < 0 {
                return Err(io::Error::last_os_error());
            }
            if libc::syscall(
                libc::SYS_close_range,
                3u32,
                u32::MAX,
                libc::CLOSE_RANGE_CLOEXEC,
            ) != 0
            {
                return Err(io::Error::last_os_error());
            }
            for &fd in &inherited {
                if libc::fcntl(fd, libc::F_SETFD, 0) < 0 {
                    return Err(io::Error::last_os_error());
                }
            }
            Ok(())
        });
    }
    let child = command.spawn()?;
    let pid = child.id() as libc::pid_t;
    Ok(DiagnosticOwner {
        child: Some(child),
        pid,
    })
}

impl DualOwner {
    /// Neutral-only two-child diagnostic. Both exact fixtures must be trusted
    /// absolute paths; no arbitrary process group identifier accepted.
    /// The native stdin/stdout are private control pipes, and the supervisor
    /// inherits only their opposite endpoints plus result/receipt writers.
    /// The outer process exclusively owns both groups' direct leaders.
    pub fn spawn_neutral(
        interpreter: &Path,
        native_fixture: &Path,
        supervisor_fixture: &Path,
        native_args: &[&str],
        supervisor_args: &[&str],
    ) -> std::result::Result<(Self, DiagnosticReaders), LaunchFailure> {
        let mut owner = Self {
            native: None,
            supervisor: None,
            native_status: None,
            supervisor_status: None,
        };
        let res = (|| {
            if [interpreter, native_fixture, supervisor_fixture]
                .iter()
                .any(|p| !p.is_absolute())
            {
                return Err(io::Error::new(
                    io::ErrorKind::InvalidInput,
                    "absolute trusted fixture paths required",
                ));
            }
            reject_auto_reap()?;
            let (native_input, supervisor_request) = pipe()?;
            let (supervisor_response, native_output) = pipe()?;
            let (result, result_writer) = pipe()?;
            let (receipt, receipt_writer) = pipe()?;
            if unsafe { libc::fpathconf(receipt_writer.as_raw_fd(), libc::_PC_PIPE_BUF) }
                < RECEIPT_BYTES
            {
                return Err(io::Error::new(
                    io::ErrorKind::Unsupported,
                    "receipt PIPE_BUF too small",
                ));
            }
            let mut native = Command::new(interpreter);
            native
                .arg(native_fixture)
                .args(native_args)
                .env_clear()
                .stdin(Stdio::from(native_input))
                .stdout(Stdio::from(native_output))
                .stderr(Stdio::null());
            owner.native = Some(group(&mut native, &[])?);
            // Command retains configured Stdio objects after spawn; drop
            // immediately so the outer parent cannot keep these ends alive.
            drop(native);

            let fds = [
                supervisor_request.as_raw_fd(),
                supervisor_response.as_raw_fd(),
                result_writer.as_raw_fd(),
                receipt_writer.as_raw_fd(),
            ];
            let mut supervisor = Command::new(interpreter);
            supervisor
                .arg(supervisor_fixture)
                .args(supervisor_args)
                .env_clear()
                .stdin(Stdio::null())
                .stdout(Stdio::null())
                .stderr(Stdio::null());
            for (name, fd) in [
                "ALLY_DIAG_NATIVE_IN_FD",
                "ALLY_DIAG_NATIVE_OUT_FD",
                "ALLY_DIAG_RESULT_FD",
                "ALLY_DIAG_RECEIPT_FD",
            ]
            .into_iter()
            .zip(fds)
            {
                supervisor.env(name, fd.to_string());
            }
            owner.supervisor = Some(group(&mut supervisor, &fds)?);
            drop(supervisor);
            // No writer/control ends remain in the outer parent.
            drop((
                supervisor_request,
                supervisor_response,
                result_writer,
                receipt_writer,
            ));
            Ok(DiagnosticReaders { result, receipt })
        })();
        match res {
            Ok(readers) => Ok((owner, readers)),
            Err(error) => {
                let _ = owner.retire(Duration::from_secs(2));
                Err(LaunchFailure { error, owner })
            }
        }
    }

    /// Neutral-only full seven-pipe launch. The controller factory runs
    /// before spawning either child, owns five outer endpoints and may
    /// preflight identity against two borrowed native endpoints. The
    /// caller cannot obtain native group authority from any wire record.
    /// The supervisor fixture receives only its seven exact private ends,
    /// via explicit descriptor-number environment variables, plus test
    /// generation/deadline. No vendor process or production path.
    pub fn spawn_neutral_control<T>(
        interpreter: &Path,
        native_fixture: &Path,
        supervisor_fixture: &Path,
        native_args: &[&str],
        supervisor_args: &[&str],
        generation: u64,
        admission_deadline: u64,
        factory: impl for<'a> FnOnce(OuterControlChannels, [BorrowedFd<'a>; 2]) -> io::Result<T>,
    ) -> std::result::Result<(Self, T), LaunchFailure> {
        let mut owner = Self {
            native: None,
            supervisor: None,
            native_status: None,
            supervisor_status: None,
        };
        let res = (|| {
            if generation == 0
                || admission_deadline == 0
                || [interpreter, native_fixture, supervisor_fixture]
                    .iter()
                    .any(|p| !p.is_absolute())
            {
                return Err(io::Error::new(
                    io::ErrorKind::InvalidInput,
                    "trusted neutral paths/identity required",
                ));
            }
            reject_auto_reap()?;
            let (native_input, supervisor_request) = pipe()?;
            let (supervisor_response, native_output) = pipe()?;
            let (request_reader, request) = pipe()?;
            let (cancel_reader, cancel) = pipe()?;
            let (status, status_writer) = pipe()?;
            let (result, result_writer) = pipe()?;
            let (receipt, receipt_writer) = pipe()?;
            // Factory preflights all seven identities before launching.
            let controller = factory(
                OuterControlChannels {
                    request,
                    cancel,
                    status,
                    result,
                    receipt,
                },
                [supervisor_request.as_fd(), supervisor_response.as_fd()],
            )?;
            let mut native = Command::new(interpreter);
            native
                .arg(native_fixture)
                .args(native_args)
                .env_clear()
                .stdin(Stdio::from(native_input))
                .stdout(Stdio::from(native_output))
                .stderr(Stdio::null());
            owner.native = Some(group(&mut native, &[])?);
            drop(native);

            let fds = [
                supervisor_request.as_raw_fd(),
                supervisor_response.as_raw_fd(),
                request_reader.as_raw_fd(),
                cancel_reader.as_raw_fd(),
                status_writer.as_raw_fd(),
                result_writer.as_raw_fd(),
                receipt_writer.as_raw_fd(),
            ];
            let mut supervisor = Command::new(interpreter);
            supervisor
                .arg(supervisor_fixture)
                .args(supervisor_args)
                .env_clear()
                .env("ALLY_DIAG_GENERATION", generation.to_string())
                .env(
                    "ALLY_DIAG_ADMISSION_DEADLINE",
                    admission_deadline.to_string(),
                )
                .stdin(Stdio::null())
                .stdout(Stdio::null())
                .stderr(Stdio::null());
            for (name, fd) in [
                "ALLY_DIAG_NATIVE_IN_FD",
                "ALLY_DIAG_NATIVE_OUT_FD",
                "ALLY_DIAG_REQUEST_FD",
                "ALLY_DIAG_CANCEL_FD",
                "ALLY_DIAG_STATUS_FD",
                "ALLY_DIAG_RESULT_FD",
                "ALLY_DIAG_RECEIPT_FD",
            ]
            .into_iter()
            .zip(fds)
            {
                supervisor.env(name, fd.to_string());
            }
            owner.supervisor = Some(group(&mut supervisor, &fds)?);
            drop(supervisor);
            drop((
                supervisor_request,
                supervisor_response,
                request_reader,
                cancel_reader,
                status_writer,
                result_writer,
                receipt_writer,
            ));
            Ok(controller)
        })();
        match res {
            Ok(controller) => Ok((owner, controller)),
            Err(error) => {
                let _ = owner.retire(Duration::from_secs(2));
                Err(LaunchFailure { error, owner })
            }
        }
    }

    /// Both direct leaders must have exited successfully before transport
    /// completion can be corroborated. WNOWAIT preserves exact group leases
    /// until retire; use one shared deadline and check both while waiting.
    pub fn wait_success_unreaped(&self, timeout: Duration) -> io::Result<()> {
        let until = deadline(timeout)?;
        loop {
            let mut all = true;
            for child in [&self.native, &self.supervisor] {
                let group = child.as_ref().ok_or_else(|| {
                    io::Error::new(io::ErrorKind::InvalidInput, "group not owned")
                })?;
                match group.observe()? {
                    Some((libc::CLD_EXITED, 0)) => (),
                    Some(_) => return Err(io::Error::other("neutral child failed")),
                    None => all = false,
                }
            }
            if all {
                return Ok(());
            }
            sleep_until(until)?;
        }
    }

    /// Retire both groups: signal both before waiting for either, so a failed
    /// intermediary cannot strand its blocked native peer. Retain all
    /// unreaped children on failure; successfully reaped groups never signal
    /// again. One absolute shared timeout (not multiplied per child).
    pub fn retire(&mut self, timeout: Duration) -> io::Result<DualExit> {
        let until = deadline(timeout)?;
        let mut first_error = None;
        for group in [&self.supervisor, &self.native].into_iter().flatten() {
            if let Err(e) = group.signal_group(libc::SIGTERM) {
                first_error.get_or_insert(e);
            }
        }
        if self.native.is_some() || self.supervisor.is_some() {
            std::thread::sleep(
                Duration::from_millis(100).min(until.saturating_duration_since(Instant::now())),
            );
        }
        let mut safe_to_reap = [true, true];
        for (i, group) in [&self.supervisor, &self.native].into_iter().enumerate() {
            if let Some(group) = group {
                if let Err(e) = group.signal_group(libc::SIGKILL) {
                    first_error.get_or_insert(e);
                    safe_to_reap[i] = false;
                }
            }
        }
        // Never reap a group without its own successful KILL-before-reap.
        // On signal/ownership error, retain that lease but still complete
        // independent cleanup of the unaffected group.
        loop {
            let mut pending = false;
            for (i, (group, status)) in [
                (&mut self.supervisor, &mut self.supervisor_status),
                (&mut self.native, &mut self.native_status),
            ]
            .into_iter()
            .enumerate()
            {
                if !safe_to_reap[i] {
                    continue;
                }
                if let Some(owned) = group.as_mut() {
                    let observed = match owned.observe() {
                        Ok(observed) => observed,
                        Err(e) => {
                            first_error.get_or_insert(e);
                            safe_to_reap[i] = false;
                            continue;
                        }
                    };
                    if observed.is_some() {
                        match owned.child.as_mut().expect("observe checked owner").wait() {
                            Ok(exit) => {
                                owned.child = None;
                                *group = None;
                                *status = Some(exit);
                            }
                            Err(e) => {
                                first_error.get_or_insert(e);
                                safe_to_reap[i] = false;
                            }
                        }
                    } else {
                        pending = true;
                    }
                }
            }
            if !pending {
                return match first_error {
                    Some(error) => Err(error),
                    None => Ok(DualExit {
                        native: self.native_status,
                        supervisor: self.supervisor_status,
                    }),
                };
            }
            if let Err(e) = sleep_until(until) {
                return Err(first_error.unwrap_or(e));
            }
        }
    }
}

impl Drop for DualOwner {
    fn drop(&mut self) {
        let _ = self.retire(Duration::from_millis(500));
    }
}

#[cfg(test)]
mod tests;
