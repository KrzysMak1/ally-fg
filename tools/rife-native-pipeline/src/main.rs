use ally_vulkan_native::*;
use std::{
    fs::File,
    io::{self, Read, Write},
    os::{fd::AsRawFd, unix::process::CommandExt},
    path::Path,
    process::{Child, Command, Stdio},
    time::{Duration, Instant},
};

struct Worker(Child);
impl Drop for Worker {
    fn drop(&mut self) {
        // A private process group includes compiler helpers. Never signal a reaped PID.
        if matches!(self.0.try_wait(), Ok(None)) {
            unsafe {
                libc::kill(-(self.0.id() as i32), libc::SIGKILL);
            }
            let _ = self.0.kill();
            let _ = self.0.wait();
        }
    }
}
fn wait(fd: i32, event: i16, end: Instant) -> Result<()> {
    loop {
        let ms = end.saturating_duration_since(Instant::now()).as_millis();
        if ms == 0 {
            return Err("batch deadline expired".into());
        }
        let mut p = libc::pollfd {
            fd,
            events: event,
            revents: 0,
        };
        let n = unsafe { libc::poll(&mut p, 1, ms.min(i32::MAX as u128) as i32) };
        if n > 0 {
            return Ok(());
        }
        if n < 0 && io::Error::last_os_error().kind() != io::ErrorKind::Interrupted {
            return Err(io::Error::last_os_error().into());
        }
    }
}
fn exact(r: &mut (impl Read + AsRawFd), mut dst: &mut [u8], end: Instant) -> Result<()> {
    while !dst.is_empty() {
        wait(r.as_raw_fd(), libc::POLLIN, end)?;
        let n = r.read(dst)?;
        if n == 0 {
            return Err("unexpected EOF or worker admission refused".into());
        }
        dst = &mut dst[n..];
    }
    Ok(())
}
fn eof(r: &mut (impl Read + AsRawFd), end: Instant) -> Result<()> {
    wait(r.as_raw_fd(), libc::POLLIN, end)?;
    if r.read(&mut [0])? != 0 {
        return Err("trailing batch bytes".into());
    }
    Ok(())
}
struct Frame {
    pts: u64,
    bgra: Vec<u8>,
}
struct Fields {
    flow: Vec<u8>,
    mask: Vec<u8>,
}
struct Batch {
    w: u32,
    h: u32,
    frames: Vec<Frame>,
    fields: Vec<Fields>,
}
fn u32le(b: &[u8]) -> u32 {
    u32::from_le_bytes(b[..4].try_into().unwrap())
}
fn run(
    mut command: Command,
    source: &mut (impl Read + AsRawFd),
    count: usize,
    end: Instant,
) -> Result<Batch> {
    if !(1..=8).contains(&count) {
        return Err("expected 1..8 pairs".into());
    }
    let (mut rx, tx) = io::pipe()?;
    let fd = tx.as_raw_fd();
    if fd < 3 {
        return Err("missing standard descriptors".into());
    }
    command
        .arg(count.to_string())
        .arg(fd.to_string())
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::inherit())
        .process_group(0);
    // Child only. Parent descriptors retain CLOEXEC, writer remains blocking.
    unsafe {
        command.pre_exec(move || {
            // Linux 5.11+ marks unrelated inherited descriptors close-on-exec.
            if libc::syscall(
                libc::SYS_close_range,
                3u32,
                u32::MAX,
                libc::CLOSE_RANGE_CLOEXEC,
            ) < 0
            {
                return Err(io::Error::last_os_error());
            }
            if libc::fcntl(fd, libc::F_SETFD, 0) < 0 {
                return Err(io::Error::last_os_error());
            }
            Ok(())
        });
    }
    let mut child = Worker(command.spawn()?);
    drop(tx);
    let mut ready = child.0.stdout.take().unwrap();
    let mut signal = [0];
    exact(&mut ready, &mut signal, end)?;
    if signal != *b"R" {
        return Err("bad admission signal".into());
    }
    eof(&mut ready, end)?;
    let mut sink = child.0.stdin.take().unwrap();
    let mut frames: Vec<Frame> = Vec::new();
    let mut geometry = None;
    for _ in 0..=count {
        let mut hdr = [0; 32];
        exact(source, &mut hdr, end)?;
        let (w, h) = (u32le(&hdr[8..]), u32le(&hdr[12..]));
        let extent = FrameExtent::new(w, h)?;
        let pts = u64::from_le_bytes(hdr[24..].try_into()?);
        if &hdr[..8] != b"AF01RGBA"
            || w < 2
            || h < 2
            || u32le(&hdr[16..]) != 4 * w
            || u32le(&hdr[20..]) as usize != extent.bytes()
            || pts == u64::MAX
            || *geometry.get_or_insert((w, h)) != (w, h)
            || frames
                .last()
                .is_some_and(|f| !(2..=250_000_000).contains(&pts.saturating_sub(f.pts)))
        {
            return Err("invalid AF01 geometry or PTS".into());
        }
        let mut bgra = vec![0; extent.bytes()];
        exact(source, &mut bgra, end)?;
        // Linux PIPE_BUF sized writes after POLLOUT, sole writer.
        for part in std::iter::once(&hdr[..]).chain(bgra.chunks(4096)) {
            wait(sink.as_raw_fd(), libc::POLLOUT, end)?;
            sink.write_all(part)?;
        }
        for p in bgra.as_chunks_mut::<4>().0 {
            p.swap(0, 2)
        }
        frames.push(Frame { pts, bgra });
    }
    eof(source, end)?;
    drop(sink);
    let (w, h) = geometry.unwrap();
    let mut header = [0; 8];
    exact(&mut rx, &mut header, end)?;
    if &header[..4] != b"RQ01" || u32le(&header[4..]) as usize != count {
        return Err("wrong RQ01 batch".into());
    }
    let mut fields = Vec::new();
    for pair in frames.windows(2) {
        let mut meta = [0; 24];
        exact(&mut rx, &mut meta, end)?;
        if u32le(&meta) != w
            || u32le(&meta[4..]) != h
            || meta[8..16] != pair[0].pts.to_le_bytes()
            || meta[16..] != pair[1].pts.to_le_bytes()
        {
            return Err("RQ01 pair mismatch".into());
        }
        let mut flow = vec![0; RIFE_FLOW_BYTES];
        let mut mask = vec![0; RIFE_MASK_BYTES];
        exact(&mut rx, &mut flow, end)?;
        exact(&mut rx, &mut mask, end)?;
        for (i, &lane) in flow.as_chunks::<4>().0.iter().enumerate() {
            let limit = if i % 2 == 0 { 383. } else { 255. };
            if !(-limit..=limit).contains(&f32::from_le_bytes(lane)) {
                return Err("invalid RQ01 displacement".into());
            }
        }
        RifeInputs {
            frame_a: &pair[0].bgra,
            frame_b: &pair[1].bgra,
            flow: &flow,
            mask: &mask,
        }
        .validate(FrameExtent::new(w, h)?)?;
        fields.push(Fields { flow, mask });
    }
    eof(&mut rx, end)?;
    loop {
        if Instant::now() >= end {
            return Err("worker exit timeout".into());
        }
        if let Some(status) = child.0.try_wait()? {
            if !status.success() {
                return Err("worker failed".into());
            }
            break;
        }
        std::thread::sleep(Duration::from_millis(5));
    }
    Ok(Batch {
        w,
        h,
        frames,
        fields,
    })
}
fn compose(
    batch: &Batch,
    vertex: &Path,
    fragment: &Path,
    mut inspect: impl FnMut(&[u8]),
) -> Result<Vec<u64>> {
    let load = |path: &Path| -> Result<Vec<u32>> {
        let mut f = File::open(path)?;
        if f.metadata()?.len() > 1024 * 1024 {
            return Err("oversized SPIR-V".into());
        }
        Ok(ash::util::read_spv(&mut f)?)
    };
    // Operator supplies trusted validated fullscreen and RIFE compiler outputs.
    let mut pass = unsafe {
        RifeMidpoint::new(
            &load(vertex)?,
            &load(fragment)?,
            FrameExtent::new(batch.w, batch.h)?,
        )?
    };
    let mut pts = vec![batch.frames[0].pts];
    for (pair, fields) in batch.frames.windows(2).zip(&batch.fields) {
        let out = pass.render(RifeInputs {
            frame_a: &pair[0].bgra,
            frame_b: &pair[1].bgra,
            flow: &fields.flow,
            mask: &fields.mask,
        })?;
        inspect(&out);
        pts.extend([pair[0].pts + (pair[1].pts - pair[0].pts) / 2, pair[1].pts]);
    }
    Ok(pts)
}
fn main() -> Result<()> {
    let args: Vec<_> = std::env::args_os().skip(1).collect();
    let [python, worker, model, vertex, fragment, count] = args.as_slice() else {
        return Err("expected absolute PYTHON qualification_pipe.py MODEL vs_main.spv rife_compose.spv PAIRS".into());
    };
    for path in &args[..5] {
        let p = Path::new(path);
        if !p.is_absolute() || !p.is_file() {
            return Err("expected trusted absolute regular files".into());
        }
    }
    if !Path::new(worker).ends_with("qualification_pipe.py") {
        return Err("wrong worker".into());
    }
    let mut command = Command::new(python);
    command
        .args(["-I", "-B", "-c", include_str!("launch.py")])
        .arg(worker)
        .arg(model)
        .env("XLNX_ONNX_EP_REPORT_FILE", "vitisai_ep_report.json");
    let mut source = File::from(std::os::fd::AsFd::as_fd(&io::stdin()).try_clone_to_owned()?);
    let batch = run(
        command,
        &mut source,
        count.to_str().ok_or("invalid count")?.parse()?,
        Instant::now() + Duration::from_secs(300),
    )?;
    let pts = compose(&batch, vertex.as_ref(), fragment.as_ref(), |_| {})?;
    println!(
        "offline qualification {}x{} midpoints={} pts_ns={pts:?}",
        batch.w,
        batch.h,
        batch.fields.len()
    );
    Ok(())
}
#[cfg(test)]
mod tests;
