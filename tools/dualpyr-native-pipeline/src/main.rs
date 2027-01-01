use ally_afgp_client::WorkerClient;
use ally_dualpyr_native_pipeline::{
    run,
    wire::{write_packet, Packet},
    RawSink, Result, Shaders, MAX_INPUT_FRAMES,
};
use std::fs::File;
use std::io::{self, Write};
use std::os::fd::{AsRawFd, FromRawFd};
use std::os::unix::fs::FileTypeExt;
use std::path::{Path, PathBuf};
use std::process::{Command, ExitCode, Stdio};
use std::time::{Duration, Instant};

const USAGE:&str="Usage: ally-dualpyr-native-pipeline --count N --python /trusted/python --worker /trusted/dualpyr_worker.py --models /trusted/linux-contexts --shaders /trusted/validated-spv --run-trusted-linux-contexts --trust-shaders [--worker-timeout-ms N] [--frame-budget-ms N] [--output-af02]\nRead bounded AF01 RGBA frames on stdin. Default metadata only; optional AF02 binary requires FIFO stdout. NPU hardware execution unverified; no CPU/GPU model fallback.";

#[derive(Debug)]
struct Args {
    count: usize,
    python: PathBuf,
    worker: PathBuf,
    models: PathBuf,
    shaders: PathBuf,
    timeout: Duration,
    budget: Duration,
    raw: bool,
}

fn parse(args: Vec<String>) -> Result<Args> {
    let mut count = None;
    let mut python = None;
    let mut worker = None;
    let mut models = None;
    let mut shaders = None;
    let mut timeout = None;
    let mut budget = None;
    let mut raw = false;
    let mut trust_model = false;
    let mut trust_shaders = false;
    let mut iter = args.into_iter();
    while let Some(flag) = iter.next() {
        match flag.as_str() {
            "--run-trusted-linux-contexts" if !trust_model => trust_model = true,
            "--trust-shaders" if !trust_shaders => trust_shaders = true,
            "--output-af02" if !raw => raw = true,
            "--count" if count.is_none() => {
                count = Some(iter.next().ok_or("missing count")?.parse::<usize>()?)
            }
            "--python" if python.is_none() => {
                python = Some(PathBuf::from(iter.next().ok_or("missing python path")?))
            }
            "--worker" if worker.is_none() => {
                worker = Some(PathBuf::from(iter.next().ok_or("missing worker path")?))
            }
            "--models" if models.is_none() => {
                models = Some(PathBuf::from(iter.next().ok_or("missing models path")?))
            }
            "--shaders" if shaders.is_none() => {
                shaders = Some(PathBuf::from(iter.next().ok_or("missing shaders path")?))
            }
            "--worker-timeout-ms" if timeout.is_none() => {
                timeout = Some(iter.next().ok_or("missing timeout")?.parse::<u64>()?)
            }
            "--frame-budget-ms" if budget.is_none() => {
                budget = Some(iter.next().ok_or("missing budget")?.parse::<u64>()?)
            }
            _ => return Err("unknown or duplicate argument".into()),
        }
    }
    let count = count.ok_or("missing --count")?;
    let timeout = timeout.unwrap_or(30_000);
    let budget = budget.unwrap_or(1_000);
    if !trust_model
        || !trust_shaders
        || !(1..=MAX_INPUT_FRAMES).contains(&count)
        || !(1..=300_000).contains(&timeout)
        || !(1..=300_000).contains(&budget)
    {
        return Err(
            "require explicit trusted contexts/shaders, count 1..120, deadlines 1..300000 ms"
                .into(),
        );
    }
    let python = python.ok_or("missing --python")?;
    let worker = worker.ok_or("missing --worker")?;
    let models = models.ok_or("missing --models")?;
    let shaders = shaders.ok_or("missing --shaders")?;
    if [&python, &worker, &models, &shaders]
        .iter()
        .any(|p| !p.is_absolute())
        || worker.file_name().and_then(|f| f.to_str()) != Some("dualpyr_worker.py")
    {
        return Err("require absolute trusted paths and the dualpyr_worker.py entry point".into());
    }
    Ok(Args {
        count,
        python,
        worker,
        models,
        shaders,
        timeout: Duration::from_millis(timeout),
        budget: Duration::from_millis(budget),
        raw,
    })
}

/// Preliminary VitisAI inventory gate without model initialization or input
/// consumption. The actual worker separately admits all three Linux contexts
/// and checks device access. A positive inventory is not hardware evidence.
fn provider_gate(python: &Path, worker: &Path, timeout: Duration) -> Result<()> {
    let validator = worker
        .parent()
        .ok_or("worker parent missing")?
        .join("validate_provider.py");
    if !validator.is_file() {
        return Err("trusted provider validator missing".into());
    }
    let mut child = Command::new(python)
        .args(["-B"])
        .arg(validator)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::inherit())
        .spawn()?;
    let end = Instant::now()
        .checked_add(timeout)
        .ok_or("deadline overflow")?;
    let result: Result<()> = loop {
        if Instant::now() >= end {
            break Err("strict VitisAI inventory timed out".into());
        }
        match child.try_wait() {
            Ok(Some(status)) => {
                break if status.success() {
                    Ok(())
                } else {
                    Err("strict VitisAI provider inventory failed; run validate_provider.py in the trusted environment".into())
                }
            }
            Ok(None) => std::thread::sleep(Duration::from_millis(5)),
            Err(err) => break Err(err.into()),
        }
    };
    if result.is_err() {
        let _ = child.kill();
        let _ = child.wait();
    }
    result
}

/// Optional local raw output is a FIFO only, with an absolute per-record
/// write deadline. No filesystem output and no arbitrary shell command.
struct TimedPipe {
    file: File,
    flags: i32,
    timeout: Duration,
    end: Instant,
}
impl TimedPipe {
    fn open(timeout: Duration) -> Result<Self> {
        Self::from_fd(1, timeout)
    }

    fn from_fd(source_fd: std::os::fd::RawFd, timeout: Duration) -> Result<Self> {
        // SAFETY: duplicate the caller's live descriptor; owned by File afterwards.
        let fd = unsafe { libc::fcntl(source_fd, libc::F_DUPFD_CLOEXEC, 3) };
        if fd < 0 {
            return Err(io::Error::last_os_error().into());
        }
        let file = unsafe { File::from_raw_fd(fd) };
        if !file.metadata()?.file_type().is_fifo() {
            return Err("--output-af02 requires stdout to be a local FIFO".into());
        }
        let flags = unsafe { libc::fcntl(fd, libc::F_GETFL) };
        if flags < 0 || unsafe { libc::fcntl(fd, libc::F_SETFL, flags | libc::O_NONBLOCK) } < 0 {
            return Err(io::Error::last_os_error().into());
        }
        Ok(Self {
            file,
            flags,
            timeout,
            end: Instant::now(),
        })
    }
}
impl Drop for TimedPipe {
    fn drop(&mut self) {
        unsafe { libc::fcntl(self.file.as_raw_fd(), libc::F_SETFL, self.flags) };
    }
}
impl RawSink for TimedPipe {
    fn emit(&mut self, packet: &Packet<'_>) -> Result<()> {
        self.end = Instant::now()
            .checked_add(self.timeout)
            .ok_or("output deadline overflow")?;
        write_packet(self, packet)
    }
}
impl Write for TimedPipe {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
        loop {
            let remain = self
                .end
                .checked_duration_since(Instant::now())
                .ok_or(io::ErrorKind::TimedOut)?;
            if remain.is_zero() {
                return Err(io::ErrorKind::TimedOut.into());
            }
            let mut fd = libc::pollfd {
                fd: self.file.as_raw_fd(),
                events: libc::POLLOUT,
                revents: 0,
            };
            let ms = remain.as_nanos().div_ceil(1_000_000).min(i32::MAX as u128) as i32;
            // SAFETY: one live pollfd for the duration of this call.
            let ready = unsafe { libc::poll(&mut fd, 1, ms) };
            if ready == 0 {
                continue;
            }
            if ready < 0 {
                let err = io::Error::last_os_error();
                if err.kind() == io::ErrorKind::Interrupted {
                    continue;
                }
                return Err(err);
            }
            if Instant::now() >= self.end {
                return Err(io::ErrorKind::TimedOut.into());
            }
            match self.file.write(bytes) {
                Err(err)
                    if matches!(
                        err.kind(),
                        io::ErrorKind::Interrupted | io::ErrorKind::WouldBlock
                    ) =>
                {
                    continue
                }
                result => return result,
            }
        }
    }
    fn flush(&mut self) -> io::Result<()> {
        self.file.flush()
    }
}

fn execute(args: Args) -> Result<()> {
    if !args.python.is_file()
        || !args.worker.is_file()
        || !args.models.is_dir()
        || !args.shaders.is_dir()
    {
        return Err("trusted executable/worker/model/shader path missing".into());
    }
    let mut raw = if args.raw {
        Some(TimedPipe::open(args.timeout)?)
    } else {
        None
    };
    // Before reading any capture bytes, require the intended environment to
    // enumerate an admissible VitisAI provider. No inference is run here.
    provider_gate(&args.python, &args.worker, args.timeout)?;
    // SAFETY: the owner explicitly opted into a trusted validated shader set.
    let shaders = unsafe { Shaders::load_trusted(&args.shaders)? };
    let mut command = Command::new(&args.python);
    command
        .arg("-B")
        .arg(&args.worker)
        .arg("--models")
        .arg(&args.models)
        .arg("--run-trusted-linux-contexts");
    let worker = WorkerClient::spawn(&mut command, args.timeout)?;
    let mut input = io::stdin().lock();
    if let Some(raw) = raw.as_mut() {
        run(
            &mut input,
            &mut io::stderr().lock(),
            Some(raw),
            args.count,
            &shaders,
            worker,
            args.budget,
        )?;
    } else {
        run(
            &mut input,
            &mut io::stdout().lock(),
            None,
            args.count,
            &shaders,
            worker,
            args.budget,
        )?;
    }
    Ok(())
}

fn main() -> ExitCode {
    let args: std::result::Result<Vec<String>, _> = std::env::args_os()
        .skip(1)
        .map(|a| a.into_string())
        .collect();
    if matches!(&args,Ok(a) if a==&["--help"]) {
        println!("{USAGE}");
        return ExitCode::SUCCESS;
    }
    let result = args
        .map_err(|_| "arguments must be UTF-8".into())
        .and_then(parse)
        .and_then(execute);
    match result {
        Ok(()) => ExitCode::SUCCESS,
        Err(err) => {
            eprintln!("ally-dualpyr-native-pipeline: {err}");
            ExitCode::from(2)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn args() -> Vec<String> {
        "--count 3 --python /trusted/python --worker /trusted/dualpyr_worker.py --models /trusted/models --shaders /trusted/shaders --run-trusted-linux-contexts --trust-shaders".split_whitespace().map(str::to_owned).collect()
    }
    #[test]
    fn production_requires_explicit_trust_paths_and_bounds() {
        assert_eq!(parse(args()).unwrap().count, 3);
        for flag in ["--run-trusted-linux-contexts", "--trust-shaders"] {
            let mut a = args();
            a.retain(|v| v != flag);
            assert!(parse(a).is_err());
        }
        let mut a = args();
        a[1] = "121".into();
        assert!(parse(a).is_err());
        let mut a = args();
        a[3] = "python3".into();
        assert!(parse(a).is_err());
        let mut a = args();
        a.push("--count".into());
        a.push("1".into());
        assert!(parse(a).is_err());
    }

    #[test]
    fn fifo_output_is_rgba_and_times_out_if_receiver_stalls() {
        use ally_dualpyr_native_pipeline::wire::{Geometry, Kind};
        use std::io::Read;
        let make_pipe = || {
            let mut fds = [-1; 2];
            assert_eq!(unsafe { libc::pipe2(fds.as_mut_ptr(), libc::O_CLOEXEC) }, 0);
            // SAFETY: pipe2 returned two owned descriptors.
            unsafe { (File::from_raw_fd(fds[0]), File::from_raw_fd(fds[1])) }
        };
        let (mut read, write) = make_pipe();
        let mut output = TimedPipe::from_fd(write.as_raw_fd(), Duration::from_secs(1)).unwrap();
        output
            .emit(&Packet {
                kind: Kind::Real,
                geometry: Geometry {
                    width: 1,
                    height: 1,
                },
                pts: 0,
                generation: 1,
                first: 1,
                second: 1,
                bgra: &[33, 22, 11, 44],
            })
            .unwrap();
        let mut bytes = [0u8; 68];
        read.read_exact(&mut bytes).unwrap();
        assert_eq!(&bytes[..8], b"AF02RGBA");
        assert_eq!(&bytes[64..], &[11, 22, 33, 44]);
        let (_read, write) = make_pipe();
        assert!(unsafe { libc::fcntl(write.as_raw_fd(), libc::F_SETPIPE_SZ, 4096) } > 0);
        let mut output = TimedPipe::from_fd(write.as_raw_fd(), Duration::from_millis(50)).unwrap();
        let started = Instant::now();
        let pixels = vec![0; 64 * 64 * 4];
        let error = output
            .emit(&Packet {
                kind: Kind::Real,
                geometry: Geometry {
                    width: 64,
                    height: 64,
                },
                pts: 0,
                generation: 1,
                first: 1,
                second: 1,
                bgra: &pixels,
            })
            .unwrap_err();
        assert_eq!(
            error.downcast_ref::<io::Error>().unwrap().kind(),
            io::ErrorKind::TimedOut
        );
        assert!(started.elapsed() < Duration::from_secs(2));
        assert!(TimedPipe::from_fd(
            File::open("/dev/null").unwrap().as_raw_fd(),
            Duration::from_secs(1)
        )
        .is_err());
    }
}
