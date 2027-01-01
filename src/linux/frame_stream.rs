#[cfg(test)]
mod tests {
    use super::*;
    use std::io::{Cursor, Read};

    fn header(width: u32, height: u32, stride: u32, bytes: u32, pts: u64) -> [u8; 32] {
        let mut h = [0; 32];
        h[..4].copy_from_slice(b"AF01");
        h[4..8].copy_from_slice(b"RGBA");
        for (i, v) in [width, height, stride, bytes].iter().enumerate() {
            h[8 + 4 * i..12 + 4 * i].copy_from_slice(&v.to_le_bytes());
        }
        h[24..].copy_from_slice(&pts.to_le_bytes());
        h
    }

    fn record(width: u32, height: u32, pts: u64) -> Vec<u8> {
        let size = width * height * 4;
        let mut r = header(width, height, width * 4, size, pts).to_vec();
        r.extend(std::iter::repeat_n(b'X', size as usize));
        r
    }

    fn inspect(data: Vec<u8>, count: usize, multiplier: u8) -> (Result<(), String>, String) {
        let mut output = Vec::new();
        let result = inspect_stream(&mut Cursor::new(data), &mut output, count, multiplier);
        (result, String::from_utf8(output).unwrap())
    }

    #[test]
    fn exact_record_and_zero_initial_pts_are_accepted() {
        let (result, output) = inspect(record(2, 1, 0), 1, 2);
        assert!(result.is_ok());
        assert_eq!(output, "frame=1 width=2 height=1 stride=8 payload_bytes=8 pts_ns=0 pacing=primed\nvalidated_frames=1\n");
    }

    #[test]
    fn successive_frames_predict_source_pts_with_requested_multiplier() {
        let data = [record(2, 1, 0), record(2, 1, 60)].concat();
        let (result, output) = inspect(data, 2, 3);
        assert!(result.is_ok());
        assert!(output.contains(
            "pacing=predicted predicted_generated_pts_ns=80,100 predicted_next_real_pts_ns=120"
        ));
        assert!(output.ends_with("validated_frames=2\n"));
    }

    #[test]
    fn geometry_changes_reset_pacing_history() {
        let data = [
            record(1, 2, 0),
            record(1, 2, 60),
            record(2, 1, 120),
            record(2, 1, 180),
        ]
        .concat();
        let (result, output) = inspect(data, 4, 2);
        assert!(result.is_ok());
        let lines: Vec<_> = output.lines().collect();
        assert!(lines[1].contains("predicted_generated_pts_ns=90"));
        // Same byte count, different width/height: invalidate the old prediction.
        assert!(lines[2].ends_with("pacing=geometry_change"));
        assert!(lines[3].contains("predicted_generated_pts_ns=210"));
    }

    #[test]
    fn invalid_pacing_gap_does_not_invalidate_well_formed_frame() {
        let data = [
            record(1, 1, 0),
            record(1, 1, 250_000_001),
            record(1, 1, 250_000_002),
            record(1, 1, 250_000_010),
        ]
        .concat();
        let (result, output) = inspect(data, 4, 4);
        assert!(result.is_ok());
        let lines: Vec<_> = output.lines().collect();
        assert!(lines[1].ends_with("pacing=discontinuity"));
        assert!(lines[2].ends_with("pacing=discontinuity"));
        assert!(lines[3].contains("predicted_generated_pts_ns=250000012,250000014,250000016"));
    }

    #[test]
    fn overflow_and_reserved_pts_are_never_predicted() {
        for pair in [[u64::MAX - 10, u64::MAX - 2], [u64::MAX - 8, u64::MAX - 4]] {
            let (result, output) = inspect(
                [record(1, 1, pair[0]), record(1, 1, pair[1])].concat(),
                2,
                2,
            );
            assert!(result.is_ok());
            assert!(output
                .lines()
                .nth(1)
                .unwrap()
                .ends_with("pacing=discontinuity"));
        }
    }

    #[test]
    fn duplicate_backwards_pts_are_rejected_across_geometry_changes() {
        for pts in [60, 59, u64::MAX] {
            let data = [record(1, 1, 60), record(2, 1, pts)].concat();
            let (result, output) = inspect(data, 2, 2);
            assert!(result.is_err());
            assert!(!output.contains("frame=2"));
            assert!(!output.contains("validated_frames"));
        }
        assert!(inspect(record(1, 1, u64::MAX), 1, 2).0.is_err());
    }

    #[test]
    fn malformed_headers_are_rejected_before_polling_payload() {
        let mut wrong_magic = header(1, 1, 4, 4, 0);
        wrong_magic[0] = b'X';
        let mut wrong_format = header(1, 1, 4, 4, 0);
        wrong_format[4..8].copy_from_slice(b"BGRA");
        for h in [
            wrong_magic,
            wrong_format,
            header(0, 1, 0, 0, 0),
            header(1, 0, 4, 0, 0),
            header(4097, 1, 16388, 16388, 0),
            header(1, 4097, 4, 16388, 0),
            header(u32::MAX, u32::MAX, u32::MAX, u32::MAX, 0),
            header(1, 1, 8, 8, 0),                  // padded
            header(2, 2, 8, 15, 0),                 // size mismatch
            header(4096, 2049, 16384, 33570816, 0), // >32 MiB
        ] {
            let mut reader = Cursor::new([h.as_slice(), &[b'X'; 16]].concat());
            let mut output = Vec::new();
            assert!(inspect_stream(&mut reader, &mut output, 1, 2).is_err());
            assert_eq!(
                reader.position(),
                32,
                "header must be rejected before payload"
            );
            assert!(output.is_empty());
        }
    }

    #[test]
    fn maximum_packed_geometry_is_accepted_without_frame_allocation() {
        let h = header(4096, 2048, 16384, 32 << 20, 42);
        let mut reader = Cursor::new(h).chain(std::io::repeat(0u8).take(32 << 20));
        let mut output = Vec::new();
        assert!(inspect_stream(&mut reader, &mut output, 1, 2).is_ok());
        assert!(String::from_utf8(output)
            .unwrap()
            .contains("payload_bytes=33554432"));
    }

    #[test]
    fn truncated_header_payload_and_missing_or_extra_frames_are_rejected() {
        for data in [vec![], vec![0; 31], record(1, 1, 0)[..35].to_vec()] {
            let (result, output) = inspect(data, 1, 2);
            assert!(result.is_err());
            assert!(output.is_empty());
        }
        for (data, count) in [
            (record(1, 1, 0), 2),
            ([record(1, 1, 0), record(1, 1, 1)].concat(), 1),
            ([record(1, 1, 0), vec![0]].concat(), 1),
        ] {
            let (result, output) = inspect(data, count, 2);
            assert!(result.is_err());
            assert!(!output.contains("validated_frames"));
        }
    }

    #[test]
    fn count_bounds_and_multiplier_checked_before_reading() {
        for (count, multiplier) in [(0, 2), (121, 2), (usize::MAX, 2), (1, 1), (1, 5)] {
            let mut reader = Cursor::new(record(1, 1, 0));
            let mut output = Vec::new();
            assert!(inspect_stream(&mut reader, &mut output, count, multiplier).is_err());
            assert_eq!(reader.position(), 0);
            assert!(output.is_empty());
        }
        let data: Vec<_> = (0..120).flat_map(|i| record(1, 1, i)).collect();
        assert!(inspect(data, 120, 2).0.is_ok());
    }

    #[test]
    fn analyze_restarts_on_geometry_and_timestamp_gap() {
        fn color_record(width: u32, height: u32, pts: u64, color: [u8; 4]) -> Vec<u8> {
            let mut r = record(width, height, pts);
            for px in r[32..].chunks_exact_mut(4) {
                px.copy_from_slice(&color);
            }
            r
        }
        let black = [0, 0, 0, 255];
        let white = [255, 255, 255, 255];
        let data = [
            color_record(1, 2, 0, black),
            color_record(1, 2, 60, white),
            color_record(2, 1, 120, black),
            color_record(2, 1, 180, black),
            color_record(2, 1, 250_000_181, white),
            color_record(2, 1, 250_000_241, white),
        ]
        .concat();
        let mut output = Vec::new();
        assert!(analyze_stream(&mut Cursor::new(data), &mut output, 6, 2).is_ok());
        let output = String::from_utf8(output).unwrap();
        let lines: Vec<_> = output.lines().collect();
        assert!(lines[1].contains("scene_cut=true"));
        assert!(lines[1].contains("idle_score=8"));
        assert!(lines[2].ends_with("pacing=geometry_change analysis=cpu_reference motion=primed"));
        assert!(lines[3].contains("is_static=true static_streak=1 idle_score=0 idle=true"));
        assert!(lines[4].ends_with("pacing=discontinuity analysis=cpu_reference motion=primed"));
        assert!(lines[5].contains("is_static=true static_streak=1 idle_score=0 idle=true"));
        assert_eq!(lines[6], "validated_frames=6");
    }

    #[test]
    fn analyze_rejects_malformed_or_truncated_before_reporting_pixels() {
        let mut invalid = record(1, 1, 0);
        invalid[0] = b'X';
        let truncated = record(2, 2, 0)[..35].to_vec();
        let extra = [record(1, 1, 0), vec![0]].concat();
        for (data, expect_summary) in [(invalid, false), (truncated, false), (extra, true)] {
            let mut output = Vec::new();
            assert!(analyze_stream(&mut Cursor::new(data), &mut output, 1, 2).is_err());
            let output = String::from_utf8(output).unwrap();
            assert_eq!(output.contains("analysis=cpu_reference"), expect_summary);
            assert!(!output.contains("validated_frames"));
            assert!(!output.contains("XXX"));
        }
    }

    #[test]
    fn incremental_short_reads_work_and_pixels_are_not_printed() {
        struct Short<R>(R);
        impl<R: Read> Read for Short<R> {
            fn read(&mut self, buf: &mut [u8]) -> std::io::Result<usize> {
                let max_len = buf.len().min(3);
                self.0.read(&mut buf[..max_len])
            }
        }
        let mut reader = Short(Cursor::new(record(5, 5, 0)));
        let mut output = Vec::new();
        assert!(inspect_stream(&mut reader, &mut output, 1, 2).is_ok());
        assert!(!String::from_utf8(output).unwrap().contains("XXX"));
    }
}

use super::{frame_analysis::FrameAnalyzer, pacing, MAX_CAPTURE_GAP_NS};
use std::io::{self, Read, Write};

const MAX_COUNT: usize = 120;
const MAX_PAYLOAD_BYTES: u32 = 32 << 20;
const HEADER_BYTES: usize = 32;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
struct Geometry {
    width: u32,
    height: u32,
    stride: u32,
    payload_bytes: u32,
}

#[derive(Clone, Copy, Debug)]
struct FrameHeader {
    geometry: Geometry,
    pts_ns: u64,
}

fn parse_header(
    bytes: &[u8; HEADER_BYTES],
    previous_pts: Option<u64>,
) -> Result<FrameHeader, &'static str> {
    if &bytes[..4] != b"AF01" || &bytes[4..8] != b"RGBA" {
        return Err("unsupported AF01 record version or pixel format");
    }
    let width = u32::from_le_bytes(bytes[8..12].try_into().unwrap());
    let height = u32::from_le_bytes(bytes[12..16].try_into().unwrap());
    let stride = u32::from_le_bytes(bytes[16..20].try_into().unwrap());
    let payload_bytes = u32::from_le_bytes(bytes[20..24].try_into().unwrap());
    let pts_ns = u64::from_le_bytes(bytes[24..32].try_into().unwrap());
    if !(1..=4096).contains(&width) || !(1..=4096).contains(&height) {
        return Err("invalid frame dimensions (expected 1..4096)");
    }
    if width.checked_mul(4) != Some(stride)
        || height.checked_mul(stride) != Some(payload_bytes)
        || payload_bytes > MAX_PAYLOAD_BYTES
    {
        return Err("invalid packed RGBA stride or payload length");
    }
    if pts_ns == u64::MAX || previous_pts.is_some_and(|previous| pts_ns <= previous) {
        return Err("missing or non-increasing PTS");
    }
    Ok(FrameHeader {
        geometry: Geometry {
            width,
            height,
            stride,
            payload_bytes,
        },
        pts_ns,
    })
}

fn read_exact(
    reader: &mut impl Read,
    bytes: &mut [u8],
    part: &str,
    frame_index: usize,
) -> Result<(), String> {
    reader.read_exact(bytes).map_err(|error| {
        if error.kind() == io::ErrorKind::UnexpectedEof {
            format!("frame {frame_index}: truncated {part}")
        } else {
            format!("frame {frame_index}: cannot read {part}: {error}")
        }
    })
}

/// Inspect metadata incrementally without storing or analyzing pixels.
pub(crate) fn inspect_stream(
    reader: &mut impl Read,
    writer: &mut impl Write,
    count: usize,
    multiplier: u8,
) -> Result<(), String> {
    process_stream(reader, writer, count, multiplier, false)
}

/// Explicit opt-in CPU reference analysis. Store at most one validated,
/// bounded RGBA payload and two fixed-size planar RGB tensors.
pub(crate) fn analyze_stream(
    reader: &mut impl Read,
    writer: &mut impl Write,
    count: usize,
    multiplier: u8,
) -> Result<(), String> {
    process_stream(reader, writer, count, multiplier, true)
}

/// The predictions use source PTS, not wall-clock render deadlines, and
/// are estimates superseded by subsequent captures. A stream is complete
/// only when the agreed number of records is followed by EOF.
fn process_stream(
    reader: &mut impl Read,
    writer: &mut impl Write,
    count: usize,
    multiplier: u8,
    analyze: bool,
) -> Result<(), String> {
    if !(1..=MAX_COUNT).contains(&count) {
        return Err("count must be 1..120".to_owned());
    }
    if !(2..=4).contains(&multiplier) {
        return Err("multiplier must be 2, 3 or 4".to_owned());
    }
    let mut previous: Option<FrameHeader> = None;
    let mut scratch = [0u8; 64 * 1024];
    let mut analyzer = analyze.then(FrameAnalyzer::default);
    let mut payload = Vec::new();
    for frame_index in 1..=count {
        let mut bytes = [0; HEADER_BYTES];
        read_exact(reader, &mut bytes, "header", frame_index)?;
        let frame = parse_header(&bytes, previous.map(|header| header.pts_ns))
            .map_err(|error| format!("frame {frame_index}: {error}"))?;
        let geometry = frame.geometry;
        let size = geometry.payload_bytes as usize;
        if analyze {
            if size > payload.len() {
                payload
                    .try_reserve_exact(size - payload.len())
                    .map_err(|error| {
                        format!("frame {frame_index}: cannot allocate RGBA payload: {error}")
                    })?;
            }
            payload.resize(size, 0u8);
            read_exact(reader, &mut payload, "payload", frame_index)?;
        } else {
            let mut remaining = size;
            while remaining != 0 {
                let chunk = remaining.min(scratch.len());
                read_exact(reader, &mut scratch[..chunk], "payload", frame_index)?;
                remaining -= chunk;
            }
        }

        let (timing, reset_history) = match previous {
            None => ("pacing=primed".to_owned(), true),
            Some(last) if last.geometry != geometry => ("pacing=geometry_change".to_owned(), true),
            Some(last) => match pacing::extrapolation_schedule(
                last.pts_ns,
                frame.pts_ns,
                multiplier,
                MAX_CAPTURE_GAP_NS,
            ) {
                Ok(plan) if plan.next_real_estimate_ns != u64::MAX => {
                    let predicted = plan
                        .generated_deadlines_ns()
                        .iter()
                        .map(u64::to_string)
                        .collect::<Vec<_>>()
                        .join(",");
                    (format!("pacing=predicted predicted_generated_pts_ns={predicted} predicted_next_real_pts_ns={}",
                        plan.next_real_estimate_ns), false)
                }
                // A legal timestamp can still be unsuitable for prediction:
                // discontinuity, sub-nanosecond target spacing or overflow.
                _ => ("pacing=discontinuity".to_owned(), true),
            },
        };
        let analysis = if let Some(analyzer) = &mut analyzer {
            let observation = analyzer
                .observe(geometry.width, geometry.height, &payload, reset_history)
                .map_err(|error| {
                    format!("frame {frame_index}: CPU reference analysis failed: {error}")
                })?;
            format!(" {observation}")
        } else {
            String::new()
        };
        writeln!(
            writer,
            "frame={frame_index} width={} height={} stride={} payload_bytes={} pts_ns={} {timing}{analysis}",
            geometry.width, geometry.height, geometry.stride, geometry.payload_bytes, frame.pts_ns
        )
        .map_err(|error| format!("cannot write frame summary: {error}"))?;
        previous = Some(frame);
    }
    let mut extra = [0u8; 1];
    match reader.read_exact(&mut extra) {
        Ok(()) => return Err("unexpected trailing data".to_owned()),
        Err(error) if error.kind() == io::ErrorKind::UnexpectedEof => (),
        Err(error) => return Err(format!("cannot verify end of stream: {error}")),
    }
    writeln!(writer, "validated_frames={count}")
        .map_err(|error| format!("cannot write stream summary: {error}"))?;
    writer
        .flush()
        .map_err(|error| format!("cannot flush stream summary: {error}"))
}
