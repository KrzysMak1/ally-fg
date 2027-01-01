pub mod wire;
pub type Result<T> = std::result::Result<T, Box<dyn std::error::Error>>;

const MAX_GAP_NS: u64 = 250_000_000;
pub const MAX_INPUT_FRAMES: usize = 120;

fn midpoint(anchor_pts: u64, current_pts: u64, anchor_id: u64, last_id: u64) -> Option<u64> {
    let gap = current_pts.checked_sub(anchor_pts)?;
    if anchor_id != last_id || !(2..=MAX_GAP_NS).contains(&gap) {
        return None;
    }
    Some(anchor_pts + gap / 2)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn midpoint_is_strictly_between_adjacent_real_frames() {
        assert_eq!(midpoint(0, 20, 5, 5), Some(10));
        assert_eq!(midpoint(100, 103, 7, 7), Some(101));
        assert_eq!(
            midpoint(u64::MAX - 4, u64::MAX - 1, 7, 7),
            Some(u64::MAX - 3)
        );
        assert_eq!(midpoint(0, 20, 5, 6), None);
        assert_eq!(midpoint(10, 11, 5, 5), None);
        assert_eq!(midpoint(10, 9, 5, 5), None);
        assert_eq!(midpoint(0, 250_000_001, 5, 5), None);
    }
}

use ally_afgp_client::{Reply, WorkerClient};
use ally_vulkan_native::{DownscalePass, MotionInputs, MotionMode, MotionPass};
use std::io::{Read, Write};
use std::path::Path;
use std::time::{Duration, Instant};
use wire::{Frame, Geometry, Kind, Packet};

/// Output only. Production always requires the original AFGP worker and
/// Vulkan renderer. A raw sink is optional; the default emits metadata only.
pub trait RawSink {
    fn emit(&mut self, packet: &Packet<'_>) -> Result<()>;
}

pub struct Shaders {
    vertex: Vec<u32>,
    downscale: Vec<u32>,
    midpoint: Vec<u32>,
}

impl Shaders {
    /// # Safety
    /// Directory must contain the trusted, validated modules corresponding to
    /// the original descriptor/entrypoint ABI from tools/vulkan-shaders.
    /// This loader bounds sizes and verifies SPIR-V framing, not semantic
    /// shader interface, provenance or safety. Do not pass downloaded modules.
    pub unsafe fn load_trusted(dir: &Path) -> Result<Self> {
        fn load(path: &Path) -> Result<Vec<u32>> {
            const MAX_MODULE: usize = 4 * 1024 * 1024;
            let file = std::fs::File::open(path)?;
            let mut bytes = Vec::new();
            file.take((MAX_MODULE + 1) as u64).read_to_end(&mut bytes)?;
            if !(20..=MAX_MODULE).contains(&bytes.len())
                || bytes.len() % 4 != 0
                || bytes[..4] != [0x03, 0x02, 0x23, 0x07]
            {
                return Err("invalid bounded SPIR-V module".into());
            }
            Ok(bytes
                .chunks_exact(4)
                .map(|w| u32::from_le_bytes(w.try_into().unwrap()))
                .collect())
        }
        Ok(Self {
            vertex: load(&dir.join("vs_main.spv"))?,
            downscale: load(&dir.join("ps_downscale.spv"))?,
            midpoint: load(&dir.join("ps_dualpyr_4tap.spv"))?,
        })
    }

    fn passes(&self, geometry: Geometry) -> Result<Passes> {
        let extent = geometry.extent()?;
        // SAFETY: constructor requires a caller-selected trusted validated set.
        let downscale =
            unsafe { DownscalePass::with_extent(&self.vertex, &self.downscale, extent)? };
        let midpoint = unsafe {
            MotionPass::with_extent(
                &self.vertex,
                &self.midpoint,
                MotionMode::Interpolate,
                extent,
            )?
        };
        Ok(Passes {
            geometry,
            downscale,
            midpoint,
        })
    }
}

struct Passes {
    geometry: Geometry,
    downscale: DownscalePass,
    midpoint: MotionPass,
}

struct Anchor {
    generation: u64,
    id: u64,
    frame: Frame,
    down: Vec<u8>,
}
#[derive(Clone, Copy)]
struct Last {
    generation: u64,
    id: u64,
    geometry: Geometry,
    pts: u64,
}

#[derive(Debug, Default, PartialEq, Eq)]
pub struct Stats {
    pub real_frames: usize,
    pub generated_frames: usize,
}

/// Run a bounded source-timeline diagnostic batch. No capture, timer, display
/// or latency guarantee. A soft frame budget can drop a valid late midpoint;
/// the hard AFGP timeout remains terminal. No model inference fallback.
pub fn run(
    reader: &mut impl Read,
    metadata: &mut impl Write,
    mut raw: Option<&mut dyn RawSink>,
    count: usize,
    shaders: &Shaders,
    mut worker: WorkerClient,
    budget: Duration,
) -> Result<Stats> {
    if !(1..=MAX_INPUT_FRAMES).contains(&count) || budget.is_zero() {
        return Err("invalid frame count or budget".into());
    }
    let mut stats = Stats::default();
    let mut last: Option<Last> = None;
    let mut anchor: Option<Anchor> = None;
    let mut passes: Option<Passes> = None;
    for _ in 0..count {
        let frame = wire::read_frame(reader, last.map(|p| p.pts))?;
        let start = Instant::now();
        let reset = last.is_none_or(|p| {
            p.geometry != frame.geometry || !(2..=MAX_GAP_NS).contains(&(frame.pts - p.pts))
        });
        let (generation, id) = match last {
            None => (1, 1),
            Some(p) if reset => (p.generation + 1, 1),
            Some(p) => (p.generation, p.id + 1),
        };
        if reset {
            anchor = None;
        }
        if passes.as_ref().is_none_or(|p| p.geometry != frame.geometry) {
            // Release old GPU resources before allocating another extent.
            drop(passes.take());
            passes = Some(shaders.passes(frame.geometry)?);
        }
        let gpu = passes.as_mut().expect("passes initialized");
        let down = gpu.downscale.render(&frame.bgra)?;
        let reply = worker.request(generation, id, &down)?;
        let mut generated = None;
        let (status, reason, advance) = match reply {
            Reply::Primed { .. } => ("primed", "no_pair", true),
            Reply::Static { .. } => ("static", "static", false),
            Reply::Cut { .. } => ("cut", "scene_cut", true),
            Reply::Stale { .. } => ("stale", "stale", false),
            Reply::Ready {
                generation: returned_gen,
                previous,
                current,
                textures,
            } => {
                let a = anchor
                    .as_ref()
                    .ok_or("ready reply has no locally retained anchor")?;
                if returned_gen != generation
                    || current != id
                    || a.generation != generation
                    || a.id != previous
                    || a.frame.geometry != frame.geometry
                {
                    return Err("ready pair does not match local retained frames".into());
                }
                let candidate = last.and_then(|p| midpoint(a.frame.pts, frame.pts, a.id, p.id));
                if candidate.is_none() {
                    ("ready", "nonadjacent_anchor_or_gap", true)
                } else if start.elapsed() >= budget {
                    ("ready", "over_budget", true)
                } else {
                    let output = gpu.midpoint.render(
                        MotionInputs {
                            frame_a: &a.frame.bgra,
                            frame_b: &frame.bgra,
                            flow_a: textures.plane(0).ok_or("missing flow A")?,
                            flow_b: textures.plane(1).ok_or("missing flow B")?,
                            logits: textures.plane(2).ok_or("missing logits")?,
                            down_a: &a.down,
                            down_b: &down,
                        },
                        0.5,
                    )?;
                    if start.elapsed() >= budget {
                        ("ready", "over_budget", true)
                    } else {
                        generated = Some((candidate.expect("candidate checked"), previous, output));
                        ("ready", "midpoint", true)
                    }
                }
            }
        };
        if let Some((pts, previous, pixels)) = &generated {
            let packet = Packet {
                kind: Kind::Generated,
                geometry: frame.geometry,
                pts: *pts,
                generation,
                first: *previous,
                second: id,
                bgra: pixels,
            };
            if let Some(sink) = raw.as_deref_mut() {
                sink.emit(&packet)?;
            }
            writeln!(metadata,"kind=generated width={} height={} generation={generation} first_id={previous} second_id={id} pts_ns={pts} hardware_execution=unverified",
                frame.geometry.width,frame.geometry.height)?;
            stats.generated_frames += 1;
        }
        let packet = Packet {
            kind: Kind::Real,
            geometry: frame.geometry,
            pts: frame.pts,
            generation,
            first: id,
            second: id,
            bgra: &frame.bgra,
        };
        if let Some(sink) = raw.as_deref_mut() {
            sink.emit(&packet)?;
        }
        writeln!(metadata,"kind=real width={} height={} generation={generation} first_id={id} second_id={id} pts_ns={} worker={status} reason={reason} hardware_execution=unverified",
            frame.geometry.width,frame.geometry.height,frame.pts)?;
        stats.real_frames += 1;
        last = Some(Last {
            generation,
            id,
            geometry: frame.geometry,
            pts: frame.pts,
        });
        if advance {
            anchor = Some(Anchor {
                generation,
                id,
                frame,
                down,
            });
        }
    }
    wire::require_eof(reader)?;
    worker.finish()?;
    writeln!(metadata,"completed=true real_frames={} generated_frames={} output_frames={} hardware_execution=unverified rendering=vulkan_offscreen",
        stats.real_frames,stats.generated_frames,stats.real_frames+stats.generated_frames)?;
    metadata.flush()?;
    Ok(stats)
}
