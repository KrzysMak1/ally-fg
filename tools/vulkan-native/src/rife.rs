//! Fixed midpoint composition for packed RIFE fields.
use super::{FrameExtent, Pass, Result, Spec, DOWN};
use ash::vk::Format;

pub const RIFE_MASK_BYTES: usize = 384 * 256 * 4;
pub const RIFE_FLOW_BYTES: usize = 4 * RIFE_MASK_BYTES;
const FLOW: Spec = Spec {
    extent: DOWN.extent,
    format: Format::R32G32B32A32_SFLOAT,
    size: RIFE_FLOW_BYTES,
};
const MASK: Spec = Spec {
    extent: DOWN.extent,
    format: Format::R32_SFLOAT,
    size: RIFE_MASK_BYTES,
};

fn geometry(extent: FrameExtent) -> Result<()> {
    if extent.0.extent.width < 2 || extent.0.extent.height < 2 {
        return Err("aligned corners require at least 2x2".into());
    }
    Ok(())
}

/// Borrowed native BGRA8 and packed little-endian model textures.
/// Caller must verify NPU provenance, pairing and layout before use.
#[derive(Clone, Copy)]
pub struct RifeInputs<'a> {
    pub frame_a: &'a [u8],
    pub frame_b: &'a [u8],
    /// Interleaved Ax, Ay, Bx, By backward offsets in model pixels.
    pub flow: &'a [u8],
    /// Already sigmoid, one float per model pixel weighting frame A.
    pub mask: &'a [u8],
}
impl RifeInputs<'_> {
    pub fn validate(&self, extent: FrameExtent) -> Result<()> {
        geometry(extent)?;
        if self.frame_a.len() != extent.bytes() || self.frame_b.len() != extent.bytes() {
            return Err("RIFE native BGRA8 frame size mismatch".into());
        }
        for (name, data, len, range) in [
            (
                "flow",
                self.flow,
                RIFE_FLOW_BYTES,
                -1_000_000.0..=1_000_000.0,
            ),
            ("mask", self.mask, RIFE_MASK_BYTES, 0.0..=1.0),
        ] {
            if data.len() != len {
                return Err(format!("RIFE {name}: expected {len} bytes").into());
            }
            if data
                .as_chunks::<4>()
                .0
                .iter()
                .any(|&lane| !range.contains(&f32::from_le_bytes(lane)))
            {
                return Err(format!("RIFE {name}: nonfinite or out of range").into());
            }
        }
        Ok(())
    }
}
pub struct RifeMidpoint(Pass);
impl RifeMidpoint {
    /// # Safety
    /// Use trusted validated vs_main and rife_compose (main) SPIR-V with
    /// the exact bindings and formats documented in tools/rife-renderer.
    pub unsafe fn new(vertex: &[u32], fragment: &[u32], extent: FrameExtent) -> Result<Self> {
        geometry(extent)?;
        Ok(Self(Pass::new(
            vertex,
            fragment,
            c"main",
            &[extent.0, extent.0, FLOW, MASK],
            extent.0,
        )?))
    }
    pub fn render(&mut self, input: RifeInputs<'_>) -> Result<Vec<u8>> {
        input.validate(self.0.source)?;
        self.0.render(
            &[input.frame_a, input.frame_b, input.flow, input.mask],
            0,
            None,
        )
    }
}
