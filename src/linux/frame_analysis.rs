#[cfg(test)]
mod tests {
    use super::*;

    fn constant(rgba: [u8; 4]) -> Vec<u8> {
        rgba.to_vec()
    }

    fn result(width: u32, height: u32, rgba: &[u8]) -> Vec<f32> {
        let mut dst = vec![0.0; PLANAR_LEN];
        downscale_rgba(width, height, rgba, &mut dst).unwrap();
        dst
    }

    #[test]
    fn constant_color_preserves_rgb_channels_and_normalization() {
        let a = result(1, 1, &[19, 71, 233, 0]);
        let b = result(1, 1, &[19, 71, 233, 255]);
        assert_eq!(a, b);
        for (c, byte) in [19u8, 71, 233].into_iter().enumerate() {
            assert!(a[c * PLANE..(c + 1) * PLANE]
                .iter()
                .all(|&x| x.to_bits() == (f32::from(byte) * INV255).to_bits()));
        }
    }

    #[test]
    fn linear_clamp_matches_analytic_two_texel_ramp() {
        let rgba = [0, 0, 0, 255, 255, 0, 0, 255];
        let down = result(2, 1, &rgba);
        for y in [0, ENC_H / 2, ENC_H - 1] {
            let at = |x| down[y * ENC_W + x];
            assert_eq!(at(0), 0.0);
            assert_eq!(at(191), 127.0 * INV255);
            assert_eq!(at(192), 128.0 * INV255);
            assert_eq!(at(383), 255.0 * INV255);
        }
        assert!(down[PLANE..].iter().all(|&x| x == 0.0));
    }

    #[test]
    fn quarter_texel_offsets_average_four_taps_not_center_sample() {
        // Full-height vertical red line at source pixel x=10; identical
        // source/output width. Quarter-pixel offsets give weights 1/8,
        // 3/4, 1/8; a center-only sampler would instead produce 0,255,0.
        let mut rgba = vec![0u8; ENC_W * 4];
        rgba[10 * 4] = 255;
        let down = result(ENC_W as u32, 1, &rgba);
        assert_eq!(down[8], 0.0);
        assert_eq!(down[9], 32.0 * INV255);
        assert_eq!(down[10], 191.0 * INV255);
        assert_eq!(down[11], 32.0 * INV255);
        assert_eq!(down[12], 0.0);
        // Same reasoning on vertical axis, with blue input.
        let mut rgba = vec![0u8; ENC_H * 4];
        rgba[10 * 4 + 2] = 255;
        let down = result(1, ENC_H as u32, &rgba);
        assert_eq!(down[2 * PLANE + 9 * ENC_W], 32.0 * INV255);
        assert_eq!(down[2 * PLANE + 10 * ENC_W], 191.0 * INV255);
        assert_eq!(down[2 * PLANE + 11 * ENC_W], 32.0 * INV255);
    }

    #[test]
    fn malformed_payload_dimensions_and_destination_are_rejected() {
        let mut dst = vec![0.0; PLANAR_LEN];
        for (w, h, rgba) in [
            (0, 1, &[0; 4][..]),
            (4097, 1, &[0; 4]),
            (1, 1, &[0; 3]),
            (1, 1, &[0; 5]),
            (4096, 4096, &[0; 4]),
        ] {
            assert!(downscale_rgba(w, h, rgba, &mut dst).is_err());
        }
        assert!(downscale_rgba(1, 1, &[0; 4], &mut [0.0; 1]).is_err());
    }

    #[test]
    fn first_frame_primes_and_identical_pixels_enter_idle() {
        let mut analyzer = FrameAnalyzer::default();
        let pixels = constant([11, 40, 80, 255]);
        assert_eq!(
            analyzer.observe(1, 1, &pixels, false).unwrap(),
            Observation::Primed
        );
        match analyzer.observe(1, 1, &pixels, false).unwrap() {
            Observation::Compared {
                mean_diff,
                rgb_hist_l1,
                scene_cut,
                is_static,
                static_streak,
                idle_score,
                idle,
            } => {
                assert_eq!((mean_diff, rgb_hist_l1), (0.0, 0.0));
                assert!(!scene_cut && is_static && idle);
                assert_eq!((static_streak, idle_score), (1, 0));
            }
            _ => panic!("expected comparison"),
        }
    }

    #[test]
    fn scene_cut_wakes_idle_and_replaces_static_anchor() {
        let mut analyzer = FrameAnalyzer::default();
        let black = constant([0, 0, 0, 255]);
        let white = constant([255, 255, 255, 255]);
        analyzer.observe(1, 1, &black, false).unwrap();
        analyzer.observe(1, 1, &black, false).unwrap();
        match analyzer.observe(1, 1, &white, false).unwrap() {
            Observation::Compared {
                mean_diff,
                rgb_hist_l1,
                scene_cut,
                is_static,
                static_streak,
                idle_score,
                idle,
            } => {
                assert_eq!(mean_diff, 1.0);
                assert!((rgb_hist_l1 - 2.0).abs() < 1e-6);
                assert!(scene_cut && !is_static && !idle);
                assert_eq!((static_streak, idle_score), (0, 8));
            }
            _ => panic!("expected comparison"),
        }
        match analyzer.observe(1, 1, &white, false).unwrap() {
            Observation::Compared {
                mean_diff,
                is_static,
                idle_score,
                ..
            } => {
                assert_eq!(mean_diff, 0.0);
                assert!(is_static);
                assert_eq!(idle_score, 7);
            }
            _ => panic!("expected comparison"),
        }
    }

    #[test]
    fn static_anchor_stays_fixed_so_subtle_changes_accumulate() {
        let mut analyzer = FrameAnalyzer::default();
        analyzer.observe(1, 1, &[0, 0, 0, 255], false).unwrap();
        for _ in 0..10 {
            analyzer.observe(1, 1, &[0, 0, 0, 255], false).unwrap();
        }
        assert!(matches!(
            analyzer.observe(1, 1, &[1, 0, 0, 255], false).unwrap(),
            Observation::Compared {
                is_static: true,
                static_streak: 11,
                ..
            }
        ));
        // If the previous tiny red=1 static frame were used as anchor the
        // red=3 change would be 2/(255*3) < 0.0035. The correct anchor is zero.
        assert!(matches!(
            analyzer.observe(1, 1, &[3, 0, 0, 255], false).unwrap(),
            Observation::Compared {
                is_static: false,
                static_streak: 0,
                idle_score: 2,
                ..
            }
        ));
    }

    #[test]
    fn reset_replaces_anchor_and_resets_idle_and_streak() {
        let mut analyzer = FrameAnalyzer::default();
        analyzer.observe(1, 1, &[0, 0, 0, 255], false).unwrap();
        analyzer
            .observe(1, 1, &[255, 255, 255, 255], false)
            .unwrap();
        assert_eq!(
            analyzer.observe(1, 1, &[3, 7, 9, 255], true).unwrap(),
            Observation::Primed
        );
        assert!(matches!(
            analyzer.observe(1, 1, &[3, 7, 9, 255], false).unwrap(),
            Observation::Compared {
                is_static: true,
                static_streak: 1,
                idle_score: 0,
                idle: true,
                ..
            }
        ));
    }
}

const ENC_W: usize = 384;
const ENC_H: usize = 256;
const PLANE: usize = ENC_W * ENC_H;
const PLANAR_LEN: usize = 3 * PLANE;
const INV255: f32 = 1.0 / 255.0;

#[derive(Debug, PartialEq)]
pub(super) enum Observation {
    Primed,
    Compared {
        mean_diff: f32,
        rgb_hist_l1: f32,
        scene_cut: bool,
        is_static: bool,
        static_streak: u32,
        idle_score: u8,
        idle: bool,
    },
}

#[derive(Default)]
pub(super) struct FrameAnalyzer {
    geometry: Option<(u32, u32)>,
    anchor: Vec<f32>,
    current: Vec<f32>,
    static_streak: u32,
    idle_score: u8,
    idle: bool,
}

#[derive(Clone, Copy)]
struct LinearTap {
    lo: usize,
    hi: usize,
    fraction: f64,
}

fn axis_taps(source: usize, destination: usize, index: usize) -> [LinearTap; 2] {
    [0.25, 0.75].map(|subpixel| {
        // Output pixel center +/- quarter output texel, converted from
        // normalized texture coordinates to source texel-center coordinates.
        let position = (((index as f64 + subpixel) / destination as f64) * source as f64 - 0.5)
            .clamp(0.0, (source - 1) as f64);
        let lo = position.floor() as usize;
        LinearTap {
            lo,
            hi: (lo + 1).min(source - 1),
            fraction: position - lo as f64,
        }
    })
}

/// CPU reference of HLSL ps_downscale and Windows BGRA-to-CHW conversion.
/// Four linear CLAMP samples at output-texel offsets (+/-0.25,+/-0.25),
/// averaged in byte units. Use f64 reference weights and explicit nearest
/// ties-even UNORM8 quantization; GPU filtering precision/rounding can differ.
/// Input is packed RGBA8 (not BGRA); ignore alpha, retain RGB order, normalize
/// quantized bytes using the Windows f32 multiplication by 1/255.
/// This is neither GPU bit-parity nor a real-time throughput implementation.
pub(super) fn downscale_rgba(
    width: u32,
    height: u32,
    rgba: &[u8],
    dst: &mut [f32],
) -> Result<(), &'static str> {
    if !(1..=4096).contains(&width) || !(1..=4096).contains(&height) {
        return Err("invalid source geometry");
    }
    let bytes = (width as usize)
        .checked_mul(height as usize)
        .and_then(|pixels| pixels.checked_mul(4))
        .ok_or("source size overflow")?;
    if bytes > 32 << 20 || rgba.len() != bytes {
        return Err("invalid packed RGBA source length");
    }
    if dst.len() != PLANAR_LEN {
        return Err("invalid 384x256 planar RGB destination length");
    }
    let width = width as usize;
    let height = height as usize;
    let xs: Vec<_> = (0..ENC_W).map(|x| axis_taps(width, ENC_W, x)).collect();
    let ys: Vec<_> = (0..ENC_H).map(|y| axis_taps(height, ENC_H, y)).collect();
    for (oy, y_taps) in ys.iter().enumerate() {
        for (ox, x_taps) in xs.iter().enumerate() {
            let mut channel_sums = [0.0; 3];
            for y in y_taps {
                for x in x_taps {
                    let top_lo = 4 * (y.lo * width + x.lo);
                    let top_hi = 4 * (y.lo * width + x.hi);
                    let bottom_lo = 4 * (y.hi * width + x.lo);
                    let bottom_hi = 4 * (y.hi * width + x.hi);
                    for (ch, sum) in channel_sums.iter_mut().enumerate() {
                        let top = f64::from(rgba[top_lo + ch]) * (1.0 - x.fraction)
                            + f64::from(rgba[top_hi + ch]) * x.fraction;
                        let bottom = f64::from(rgba[bottom_lo + ch]) * (1.0 - x.fraction)
                            + f64::from(rgba[bottom_hi + ch]) * x.fraction;
                        *sum += top * (1.0 - y.fraction) + bottom * y.fraction;
                    }
                }
            }
            let pixel = oy * ENC_W + ox;
            for (ch, sum) in channel_sums.into_iter().enumerate() {
                let quantized = (sum * 0.25).round_ties_even().clamp(0.0, 255.0) as u8;
                dst[ch * PLANE + pixel] = f32::from(quantized) * INV255;
            }
        }
    }
    Ok(())
}

impl FrameAnalyzer {
    /// Compare to the last non-static (or initial) anchor, like the Windows
    /// NPU pipeline's static early return. A geometry or external timing
    /// discontinuity primes a fresh sequence, including idle hysteresis.
    pub(super) fn observe(
        &mut self,
        width: u32,
        height: u32,
        rgba: &[u8],
        reset: bool,
    ) -> Result<Observation, String> {
        if self.current.len() != PLANAR_LEN {
            self.current
                .try_reserve_exact(PLANAR_LEN - self.current.len())
                .map_err(|error| format!("cannot allocate CPU reference tensor: {error}"))?;
            self.current.resize(PLANAR_LEN, 0.0);
        }
        downscale_rgba(width, height, rgba, &mut self.current).map_err(str::to_owned)?;
        if reset || self.geometry != Some((width, height)) {
            self.geometry = Some((width, height));
            self.static_streak = 0;
            self.idle_score = 0;
            self.idle = false;
            std::mem::swap(&mut self.anchor, &mut self.current);
            return Ok(Observation::Primed);
        }
        let metrics = crate::motion::frame_metrics(&self.anchor, &self.current, PLANE);
        let classification = crate::motion::classify_motion(
            metrics.mean_diff,
            metrics.rgb_hist_l1,
            self.static_streak,
        );
        self.static_streak = classification.static_streak;
        self.idle = crate::motion::transition_idle(
            &mut self.idle_score,
            self.idle,
            classification.is_static,
            metrics.mean_diff,
        );
        if !classification.is_static {
            std::mem::swap(&mut self.anchor, &mut self.current);
        }
        Ok(Observation::Compared {
            mean_diff: metrics.mean_diff,
            rgb_hist_l1: metrics.rgb_hist_l1,
            scene_cut: classification.scene_cut,
            is_static: classification.is_static,
            static_streak: self.static_streak,
            idle_score: self.idle_score,
            idle: self.idle,
        })
    }
}

impl std::fmt::Display for Observation {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Primed => f.write_str("analysis=cpu_reference motion=primed"),
            Self::Compared{mean_diff,rgb_hist_l1,scene_cut,is_static,static_streak,idle_score,idle} =>
                write!(f, "analysis=cpu_reference motion=compared mean_diff={mean_diff:.9} rgb_hist_l1={rgb_hist_l1:.9} scene_cut={scene_cut} is_static={is_static} static_streak={static_streak} idle_score={idle_score} idle={idle}"),
        }
    }
}
