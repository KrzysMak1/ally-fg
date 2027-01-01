//! Linux private transport / process-group ownership diagnostic.
//! No production supervisor entry point, NPU device, or model admission.
#![cfg(target_os = "linux")]

use std::io;
use std::os::fd::{AsRawFd, FromRawFd, OwnedFd};
use std::os::unix::process::CommandExt;
use std::path::Path;
use std::process::{Child, Command, ExitStatus, Stdio};
use std::time::{Duration, Instant};

const RECEIPT_BYTES: libc::c_long = 212;
const MAX_WAIT: Duration = Duration::from_secs(30);

fn pipe() -> io::Result<(OwnedFd, OwnedFd)> {
    let mut raw = [-1; 2];
    if unsafe { libc::pipe2(raw.as_mut_ptr(), libc::O_CLOEXEC) } != 0 {
        return Err(io::Error::last_os_error());
    }
    let (a, b) = unsafe { (OwnedFd::from_raw_fd(raw[0]), OwnedFd::from_raw_fd(raw[1])) };
    if raw.iter().any(|&fd| fd < 3) {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "standard fd unavailable",
        ));
    }
    Ok((a, b))
}

fn reject_auto_reap() -> io::Result<()> {
    let mut action: libc::sigaction = unsafe { std::mem::zeroed() };
    if unsafe { libc::sigaction(libc::SIGCHLD, std::ptr::null(), &mut action) } != 0 {
        return Err(io::Error::last_os_error());
    }
    if action.sa_sigaction == libc::SIG_IGN || action.sa_flags & libc::SA_NOCLDWAIT != 0 {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "SIGCHLD auto-reap enabled",
        ));
    }
    Ok(())
}

pub struct DiagnosticReaders {
    pub result: OwnedFd,
    pub receipt: OwnedFd,
}

/// Owns the exact direct child and same-session process group; callers must
/// not reap it or allow other reapers, and descendants must never setsid or
/// change group. This cannot own the separately sessioned native vendor child
/// in the current Python diagnostic. Real launch is intentionally unavailable.
pub struct DiagnosticOwner {
    child: Option<Child>,
    pid: libc::pid_t,
}

impl DiagnosticOwner {
    /// Launch ONLY a trusted neutral diagnostic subprocess, not a real vendor
    /// supervisor. It gets null stdio, no inherited environment, and exactly
    /// two extra write-only pipes named by explicit environment variables.
    /// No public assertion of hardware qualification is accepted or generated.
    pub fn spawn_neutral(
        interpreter: &Path,
        fixture: &Path,
        args: &[&str],
    ) -> io::Result<(Self, DiagnosticReaders)> {
        if !interpreter.is_absolute() || !fixture.is_absolute() {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "absolute trusted fixture paths required",
            ));
        }
        reject_auto_reap()?;
        let (result, result_writer) = pipe()?;
        let (receipt, receipt_writer) = pipe()?;
        let data_fd = result_writer.as_raw_fd();
        let receipt_fd = receipt_writer.as_raw_fd();
        if unsafe { libc::fpathconf(receipt_fd, libc::_PC_PIPE_BUF) } < RECEIPT_BYTES {
            return Err(io::Error::new(
                io::ErrorKind::Unsupported,
                "receipt PIPE_BUF too small",
            ));
        }
        let mut command = Command::new(interpreter);
        command
            .arg(fixture)
            .args(args)
            .env_clear()
            .env("ALLY_DIAG_RESULT_FD", data_fd.to_string())
            .env("ALLY_DIAG_RECEIPT_FD", receipt_fd.to_string())
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null());
        // Child-local only. CLOSE_RANGE_CLOEXEC preserves Rust's own exec
        // error pipe until exec (then closes it). No fallback to a guessing
        // fd enumeration or mutation of the parent descriptor table.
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
                for fd in [data_fd, receipt_fd] {
                    if libc::fcntl(fd, libc::F_SETFD, 0) < 0 {
                        return Err(io::Error::last_os_error());
                    }
                }
                Ok(())
            });
        }
        let child = command.spawn()?;
        let pid = child.id() as libc::pid_t;
        // Only the child owns the writer ends after successful spawn.
        drop(result_writer);
        drop(receipt_writer);
        Ok((
            Self {
                child: Some(child),
                pid,
            },
            DiagnosticReaders { result, receipt },
        ))
    }

    fn observe(&self) -> io::Result<Option<(i32, i32)>> {
        if self.child.is_none() {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "already reaped",
            ));
        }
        loop {
            let mut info: libc::siginfo_t = unsafe { std::mem::zeroed() };
            if unsafe {
                libc::waitid(
                    libc::P_PID,
                    self.pid as libc::id_t,
                    &mut info,
                    libc::WEXITED | libc::WNOHANG | libc::WNOWAIT,
                )
            } == 0
            {
                return Ok((unsafe { info.si_pid() } == self.pid)
                    .then(|| (info.si_code, unsafe { info.si_status() })));
            }
            let error = io::Error::last_os_error();
            if error.kind() != io::ErrorKind::Interrupted {
                return Err(error);
            }
        }
    }

    fn signal_group(&self, signal: i32) -> io::Result<()> {
        // WNOWAIT preserves the leader PID even after it has exited.
        // ECHILD refuses to signal an identity no longer owned.
        self.observe()?;
        if unsafe { libc::kill(-self.pid, signal) } == 0 {
            return Ok(());
        }
        let err = io::Error::last_os_error();
        if err.raw_os_error() == Some(libc::ESRCH) {
            Ok(())
        } else {
            Err(err)
        }
    }

    /// Check leader success without reaping, even if a same-group descendant
    /// keeps a private writer open. Always call terminate afterward.
    pub fn wait_success_unreaped(&self, timeout: Duration) -> io::Result<()> {
        let until = deadline(timeout)?;
        loop {
            if let Some((code, status)) = self.observe()? {
                if code == libc::CLD_EXITED && status == 0 {
                    return Ok(());
                }
                return Err(io::Error::other("diagnostic child failed"));
            }
            sleep_until(until)?;
        }
    }

    /// Terminate exactly the owned group before reaping the leader.
    /// Timeout is bounded: the owner remains valid and retryable on error,
    /// including a theoretically uninterruptible child. No post-reap signal.
    pub fn terminate(&mut self, timeout: Duration) -> io::Result<ExitStatus> {
        let until = deadline(timeout)?;
        self.signal_group(libc::SIGTERM)?;
        let grace = Duration::from_millis(100).min(until.saturating_duration_since(Instant::now()));
        std::thread::sleep(grace);
        self.signal_group(libc::SIGKILL)?;
        loop {
            if self.observe()?.is_some() {
                let status = self.child.as_mut().expect("observe checked owner").wait()?;
                self.child = None;
                return Ok(status);
            }
            sleep_until(until)?;
        }
    }
}

fn deadline(timeout: Duration) -> io::Result<Instant> {
    if timeout.is_zero() || timeout > MAX_WAIT {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "bounded timeout required",
        ));
    }
    Ok(Instant::now() + timeout)
}

fn sleep_until(until: Instant) -> io::Result<()> {
    let remaining = until.saturating_duration_since(Instant::now());
    if remaining.is_zero() {
        return Err(io::Error::new(
            io::ErrorKind::TimedOut,
            "diagnostic child timeout",
        ));
    }
    std::thread::sleep(remaining.min(Duration::from_millis(10)));
    Ok(())
}

impl Drop for DiagnosticOwner {
    fn drop(&mut self) {
        if self.child.is_some() {
            // Best-effort bounded fallback only. Explicit terminate is
            // required and callers must retain ownership on timeout.
            let _ = self.terminate(Duration::from_millis(500));
        }
    }
}

pub mod dual;

#[cfg(test)]
mod tests;
