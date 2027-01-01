use ally_afgp_client::WorkerClient;
use ally_dualpyr_native_pipeline::{
    run,
    wire::{write_packet, Packet},
    RawSink, Result, Shaders,
};
use std::io::Cursor;
use std::path::PathBuf;
use std::process::Command;
use std::time::Duration;

#[derive(Default)]
struct MemorySink(Vec<u8>);
impl RawSink for MemorySink {
    fn emit(&mut self, packet: &Packet<'_>) -> Result<()> {
        write_packet(&mut self.0, packet)
    }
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

fn shaders() -> Shaders {
    let dir =
        PathBuf::from(std::env::var("ALLY_SPV_DIR").expect("trusted validated SPIR-V directory"));
    // SAFETY: ignored test explicitly requires validated shader output.
    unsafe { Shaders::load_trusted(&dir).unwrap() }
}

fn frame(width: u32, height: u32, pts: u64, rgba: [u8; 4]) -> Vec<u8> {
    let mut result = b"AF01RGBA".to_vec();
    for n in [width, height, width * 4, width * height * 4] {
        result.extend_from_slice(&n.to_le_bytes());
    }
    result.extend_from_slice(&pts.to_le_bytes());
    for _ in 0..width * height {
        result.extend_from_slice(&rgba);
    }
    result
}

#[derive(Debug)]
struct Record {
    kind: u16,
    width: u32,
    height: u32,
    pts: u64,
    generation: u64,
    first: u64,
    second: u64,
    payload: Vec<u8>,
}
fn decode(mut data: &[u8]) -> Vec<Record> {
    let mut records = Vec::new();
    while !data.is_empty() {
        assert_eq!(&data[..8], b"AF02RGBA");
        assert_eq!(&data[10..12], &[0, 0]);
        assert_eq!(&data[28..32], &[0; 4]);
        let u32at = |i| u32::from_le_bytes(data[i..i + 4].try_into().unwrap());
        let u64at = |i| u64::from_le_bytes(data[i..i + 8].try_into().unwrap());
        let size = u32at(24) as usize;
        assert_eq!(u32at(20), u32at(12) * 4);
        assert_eq!(size, (u32at(16) * u32at(20)) as usize);
        records.push(Record {
            kind: u16::from_le_bytes(data[8..10].try_into().unwrap()),
            width: u32at(12),
            height: u32at(16),
            pts: u64at(32),
            generation: u64at(40),
            first: u64at(48),
            second: u64at(56),
            payload: data[64..64 + size].to_vec(),
        });
        data = &data[64 + size..];
    }
    assert!(records.windows(2).all(|pair| pair[0].pts < pair[1].pts));
    records
}

#[test]
#[ignore = "requires Vulkan and trusted ALLY_SPV_DIR; model replies explicitly mocked"]
fn actual_vulkan_downscale_and_midpoint_preserve_rgba_and_pts() {
    let input: Vec<_> = (0..3u64)
        .flat_map(|i| {
            frame(
                64,
                36,
                i * 20,
                [
                    10 + (8 * i) as u8,
                    20 + (8 * i) as u8,
                    30 + (8 * i) as u8,
                    255,
                ],
            )
        })
        .collect();
    let mut meta = Vec::new();
    let mut raw = MemorySink::default();
    let result = run(
        &mut Cursor::new(input),
        &mut meta,
        Some(&mut raw),
        3,
        &shaders(),
        worker("colors"),
        Duration::from_secs(30),
    )
    .unwrap();
    assert_eq!((result.real_frames, result.generated_frames), (3, 2));
    let records = decode(&raw.0);
    assert_eq!(records.len(), 5);
    for (i, record) in records.iter().enumerate() {
        assert_eq!(record.pts, i as u64 * 10);
        assert_eq!(record.generation, 1);
        assert_eq!((record.width, record.height), (64, 36));
        let color = [10 + 4 * i as u8, 20 + 4 * i as u8, 30 + 4 * i as u8, 255];
        for px in record.payload.chunks_exact(4) {
            for (a, e) in px.iter().zip(color) {
                assert!(
                    a.abs_diff(e) <= u8::from(i % 2 == 1),
                    "record {i} actual {px:?} reference {color:?}"
                );
            }
        }
        if i % 2 == 0 {
            assert_eq!(record.kind, 1);
            assert_eq!(record.first, record.second);
        } else {
            assert_eq!(record.kind, 2);
            assert_eq!(record.first + 1, record.second);
        }
    }
    let meta = String::from_utf8(meta).unwrap();
    assert!(meta.contains("completed=true real_frames=3 generated_frames=2 output_frames=5"));
    assert!(meta.contains("hardware_execution=unverified"));
}

#[test]
#[ignore = "requires Vulkan and trusted ALLY_SPV_DIR; model replies explicitly mocked"]
fn static_cut_nonadjacent_geometry_and_gap_preserve_real_frames() {
    let frames = [
        (64, 36, 0),
        (64, 36, 20),
        (64, 36, 40),
        (64, 36, 60),
        (64, 36, 80),
        (64, 36, 100),
        (32, 16, 120),
        (32, 16, 140),
        (32, 16, 250_000_141),
    ];
    let input: Vec<_> = frames
        .iter()
        .flat_map(|&(w, h, pts)| frame(w, h, pts, [10, 20, 30, 255]))
        .collect();
    let mut meta = Vec::new();
    let mut raw = MemorySink::default();
    let result = run(
        &mut Cursor::new(input),
        &mut meta,
        Some(&mut raw),
        frames.len(),
        &shaders(),
        worker("history"),
        Duration::from_secs(30),
    )
    .unwrap();
    assert_eq!((result.real_frames, result.generated_frames), (9, 3));
    let records = decode(&raw.0);
    let real: Vec<_> = records.iter().filter(|r| r.kind == 1).collect();
    assert_eq!(
        real.iter().map(|r| r.pts).collect::<Vec<_>>(),
        frames.map(|x| x.2)
    );
    assert_eq!(
        real.iter()
            .map(|r| (r.generation, r.first))
            .collect::<Vec<_>>(),
        [
            (1, 1),
            (1, 2),
            (1, 3),
            (1, 4),
            (1, 5),
            (1, 6),
            (2, 1),
            (2, 2),
            (3, 1)
        ]
    );
    assert_eq!(
        records
            .iter()
            .filter(|r| r.kind == 2)
            .map(|r| (r.pts, r.first, r.second))
            .collect::<Vec<_>>(),
        [(50, 3, 4), (90, 5, 6), (130, 1, 2)]
    );
    let meta = String::from_utf8(meta).unwrap();
    for reason in [
        "reason=static",
        "reason=scene_cut",
        "reason=nonadjacent_anchor_or_gap",
    ] {
        assert!(meta.contains(reason));
    }
}

#[test]
#[ignore = "requires Vulkan and trusted ALLY_SPV_DIR; model replies explicitly mocked"]
fn budget_drops_midpoint_and_bad_worker_or_trailing_input_never_completes() {
    let input: Vec<_> = [0, 20, 40]
        .into_iter()
        .flat_map(|pts| frame(32, 16, pts, [10, 20, 30, 255]))
        .collect();
    let mut meta = Vec::new();
    let shaders = shaders();
    let stats = run(
        &mut Cursor::new(&input),
        &mut meta,
        None,
        3,
        &shaders,
        worker("late"),
        Duration::from_nanos(1),
    )
    .unwrap();
    assert_eq!((stats.real_frames, stats.generated_frames), (3, 0));
    assert!(String::from_utf8(meta)
        .unwrap()
        .contains("reason=over_budget"));
    for (case, data, count) in [
        ("bad_id", input.clone(), 3),
        ("ready", [input.clone(), vec![1]].concat(), 3),
    ] {
        let mut meta = Vec::new();
        assert!(run(
            &mut Cursor::new(data),
            &mut meta,
            None,
            count,
            &shaders,
            worker(case),
            Duration::from_secs(30)
        )
        .is_err());
        assert!(!String::from_utf8(meta).unwrap().contains("completed=true"));
    }
}

#[test]
#[ignore = "requires Vulkan and trusted ALLY_SPV_DIR; actual AF01 fixture producer and mock model replies"]
fn actual_python_af01_fixture_flows_through_native_controller() {
    let capture =
        std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../linux-capture/frame_stream.py");
    let mut producer = Command::new("python3")
        .arg("-B")
        .arg(capture)
        .args(["fixture", "--count", "3"])
        .stdout(std::process::Stdio::piped())
        .spawn()
        .unwrap();
    let mut source = producer.stdout.take().unwrap();
    let mut meta = Vec::new();
    let mut raw = MemorySink::default();
    let result = run(
        &mut source,
        &mut meta,
        Some(&mut raw),
        3,
        &shaders(),
        worker("ready"),
        Duration::from_secs(30),
    );
    drop(source);
    if result.is_err() {
        let _ = producer.kill();
    }
    assert!(producer.wait().unwrap().success());
    let result = result.unwrap();
    assert_eq!((result.real_frames, result.generated_frames), (3, 2));
    let records = decode(&raw.0);
    assert_eq!(
        records.iter().map(|r| r.pts).collect::<Vec<_>>(),
        [0, 8_333_333, 16_666_666, 24_999_999, 33_333_333]
    );
    assert!(records.iter().all(|r| (r.width, r.height) == (64, 36)));
    assert!(String::from_utf8(meta)
        .unwrap()
        .contains("completed=true real_frames=3 generated_frames=2"));
}
