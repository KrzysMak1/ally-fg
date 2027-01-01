//! Test-only infrastructure regression, not AMD NPU or physical Wayland
//! presentation. Requires explicit validated SPIR-V and receive binary.
use ally_afgp_client::WorkerClient;
use ally_dualpyr_native_pipeline::{
    run,
    wire::{write_packet, Kind, Packet},
    RawSink, Result, Shaders,
};
use std::io::{Cursor, Read, Write};
use std::os::unix::process::CommandExt;
use std::path::PathBuf;
use std::process::{Child, ChildStdin, Command, Stdio};
use std::time::Duration;

struct Guard(Option<Child>, bool);
impl Drop for Guard {
    fn drop(&mut self) {
        if let Some(mut child) = self.0.take() {
            if self.1 {
                // The private peer and its receiver share this test-only process group.
                unsafe { libc::kill(-(child.id() as i32), libc::SIGKILL) };
            } else {
                let _ = child.kill();
            }
            let _ = child.wait();
        }
    }
}

fn shader_bundle() -> Shaders {
    let path =
        PathBuf::from(std::env::var("ALLY_SPV_DIR").expect("trusted validated SPIR-V directory"));
    // SAFETY: explicitly opt into the validated offline build output.
    unsafe { Shaders::load_trusted(&path).unwrap() }
}

fn worker(case: &str) -> WorkerClient {
    let mut command = Command::new("python3");
    command.args([
        "-B",
        concat!(env!("CARGO_MANIFEST_DIR"), "/tests/mock_worker.py"),
        case,
    ]);
    WorkerClient::spawn(&mut command, Duration::from_secs(10)).unwrap()
}

fn color_frame(pts: u64, rgba: [u8; 4]) -> Vec<u8> {
    let mut data = b"AF01RGBA".to_vec();
    for n in [64u32, 36, 64 * 4, 64 * 36 * 4] {
        data.extend_from_slice(&n.to_le_bytes());
    }
    data.extend_from_slice(&pts.to_le_bytes());
    for _ in 0..64 * 36 {
        data.extend_from_slice(&rgba);
    }
    data
}

fn crc32(bytes: impl Iterator<Item = u8>) -> u32 {
    let mut crc = u32::MAX;
    for byte in bytes {
        crc ^= u32::from(byte);
        for _ in 0..8 {
            crc = (crc >> 1) ^ if crc & 1 != 0 { 0xedb88320 } else { 0 };
        }
    }
    !crc
}

fn xrgb_crc(bgra: &[u8]) -> u32 {
    crc32(bgra.chunks_exact(4).flat_map(|p| {
        (0xff000000u32 | u32::from(p[2]) << 16 | u32::from(p[1]) << 8 | u32::from(p[0]))
            .to_ne_bytes()
    }))
}

struct HeaderTap<'a, W: Write> {
    stream: &'a mut W,
    header: [u8; 64],
    copied: usize,
}
impl<W: Write> Write for HeaderTap<'_, W> {
    fn write(&mut self, bytes: &[u8]) -> std::io::Result<usize> {
        let written = self.stream.write(bytes)?;
        let n = written.min(64 - self.copied);
        self.header[self.copied..self.copied + n].copy_from_slice(&bytes[..n]);
        self.copied += n;
        Ok(written)
    }
    fn flush(&mut self) -> std::io::Result<()> {
        self.stream.flush()
    }
}
struct PacketSink<W: Write> {
    stream: W,
    headers: Vec<[u8; 64]>,
    crcs: Vec<u32>,
    colors: bool,
}
impl<W: Write> RawSink for PacketSink<W> {
    fn emit(&mut self, packet: &Packet<'_>) -> Result<()> {
        if self.colors {
            let i = (packet.pts / 100_000_000) as u8;
            let expected = [30 + 4 * i, 20 + 4 * i, 10 + 4 * i, 255];
            let tolerance = u8::from(packet.kind == Kind::Generated);
            for pixel in packet.bgra.chunks_exact(4) {
                for (value, reference) in pixel.iter().zip(expected) {
                    assert!(
                        value.abs_diff(reference) <= tolerance,
                        "known color frame {:?} expected {:?}",
                        pixel,
                        expected
                    );
                }
            }
        }
        let mut tap = HeaderTap {
            stream: &mut self.stream,
            header: [0; 64],
            copied: 0,
        };
        write_packet(&mut tap, packet)?;
        assert_eq!(tap.copied, 64);
        self.headers.push(tap.header);
        self.crcs.push(xrgb_crc(packet.bgra));
        Ok(())
    }
}

fn start_peer(count: usize, commits: usize, mode: &str) -> (Guard, ChildStdin) {
    let receiver = std::env::var("ALLY_RECEIVE_BIN")
        .expect("explicit compiled tools/linux-present/.build/receive path");
    let script = concat!(env!("CARGO_MANIFEST_DIR"), "/tests/wayland_stack_peer.py");
    let mut process = Command::new("python3")
        .args([
            "-B",
            script,
            &receiver,
            &count.to_string(),
            "64",
            "36",
            &commits.to_string(),
            mode,
        ])
        .process_group(0)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    let input = process.stdin.take().unwrap();
    (Guard(Some(process), true), input)
}

type HeaderIds = (u16, u64, u64, u64, u64);
fn ids(header: &[u8; 64]) -> HeaderIds {
    assert_eq!(&header[..8], b"AF02RGBA");
    assert_eq!(&header[10..12], &[0; 2]);
    assert_eq!(&header[28..32], &[0; 4]);
    for (offset, n) in [(12, 64u32), (16, 36), (20, 256), (24, 9216)] {
        assert_eq!(
            u32::from_le_bytes(header[offset..offset + 4].try_into().unwrap()),
            n
        );
    }
    let at = |offset| u64::from_le_bytes(header[offset..offset + 8].try_into().unwrap());
    (
        u16::from_le_bytes(header[8..10].try_into().unwrap()),
        at(32),
        at(40),
        at(48),
        at(56),
    )
}

/// Buffer only this tiny diagnostic batch before paced presentation, so a
/// slow software Vulkan shader JIT is not mistaken for protocol/pixel loss.
/// The actual AF02 bytes are then delivered verbatim over a real FIFO.
struct BoundedBytes {
    bytes: Vec<u8>,
    limit: usize,
}
impl Write for BoundedBytes {
    fn write(&mut self, bytes: &[u8]) -> std::io::Result<usize> {
        if bytes.len() > self.limit - self.bytes.len() {
            return Err(std::io::Error::other("test AF02 memory bound exceeded"));
        }
        self.bytes.extend_from_slice(bytes);
        Ok(bytes.len())
    }
    fn flush(&mut self) -> std::io::Result<()> {
        Ok(())
    }
}

fn produce<W: Write>(
    input: &mut impl Read,
    case: &str,
    count: usize,
    stream: W,
    colors: bool,
) -> (
    Result<ally_dualpyr_native_pipeline::Stats>,
    PacketSink<W>,
    String,
) {
    let shaders = shader_bundle();
    let mut sink = PacketSink {
        stream,
        headers: Vec::new(),
        crcs: Vec::new(),
        colors,
    };
    let client = worker(case);
    let pid = client.pid().unwrap();
    let mut metadata = Vec::new();
    let result = run(
        input,
        &mut metadata,
        Some(&mut sink),
        count,
        &shaders,
        client,
        Duration::from_secs(30),
    );
    assert!(
        !std::path::Path::new(&format!("/proc/{pid}")).exists(),
        "AFGP child not reaped"
    );
    (result, sink, String::from_utf8(metadata).unwrap())
}

fn stack(
    input: &mut impl Read,
    case: &str,
    count: usize,
    commits: usize,
    fail: bool,
    colors: bool,
) -> (Vec<HeaderIds>, Vec<u32>, String) {
    let (result, headers, crcs, metadata, mut peer_guard) = if fail {
        // Failure test intentionally keeps the producer and receiver directly
        // connected: a hard worker failure must close the real FIFO and
        // the receiver must reject its incomplete batch.
        let (peer, stream) = start_peer(count, commits, "fail");
        let (result, sink, metadata) = produce(input, case, count, stream, colors);
        let PacketSink {
            stream,
            headers,
            crcs,
            ..
        } = sink;
        drop(stream);
        (result, headers, crcs, metadata, peer)
    } else {
        assert!(count <= 3, "this barrier is for tiny test fixtures only");
        let (result, sink, metadata) = produce(
            input,
            case,
            count,
            BoundedBytes {
                bytes: Vec::new(),
                limit: (2 * count - 1) * (64 + 64 * 36 * 4),
            },
            colors,
        );
        assert!(result.is_ok(), "controller buffer test failed: {result:?}");
        let PacketSink {
            stream,
            headers,
            crcs,
            ..
        } = sink;
        let (peer, mut fifo) = start_peer(count, commits, "success");
        fifo.write_all(&stream.bytes).unwrap();
        drop(fifo); // Exact EOF after the complete, unmodified AF02 batch.
        (result, headers, crcs, metadata, peer)
    };
    let peer = peer_guard.0.take().unwrap().wait_with_output().unwrap();
    assert!(
        peer.status.success(),
        "private peer failed: {} {}",
        String::from_utf8_lossy(&peer.stdout),
        String::from_utf8_lossy(&peer.stderr)
    );
    let lines = String::from_utf8(peer.stdout).unwrap();
    let seen: Vec<_> = lines
        .lines()
        .filter_map(|line| {
            if line.starts_with("commit=") {
                let c = line.split("crc32=").nth(1).unwrap();
                Some(u32::from_str_radix(c, 16).unwrap())
            } else {
                None
            }
        })
        .collect();
    assert_eq!(
        seen, crcs,
        "receiver SHM CRCs differ from actual controller packets"
    );
    if fail {
        assert!(result.is_err());
        assert!(!metadata.contains("completed=true"));
        assert!(lines.contains("receiver_exit=1 receiver_feedback_checked=False"));
    } else {
        let stats = result.unwrap();
        assert_eq!(stats.real_frames, count);
        assert_eq!(stats.real_frames + stats.generated_frames, commits);
        assert!(metadata.contains("completed=true"));
        assert!(lines.contains("receiver_exit=0 receiver_feedback_checked=True"));
    }
    (headers.iter().map(ids).collect(), crcs, metadata)
}

#[test]
#[ignore = "explicit mocked AFGP + software Vulkan + fake Wayland peer; set ALLY_SPV_DIR and ALLY_RECEIVE_BIN"]
fn complete_known_colors_over_fifo_and_wayland_shm() {
    let data: Vec<_> = (0..3u64)
        .flat_map(|i| {
            color_frame(
                i * 200_000_000,
                [10 + 8 * i as u8, 20 + 8 * i as u8, 30 + 8 * i as u8, 255],
            )
        })
        .collect();
    let (headers, _, metadata) = stack(&mut Cursor::new(data), "colors", 3, 5, false, true);
    assert_eq!(
        headers,
        [
            (1, 0, 1, 1, 1),
            (2, 100_000_000, 1, 1, 2),
            (1, 200_000_000, 1, 2, 2),
            (2, 300_000_000, 1, 2, 3),
            (1, 400_000_000, 1, 3, 3)
        ]
    );
    assert!(metadata.contains("real_frames=3 generated_frames=2 output_frames=5"));
}

#[test]
#[ignore = "explicit mocked AFGP + actual Python AF01 fixture + software Vulkan + fake Wayland peer"]
fn complete_python_fixture_over_fifo_and_wayland_shm() {
    let path = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../linux-capture/frame_stream.py");
    let producer = Command::new("python3")
        .arg("-B")
        .arg(path)
        .args(["fixture", "--count", "3"])
        .stdout(Stdio::piped())
        .spawn()
        .unwrap();
    let mut guard = Guard(Some(producer), false);
    let mut input = guard.0.as_mut().unwrap().stdout.take().unwrap();
    let (headers, crcs, _) = stack(&mut input, "ready", 3, 5, false, false);
    drop(input);
    assert!(guard.0.take().unwrap().wait().unwrap().success());
    assert_eq!(
        headers,
        [
            (1, 0, 1, 1, 1),
            (2, 8_333_333, 1, 1, 2),
            (1, 16_666_666, 1, 2, 2),
            (2, 24_999_999, 1, 2, 3),
            (1, 33_333_333, 1, 3, 3)
        ]
    );
    // Independently verify all real-frame CRCs against Python fixture geometry
    // and colors (background and moving 8x8 square).
    for i in 0..3usize {
        let mut bgra = Vec::new();
        for y in 0..36 {
            for x in 0..64 {
                let rgb = if (14..22).contains(&y) && (i * 3..i * 3 + 8).contains(&x) {
                    [0xff, 0xc0, 0x40]
                } else {
                    [0x12, 0x24, 0x38]
                };
                bgra.extend_from_slice(&[rgb[2], rgb[1], rgb[0], 0xff]);
            }
        }
        assert_eq!(crcs[2 * i], xrgb_crc(&bgra));
    }
}

#[test]
#[ignore = "explicit failing mock AFGP + fake Wayland; receiver must reject short FIFO and worker is reaped"]
fn complete_stack_failure_reaps_worker_and_receiver_rejects_partial() {
    let data: Vec<_> = (0..3u64)
        .flat_map(|i| color_frame(i * 200_000_000, [10, 20, 30, 255]))
        .collect();
    let (headers, _, metadata) = stack(&mut Cursor::new(data), "bad_id", 3, 1, true, false);
    assert_eq!(headers, [(1, 0, 1, 1, 1)]);
    assert!(!metadata.contains("completed=true"));
}

#[test]
#[ignore = "direct synthetic FIFO smoke; late drops allowed, no real-time performance claim"]
fn direct_fifo_smoke_accepts_only_ordered_submitted_subset() {
    let data: Vec<_> = (0..3u64)
        .flat_map(|i| {
            color_frame(
                i * 200_000_000,
                [10 + 8 * i as u8, 20 + 8 * i as u8, 30 + 8 * i as u8, 255],
            )
        })
        .collect();
    let (mut peer, stream) = start_peer(3, 5, "direct");
    let (result, sink, metadata) = produce(&mut Cursor::new(data), "colors", 3, stream, true);
    let PacketSink {
        stream,
        headers,
        crcs,
        ..
    } = sink;
    drop(stream);
    let stats = result.unwrap();
    assert_eq!((stats.real_frames, stats.generated_frames), (3, 2));
    assert!(metadata.contains("completed=true"));
    assert_eq!(headers.len(), 5);
    let output = peer.0.take().unwrap().wait_with_output().unwrap();
    assert!(
        output.status.success(),
        "direct peer failed: {} {}",
        String::from_utf8_lossy(&output.stdout),
        String::from_utf8_lossy(&output.stderr)
    );
    let lines = String::from_utf8(output.stdout).unwrap();
    let seen: Vec<_> = lines
        .lines()
        .filter_map(|line| {
            if line.starts_with("commit=") {
                Some(u32::from_str_radix(line.split("crc32=").nth(1).unwrap(), 16).unwrap())
            } else {
                None
            }
        })
        .collect();
    assert!(!seen.is_empty() && seen.len() <= crcs.len());
    assert_eq!(
        seen.last(),
        crcs.last(),
        "receiver preserves final real frame"
    );
    let mut remaining = crcs.iter();
    for checksum in &seen {
        assert!(
            remaining.by_ref().any(|c| c == checksum),
            "submitted CRC is not an ordered subset"
        );
    }
    assert!(lines.contains("receiver_exit=0 receiver_feedback_checked=True"));
    eprintln!(
        "direct synthetic FIFO: {}",
        lines
            .lines()
            .find(|line| line.starts_with("direct_submitted="))
            .unwrap()
    );
}
