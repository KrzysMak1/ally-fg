use crate::{wire, ClientError, Reply, TexturePack, FRAME_BYTES, TEXTURE_BYTES};
use std::io::{self, Read, Write};
use std::os::fd::{AsRawFd, RawFd};
use std::process::{Child, ChildStdin, ChildStdout, Command, Stdio};
use std::thread;
use std::time::{Duration, Instant};

/// A single trusted local AFGP child. Its stdout is reserved for records;
/// stderr is inherited separately. Only the application's caller may choose
/// the executable/arguments/environment. Never build that command from
/// incoming records or arbitrary external input.
/// All requests are serialized via &mut self. A per-operation absolute
/// timeout covers both sending the request and receiving its reply, including
/// first-request admission. On any failure/drop the direct child is killed
/// if still running and reaped. This is not a process sandbox.
pub struct WorkerClient {
    child: Option<Child>,
    input: Option<ChildStdin>,
    output: Option<ChildStdout>,
    history: wire::History,
    timeout: Duration,
}

impl WorkerClient {
    pub fn spawn(command: &mut Command, timeout: Duration) -> Result<Self, ClientError> {
        deadline(timeout)?;
        let mut child = command
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::inherit())
            .spawn()
            .map_err(|error| ClientError::Io("spawn", error))?;
        let input = child.stdin.take();
        let output = child.stdout.take();
        let client = Self {
            child: Some(child),
            input,
            output,
            history: wire::History::default(),
            timeout,
        };
        nonblocking(
            client
                .input
                .as_ref()
                .ok_or(ClientError::Closed)?
                .as_raw_fd(),
        )?;
        nonblocking(
            client
                .output
                .as_ref()
                .ok_or(ClientError::Closed)?
                .as_raw_fd(),
        )?;
        Ok(client)
    }

    pub fn pid(&self) -> Option<u32> {
        self.child.as_ref().map(Child::id)
    }

    /// Send a packed top-down 384x256 BGRA8 frame. Use increasing IDs per
    /// generation; stale responses are defined relative to the cached anchor
    /// (the worker does not advance that anchor on a static or stale frame).
    /// A generation change requires a primed reply.
    pub fn request(
        &mut self,
        generation: u64,
        current: u64,
        frame: &[u8],
    ) -> Result<Reply, ClientError> {
        let result = self.request_inner(generation, current, frame);
        if result.is_err() {
            self.abort();
        }
        result
    }

    fn request_inner(
        &mut self,
        generation: u64,
        current: u64,
        frame: &[u8],
    ) -> Result<Reply, ClientError> {
        if self.child.is_none() {
            return Err(ClientError::Closed);
        }
        if frame.len() != FRAME_BYTES {
            return Err(ClientError::InvalidInput(
                "expected exactly 393216 packed BGRA8 bytes",
            ));
        }
        self.history.check_count()?;
        let end = deadline(self.timeout)?;
        let input = self.input.as_mut().ok_or(ClientError::Closed)?;
        let output = self.output.as_mut().ok_or(ClientError::Closed)?;
        let header = wire::request_header(generation, current);
        let response = exchange_header(input, output, &header, frame, end)?;
        self.history.validate(&response, generation, current)?;
        let textures = if response.kind == wire::Kind::Ready {
            let mut bytes = Vec::new();
            bytes
                .try_reserve_exact(TEXTURE_BYTES)
                .map_err(|_| ClientError::WorkerAllocation)?;
            bytes.resize(TEXTURE_BYTES, 0);
            read_reply_payload(output, &mut bytes, end)?;
            Some(TexturePack::validate(bytes)?)
        } else {
            None
        };
        if Instant::now() >= end {
            return Err(ClientError::Timeout);
        }
        self.history.commit(response, textures)
    }

    /// Close stdin at a record boundary, require exact stdout EOF and exit 0.
    /// No more frames may be sent after finishing. A fresh worker is required
    /// for the next batch; history and any pending texture are never retried.
    pub fn finish(mut self) -> Result<(), ClientError> {
        self.finish_inner()
    }

    fn finish_inner(&mut self) -> Result<(), ClientError> {
        if self.child.is_none() {
            return Err(ClientError::Closed);
        }
        let end = deadline(self.timeout)?;
        self.input.take();
        let output = self.output.as_mut().ok_or(ClientError::Closed)?;
        let mut byte = [0u8; 1];
        loop {
            let mut fds = [pollfd(output.as_raw_fd(), libc::POLLIN)];
            poll_until(&mut fds, end)?;
            match output.read(&mut byte) {
                Ok(0) => break,
                Ok(_) => return Err(ClientError::Protocol("trailing bytes after final response")),
                Err(error) if retry_io(&error) => continue,
                Err(error) => return Err(ClientError::Io("read final EOF", error)),
            }
        }
        self.output.take();
        loop {
            if Instant::now() >= end {
                return Err(ClientError::Timeout);
            }
            let child = self.child.as_mut().ok_or(ClientError::Closed)?;
            match child
                .try_wait()
                .map_err(|error| ClientError::Io("wait", error))?
            {
                Some(status) => {
                    self.child.take();
                    return if status.success() {
                        Ok(())
                    } else {
                        Err(ClientError::Exit(status))
                    };
                }
                None => {
                    let remaining = end
                        .checked_duration_since(Instant::now())
                        .ok_or(ClientError::Timeout)?;
                    if remaining.is_zero() {
                        return Err(ClientError::Timeout);
                    }
                    thread::sleep(remaining.min(Duration::from_millis(2)));
                }
            }
        }
    }

    fn abort(&mut self) {
        self.input.take();
        self.output.take();
        if let Some(mut child) = self.child.take() {
            if !matches!(child.try_wait(), Ok(Some(_))) {
                let _ = child.kill();
            }
            // Reap the direct child even if it exited before kill; wait is
            // idempotent after try_wait. No detached I/O threads to join.
            let _ = child.wait();
        }
    }
}

impl Drop for WorkerClient {
    fn drop(&mut self) {
        self.abort();
    }
}

fn deadline(timeout: Duration) -> Result<Instant, ClientError> {
    if timeout.is_zero() {
        return Err(ClientError::InvalidInput("timeout must be positive"));
    }
    Instant::now()
        .checked_add(timeout)
        .ok_or(ClientError::InvalidInput("timeout out of range"))
}

fn retry_io(error: &io::Error) -> bool {
    matches!(
        error.kind(),
        io::ErrorKind::WouldBlock | io::ErrorKind::Interrupted
    )
}

fn nonblocking(fd: RawFd) -> Result<(), ClientError> {
    // SAFETY: fd is borrowed from a live ChildStdin/ChildStdout. Preserve all
    // existing flags; the variadic F_SETFL argument is a C int.
    let flags = unsafe { libc::fcntl(fd, libc::F_GETFL) };
    if flags < 0 {
        return Err(ClientError::Io(
            "get pipe flags",
            io::Error::last_os_error(),
        ));
    }
    if unsafe { libc::fcntl(fd, libc::F_SETFL, flags | libc::O_NONBLOCK) } < 0 {
        return Err(ClientError::Io(
            "set nonblocking pipe",
            io::Error::last_os_error(),
        ));
    }
    Ok(())
}

fn pollfd(fd: RawFd, events: libc::c_short) -> libc::pollfd {
    libc::pollfd {
        fd,
        events,
        revents: 0,
    }
}

fn poll_until(fds: &mut [libc::pollfd], end: Instant) -> Result<(), ClientError> {
    loop {
        let remaining = end
            .checked_duration_since(Instant::now())
            .ok_or(ClientError::Timeout)?;
        if remaining.is_zero() {
            return Err(ClientError::Timeout);
        }
        // Round up so sub-millisecond deadlines do not busy-loop; recheck
        // monotonic time after every wake, EINTR and timeout.
        let millis = remaining
            .as_nanos()
            .div_ceil(1_000_000)
            .min(i32::MAX as u128) as i32;
        // SAFETY: fds is a live contiguous pollfd slice, valid for the call.
        let result = unsafe { libc::poll(fds.as_mut_ptr(), fds.len() as libc::nfds_t, millis) };
        if result < 0 {
            let error = io::Error::last_os_error();
            if error.kind() == io::ErrorKind::Interrupted {
                continue;
            }
            return Err(ClientError::Io("poll", error));
        }
        if Instant::now() >= end {
            return Err(ClientError::Timeout);
        }
        if result == 0 {
            continue;
        }
        if fds.iter().any(|fd| fd.revents & libc::POLLNVAL != 0) {
            return Err(ClientError::Protocol("invalid pipe descriptor"));
        }
        return Ok(());
    }
}

fn exchange_header(
    input: &mut ChildStdin,
    output: &mut ChildStdout,
    request: &[u8; wire::HEADER_BYTES],
    frame: &[u8],
    end: Instant,
) -> Result<wire::Header, ClientError> {
    let total = request.len() + frame.len();
    let mut sent = 0;
    let mut write_failed = false;
    let mut early_reply_bytes = false;
    let mut reply = [0u8; wire::HEADER_BYTES];
    let mut received = 0;
    while received < reply.len() {
        let mut fds = [
            pollfd(output.as_raw_fd(), libc::POLLIN),
            pollfd(
                if sent < total && !write_failed {
                    input.as_raw_fd()
                } else {
                    -1
                },
                libc::POLLOUT,
            ),
        ];
        poll_until(&mut fds, end)?;
        // Read first: the worker can reject admission and send fatal before
        // it consumes the request, while the input pipe is blocked.
        if fds[0].revents != 0 {
            match output.read(&mut reply[received..]) {
                Ok(0) => {
                    return Err(ClientError::Io(
                        "read reply header",
                        io::ErrorKind::UnexpectedEof.into(),
                    ))
                }
                Ok(n) => {
                    if sent < total {
                        early_reply_bytes = true;
                    }
                    received += n;
                }
                Err(error) if retry_io(&error) => (),
                Err(error) => return Err(ClientError::Io("read reply header", error)),
            }
            if received == reply.len() {
                break;
            }
        }
        if fds[1].revents != 0 && sent < total && !write_failed {
            let bytes = if sent < request.len() {
                &request[sent..]
            } else {
                &frame[sent - request.len()..]
            };
            match input.write(bytes) {
                Ok(0) => {
                    return Err(ClientError::Io(
                        "write request",
                        io::ErrorKind::WriteZero.into(),
                    ))
                }
                Ok(n) => sent += n,
                Err(error) if retry_io(&error) => (),
                // There may already be a fragmented fatal response waiting
                // on stdout. Stop writes and consume its fixed header.
                Err(error) if error.kind() == io::ErrorKind::BrokenPipe => {
                    write_failed = true;
                }
                Err(error) => return Err(ClientError::Io("write request", error)),
            }
        }
    }
    // A fatal is legal even before any request bytes were received.
    let header = wire::decode_reply(&reply)?;
    if sent != total || write_failed || early_reply_bytes {
        return Err(ClientError::Protocol(
            "nonfatal response before complete request",
        ));
    }
    Ok(header)
}

fn read_reply_payload(
    output: &mut ChildStdout,
    mut bytes: &mut [u8],
    end: Instant,
) -> Result<(), ClientError> {
    while !bytes.is_empty() {
        let mut fds = [pollfd(output.as_raw_fd(), libc::POLLIN)];
        poll_until(&mut fds, end)?;
        match output.read(bytes) {
            Ok(0) => {
                return Err(ClientError::Io(
                    "read texture payload",
                    io::ErrorKind::UnexpectedEof.into(),
                ))
            }
            Ok(n) => bytes = &mut bytes[n..],
            Err(error) if retry_io(&error) => (),
            Err(error) => return Err(ClientError::Io("read texture payload", error)),
        }
    }
    Ok(())
}
