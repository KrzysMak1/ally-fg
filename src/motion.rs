#[cfg(test)]
mod tests {
    use super::*;

    // The pre-extraction Windows loop, kept as a test-only behavioral oracle.
    fn legacy_metrics(x_prev: &[f32], x_curr: &[f32], plane: usize) -> (f32, f32) {
        let mut sad = 0.0f32;
        let mut cnt = 0u32;
        let mut h_prev = [[0u32; 16]; 3];
        let mut h_curr = [[0u32; 16]; 3];
        let mut p = 0usize;
        while p < plane {
            for ch in 0..3 {
                let idx = ch * plane + p;
                let a = x_prev[idx];
                let b = x_curr[idx];
                sad += (b - a).abs();
                let ba = ((a * 15.999) as isize).clamp(0, 15) as usize;
                let bb = ((b * 15.999) as isize).clamp(0, 15) as usize;
                h_prev[ch][ba] += 1;
                h_curr[ch][bb] += 1;
            }
            cnt += 1;
            p += 17;
        }
        let mean_diff = sad / ((cnt * 3).max(1) as f32);
        let inv_cnt = 1.0f32 / (cnt.max(1) as f32);
        let mut hist_sum = 0.0f32;
        for ch in 0..3 {
            for bin in 0..16 {
                hist_sum += (h_curr[ch][bin] as f32 - h_prev[ch][bin] as f32).abs() * inv_cnt;
            }
        }
        (mean_diff, hist_sum / 3.0)
    }

    fn assert_metrics_parity(prev: &[f32], curr: &[f32], plane: usize) {
        let expected = legacy_metrics(prev, curr, plane);
        let actual = frame_metrics(prev, curr, plane);
        assert_eq!(actual.mean_diff.to_bits(), expected.0.to_bits());
        assert_eq!(actual.rgb_hist_l1.to_bits(), expected.1.to_bits());
    }

    #[test]
    fn metrics_are_bit_exact_for_encoder_sized_planar_frames() {
        let plane = 384 * 256;
        let prev: Vec<f32> = (0..plane * 3)
            .map(|i| ((i * 73 + 91) % 256) as f32 / 255.0)
            .collect();
        let other: Vec<f32> = (0..plane * 3)
            .map(|i| ((i * 13 + 19) % 256) as f32 / 255.0)
            .collect();
        assert_metrics_parity(&prev, &other, plane);
        assert_metrics_parity(&prev, &prev, plane);
        assert_metrics_parity(&vec![0.0; plane * 3], &vec![1.0; plane * 3], plane);
        let actual = frame_metrics(&prev, &prev, plane);
        assert_eq!(actual.mean_diff, 0.0);
        assert_eq!(actual.rgb_hist_l1, 0.0);
    }

    #[test]
    fn metrics_keep_stride_and_planar_channel_offsets() {
        let plane = 35; // samples 0,17,34 in each RGB plane
        let prev = vec![0.0; plane * 3];
        let mut curr = prev.clone();
        curr[1] = 1.0;
        curr[plane + 2] = 1.0;
        let unsampled = frame_metrics(&prev, &curr, plane);
        assert_eq!(unsampled.mean_diff, 0.0);
        assert_eq!(unsampled.rgb_hist_l1, 0.0);
        curr[plane + 17] = 1.0;
        assert_metrics_parity(&prev, &curr, plane);
        let sampled = frame_metrics(&prev, &curr, plane);
        assert_eq!(sampled.mean_diff, 1.0 / 9.0);
        assert_eq!(sampled.rgb_hist_l1, (2.0 / 3.0) / 3.0);
    }

    #[test]
    #[should_panic(expected = "planar RGB")]
    fn malformed_planar_dimensions_are_rejected() {
        frame_metrics(&[0.0; 9], &[0.0; 8], 3);
    }

    #[test]
    #[should_panic(expected = "planar RGB")]
    fn overflowing_plane_length_is_rejected() {
        frame_metrics(&[], &[], usize::MAX);
    }

    fn next(x: f32) -> f32 {
        f32::from_bits(x.to_bits() + 1)
    }

    fn previous(x: f32) -> f32 {
        f32::from_bits(x.to_bits() - 1)
    }

    #[test]
    fn scene_cut_thresholds_are_strict_and_combined() {
        assert!(!is_scene_cut(0.16, 0.0));
        assert!(is_scene_cut(next(0.16), 0.0));
        assert!(!is_scene_cut(0.035, 0.29));
        assert!(is_scene_cut(next(0.035), 0.29));
        assert!(!is_scene_cut(0.036, 0.28));
        assert!(is_scene_cut(0.036, next(0.28)));
        assert!(!is_scene_cut(0.025, 0.9));
        assert!(is_scene_cut(next(0.025), 0.9));
        assert!(!is_scene_cut(0.026, 0.42));
        assert!(is_scene_cut(0.026, next(0.42)));
    }

    #[test]
    fn scene_cut_ignores_tint_flicker_and_whip_pan_but_catches_menu() {
        assert!(!is_scene_cut(0.0027, 0.85));
        assert!(!is_scene_cut(0.11, 0.18));
        assert!(is_scene_cut(0.045, 0.45));
        assert!(is_scene_cut(0.20, 0.10));
    }

    #[test]
    fn static_threshold_meets_exact_streak_boundary() {
        for streak in [0, 9] {
            assert!(classify_motion(previous(0.0008), 0.0, streak).is_static);
            assert!(!classify_motion(0.0008, 0.0, streak).is_static);
            assert!(!classify_motion(0.0027, 0.85, streak).is_static);
        }
        assert!(classify_motion(0.0027, 0.85, 10).is_static);
        assert!(classify_motion(previous(0.0035), 0.0, 10).is_static);
        assert!(!classify_motion(0.0035, 0.0, 10).is_static);
        assert_eq!(classify_motion(0.0, 0.0, u32::MAX).static_streak, u32::MAX);
        let cut = classify_motion(0.2, 0.0, u32::MAX);
        assert!(cut.scene_cut);
        assert!(!cut.is_static);
        assert_eq!(cut.static_streak, 0);
    }

    #[test]
    fn classifier_matches_original_state_updates_across_boundaries() {
        for streak in [0, 1, 9, 10, 11, u32::MAX] {
            for sad in [
                0.0,
                previous(0.0008),
                0.0008,
                next(0.0008),
                previous(0.0035),
                0.0035,
                next(0.0035),
                0.025,
                next(0.025),
                0.035,
                next(0.035),
                0.16,
                next(0.16),
                f32::NAN,
            ] {
                for hist in [0.0, 0.28, next(0.28), 0.42, next(0.42), 2.0, f32::NAN] {
                    let scene_cut =
                        sad > 0.16 || (sad > 0.035 && hist > 0.28) || (sad > 0.025 && hist > 0.42);
                    let static_thr = if streak >= 10 { 0.0035 } else { 0.0008 };
                    let is_static = !scene_cut && sad < static_thr;
                    let static_streak = if is_static {
                        streak.saturating_add(1)
                    } else {
                        0
                    };
                    let actual = classify_motion(sad, hist, streak);
                    assert_eq!(
                        (actual.scene_cut, actual.is_static, actual.static_streak),
                        (scene_cut, is_static, static_streak),
                        "sad={sad}, hist={hist}, streak={streak}"
                    );
                }
            }
        }
    }

    #[test]
    fn idle_hysteresis_matches_legacy_state_for_all_valid_scores() {
        for initial in 0..=8u8 {
            for was_idle in [false, true] {
                for is_static in [false, true] {
                    for sad in [
                        0.0,
                        0.0027,
                        previous(0.015),
                        0.015,
                        next(0.015),
                        1.0,
                        f32::NAN,
                    ] {
                        let mut expected = initial;
                        if is_static {
                            expected = expected.saturating_sub(1);
                        } else if sad >= 0.015 {
                            expected = 8;
                        } else {
                            expected = (expected + 2).min(8);
                        }
                        let expected_idle = if was_idle {
                            expected < 8
                        } else {
                            expected == 0
                        };
                        let mut actual = initial;
                        assert_eq!(
                            transition_idle(&mut actual, was_idle, is_static, sad),
                            expected_idle
                        );
                        assert_eq!(actual, expected);
                    }
                }
            }
        }
    }

    #[test]
    fn idle_stays_during_isolated_flicker_and_wakes_on_motion() {
        let mut score = 0;
        let mut idle = true;
        for _ in 0..5 {
            for _ in 0..3 {
                idle = transition_idle(&mut score, idle, false, 0.0027);
                assert!(idle);
            }
            for _ in 0..10 {
                idle = transition_idle(&mut score, idle, true, 0.0);
            }
            assert_eq!(score, 0);
        }
        for i in 0..4 {
            idle = transition_idle(&mut score, idle, false, 0.003);
            assert_eq!(idle, i < 3);
        }
        assert_eq!(score, 8);
        for i in 0..8 {
            idle = transition_idle(&mut score, idle, true, 0.0);
            assert_eq!(idle, i == 7);
        }
        assert!(!transition_idle(&mut score, idle, false, 0.015));
        assert_eq!(score, 8);
    }
}

#[derive(Debug)]
pub(crate) struct MotionMetrics {
    pub(crate) mean_diff: f32,
    pub(crate) rgb_hist_l1: f32,
}

#[derive(Debug)]
pub(crate) struct MotionClassification {
    pub(crate) scene_cut: bool,
    pub(crate) is_static: bool,
    pub(crate) static_streak: u32,
}

/// Fast strided planar RGB SAD and per-channel 16-bin histogram L1.
///
/// For the Windows encoder the plane is ENC_H * ENC_W; inputs must contain
/// exactly three contiguous planes. Keep the donor's traversal, arithmetic
/// types and accumulation order: its thresholds were tuned against them.
/// This deliberately samples every 17th pixel, not the whole input frame.
pub(crate) fn frame_metrics(previous: &[f32], current: &[f32], plane: usize) -> MotionMetrics {
    let len = plane.checked_mul(3).expect("planar RGB length overflow");
    assert_eq!(previous.len(), len, "previous planar RGB length mismatch");
    assert_eq!(current.len(), len, "current planar RGB length mismatch");
    let mut sad = 0.0f32;
    let mut cnt = 0u32;
    let mut h_prev = [[0u32; 16]; 3];
    let mut h_curr = [[0u32; 16]; 3];
    let mut p = 0usize;
    while p < plane {
        for ch in 0..3 {
            let idx = ch * plane + p;
            let a = previous[idx];
            let b = current[idx];
            sad += (b - a).abs();
            let ba = ((a * 15.999) as isize).clamp(0, 15) as usize;
            let bb = ((b * 15.999) as isize).clamp(0, 15) as usize;
            h_prev[ch][ba] += 1;
            h_curr[ch][bb] += 1;
        }
        cnt += 1;
        p += 17;
    }
    let mean_diff = sad / ((cnt * 3).max(1) as f32);
    let inv_cnt = 1.0f32 / (cnt.max(1) as f32);
    let mut hist_sum = 0.0f32;
    for ch in 0..3 {
        for bin in 0..16 {
            hist_sum += (h_curr[ch][bin] as f32 - h_prev[ch][bin] as f32).abs() * inv_cnt;
        }
    }
    MotionMetrics {
        mean_diff,
        rgb_hist_l1: hist_sum / 3.0,
    }
}

/// Scene-cut detector combining mean RGB SAD and 16-bin histogram L1.
/// Requires mean_diff > 0.025 on the histogram-only clause so flat solid-color wallpapers
/// shifting 1/255 across a 1/16 bin boundary never false-trigger a scene cut!
#[inline]
pub(crate) fn is_scene_cut(mean_diff: f32, rgb_hist_l1: f32) -> bool {
    mean_diff > 0.16
        || (mean_diff > 0.035 && rgb_hist_l1 > 0.28)
        || (mean_diff > 0.025 && rgb_hist_l1 > 0.42)
}

/// Schmitt-trigger static idle threshold: strict while active; tolerate tiny
/// flickers after 10 consecutive static observations. The caller must keep
/// the previous frame anchored when static, just as the Windows backend does.
pub(crate) fn classify_motion(
    mean_diff: f32,
    rgb_hist_l1: f32,
    static_streak: u32,
) -> MotionClassification {
    let scene_cut = is_scene_cut(mean_diff, rgb_hist_l1);
    let static_thr = if static_streak >= 10 { 0.0035 } else { 0.0008 };
    let is_static = !scene_cut && mean_diff < static_thr;
    MotionClassification {
        scene_cut,
        is_static,
        static_streak: if is_static {
            static_streak.saturating_add(1)
        } else {
            0
        },
    }
}

/// Leaky-bucket hysteresis filter for desktop/pause 30 Hz idle throttling:
/// Invisible Windows 11 DWM/MPO taskbar tint flickers (1–3 frames of ~0.0027 SAD followed by
/// dozens of 0.0000 static frames) never push `score` to 8, keeping idle 30/30 rock-solid.
/// Real game/video motion (>= 0.015 SAD jumps to 8 on frame 1; sustained micro-motion adds +2
/// vs -1 per static frame) wakes full-speed FG immediately and stays awake even at 50% duty cycle.
/// Score is caller-initialized to zero and remains in 0..=8.
pub(crate) fn update_idle_motion_score(score: &mut u8, is_static: bool, mean_diff: f32) -> bool {
    if is_static {
        *score = score.saturating_sub(1);
    } else if mean_diff >= 0.015 {
        *score = 8;
    } else {
        *score = (*score + 2).min(8);
    }
    *score == 0
}

/// Determine whether to treat the frame as idle using the same two
/// transition thresholds as the Windows presentation loop.
pub(crate) fn transition_idle(
    score: &mut u8,
    was_idle: bool,
    is_static: bool,
    mean_diff: f32,
) -> bool {
    let at_zero = update_idle_motion_score(score, is_static, mean_diff);
    if was_idle {
        *score < 8
    } else {
        at_zero
    }
}
